from __future__ import annotations

import json
import time
from pathlib import Path

from conftest import wait_until

from hf_model_manager.core.download import INCOMPLETE_SUFFIX, RateLimiter
from hf_model_manager.core.hub import HubError
from hf_model_manager.paths import STATE_FILENAME


def add_files(server, repo_id, payloads):
    for name, data in payloads.items():
        server.add(f"{repo_id}/{name}", data)
    return [(name, len(data)) for name, data in payloads.items()]


def test_download_completes_and_writes_manifest(server, harness_factory, tmp_path):
    payloads = {
        "config.json": b'{"hidden_size": 128}',
        "weights.bin": bytes(range(256)) * 800,
        "sub/extra.txt": b"hello" * 1000,
        "empty.bin": b"",
    }
    files = add_files(server, "org/model", payloads)
    h = harness_factory()
    tid = h.enqueue(files=files)

    snap = h.wait_status(tid, {"completed"}, timeout=15)
    total = sum(len(v) for v in payloads.values())
    assert snap.total_bytes == total
    assert snap.received_bytes == total
    assert snap.progress == 1.0
    assert snap.files_total == 4 and snap.files_done == 4 and snap.files_failed == 0
    assert all(f.status == "done" for f in snap.files)
    assert snap.error_kind == ""
    assert snap.finished_at > 0
    assert h.hub.resolve_calls and all(c[0] == "org/model" for c in h.hub.resolve_calls)

    target = tmp_path / "models" / "org/model"
    for name, data in payloads.items():
        assert (target / name).read_bytes() == data
    manifest = json.loads((target / STATE_FILENAME).read_text(encoding="utf-8"))
    assert manifest["repo_id"] == "org/model"
    assert manifest["revision"] == "main"
    assert manifest["total_bytes"] == total
    assert {f["filename"] for f in manifest["files"]} == set(payloads)
    assert {f["filename"]: f["size"] for f in manifest["files"]} == {k: len(v) for k, v in payloads.items()}
    assert manifest["completed_at"]
    assert not list(target.rglob("*" + INCOMPLETE_SUFFIX))

    events = {e for e, _ in h.events}
    assert {"tick", "structure"} <= events
    # remove() drops the task record
    assert h.manager.remove(tid) is True
    assert h.manager.snapshot() == []


def test_download_sends_configured_token(server, harness_factory):
    payloads = {"config.json": b"{}", "weights.bin": b"x" * 4096}
    files = add_files(server, "org/private", payloads)
    h = harness_factory()
    h.hub.token = "hf_setting_token"
    tid = h.enqueue(repo_id="org/private", files=files)
    h.wait_status(tid, {"completed"})
    assert server.auth
    assert all(a == "Bearer hf_setting_token" for a in server.auth)


def test_pause_then_resume_sends_range_and_keeps_partial(server, harness_factory, tmp_path):
    data = bytes(range(256)) * 2048  # 512 KiB -> 64 chunks
    files = add_files(server, "org/resume", {"weights.bin": data})
    server.chunk = 8192
    server.delay = 0.02
    h = harness_factory()
    tid = h.enqueue(repo_id="org/resume", files=files)
    target = tmp_path / "models/org/resume/weights.bin"
    tmp = target.with_name(target.name + INCOMPLETE_SUFFIX)

    wait_until(lambda: h.snap(tid).received_bytes > 64 * 1024 and h.snap(tid).status == "running", timeout=10)
    h.manager.pause(tid)
    paused = h.wait_status(tid, {"paused"}, timeout=10)
    assert not target.exists()
    partial = tmp.stat().st_size
    assert 0 < partial < len(data)
    assert paused.received_bytes >= partial
    assert paused.files[0].status in ("pending", "downloading")

    server.delay = 0.0
    h.manager.resume(tid)
    done = h.wait_status(tid, {"completed"}, timeout=20)
    assert done.received_bytes == len(data) == done.total_bytes
    assert target.read_bytes() == data
    assert not tmp.exists()
    ranges = [r for r in server.ranges("org/resume/weights.bin") if r]
    assert ranges and ranges[0].startswith("bytes=")
    assert any(status == 206 for _, _, status in server.log)


def test_restart_when_server_ignores_range(server, harness_factory, tmp_path):
    data = b"Z" * (200 * 1024)
    files = add_files(server, "org/norange", {"m.bin": data})
    server.chunk = 8192
    server.delay = 0.02
    h = harness_factory()
    tid = h.enqueue(repo_id="org/norange", files=files)
    tmp = (tmp_path / "models/org/norange/m.bin").with_name("m.bin" + INCOMPLETE_SUFFIX)
    wait_until(lambda: h.snap(tid).received_bytes > 8192, timeout=10)
    h.manager.pause(tid)
    h.wait_status(tid, {"paused"}, timeout=10)
    assert 0 < tmp.stat().st_size < len(data)

    server.delay = 0.0
    server.ignore_range = True
    h.manager.resume(tid)
    done = h.wait_status(tid, {"completed"}, timeout=20)
    assert done.total_bytes == len(data)
    assert (tmp_path / "models/org/norange/m.bin").read_bytes() == data
    assert not tmp.exists()


def test_cancel_running_paused_and_queued(server, harness_factory, tmp_path):
    data = b"Q" * (512 * 1024)
    server.chunk = 8192
    server.delay = 0.02
    h = harness_factory()

    # running
    files = add_files(server, "org/c1", {"big.bin": data})
    t1 = h.enqueue(repo_id="org/c1", files=files)
    wait_until(lambda: h.snap(t1).received_bytes > 8192, timeout=10)
    h.manager.cancel(t1)
    s1 = h.wait_status(t1, {"cancelled"}, timeout=10)
    target1 = tmp_path / "models/org/c1/big.bin"
    assert not target1.exists()
    assert not target1.with_name("big.bin" + INCOMPLETE_SUFFIX).exists()
    assert s1.finished_at > 0 and s1.speed_bps == 0

    # paused
    files2 = add_files(server, "org/c2", {"big.bin": data})
    t2 = h.enqueue(repo_id="org/c2", files=files2)
    wait_until(lambda: h.snap(t2).received_bytes > 8192, timeout=10)
    h.manager.pause(t2)
    h.wait_status(t2, {"paused"}, timeout=10)
    tmp2 = tmp_path / "models/org/c2/big.bin.incomplete"
    assert tmp2.exists()
    h.manager.cancel(t2)
    h.wait_status(t2, {"cancelled"}, timeout=5)
    assert not tmp2.exists()

    # queued
    h.manager.configure(1, 0)
    files3 = add_files(server, "org/c3", {"big.bin": data})
    t3 = h.enqueue(repo_id="org/c3", files=files3)
    files4 = add_files(server, "org/c4", {"big.bin": data})
    t4 = h.enqueue(repo_id="org/c4", files=files4)
    wait_until(lambda: h.snap(t3).status == "running", timeout=10)
    if h.snap(t4).status == "queued":
        h.manager.cancel(t4)
        h.wait_status(t4, {"cancelled"}, timeout=5)
    server.delay = 0.0
    h.manager.cancel(t3)
    h.wait_status(t3, {"cancelled"}, timeout=10)


def test_retry_after_server_errors(server, harness_factory):
    files = add_files(server, "org/retry", {"small.bin": b"x" * 2000})
    server.fail_first["org/retry/small.bin"] = 1
    h = harness_factory()
    tid = h.enqueue(repo_id="org/retry", files=files)
    done = h.wait_status(tid, {"completed"}, timeout=15)
    assert done.error_kind == ""
    statuses = [s for k, _, s in server.log if k == "org/retry/small.bin"]
    assert statuses == [500, 200]


def test_fatal_errors_fail_fast(server, harness_factory):
    # 404
    files = add_files(server, "org/missing", {"model.bin": b"x"})
    server.force_status["org/missing/model.bin"] = 404
    h = harness_factory()
    t1 = h.enqueue(repo_id="org/missing", files=files)
    s1 = h.wait_status(t1, {"failed"}, timeout=10)
    assert s1.error_kind == "notfound"
    assert "model.bin" in s1.error_detail and "404" in s1.error_detail
    assert s1.files_failed == 1

    # 401
    files = add_files(server, "org/private", {"model.bin": b"x"})
    server.force_status["org/private/model.bin"] = 401
    t2 = h.enqueue(repo_id="org/private", files=files)
    s2 = h.wait_status(t2, {"failed"}, timeout=10)
    assert s2.error_kind == "auth"
    assert s2.files_failed == 1


def test_concurrency_limit_and_dynamic_configure(server, harness_factory):
    payload = b"A" * (256 * 1024)
    server.chunk = 8192
    server.delay = 0.03
    files_a = add_files(server, "org/a", {"a.bin": payload})
    files_b = add_files(server, "org/b", {"b.bin": payload})
    h = harness_factory(max_concurrent=1)
    assert h.manager.max_concurrent == 1
    ta = h.enqueue(repo_id="org/a", files=files_a)
    wait_until(lambda: h.snap(ta).status == "running", timeout=10)
    tb = h.enqueue(repo_id="org/b", files=files_b)
    time.sleep(0.2)
    assert h.snap(tb).status == "queued"
    assert h.manager.running_count == 1
    h.wait_status(ta, {"completed"}, timeout=15)
    h.wait_status(tb, {"completed"}, timeout=15)
    assert h.manager.running_count == 0

    # Raise the limit at runtime: both slow tasks run at the same time.
    files_c = add_files(server, "org/c", {"c.bin": payload})
    files_d = add_files(server, "org/d", {"d.bin": payload})
    h.manager.configure(2, 0)
    assert h.manager.max_concurrent == 2
    tc = h.enqueue(repo_id="org/c", files=files_c)
    td = h.enqueue(repo_id="org/d", files=files_d)
    wait_until(lambda: h.manager.running_count == 2, timeout=10)
    server.delay = 0.0
    h.wait_status(tc, {"completed"}, timeout=15)
    h.wait_status(td, {"completed"}, timeout=15)


def test_speed_limit_delays_transfer(server, harness_factory):
    payload = b"S" * (64 * 1024)
    files = add_files(server, "org/slow", {"s.bin": payload})
    server.delay = 0.0
    h = harness_factory(speed_limit_kbps=128)  # 64 KiB takes ~0.5 s
    started = time.monotonic()
    tid = h.enqueue(repo_id="org/slow", files=files)
    h.wait_status(tid, {"completed"}, timeout=10)
    elapsed = time.monotonic() - started
    assert elapsed >= 0.4

    limiter = RateLimiter()
    assert limiter.reserve(1024, 0) == 0.0
    limiter.reset()
    first = limiter.reserve(1024, 1024)
    second = limiter.reserve(1024, 1024)
    assert first > 0
    assert second >= first


def test_duplicate_enqueue_returns_existing_active_task(server, harness_factory):
    server.chunk = 8192
    server.delay = 0.02
    files = add_files(server, "org/dup", {"d.bin": b"D" * (256 * 1024)})
    h = harness_factory()
    t1 = h.enqueue(repo_id="org/dup", files=files)
    t2 = h.enqueue(repo_id="org/dup", files=files)
    assert t1 == t2
    assert len(h.manager.snapshot()) == 1
    # a different target directory is a different task
    t3 = h.enqueue(repo_id="org/dup", files=files, target_dir=h.tmp / "elsewhere")
    assert t3 != t1
    server.delay = 0.0
    h.wait_status(t1, {"completed"}, timeout=20)
    h.wait_status(t3, {"completed"}, timeout=20)


def test_files_resolved_from_hub_detail(server, harness_factory, tmp_path):
    payloads = {"config.json": b"{}", "model-00001.bin": b"M" * 5000}
    add_files(server, "org/detail", payloads)
    h = harness_factory()
    h.hub.detail_files = [("config.json", 2), ("model-00001.bin", 5000), ("ignored/", 10)]
    tid = h.enqueue(repo_id="org/detail", files=None)
    done = h.wait_status(tid, {"completed"}, timeout=15)
    assert h.hub.detail_calls == 1
    assert done.files_total == 2
    assert done.total_bytes == 5002
    assert done.revision == "abc123"
    assert {f.filename for f in done.files} == {"config.json", "model-00001.bin"}
    manifest = json.loads((tmp_path / "models/org/detail" / STATE_FILENAME).read_text(encoding="utf-8"))
    assert manifest["sha"] == "abc123"


def test_detail_failure_marks_task_failed(server, harness_factory):
    h = harness_factory()
    h.hub.detail_error = HubError("network", "boom")
    tid = h.enqueue(repo_id="org/detailfail", files=None)
    snap = h.wait_status(tid, {"failed"}, timeout=10)
    assert snap.error_kind == "network"
    assert snap.error_detail == "boom"


def test_state_persisted_and_progress_restored_after_restart(server, harness_factory, tmp_path):
    data = b"R" * (512 * 1024)
    files = add_files(server, "org/persist", {"big.bin": data})
    server.chunk = 8192
    server.delay = 0.02
    h1 = harness_factory()
    tid = h1.enqueue(repo_id="org/persist", files=files)
    wait_until(lambda: h1.snap(tid).received_bytes > 64 * 1024, timeout=10)
    h1.close()

    state = json.loads(h1.state_path.read_text(encoding="utf-8"))
    assert state["version"] == 1
    saved = state["tasks"][0]
    assert saved["id"] == tid
    assert saved["status"] == "paused"
    assert saved["files"] == [{"filename": "big.bin", "size": len(data)}]
    tmp = tmp_path / "models/org/persist/big.bin.incomplete"
    partial = tmp.stat().st_size
    assert 0 < partial < len(data)

    server.delay = 0.0
    h2 = harness_factory(state_path=h1.state_path)
    restored = h2.snap(tid)
    assert restored is not None
    assert restored.status == "paused"
    assert restored.total_bytes == len(data)
    assert restored.received_bytes == partial
    assert restored.files[0].status == "downloading"

    h2.manager.resume(tid)
    done = h2.wait_status(tid, {"completed"}, timeout=20)
    assert done.received_bytes == len(data)
    assert (tmp_path / "models/org/persist/big.bin").read_bytes() == data
    assert not tmp.exists()


def test_corrupt_oversized_partial_is_discarded(server, harness_factory, tmp_path):
    data = b"C" * 4096
    files = add_files(server, "org/oversize", {"m.bin": data})
    target = tmp_path / "models/org/oversize/m.bin"
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name("m.bin" + INCOMPLETE_SUFFIX)
    tmp.write_bytes(b"!" * 9000)  # larger than the real file
    h = harness_factory()
    tid = h.enqueue(repo_id="org/oversize", files=files)
    done = h.wait_status(tid, {"completed"}, timeout=10)
    assert done.total_bytes == len(data)
    assert target.read_bytes() == data
    assert not tmp.exists()


def test_remove_and_clear_finished(server, harness_factory, tmp_path):
    server.chunk = 8192
    server.delay = 0.02
    h = harness_factory()

    # completed task
    t_done = h.enqueue(repo_id="org/done", files=add_files(server, "org/done", {"a.bin": b"a" * 100}))
    h.wait_status(t_done, {"completed"}, timeout=10)
    assert h.manager.remove(t_done) is True
    assert h.snap(t_done) is None

    # failed task
    add_files(server, "org/fail", {"f.bin": b"f" * 10})
    server.force_status["org/fail/f.bin"] = 404
    t_fail = h.enqueue(repo_id="org/fail", files=[("f.bin", 10)])
    h.wait_status(t_fail, {"failed"}, timeout=10)

    # cancelled task
    server.force_status.pop("org/fail/f.bin")
    server.delay = 0.02
    slow = add_files(server, "org/cancel", {"c.bin": b"c" * (512 * 1024)})
    t_cancel = h.enqueue(repo_id="org/cancel", files=slow)
    wait_until(lambda: h.snap(t_cancel).received_bytes > 8192, timeout=10)
    h.manager.cancel(t_cancel)
    h.wait_status(t_cancel, {"cancelled"}, timeout=10)

    # paused task is kept by clear_finished
    slow2 = add_files(server, "org/paused", {"p.bin": b"p" * (512 * 1024)})
    t_paused = h.enqueue(repo_id="org/paused", files=slow2)
    wait_until(lambda: h.snap(t_paused).received_bytes > 8192, timeout=10)
    h.manager.pause(t_paused)
    h.wait_status(t_paused, {"paused"}, timeout=10)

    # an active task cannot be removed
    h.manager.resume(t_paused)
    assert h.manager.remove(t_paused) is False
    h.manager.cancel(t_paused)
    h.wait_status(t_paused, {"cancelled"}, timeout=20)

    removed = h.manager.clear_finished()
    assert removed == 3  # failed + two cancelled; completed was already removed
    assert h.snap(t_fail) is None and h.snap(t_cancel) is None
    assert h.snap(t_paused) is None
    assert h.manager.snapshot() == []


def test_pause_queued_task_does_not_start(server, harness_factory):
    server.chunk = 8192
    server.delay = 0.02
    files1 = add_files(server, "org/q1", {"a.bin": b"a" * (512 * 1024)})
    files2 = add_files(server, "org/q2", {"b.bin": b"b" * (512 * 1024)})
    h = harness_factory()
    t1 = h.enqueue(repo_id="org/q1", files=files1)
    t2 = h.enqueue(repo_id="org/q2", files=files2)
    wait_until(lambda: h.snap(t1).status == "running", timeout=10)
    h.manager.pause(t2)
    assert h.snap(t2).status == "paused"
    server.delay = 0.0
    h.wait_status(t1, {"completed"}, timeout=20)
    time.sleep(0.3)
    assert h.snap(t2).status == "paused"
    assert h.manager.running_count == 0
    # paused task can be resumed and completed
    h.manager.resume(t2)
    h.wait_status(t2, {"completed"}, timeout=20)
