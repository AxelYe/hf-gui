"""Resumable download engine.

huggingface_hub 2.x downloads every file into a process-unique temporary file
and deletes it when the transfer is interrupted, so snapshot_download cannot
resume a partial file.  This module keeps the SDK for endpoint resolution
(hf_hub_url), token lookup and metadata, and implements the transfer itself:

* HTTP Range requests resume from the bytes already on disk
* bytes are written to <name>.incomplete and atomically moved on completion
* pausing stops workers at chunk boundaries and releases the queue slot
* a global token bucket enforces the optional speed limit (KB/s)
* one model task downloads up to FILE_WORKERS files in parallel
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import requests

from ..config import FILE_WORKERS, normalize_endpoint
from .hub import HubError, HubService

CHUNK_SIZE = 64 * 1024
RETRY_LIMIT = 3
ACTIVE_STATUSES = ("queued", "running", "pausing", "cancelling")
INCOMPLETE_SUFFIX = ".incomplete"

EVENT_TICK = "tick"
EVENT_STRUCTURE = "structure"


class _PauseDownload(Exception):
    pass


class _CancelDownload(Exception):
    pass


class _RetryableError(Exception):
    def __init__(self, kind: str, detail: str):
        super().__init__(detail or kind)
        self.kind = kind
        self.detail = detail


class _FatalError(Exception):
    def __init__(self, kind: str, detail: str):
        super().__init__(detail or kind)
        self.kind = kind
        self.detail = detail


@dataclass
class FilePlan:
    filename: str
    size: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {"filename": self.filename, "size": int(self.size or 0)}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "FilePlan":
        return cls(filename=str(data.get("filename") or ""), size=int(data.get("size") or 0))


@dataclass
class FileSnapshot:
    filename: str
    size: int
    downloaded: int
    status: str  # done | downloading | pending | failed


@dataclass
class TaskSnapshot:
    id: str
    repo_id: str
    revision: str
    local_dir: str
    status: str
    total_bytes: int
    received_bytes: int
    speed_bps: float
    eta_seconds: float | None
    files_total: int
    files_done: int
    files_failed: int
    error_kind: str
    error_detail: str
    created_at: float
    started_at: float
    finished_at: float
    files: list[FileSnapshot] = field(default_factory=list)

    @property
    def progress(self) -> float:
        if self.total_bytes <= 0:
            return 0.0 if self.status != "completed" else 1.0
        return max(0.0, min(1.0, self.received_bytes / self.total_bytes))

    @property
    def is_active(self) -> bool:
        return self.status in ACTIVE_STATUSES


@dataclass
class _Task:
    id: str
    repo_id: str
    revision: str | None
    local_dir: str
    files: list[FilePlan] = field(default_factory=list)
    sha: str = ""
    status: str = "queued"
    total_bytes: int = 0
    received_bytes: int = 0
    speed_bps: float = 0.0
    error_kind: str = ""
    error_detail: str = ""
    created_at: float = field(default_factory=time.time)
    started_at: float = 0.0
    finished_at: float = 0.0
    # runtime-only bookkeeping
    active: dict[str, int] = field(default_factory=dict)
    done: set[str] = field(default_factory=set)
    failed: dict[str, tuple[str, str]] = field(default_factory=dict)
    pause_event: threading.Event = field(default_factory=threading.Event)
    cancel_event: threading.Event = field(default_factory=threading.Event)
    _prev_received: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "repo_id": self.repo_id,
            "revision": self.revision,
            "local_dir": self.local_dir,
            "files": [f.to_dict() for f in self.files],
            "sha": self.sha,
            "status": self.status,
            "total_bytes": self.total_bytes,
            "error_kind": self.error_kind,
            "error_detail": self.error_detail,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
        }


def _now() -> float:
    return time.time()


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds") if ts else ""


class RateLimiter:
    """Global token bucket shared by all download workers."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._next = 0.0

    def reserve(self, nbytes: int, rate_bps: float) -> float:
        """Reserve time for `nbytes`; returns how long the caller should wait."""
        if rate_bps <= 0:
            return 0.0
        now = time.monotonic()
        with self._lock:
            start = max(self._next, now)
            self._next = start + nbytes / rate_bps
            return max(0.0, self._next - now)

    def reset(self) -> None:
        with self._lock:
            self._next = 0.0


class DownloadManager:
    """Queue + workers + progress tracking for model downloads."""

    def __init__(
        self,
        hub: HubService,
        state_path: Path | None = None,
        listener: Callable[[str, Any], None] | None = None,
        max_concurrent: int = 1,
        speed_limit_kbps: int = 0,
    ) -> None:
        self._hub = hub
        self._state_path = Path(state_path) if state_path else None
        self._listener = listener
        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._tasks: dict[str, _Task] = {}
        self._order: list[str] = []
        self._queue: deque[str] = deque()
        self._running = 0
        self._workers: dict[str, threading.Thread] = {}
        self._max_concurrent = max(1, int(max_concurrent or 1))
        self._speed_limit_kbps = max(0, int(speed_limit_kbps or 0))
        self._limiter = RateLimiter()
        self._stop = threading.Event()
        self._dirty = False
        self._load_state()
        self._scheduler = threading.Thread(target=self._schedule_loop, name="dl-scheduler", daemon=True)
        self._monitor = threading.Thread(target=self._monitor_loop, name="dl-monitor", daemon=True)
        self._scheduler.start()
        self._monitor.start()

    # ---- configuration --------------------------------------------------
    def set_concurrency(self, max_concurrent: int) -> None:
        with self._cond:
            self._max_concurrent = max(1, int(max_concurrent or 1))
            self._cond.notify_all()

    def set_speed_limit_kbps(self, kbps: int) -> None:
        with self._lock:
            self._speed_limit_kbps = max(0, int(kbps or 0))
            if self._speed_limit_kbps == 0:
                self._limiter.reset()

    def configure(self, max_concurrent: int, speed_limit_kbps: int) -> None:
        with self._cond:
            self._max_concurrent = max(1, int(max_concurrent or 1))
            self._speed_limit_kbps = max(0, int(speed_limit_kbps or 0))
            if self._speed_limit_kbps == 0:
                self._limiter.reset()
            self._cond.notify_all()

    @property
    def max_concurrent(self) -> int:
        with self._lock:
            return self._max_concurrent

    @property
    def running_count(self) -> int:
        with self._lock:
            return self._running

    # ---- persistence ----------------------------------------------------
    def _load_state(self) -> None:
        if not self._state_path or not self._state_path.exists():
            return
        try:
            data = json.loads(self._state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        items = data.get("tasks") if isinstance(data, dict) else None
        if not isinstance(items, list):
            return
        for item in items:
            try:
                task = self._task_from_dict(item)
            except Exception:
                continue
            if task is None:
                continue
            self._tasks[task.id] = task
            self._order.append(task.id)
        self._queue.extend(
            tid for tid in self._order if self._tasks[tid].status == "queued"
        )
        # Restore on-disk progress for interrupted tasks so the UI shows the
        # real partial state right after a restart.
        for task in self._tasks.values():
            if task.status == "paused" and task.files and task.local_dir:
                try:
                    self._restore_progress(task)
                except Exception:
                    pass

    @staticmethod
    def _task_from_dict(item: dict[str, Any]) -> _Task | None:
        if not isinstance(item, dict) or not item.get("id") or not item.get("repo_id"):
            return None
        files = [FilePlan.from_dict(f) for f in item.get("files") or [] if isinstance(f, dict)]
        status = str(item.get("status") or "paused")
        if status in ("queued", "running", "pausing", "cancelling"):
            # Interrupted by a previous exit: keep partial files, let the user resume.
            status = "paused"
        task = _Task(
            id=str(item["id"]),
            repo_id=str(item["repo_id"]),
            revision=item.get("revision") or None,
            local_dir=str(item.get("local_dir") or ""),
            files=files,
            sha=str(item.get("sha") or ""),
            status=status,
            total_bytes=int(item.get("total_bytes") or 0),
            error_kind=str(item.get("error_kind") or ""),
            error_detail=str(item.get("error_detail") or ""),
            created_at=float(item.get("created_at") or _now()),
            started_at=float(item.get("started_at") or 0),
            finished_at=float(item.get("finished_at") or 0),
        )
        return task

    def _save_state(self, force: bool = False) -> None:
        if not self._state_path:
            return
        with self._lock:
            if not force and not self._dirty:
                return
            payload = {"version": 1, "tasks": [self._tasks[tid].to_dict() for tid in self._order if tid in self._tasks]}
            self._dirty = False
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._state_path.with_suffix(self._state_path.suffix + ".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, self._state_path)
        except OSError:
            pass

    # ---- public task API ------------------------------------------------
    def enqueue(
        self,
        repo_id: str,
        *,
        revision: str | None = None,
        files: list[tuple[str, int]] | None = None,
        sha: str = "",
        target_dir: Path | str,
        total_bytes: int = 0,
    ) -> str:
        """Queue a model download; returns the task id.

        `files` may be omitted, in which case the worker resolves the file list
        from the Hub API.  Returns the id of an existing active task when the
        same repository is already queued into the same directory.
        """
        local_dir = str(Path(target_dir))
        file_plans = [FilePlan(str(name), int(size or 0)) for name, size in (files or []) if name and not str(name).endswith("/")]
        with self._cond:
            for tid in self._order:
                task = self._tasks[tid]
                if task.repo_id == repo_id and task.local_dir == local_dir and task.status in ACTIVE_STATUSES:
                    return task.id
            task = _Task(
                id=uuid.uuid4().hex,
                repo_id=repo_id,
                revision=revision or None,
                local_dir=local_dir,
                files=file_plans,
                sha=sha,
                total_bytes=int(total_bytes or sum(f.size for f in file_plans)),
                status="queued",
            )
            self._tasks[task.id] = task
            self._order.append(task.id)
            self._queue.append(task.id)
            self._dirty = True
            self._cond.notify_all()
        self._emit(EVENT_STRUCTURE)
        return task.id

    def pause(self, task_id: str) -> None:
        with self._cond:
            task = self._tasks.get(task_id)
            if task is None:
                return
            if task.status == "queued":
                try:
                    self._queue.remove(task_id)
                except ValueError:
                    pass
                task.status = "paused"
                self._dirty = True
                changed = True
            elif task.status == "running":
                task.status = "pausing"
                task.pause_event.set()
                changed = True
            else:
                changed = False
        if changed:
            self._emit(EVENT_STRUCTURE)

    def resume(self, task_id: str) -> None:
        with self._cond:
            task = self._tasks.get(task_id)
            if task is None or task.status != "paused":
                return
            task.pause_event.clear()
            task.cancel_event.clear()
            task.status = "queued"
            task.error_kind = ""
            task.error_detail = ""
            if task_id not in self._queue:
                self._queue.append(task_id)
            self._dirty = True
            self._cond.notify_all()
        self._emit(EVENT_STRUCTURE)

    def cancel(self, task_id: str) -> None:
        cleanup = False
        with self._cond:
            task = self._tasks.get(task_id)
            if task is None:
                return
            if task.status == "queued":
                try:
                    self._queue.remove(task_id)
                except ValueError:
                    pass
                task.status = "cancelled"
                task.finished_at = _now()
                cleanup = True
            elif task.status in ("running", "pausing"):
                task.status = "cancelling"
                task.pause_event.clear()
                task.cancel_event.set()
            elif task.status in ("paused", "failed"):
                task.status = "cancelled"
                task.finished_at = _now()
                cleanup = True
            else:
                return
            self._dirty = True
        if cleanup:
            self._cleanup_incomplete(task)
            self._emit(EVENT_STRUCTURE)

    def retry(self, task_id: str) -> None:
        with self._cond:
            task = self._tasks.get(task_id)
            if task is None or task.status not in ("failed", "cancelled"):
                return
            task.pause_event.clear()
            task.cancel_event.clear()
            task.error_kind = ""
            task.error_detail = ""
            task.finished_at = 0.0
            task.status = "queued"
            if task_id not in self._queue:
                self._queue.append(task_id)
            self._dirty = True
            self._cond.notify_all()
        self._emit(EVENT_STRUCTURE)

    def remove(self, task_id: str) -> bool:
        with self._cond:
            task = self._tasks.get(task_id)
            if task is None or task.status in ACTIVE_STATUSES:
                return False
            del self._tasks[task_id]
            self._order.remove(task_id)
            self._dirty = True
        self._save_state(force=True)
        self._emit(EVENT_STRUCTURE)
        return True

    def clear_finished(self) -> int:
        removed = 0
        with self._cond:
            keep: list[str] = []
            for tid in self._order:
                task = self._tasks[tid]
                if task.status in ("completed", "cancelled", "failed"):
                    del self._tasks[tid]
                    removed += 1
                else:
                    keep.append(tid)
            self._order = keep
            if removed:
                self._dirty = True
        if removed:
            self._save_state(force=True)
            self._emit(EVENT_STRUCTURE)
        return removed

    def task_snapshot(self, task_id: str) -> TaskSnapshot | None:
        with self._lock:
            task = self._tasks.get(task_id)
            return self._snapshot(task) if task else None

    def snapshot(self) -> list[TaskSnapshot]:
        with self._lock:
            return [self._snapshot(self._tasks[tid]) for tid in self._order if tid in self._tasks]

    def shutdown(self) -> None:
        """Stop workers; interrupted downloads become resumable paused tasks."""
        self._stop.set()
        with self._cond:
            for task in self._tasks.values():
                if task.status in ("queued", "running", "pausing", "cancelling"):
                    try:
                        self._queue.remove(task.id)
                    except ValueError:
                        pass
                    task.pause_event.set()
                    task.status = "paused"
            self._dirty = True
            self._cond.notify_all()
        self._save_state(force=True)
        self._scheduler.join(timeout=1.0)
        self._monitor.join(timeout=1.0)
        # Workers stop at the next chunk boundary; give them a moment so a
        # soon-to-be-created manager does not race them for the same files.
        with self._lock:
            workers = list(self._workers.values())
        for worker in workers:
            worker.join(timeout=2.0)

    # ---- internals ------------------------------------------------------
    def _emit(self, event: str) -> None:
        listener = self._listener
        if listener is None:
            return
        try:
            if event == EVENT_TICK:
                listener(EVENT_TICK, self.snapshot())
            else:
                listener(EVENT_STRUCTURE, self.snapshot())
        except Exception:
            pass

    def _snapshot(self, task: _Task) -> TaskSnapshot:
        files: list[FileSnapshot] = []
        for plan in task.files:
            if plan.filename in task.done:
                files.append(FileSnapshot(plan.filename, plan.size, plan.size, "done"))
            elif plan.filename in task.failed:
                files.append(FileSnapshot(plan.filename, plan.size, task.active.get(plan.filename, 0), "failed"))
            elif plan.filename in task.active:
                files.append(FileSnapshot(plan.filename, plan.size, task.active[plan.filename], "downloading"))
            else:
                files.append(FileSnapshot(plan.filename, plan.size, 0, "pending"))
        speed = task.speed_bps if task.status == "running" else 0.0
        remaining = max(0, task.total_bytes - task.received_bytes)
        eta: float | None = None
        if speed > 0 and task.total_bytes > 0:
            eta = remaining / speed
        return TaskSnapshot(
            id=task.id,
            repo_id=task.repo_id,
            revision=task.sha or task.revision or "main",
            local_dir=task.local_dir,
            status=task.status,
            total_bytes=task.total_bytes,
            received_bytes=task.received_bytes,
            speed_bps=speed,
            eta_seconds=eta,
            files_total=len(task.files),
            files_done=len(task.done),
            files_failed=len(task.failed),
            error_kind=task.error_kind,
            error_detail=task.error_detail,
            created_at=task.created_at,
            started_at=task.started_at,
            finished_at=task.finished_at,
            files=files,
        )

    def _schedule_loop(self) -> None:
        while not self._stop.is_set():
            with self._cond:
                while not self._stop.is_set() and (
                    not self._queue or self._running >= self._max_concurrent
                ):
                    self._cond.wait(0.5)
                if self._stop.is_set():
                    return
                task_id = self._queue.popleft()
                task = self._tasks.get(task_id)
                if task is None or task.status != "queued":
                    continue
                task.status = "running"
                task.started_at = _now()
                task.finished_at = 0.0
                self._running += 1
            worker = threading.Thread(target=self._run_task, args=(task,), name=f"dl-{task.id[:6]}", daemon=True)
            self._workers[task.id] = worker
            worker.start()

    def _monitor_loop(self) -> None:
        last_tick = 0.0
        last_save = time.monotonic()
        while not self._stop.is_set():
            time.sleep(0.2)
            now = time.monotonic()
            with self._lock:
                for tid in self._order:
                    task = self._tasks.get(tid)
                    if task is None:
                        continue
                    if task.status == "running":
                        delta = max(0, task.received_bytes - task._prev_received)
                        inst = delta / max(0.05, now - last_tick if last_tick else 0.2)
                        task.speed_bps = inst if task.speed_bps <= 0 else task.speed_bps * 0.55 + inst * 0.45
                        task._prev_received = task.received_bytes
                    else:
                        task.speed_bps = 0.0
                        task._prev_received = task.received_bytes
                dirty = self._dirty
            last_tick = now
            if dirty and now - last_save > 1.0:
                self._save_state()
                last_save = now
            # Only bother the UI while something is moving.
            with self._lock:
                any_active = any(self._tasks[t].status in ("running", "pausing", "cancelling") for t in self._order if t in self._tasks)
            if any_active or dirty:
                self._emit(EVENT_TICK)

    def _restore_progress(self, task: _Task) -> None:
        local_dir = Path(task.local_dir)
        total = 0
        received = 0
        done: set[str] = set()
        active: dict[str, int] = {}
        for plan in task.files:
            target = local_dir / plan.filename
            tmp = target.with_name(target.name + INCOMPLETE_SUFFIX)
            size = plan.size
            if target.exists():
                actual = target.stat().st_size
                if size and actual == size:
                    done.add(plan.filename)
                    total += size
                    received += size
                    continue
                if size == 0 and actual >= 0:
                    # Unknown remote size: trust an existing complete file.
                    done.add(plan.filename)
                    total += actual
                    received += actual
                    continue
            if size == 0:
                # Unknown size: only count it once discovered.
                if tmp.exists():
                    active[plan.filename] = tmp.stat().st_size
                    received += tmp.stat().st_size
                continue
            total += size
            if tmp.exists() and tmp.stat().st_size <= size:
                partial = tmp.stat().st_size
                if partial == size:
                    try:
                        os.replace(tmp, target)
                        done.add(plan.filename)
                        received += size
                        continue
                    except OSError:
                        pass
                active[plan.filename] = partial
                received += partial
        with self._lock:
            task.done = done
            task.active = active
            task.failed = {}
            task.total_bytes = total
            task.received_bytes = received
            task._prev_received = received

    def _run_task(self, task: _Task) -> None:
        final = "failed"
        error_kind = ""
        error_detail = ""
        try:
            if task.cancel_event.is_set():
                final = "cancelled"
            else:
                if not task.files:
                    detail = self._hub.get_model_detail(task.repo_id)
                    task.files = [
                        FilePlan(f.filename, f.size or 0)
                        for f in detail.files
                        if f.filename and not f.filename.endswith("/")
                    ]
                    task.sha = detail.sha or task.sha
                with self._lock:
                    self._restore_progress(task)
                self._emit(EVENT_TICK)
                with ThreadPoolExecutor(max_workers=FILE_WORKERS, thread_name_prefix="dl-file") as pool:
                    futures = [pool.submit(self._download_file, task, plan) for plan in task.files]
                    for fut in as_completed(futures):
                        try:
                            fut.result()
                        except (_PauseDownload, _CancelDownload):
                            pass
                        except Exception as exc:  # pragma: no cover - defensive
                            error_kind = error_kind or "unknown"
                            error_detail = error_detail or str(exc)
                if task.cancel_event.is_set():
                    final = "cancelled"
                elif task.pause_event.is_set():
                    final = "paused"
                elif task.failed:
                    final = "failed"
                    name, (kind, detail_text) = next(iter(task.failed.items()))
                    error_kind = kind
                    error_detail = f"{name}: {detail_text}" if detail_text else name
                else:
                    final = "completed"
                    self._write_model_state(task)
        except HubError as exc:
            final = "failed"
            error_kind = exc.kind or "hub"
            error_detail = exc.detail or str(exc)
        except Exception as exc:  # pragma: no cover - defensive
            final = "failed"
            error_kind = error_kind or "unknown"
            error_detail = error_detail or str(exc)
        with self._cond:
            if self._stop.is_set() and final == "paused":
                pass
            task.status = final
            task.speed_bps = 0.0
            task.finished_at = _now() if final != "paused" else 0.0
            task.error_kind = error_kind
            task.error_detail = error_detail
            self._running = max(0, self._running - 1)
            self._dirty = True
            self._cond.notify_all()
        if final == "cancelled":
            self._cleanup_incomplete(task)
        elif final == "completed":
            # Drop bookkeeping that no longer applies.
            with self._lock:
                task.active.clear()
                task.failed.clear()
        self._save_state(force=final == "completed")
        with self._lock:
            self._workers.pop(task.id, None)
        self._emit(EVENT_STRUCTURE)

    def _write_model_state(self, task: _Task) -> None:
        local_dir = Path(task.local_dir)
        try:
            local_dir.mkdir(parents=True, exist_ok=True)
            state = {
                "app": "hf-model-manager",
                "repo_id": task.repo_id,
                "revision": task.revision or "main",
                "sha": task.sha,
                "completed_at": _iso(_now()),
                "total_bytes": task.total_bytes,
                "files": [{"filename": p.filename, "size": p.size} for p in task.files],
            }
            tmp = local_dir / ".hf-model-manager.json.tmp"
            tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, local_dir / ".hf-model-manager.json")
        except OSError:
            pass

    def _cleanup_incomplete(self, task: _Task) -> None:
        local_dir = Path(task.local_dir)
        for plan in task.files:
            tmp = (local_dir / plan.filename).with_name(Path(plan.filename).name + INCOMPLETE_SUFFIX)
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass

    def _interruptible_sleep(self, seconds: float, task: _Task) -> bool:
        """Sleep unless paused/cancelled; True when the wait completed."""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if task.cancel_event.is_set():
                raise _CancelDownload
            if task.pause_event.is_set():
                raise _PauseDownload
            time.sleep(min(0.1, max(0.0, deadline - time.monotonic())))
        return True

    def _throttle_wait(self, nbytes: int, task: _Task) -> None:
        kbps = self._speed_limit_kbps
        if kbps <= 0:
            return
        delay = self._limiter.reserve(nbytes, kbps * 1024.0)
        deadline = time.monotonic() + delay
        while True:
            if task.cancel_event.is_set():
                raise _CancelDownload
            if task.pause_event.is_set():
                raise _PauseDownload
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            time.sleep(min(0.08, remaining))

    def _download_file(self, task: _Task, plan: FilePlan) -> None:
        if plan.filename in task.done:
            return
        attempts = 0
        while True:
            if task.cancel_event.is_set():
                raise _CancelDownload
            if task.pause_event.is_set():
                raise _PauseDownload
            try:
                self._download_once(task, plan)
                return
            except (_PauseDownload, _CancelDownload):
                raise
            except _RetryableError as exc:
                attempts += 1
                if attempts >= RETRY_LIMIT:
                    with self._lock:
                        task.failed[plan.filename] = (exc.kind, exc.detail)
                        task.active.pop(plan.filename, None)
                    self._emit(EVENT_TICK)
                    return
                self._interruptible_sleep(1.2 * attempts, task)
            except _FatalError as exc:
                with self._lock:
                    task.failed[plan.filename] = (exc.kind, exc.detail)
                    task.active.pop(plan.filename, None)
                self._emit(EVENT_TICK)
                return
            except OSError as exc:
                # Disk errors are rarely transient, report them instead of looping.
                with self._lock:
                    task.failed[plan.filename] = ("disk", str(exc))
                    task.active.pop(plan.filename, None)
                self._emit(EVENT_TICK)
                return

    def _download_once(self, task: _Task, plan: FilePlan) -> None:
        local_dir = Path(task.local_dir)
        target = local_dir / plan.filename
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + INCOMPLETE_SUFFIX)
        existing = tmp.stat().st_size if tmp.exists() else 0
        size = plan.size
        if size and existing == size:
            os.replace(tmp, target)
            with self._lock:
                task.done.add(plan.filename)
                task.active.pop(plan.filename, None)
            return
        if size and existing > size:
            # A partial file larger than the declared size is corrupt; restart.
            try:
                tmp.unlink()
            except OSError:
                pass
            with self._lock:
                task.received_bytes = max(0, task.received_bytes - existing)
                task.active.pop(plan.filename, None)
            existing = 0

        url = self._hub.resolve_url(task.repo_id, plan.filename, task.revision)
        headers = {"User-Agent": "hf-model-manager/0.1.0", "Accept-Encoding": "identity"}
        if existing > 0:
            headers["Range"] = f"bytes={existing}-"
        token = self._hub.access_token()
        if token:
            headers["Authorization"] = f"Bearer {token}"

        try:
            response = requests.get(
                url, headers=headers, stream=True, timeout=(15, 60),
                proxies=self._hub.proxies, allow_redirects=True,
            )
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError,
                requests.exceptions.ChunkedEncodingError, requests.exceptions.SSLError) as exc:
            raise _RetryableError("network", str(exc)) from exc
        except requests.exceptions.ProxyError as exc:
            raise _FatalError("proxy", str(exc)) from exc
        except requests.exceptions.InvalidSchema as exc:
            # Missing PySocks or an unsupported proxy scheme.
            raise _FatalError("proxy", str(exc)) from exc
        except requests.exceptions.RequestException as exc:
            raise _RetryableError("network", str(exc)) from exc

        try:
            status = response.status_code
            if status == 416:
                # Range beyond EOF: the partial file may already be complete.
                content_range = response.headers.get("Content-Range", "")
                remote_total = 0
                if "/" in content_range:
                    try:
                        remote_total = int(content_range.rsplit("/", 1)[1])
                    except ValueError:
                        remote_total = 0
                if remote_total and existing == remote_total:
                    os.replace(tmp, target)
                    with self._lock:
                        plan.size = remote_total
                        if size == 0:
                            task.total_bytes += remote_total
                        task.done.add(plan.filename)
                        task.active.pop(plan.filename, None)
                    return
                try:
                    tmp.unlink()
                except OSError:
                    pass
                with self._lock:
                    task.received_bytes = max(0, task.received_bytes - existing)
                    task.active.pop(plan.filename, None)
                raise _RetryableError("range", "server rejected resume range; restarting")
            if status == 200:
                if existing > 0:
                    # Server ignored the Range header: start over.
                    with self._lock:
                        task.received_bytes = max(0, task.received_bytes - existing)
                        task.active.pop(plan.filename, None)
                    existing = 0
                mode = "wb"
            elif status == 206:
                mode = "ab"
            else:
                body = ""
                try:
                    body = response.text[:200]
                except Exception:
                    pass
                if status in (401, 403):
                    raise _FatalError("auth", f"HTTP {status} {body}".strip())
                if status == 404:
                    raise _FatalError("notfound", f"HTTP 404 {body}".strip())
                if status == 429 or status >= 500:
                    raise _RetryableError("http", f"HTTP {status}")
                raise _FatalError("http", f"HTTP {status} {body}".strip())

            # Discover the total size when the API did not report one.
            remote_size = plan.size
            if remote_size == 0:
                if status == 206:
                    content_range = response.headers.get("Content-Range", "")
                    total_part = content_range.rsplit("/", 1)[1] if "/" in content_range else ""
                    if total_part.isdigit():
                        remote_size = int(total_part)
                elif response.headers.get("Content-Length", "").isdigit():
                    remote_size = int(response.headers["Content-Length"])
                if remote_size:
                    with self._lock:
                        plan.size = remote_size
                        task.total_bytes += remote_size
                        if plan.filename in task.active and status == 200 and existing == 0:
                            task.active[plan.filename] = 0
                    if existing == 0:
                        with self._lock:
                            task.active[plan.filename] = 0

            with self._lock:
                task.active.setdefault(plan.filename, existing)
            written = existing
            with open(tmp, mode) as fh:
                try:
                    for chunk in response.iter_content(chunk_size=CHUNK_SIZE):
                        if not chunk:
                            continue
                        if task.cancel_event.is_set():
                            raise _CancelDownload
                        if task.pause_event.is_set():
                            raise _PauseDownload
                        fh.write(chunk)
                        written += len(chunk)
                        with self._lock:
                            task.active[plan.filename] = written
                            task.received_bytes += len(chunk)
                        self._throttle_wait(len(chunk), task)
                finally:
                    fh.flush()
                    try:
                        os.fsync(fh.fileno())
                    except OSError:
                        pass

            if remote_size and written < remote_size:
                raise _RetryableError("incomplete", f"connection closed at {written}/{remote_size} bytes")
            if remote_size and written > remote_size:
                # Unexpected extra bytes: trim to the declared remote size.
                with open(tmp, "r+b") as fh:
                    fh.truncate(remote_size)
                with self._lock:
                    task.received_bytes -= written - remote_size
                written = remote_size
            os.replace(tmp, target)
            with self._lock:
                if size == 0 and remote_size == 0:
                    task.total_bytes += written
                    plan.size = written
                task.done.add(plan.filename)
                task.active.pop(plan.filename, None)
                task.failed.pop(plan.filename, None)
            self._emit(EVENT_TICK)
        finally:
            try:
                response.close()
            except Exception:
                pass
