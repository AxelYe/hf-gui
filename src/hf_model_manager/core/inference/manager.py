"""Inference process manager: start, monitor, log and stop engine runs."""
from __future__ import annotations

import os
import re
import shlex
import socket
import subprocess
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path

from ... import paths as app_paths
from ...config import SettingsStore
from .base import (
    EngineAdapter, InferenceError, LaunchPlan, RunSpec, default_engine_id, get_engine,
)

EVENT_INFERENCE = "inference"

STATUS_STARTING = "starting"
STATUS_RUNNING = "running"
STATUS_STOPPING = "stopping"
STATUS_QUEUED = "queued"
STATUS_STOPPED = "stopped"
STATUS_CANCELLED = "cancelled"
STATUS_COMPLETED = "completed"
STATUS_FAILED = "failed"

ACTIVE_STATUSES = frozenset({
    STATUS_QUEUED, STATUS_STARTING, STATUS_RUNNING, STATUS_STOPPING,
})
LIVE_STATUSES = frozenset({STATUS_STARTING, STATUS_RUNNING})
# A stopping process may still hold its listening socket for a moment.
RESERVED_PORT_STATUSES = frozenset({STATUS_STARTING, STATUS_RUNNING, STATUS_STOPPING})


@dataclass(frozen=True)
class RunSnapshot:
    """Immutable view of one model run, safe to pass between threads."""

    run_id: str
    model_id: str
    model_name: str
    model_path: str
    engine_id: str
    engine_name: str
    mode: str
    executable: str
    argv: tuple[str, ...]
    status: str
    pid: int
    created_at: float
    started_at: float = 0.0
    finished_at: float = 0.0
    exit_code: int | None = None
    log_path: str = ""
    host: str = ""
    port: int | None = None
    output_path: str = ""
    error: str = ""
    batch_id: str = ""
    task_index: int = 0
    task_total: int = 0


@dataclass(frozen=True)
class RunGroup:
    """Display grouping for sidebar/local cards: one run or a task batch."""

    key: str
    runs: tuple[RunSnapshot, ...]
    active: tuple[RunSnapshot, ...]
    done: int
    total: int
    is_batch: bool

    @property
    def lead(self) -> RunSnapshot:
        for run in self.active:
            if run.status != STATUS_QUEUED:
                return run
        return self.active[0]

    @property
    def queued(self) -> int:
        return sum(1 for run in self.active if run.status == STATUS_QUEUED)

    @property
    def status(self) -> str:
        statuses = {run.status for run in self.active}
        if STATUS_RUNNING in statuses:
            return STATUS_RUNNING
        if STATUS_STARTING in statuses:
            return STATUS_STARTING
        if STATUS_STOPPING in statuses:
            return STATUS_STOPPING
        if STATUS_QUEUED in statuses:
            return STATUS_QUEUED
        return self.active[0].status


def group_runs(snapshots) -> tuple[RunGroup, ...]:
    """Group snapshots into active single runs and active multi-task batches.

    A batch keeps its terminal tasks while any sibling is still active so
    progress can be computed; it disappears once every task has ended.
    """
    buckets: dict[str, tuple[bool, list[RunSnapshot]]] = {}
    for run in snapshots or ():
        if run.batch_id and run.task_total > 1:
            key = f"batch:{run.batch_id}"
            entry = buckets.get(key)
            if entry is None:
                buckets[key] = (True, [run])
            else:
                entry[1].append(run)
        elif run.status in ACTIVE_STATUSES:
            buckets[run.run_id] = (False, [run])
    groups: list[RunGroup] = []
    for key, (is_batch, runs) in buckets.items():
        active = tuple(run for run in runs if run.status in ACTIVE_STATUSES)
        if not active:
            continue
        if is_batch:
            total = max(run.task_total for run in runs)
            done = min(total, sum(1 for run in runs if run.status not in ACTIVE_STATUSES))
        else:
            total = 1
            done = 0
        groups.append(RunGroup(
            key=key, runs=tuple(runs), active=active, done=done,
            total=total, is_batch=is_batch,
        ))
    return tuple(groups)


@dataclass
class _Record:
    snapshot: RunSnapshot
    process: subprocess.Popen | None = None
    log_handle: object | None = None
    stop_requested: bool = False
    monitor: threading.Thread | None = None


@dataclass
class _PendingTask:
    run_id: str
    spec: RunSpec
    engine_id: str
    adapter: EngineAdapter
    plan: LaunchPlan
    created_at: float


@dataclass
class _Batch:
    batch_id: str
    max_parallel: int
    pending: deque[_PendingTask]


def _timestamp() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _safe_name(name: str, limit: int = 40) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", name or "").strip("._-")
    return (cleaned or "model")[:limit]


def _argv_text(argv: tuple[str, ...]) -> str:
    if os.name == "nt":
        return subprocess.list2cmdline(list(argv))
    return shlex.join(argv)


class InferenceManager:
    """Owns inference engine child processes and their log files.

    listener receives (EVENT_INFERENCE, tuple[RunSnapshot, ...]) from the
    calling thread; UI bridges marshal it to the Qt thread.
    """

    def __init__(self, store: SettingsStore | None = None, listener=None, *,
                 log_dir: Path | None = None, app_dir: Path | None = None):
        self._store = store if store is not None else SettingsStore()
        self._listener = listener
        self._log_dir = Path(log_dir) if log_dir is not None else None
        self._app_dir = Path(app_dir) if app_dir is not None else None
        self._lock = threading.RLock()
        self._records: dict[str, _Record] = {}
        self._batches: dict[str, _Batch] = {}
        self._closed = False

    # ------------------------------------------------------------- listeners
    def set_listener(self, listener) -> None:
        with self._lock:
            self._listener = listener

    def _emit(self) -> None:
        listener = self._listener
        if listener is None:
            return
        try:
            listener(EVENT_INFERENCE, self.snapshot())
        except Exception:  # noqa: BLE001 - UI must never break process handling
            pass

    # ------------------------------------------------------------ public API
    def snapshot(self) -> tuple[RunSnapshot, ...]:
        """All known runs in start order."""
        with self._lock:
            return tuple(record.snapshot for record in self._records.values())

    def active_runs(self) -> tuple[RunSnapshot, ...]:
        return tuple(run for run in self.snapshot() if run.status in ACTIVE_STATUSES)

    def get(self, run_id: str) -> RunSnapshot | None:
        with self._lock:
            record = self._records.get(run_id)
            return record.snapshot if record is not None else None

    def is_active(self, model_id: str) -> bool:
        with self._lock:
            return any(
                record.snapshot.model_id == model_id
                and record.snapshot.status in ACTIVE_STATUSES
                for record in self._records.values()
            )

    def runs_for_model(self, model_id: str) -> tuple[RunSnapshot, ...]:
        return tuple(run for run in self.snapshot() if run.model_id == model_id)

    def prepare(self, spec: RunSpec):
        """Validate everything except port uniqueness; returns (adapter, plan)."""
        settings = self._store.get()
        engine_id = (spec.engine_id or settings.inference_engine or default_engine_id()).strip()
        adapter = get_engine(engine_id)
        plan = adapter.prepare(
            spec, settings, app_dir=self._app_dir if self._app_dir is not None else app_paths.app_dir()
        )
        return adapter, plan

    def _check_port_locked(self, plan: LaunchPlan, exclude_run_id: str = "") -> None:
        if plan.port is None:
            return
        for run_id, record in self._records.items():
            if run_id == exclude_run_id:
                continue
            if (
                record.snapshot.status in RESERVED_PORT_STATUSES
                and record.snapshot.port == plan.port
            ):
                raise InferenceError(
                    f"Port {plan.port} is already in use by {record.snapshot.model_name}"
                )

    def _launch_prepared(self, spec: RunSpec, run_id: str, created: float,
                         engine_id: str, adapter: EngineAdapter, plan: LaunchPlan,
                         *, emit: bool = True) -> RunSnapshot:
        with self._lock:
            if self._closed:
                raise InferenceError("Inference manager is shutting down")
            self._check_port_locked(plan, exclude_run_id=run_id)

        log_dir = self._log_dir if self._log_dir is not None else app_paths.logs_dir()
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise InferenceError(f"Cannot create log folder: {exc}") from exc
        log_path = log_dir / (
            f"inference_{time.strftime('%Y%m%d_%H%M%S', time.localtime(time.time()))}"
            f"_{_safe_name(spec.model_name)}_{run_id[:6]}.log"
        )
        try:
            log_handle = open(log_path, "w", encoding="utf-8", errors="replace")
        except OSError as exc:
            raise InferenceError(f"Cannot open log file: {exc}") from exc
        argv = tuple(plan.argv)
        try:
            log_handle.write(f"[{_timestamp()}] 启动模型: {spec.model_name}\n")
            log_handle.write(f"[{_timestamp()}] 引擎: {adapter.name} ({engine_id}) / {spec.mode}\n")
            log_handle.write(f"[{_timestamp()}] 模型文件: {spec.model_path}\n")
            if plan.host and plan.port is not None:
                log_handle.write(f"[{_timestamp()}] 监听地址: {plan.host}:{plan.port}\n")
            if plan.output_path:
                log_handle.write(f"[{_timestamp()}] 输出音频: {plan.output_path}\n")
            if spec.task_total > 1:
                log_handle.write(
                    f"[{_timestamp()}] 任务: {spec.task_index}/{spec.task_total}\n"
                )
            log_handle.write(f"[{_timestamp()}] 命令: {_argv_text(argv)}\n")
            log_handle.write("\n")
            log_handle.flush()
        except OSError:
            pass

        kwargs = {
            "cwd": plan.cwd or None,
            "stdin": subprocess.DEVNULL,
            "stdout": log_handle,
            "stderr": subprocess.STDOUT,
            "close_fds": True,
        }
        if os.name == "nt":
            # Create a new process group so stop stays scoped to the engine,
            # and suppress the console window of console-subsystem binaries.
            kwargs["creationflags"] = (
                getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                | getattr(subprocess, "CREATE_NO_WINDOW", 0)
            )
        try:
            process = subprocess.Popen(list(argv), **kwargs)
        except (OSError, ValueError) as exc:
            try:
                log_handle.write(f"[{_timestamp()}] 启动失败: {exc}\n")
                log_handle.close()
            except OSError:
                pass
            finished = time.time()
            failed = RunSnapshot(
                run_id=run_id, model_id=spec.model_id, model_name=spec.model_name,
                model_path=spec.model_path, engine_id=engine_id, engine_name=adapter.name,
                mode=spec.mode, executable=argv[0], argv=argv, status=STATUS_FAILED,
                pid=0, created_at=created, finished_at=finished, log_path=str(log_path),
                host=plan.host, port=plan.port, output_path=plan.output_path,
                error=f"Failed to start process: {exc}",
                batch_id=spec.batch_id, task_index=spec.task_index,
                task_total=spec.task_total,
            )
            with self._lock:
                self._records[run_id] = _Record(failed)
            if emit:
                self._emit()
            raise InferenceError(f"Failed to start {adapter.name}: {exc}") from exc

        now = time.time()
        snapshot = RunSnapshot(
            run_id=run_id, model_id=spec.model_id, model_name=spec.model_name,
            model_path=spec.model_path, engine_id=engine_id, engine_name=adapter.name,
            mode=spec.mode, executable=argv[0], argv=argv, status=STATUS_RUNNING,
            pid=process.pid or 0, created_at=created, started_at=now,
            log_path=str(log_path), host=plan.host, port=plan.port,
            output_path=plan.output_path,
            batch_id=spec.batch_id, task_index=spec.task_index,
            task_total=spec.task_total,
        )
        record = _Record(snapshot=snapshot, process=process, log_handle=log_handle)
        with self._lock:
            self._records[run_id] = record
        if emit:
            self._emit()
        thread = threading.Thread(
            target=self._watch, args=(run_id, process, log_handle),
            name=f"inference-watch-{run_id[:6]}", daemon=True,
        )
        with self._lock:
            record.monitor = thread
        thread.start()
        return snapshot

    def start(self, spec: RunSpec) -> RunSnapshot:
        """Validate, launch and begin monitoring one run."""
        with self._lock:
            if self._closed:
                raise InferenceError("Inference manager is shutting down")
        settings = self._store.get()
        engine_id = (spec.engine_id or settings.inference_engine or default_engine_id()).strip()
        adapter = get_engine(engine_id)
        plan = adapter.prepare(
            spec, settings, app_dir=self._app_dir if self._app_dir is not None else app_paths.app_dir()
        )
        return self._launch_prepared(
            spec, uuid.uuid4().hex[:12], time.time(), engine_id, adapter, plan, emit=True,
        )

    def start_batch(self, specs, max_parallel: int = 1) -> tuple[RunSnapshot, ...]:
        """Queue a multi-task batch and launch up to *max_parallel* tasks now."""
        specs = tuple(specs)
        if not specs:
            return ()
        try:
            limit = max(1, int(max_parallel))
        except (TypeError, ValueError):
            limit = 1
        if len(specs) == 1:
            with self._lock:
                if self._closed:
                    raise InferenceError("Inference manager is shutting down")
            return (self.start(specs[0]),)

        with self._lock:
            if self._closed:
                raise InferenceError("Inference manager is shutting down")
        settings = self._store.get()
        batch_id = (specs[0].batch_id or "").strip() or uuid.uuid4().hex
        total = max(len(specs), max((spec.task_total or 0) for spec in specs))
        prepared: list[tuple[RunSpec, str, EngineAdapter, LaunchPlan]] = []
        for index, spec in enumerate(specs, start=1):
            spec = replace(
                spec, batch_id=batch_id, task_index=spec.task_index or index, task_total=total,
            )
            engine_id = (spec.engine_id or settings.inference_engine or default_engine_id()).strip()
            adapter = get_engine(engine_id)
            plan = adapter.prepare(
                spec, settings,
                app_dir=self._app_dir if self._app_dir is not None else app_paths.app_dir(),
            )
            prepared.append((spec, engine_id, adapter, plan))

        failure: InferenceError | None = None
        live_ids: list[str] = []
        with self._lock:
            if self._closed:
                raise InferenceError("Inference manager is shutting down")
            if batch_id in self._batches or any(
                record.snapshot.batch_id == batch_id
                and record.snapshot.status in ACTIVE_STATUSES
                for record in self._records.values()
            ):
                raise InferenceError(f"Batch {batch_id} is already active")
            created = time.time()
            pending: deque[_PendingTask] = deque()
            run_ids: list[str] = []
            for index, (spec, engine_id, adapter, plan) in enumerate(prepared, start=1):
                self._check_port_locked(plan)
                run_id = uuid.uuid4().hex[:12]
                snapshot = RunSnapshot(
                    run_id=run_id, model_id=spec.model_id, model_name=spec.model_name,
                    model_path=spec.model_path, engine_id=engine_id, engine_name=adapter.name,
                    mode=spec.mode, executable=plan.argv[0], argv=tuple(plan.argv),
                    status=STATUS_QUEUED, pid=0, created_at=created + index * 1e-6,
                    host=plan.host, port=plan.port, output_path=plan.output_path,
                    batch_id=batch_id, task_index=spec.task_index, task_total=total,
                )
                self._records[run_id] = _Record(snapshot)
                run_ids.append(run_id)
                pending.append(_PendingTask(
                    run_id=run_id, spec=spec, engine_id=engine_id,
                    adapter=adapter, plan=plan, created_at=snapshot.created_at,
                ))
            batch = _Batch(batch_id=batch_id, max_parallel=limit, pending=pending)
            self._batches[batch_id] = batch
            try:
                self._schedule_batch_locked(batch_id, raise_errors=True)
            except InferenceError as exc:
                failure = exc
                self._cancel_pending_locked(batch)
                live_ids = [
                    record.snapshot.run_id for record in self._records.values()
                    if record.snapshot.batch_id == batch_id
                    and record.snapshot.status in LIVE_STATUSES
                ]
                self._batches.pop(batch_id, None)

        if failure is not None:
            for run_id in live_ids:
                self.stop(run_id)
            self._emit()
            raise failure
        self._emit()
        with self._lock:
            return tuple(self._records[run_id].snapshot for run_id in run_ids)

    def _schedule_batch_locked(self, batch_id: str, *, raise_errors: bool = False) -> bool:
        if self._closed:
            return False
        batch = self._batches.get(batch_id)
        if batch is None:
            return False

        def live_count() -> int:
            return sum(
                1 for record in self._records.values()
                if record.snapshot.batch_id == batch_id
                and record.snapshot.status in LIVE_STATUSES
            )

        changed = False
        while batch.pending and live_count() < batch.max_parallel:
            task = batch.pending.popleft()
            changed = True
            try:
                self._launch_prepared(
                    task.spec, task.run_id, task.created_at, task.engine_id,
                    task.adapter, task.plan, emit=False,
                )
            except InferenceError as exc:
                record = self._records.get(task.run_id)
                if record is not None and record.snapshot.status == STATUS_QUEUED:
                    record.stop_requested = True
                    record.snapshot = replace(
                        record.snapshot, status=STATUS_FAILED,
                        finished_at=time.time(), error=str(exc),
                    )
                if raise_errors:
                    raise
        if not batch.pending and live_count() == 0:
            self._batches.pop(batch_id, None)
        return changed

    def _cancel_pending_locked(self, batch: _Batch) -> None:
        now = time.time()
        for task in batch.pending:
            record = self._records.get(task.run_id)
            if record is not None and record.snapshot.status == STATUS_QUEUED:
                record.stop_requested = True
                record.snapshot = replace(
                    record.snapshot, status=STATUS_CANCELLED, finished_at=now,
                )
        batch.pending.clear()

    def _prune_batch_locked(self, batch_id: str) -> None:
        batch = self._batches.get(batch_id)
        if batch is None or batch.pending:
            return
        if any(
            record.snapshot.batch_id == batch_id
            and record.snapshot.status in LIVE_STATUSES
            for record in self._records.values()
        ):
            return
        self._batches.pop(batch_id, None)

    def _stop_many(self, run_ids) -> int:
        to_terminate: list[tuple[str, subprocess.Popen]] = []
        affected_batches: set[str] = set()
        changed = 0
        with self._lock:
            for run_id in run_ids:
                record = self._records.get(run_id)
                if record is None:
                    continue
                status = record.snapshot.status
                if status == STATUS_QUEUED:
                    batch = self._batches.get(record.snapshot.batch_id)
                    if batch is not None:
                        batch.pending = deque(
                            task for task in batch.pending if task.run_id != run_id
                        )
                        affected_batches.add(record.snapshot.batch_id)
                    record.stop_requested = True
                    record.snapshot = replace(
                        record.snapshot, status=STATUS_CANCELLED, finished_at=time.time(),
                    )
                    changed += 1
                elif status in LIVE_STATUSES:
                    record.stop_requested = True
                    process = record.process
                    record.snapshot = replace(record.snapshot, status=STATUS_STOPPING)
                    if process is not None:
                        to_terminate.append((run_id, process))
                    changed += 1
            for batch_id in affected_batches:
                self._prune_batch_locked(batch_id)
        if not changed:
            return 0
        self._emit()
        for run_id, process in to_terminate:
            threading.Thread(
                target=self._terminate, args=(process,),
                name=f"inference-stop-{run_id[:6]}", daemon=True,
            ).start()
        return changed

    def stop(self, run_id: str) -> bool:
        """Cancel a queued run or request termination of a live one."""
        return self._stop_many((run_id,)) == 1

    def stop_batch(self, batch_id: str) -> int:
        """Cancel queued tasks and stop live tasks of one batch."""
        with self._lock:
            ids = [
                run_id for run_id, record in self._records.items()
                if record.snapshot.batch_id == batch_id
                and record.snapshot.status in ACTIVE_STATUSES
            ]
        return self._stop_many(ids)

    def stop_model(self, model_id: str) -> int:
        """Cancel or stop every active run belonging to model_id."""
        with self._lock:
            ids = [
                run_id for run_id, record in self._records.items()
                if record.snapshot.model_id == model_id
                and record.snapshot.status in ACTIVE_STATUSES
            ]
        return self._stop_many(ids)

    def shutdown(self, timeout: float = 4.0) -> None:
        """Stop every live run and wait briefly for monitors to finish."""
        cancelled_queued = False
        with self._lock:
            self._closed = True
            targets: list[tuple[subprocess.Popen, str]] = []
            monitors: list[threading.Thread] = []
            for batch in self._batches.values():
                for task in batch.pending:
                    record = self._records.get(task.run_id)
                    if record is not None and record.snapshot.status == STATUS_QUEUED:
                        record.stop_requested = True
                        record.snapshot = replace(
                            record.snapshot, status=STATUS_CANCELLED,
                            finished_at=time.time(),
                        )
                        cancelled_queued = True
                batch.pending.clear()
            self._batches.clear()
            for record in self._records.values():
                if record.snapshot.status in LIVE_STATUSES:
                    record.stop_requested = True
                    record.snapshot = replace(record.snapshot, status=STATUS_STOPPING)
                    if record.process is not None:
                        targets.append((record.process, record.snapshot.run_id))
                if record.monitor is not None:
                    monitors.append(record.monitor)
        if targets or cancelled_queued:
            self._emit()
        for process, _ in targets:
            self._terminate(process, graceful=False)
        deadline = time.time() + max(0.0, timeout)
        for process, _ in targets:
            remaining = max(0.0, deadline - time.time())
            try:
                process.wait(timeout=remaining)
            except (subprocess.TimeoutExpired, OSError):
                self._kill(process)
        for process, _ in targets:
            try:
                process.wait(timeout=1.0)
            except (subprocess.TimeoutExpired, OSError):
                pass
        current = threading.current_thread()
        for monitor in monitors:
            if monitor is not current and monitor.is_alive():
                monitor.join(timeout=1.5)
        self._emit()

    # --------------------------------------------------------------- port util
    def find_free_port(self, preferred: int = 8080, host: str = "127.0.0.1",
                       span: int = 100) -> int:
        """Find a free TCP port, preferring preferred upwards."""
        host = (host or "").strip() or "127.0.0.1"
        with self._lock:
            used = {
                record.snapshot.port for record in self._records.values()
                if record.snapshot.status in RESERVED_PORT_STATUSES
                and record.snapshot.port is not None
            }
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        try:
            start = int(preferred)
        except (TypeError, ValueError):
            start = 8080
        if not 1 <= start <= 65535:
            start = 8080
        candidates = [port for port in range(start, min(65535, start + max(1, span)) + 1)
                      if port not in used]
        candidates.append(0)
        for port in candidates:
            sock = socket.socket(family, socket.SOCK_STREAM)
            try:
                sock.bind((host, port))
                return int(sock.getsockname()[1])
            except OSError:
                continue
            finally:
                sock.close()
        raise InferenceError(f"No free port available on {host}")

    # ------------------------------------------------------------- internals
    @staticmethod
    def _terminate(process: subprocess.Popen, graceful: bool = True) -> None:
        try:
            if process.poll() is None:
                process.terminate()
        except OSError:
            pass
        if not graceful:
            return
        try:
            process.wait(timeout=5.0)
        except (subprocess.TimeoutExpired, OSError):
            InferenceManager._kill(process)

    @staticmethod
    def _kill(process: subprocess.Popen) -> None:
        try:
            if process.poll() is None:
                process.kill()
        except OSError:
            pass

    def _watch(self, run_id: str, process: subprocess.Popen, log_handle) -> None:
        try:
            exit_code = process.wait()
        except Exception:  # noqa: BLE001
            exit_code = None
        finished = time.time()
        with self._lock:
            record = self._records.get(run_id)
            if record is None:
                self._close_log(log_handle)
                return
            stop_requested = record.stop_requested
            previous = record.snapshot
        try:
            log_handle.write(f"\n[{_timestamp()}] 进程已退出，退出码 {exit_code}\n")
            log_handle.flush()
        except (OSError, ValueError):
            pass
        self._close_log(log_handle)
        if stop_requested:
            status, error = STATUS_STOPPED, ""
        elif exit_code == 0:
            status, error = STATUS_COMPLETED, ""
        else:
            status = STATUS_FAILED
            error = f"Process exited with code {exit_code}"
            if exit_code is not None and exit_code < 0:
                error = f"Process terminated by signal {-exit_code}"
        with self._lock:
            record = self._records.get(run_id)
            if record is None:
                return
            record.log_handle = None
            record.snapshot = replace(
                previous, status=status, finished_at=finished,
                exit_code=exit_code, error=error,
            )
            if previous.batch_id:
                self._schedule_batch_locked(previous.batch_id)
        self._emit()

    @staticmethod
    def _close_log(log_handle) -> None:
        try:
            log_handle.close()
        except (OSError, ValueError):
            pass
