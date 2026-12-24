"""Shared fixtures: a tiny Range-capable HTTP server and fake Hub service."""
from __future__ import annotations

import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from hf_model_manager.core.download import DownloadManager
from hf_model_manager.core.hub import ModelDetail, RepoFile


# ---- GGUF builder ---------------------------------------------------------
def _gguf_string(text: str) -> bytes:
    raw = text.encode("utf-8")
    return struct.pack("<Q", len(raw)) + raw


def _gguf_value(kind: str, value) -> bytes:
    fmt = {
        "u8": "<B", "i8": "<b", "u16": "<H", "i16": "<h", "u32": "<I", "i32": "<i",
        "f32": "<f", "bool": "<?", "u64": "<Q", "i64": "<q", "f64": "<d",
    }
    if kind == "str":
        return _gguf_string(value)
    if kind == "arr":
        elem_kind, items = value
        elem_type = {"u32": 4, "i32": 5, "f32": 6, "u8": 0, "str": 8}[elem_kind]
        out = struct.pack("<IQ", elem_type, len(items))
        for item in items:
            out += _gguf_string(item) if elem_kind == "str" else struct.pack(fmt[elem_kind], item)
        return out
    return struct.pack(fmt[kind], value)


def build_gguf(kvs=(), tensors=(), *, version: int = 3, magic: bytes = b"GGUF") -> bytes:
    """Serialise a minimal GGUF file.

    kvs: iterable of (key, kind, value); tensors: iterable of (name, dims, ggml_type).
    """
    kvs = list(kvs)
    tensors = list(tensors)
    out = bytearray(magic)
    out += struct.pack("<IQQ", version, len(tensors), len(kvs))
    for key, kind, value in kvs:
        out += _gguf_string(key)
        type_ids = {"u8": 0, "i8": 1, "u16": 2, "i16": 3, "u32": 4, "i32": 5, "f32": 6,
                    "bool": 7, "str": 8, "arr": 9, "u64": 10, "i64": 11, "f64": 12}
        out += struct.pack("<I", type_ids[kind])
        out += _gguf_value(kind, value)
    offset = 0
    for name, dims, ggml_type in tensors:
        out += _gguf_string(name)
        out += struct.pack("<I", len(dims))
        for dim in dims:
            out += struct.pack("<Q", int(dim))
        out += struct.pack("<I", int(ggml_type))
        out += struct.pack("<Q", offset)
        offset += 64  # placeholder offset, not parsed further
    return bytes(out)


# ---- local HTTP server ----------------------------------------------------
class FileServer:
    """Serves repo files over HTTP with Range support and failure injection."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.fail_first: dict[str, int] = {}
        self.force_status: dict[str, int] = {}
        self.delay = 0.0
        self.chunk = 16 * 1024
        self.ignore_range = False
        self.log: list[tuple[str, str | None, int]] = []
        self.auth: list[str | None] = []
        self._lock = threading.Lock()
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):  # keep test output quiet
                pass

            def _empty(self, status: int, headers: dict[str, str] | None = None) -> None:
                self.send_response(status)
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_GET(self):  # noqa: N802
                path = self.path.split("?", 1)[0]
                key = path[len("/files/"):] if path.startswith("/files/") else ""
                rng = self.headers.get("Range")
                server.auth.append(self.headers.get("Authorization"))
                with server._lock:
                    data = server.files.get(key)
                    force = server.force_status.get(key)
                    fails = server.fail_first.get(key, 0)
                    if fails > 0:
                        server.fail_first[key] = fails - 1
                if data is None:
                    server.log.append((key, rng, 404))
                    self._empty(404)
                    return
                if force:
                    server.log.append((key, rng, force))
                    self._empty(force)
                    return
                if fails > 0:
                    server.log.append((key, rng, 500))
                    self._empty(500)
                    return
                total = len(data)
                start = 0
                if rng and rng.startswith("bytes=") and not server.ignore_range:
                    spec = rng[6:].split("-", 1)[0]
                    if spec.isdigit():
                        start = int(spec)
                if total == 0:
                    server.log.append((key, rng, 200))
                    self._empty(200)
                    return
                if start >= total:
                    server.log.append((key, rng, 416))
                    self._empty(416, {"Content-Range": f"bytes */{total}"})
                    return
                partial = start > 0 and not server.ignore_range
                body = data[start:]
                server.log.append((key, rng, 206 if partial else 200))
                self.send_response(206 if partial else 200)
                if partial:
                    self.send_header("Content-Range", f"bytes {start}-{total - 1}/{total}")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Accept-Ranges", "bytes")
                self.end_headers()
                try:
                    for off in range(0, len(body), server.chunk):
                        self.wfile.write(body[off:off + server.chunk])
                        self.wfile.flush()
                        if server.delay:
                            time.sleep(server.delay)
                except OSError:
                    pass

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._httpd.daemon_threads = True
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def add(self, key: str, data: bytes) -> None:
        self.files[key] = data

    def ranges(self, key: str) -> list[str | None]:
        return [rng for k, rng, _ in self.log if k == key]

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=2.0)


class FakeHub:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.proxies = None
        self.token: str | None = None
        self.detail_files: list[tuple[str, int | None]] = []
        self.detail_error: Exception | None = None
        self.detail_calls = 0
        self.resolve_calls: list[tuple[str, str, str | None]] = []

    def access_token(self) -> str | None:
        return self.token

    def resolve_url(self, repo_id: str, filename: str, revision: str | None = None) -> str:
        self.resolve_calls.append((repo_id, filename, revision))
        return f"{self.base}/files/{repo_id}/{filename}"

    def get_model_detail(self, repo_id: str) -> ModelDetail:
        self.detail_calls += 1
        if self.detail_error is not None:
            raise self.detail_error
        files = [RepoFile(name, size) for name, size in self.detail_files]
        return ModelDetail(
            id=repo_id,
            sha="abc123",
            files=files,
            total_size=sum(f.size or 0 for f in files),
        )


# ---- fixtures & helpers ---------------------------------------------------
@pytest.fixture
def server():
    srv = FileServer()
    try:
        yield srv
    finally:
        srv.close()


def wait_until(predicate, timeout: float = 10.0, interval: float = 0.02, message: str = ""):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    raise AssertionError(message or "condition was not met in time")


class Harness:
    """A DownloadManager wired to a FakeHub and the local test server."""

    def __init__(self, server: FileServer, tmp_path, **kwargs):
        self.server = server
        self.tmp = tmp_path
        self.hub = FakeHub(server.base)
        self.events: list[tuple[str, list]] = []
        state_path = kwargs.pop("state_path", tmp_path / "downloads.json")
        self.state_path = state_path
        self.manager = DownloadManager(
            self.hub,
            state_path=state_path,
            listener=lambda event, payload: self.events.append((event, payload)),
            **kwargs,
        )
        self._closed = False

    def enqueue(self, repo_id: str = "org/model", files=None, **kwargs) -> str:
        target = kwargs.pop("target_dir", self.tmp / "models" / repo_id)
        return self.manager.enqueue(repo_id, files=files, target_dir=target, **kwargs)

    def snap(self, task_id: str):
        return self.manager.task_snapshot(task_id)

    def wait_status(self, task_id: str, statuses, timeout: float = 10.0):
        wait_until(
            lambda: self.snap(task_id) is not None and self.snap(task_id).status in statuses,
            timeout=timeout,
            message=f"task {task_id} did not reach {statuses}; last={self.snap(task_id)}",
        )
        return self.snap(task_id)

    def close(self):
        if not self._closed:
            self._closed = True
            self.manager.shutdown()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


@pytest.fixture
def harness_factory(server, tmp_path):
    created: list[Harness] = []

    def make(**kwargs) -> Harness:
        h = Harness(server, tmp_path, **kwargs)
        created.append(h)
        return h

    try:
        yield make
    finally:
        for h in created:
            h.close()
