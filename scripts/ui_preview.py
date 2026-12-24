"""Render every page offscreen to PNG files for visual inspection."""
import json
import os
import struct
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QScrollArea

from hf_model_manager.config import Settings, SettingsStore
from hf_model_manager.core.download import FileSnapshot, TaskSnapshot
from hf_model_manager.core.hub import HubService
from hf_model_manager.i18n import ensure_locale_files, i18n
from hf_model_manager.ui.async_utils import configure_pool
from hf_model_manager.ui.context import AppContext
from hf_model_manager.ui.main_window import MainWindow, ManagerBridge
from hf_model_manager.ui.theme import apply_theme

OUT = Path("build/screenshots")
OUT.mkdir(parents=True, exist_ok=True)


def make_gguf(path: Path, name: str, file_type: int = 15, params: int = 7_615_616_512,
              ctx_len: int = 131072, pad_bytes: int = 4096) -> None:
    """Write a minimal GGUF v3 header that the metadata reader understands."""
    def s(text: str) -> bytes:
        data = text.encode("utf-8")
        return struct.pack("<Q", len(data)) + data

    entries = [
        (s("general.architecture"), 8, s("llama")),
        (s("general.name"), 8, s(name)),
        (s("general.file_type"), 4, struct.pack("<I", file_type)),
        (s("general.parameter_count"), 10, struct.pack("<Q", params)),
        (s("llama.context_length"), 4, struct.pack("<I", ctx_len)),
        (s("general.size_label"), 8, s("7B")),
    ]
    blob = b"GGUF" + struct.pack("<IQQ", 3, 0, len(entries))
    for key, vtype, value in entries:
        blob += key + struct.pack("<I", vtype) + value
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(blob + b"\x00" * pad_bytes)


def seed_downloads(root: Path) -> list[TaskSnapshot]:
    now = time.time()
    gguf_name = "Qwen2.5-7B-Instruct-Q4_K_M.gguf"
    files = [
        FileSnapshot(gguf_name, 4_680_000_000, 4_680_000_000, "done"),
        FileSnapshot("Qwen2.5-7B-Instruct-Q4_K_M-00002-of-00002.gguf", 300_000_000, 0, "pending"),
        FileSnapshot("README.md", 9_000, 8_200, "downloading"),
        FileSnapshot("config.json", 1_000, 0, "pending"),
    ]
    running = TaskSnapshot(
        id="t-run", repo_id="Qwen/Qwen2.5-7B-Instruct-GGUF", revision="main",
        local_dir=str(root / "Qwen" / "Qwen2.5-7B-Instruct-GGUF"), status="running",
        total_bytes=8_000_000_000, received_bytes=4_690_000_000 - 24_000_000,
        speed_bps=4_800_000.0, eta_seconds=690.0, files_total=4, files_done=1,
        files_failed=0, error_kind="", error_detail="", created_at=now - 120,
        started_at=now - 110, finished_at=0.0, files=files,
    )
    files[1].downloaded = 420_000_000
    queued = TaskSnapshot(
        id="t-queue", repo_id="meta-llama/Llama-3.1-8B-Instruct", revision="main",
        local_dir=str(root / "meta-llama" / "Llama-3.1-8B-Instruct"), status="queued",
        total_bytes=16_000_000_000, received_bytes=0, speed_bps=0.0, eta_seconds=None,
        files_total=9, files_done=0, files_failed=0, error_kind="", error_detail="",
        created_at=now - 100, started_at=0.0, finished_at=0.0, files=[],
    )
    paused_files = [
        FileSnapshot("model-00001-of-00002.safetensors", 1_900_000_000, 1_900_000_000, "done"),
        FileSnapshot("model-00002-of-00002.safetensors", 1_800_000_000, 700_000_000, "downloading"),
    ]
    paused = TaskSnapshot(
        id="t-pause", repo_id="deepseek-ai/DeepSeek-R1-Distill-Qwen-1.5B", revision="main",
        local_dir=str(root / "deepseek-ai" / "DeepSeek-R1-Distill-Qwen-1.5B"), status="paused",
        total_bytes=3_700_000_000, received_bytes=2_600_000_000, speed_bps=0.0,
        eta_seconds=None, files_total=2, files_done=1, files_failed=0,
        error_kind="", error_detail="", created_at=now - 600, started_at=now - 590,
        finished_at=0.0, files=paused_files,
    )
    failed = TaskSnapshot(
        id="t-fail", repo_id="black-forest-labs/FLUX.1-dev", revision="main",
        local_dir=str(root / "black-forest-labs" / "FLUX.1-dev"), status="failed",
        total_bytes=23_000_000_000, received_bytes=0, speed_bps=0.0, eta_seconds=None,
        files_total=6, files_done=0, files_failed=1, error_kind="auth",
        error_detail="HTTP 401 access to model is restricted and you are not in the authorized list",
        created_at=now - 800, started_at=now - 790, finished_at=now - 780, files=[],
    )
    done = TaskSnapshot(
        id="t-done", repo_id="sentence-transformers/all-MiniLM-L6-v2", revision="main",
        local_dir=str(root / "sentence-transformers" / "all-MiniLM-L6-v2"), status="completed",
        total_bytes=91_000_000, received_bytes=91_000_000, speed_bps=0.0, eta_seconds=None,
        files_total=7, files_done=7, files_failed=0, error_kind="", error_detail="",
        created_at=now - 2000, started_at=now - 1990, finished_at=now - 1980, files=[],
    )
    # The page inserts new rows on top, so pass oldest first.
    return [done, failed, paused, queued, running]


def seed_local(root: Path) -> None:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    def write_model(repo_id: str, files: dict[str, int], ggufs: dict[str, tuple[int, int, int, int]] | None = None):
        path = root / Path(*repo_id.split("/"))
        path.mkdir(parents=True, exist_ok=True)
        entries = []
        for name, size in files.items():
            p = path / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"x" * min(size, 2048))
            entries.append({"filename": name, "size": p.stat().st_size})
        for name, (ftype, params, ctx_len, label) in (ggufs or {}).items():
            make_gguf(path / name, name, ftype, params, ctx_len)
            entries.append({"filename": name, "size": (path / name).stat().st_size})
        state = {
            "app": "hf-model-manager", "repo_id": repo_id, "revision": "main",
            "sha": "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678",
            "completed_at": now, "total_bytes": sum(e["size"] for e in entries),
            "files": entries,
        }
        (path / ".hf-model-manager.json").write_text(json.dumps(state, indent=2), encoding="utf-8")

    write_model(
        "Qwen/Qwen2.5-7B-Instruct-GGUF",
        {"README.md": 4200, "config.json": 900, "tokenizer.json": 7_000_000},
        {"Qwen2.5-7B-Instruct-Q4_K_M.gguf": (15, 7_615_616_512, 131072, "7B"),
         "Qwen2.5-7B-Instruct-Q8_0.gguf": (7, 7_615_616_512, 131072, "7B")},
    )
    write_model(
        "sentence-transformers/all-MiniLM-L6-v2",
        {"model.safetensors": 90_000_000, "config.json": 600, "tokenizer.json": 700_000,
         "vocab.txt": 230_000, "tokenizer_config.json": 1_200},
    )


class FakeManager:
    """Static download manager used only for UI screenshots."""

    def __init__(self, tasks: list[TaskSnapshot]):
        self._tasks = tasks

    def snapshot(self):
        return list(self._tasks)

    def task_snapshot(self, task_id):
        return next((t for t in self._tasks if t.id == task_id), None)

    def configure(self, *_a, **_k):
        pass

    def pause(self, *_a):
        pass

    def resume(self, *_a):
        pass

    def retry(self, *_a):
        pass

    def cancel(self, *_a):
        pass

    def remove(self, *_a):
        pass

    def clear_finished(self):
        return 0

    def enqueue(self, *_a, **_k):
        return "fake"

    def shutdown(self):
        pass


app = QApplication(sys.argv)
theme = os.environ.get("HF_PREVIEW_THEME", "dark")
apply_theme(app, theme)
configure_pool(16)
ensure_locale_files()

language = sys.argv[1] if len(sys.argv) > 1 else "zh_CN"
step = float(sys.argv[2]) if len(sys.argv) > 2 else 2.5
tmp = Path(tempfile.mkdtemp(prefix="hfm-ui-"))
download_root = tmp / "models"
seed_local(download_root)
store = SettingsStore(tmp / "settings.json")
settings = store.save(Settings(
    language=language, endpoint="https://hf-mirror.com", download_dir=str(download_root),
    proxy="", max_concurrent=2, speed_limit_kbps=0, theme=theme,
))
i18n.load(language)
hub = HubService(settings.effective_endpoint, settings.effective_proxy)
bridge = ManagerBridge()
manager = FakeManager(seed_downloads(download_root))
with_local = "--no-local" not in sys.argv
ctx = AppContext(hub=hub, manager=manager, store=store, i18n=i18n)
win = MainWindow(ctx, bridge)
win.resize(1360, 860)
win.show()


def pump(seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.02)


def shot(name: str) -> None:
    pump(0.35)
    path = OUT / f"{theme}_{language}_{name}.png"
    win.grab().save(str(path))
    print("saved", path)


def shot_dialog(name: str) -> bool:
    pump(0.4)
    for w in QApplication.topLevelWidgets():
        if w is not win and w.isVisible() and w.width() > 100:
            path = OUT / f"{theme}_{language}_{name}.png"
            w.grab().save(str(path))
            print("saved", path)
            w.close()
            pump(0.2)
            return True
    print("no dialog for", name)
    return False


def run() -> None:
    import traceback
    try:
        pump(step)
        shot("browse")
        first_card = next(iter(win.browse_page._cards.values()), None)
        if with_local and first_card is not None:
            # First card is the seeded local model; exercises the downloaded badge.
            print("detail target:", first_card.model.id)
            first_card.clicked.emit()
            pump(2.0)
            shot_dialog("browse_detail")
        win.navigate("downloads")
        pump(0.5)
        shot("downloads")
        win.navigate("local")
        pump(0.9)
        shot("local")
        if with_local:
            cards = win.local_page.cards_grid.items()
            if cards:
                cards[0]._details_btn.click()
                shot_dialog("local_detail")
        win.navigate("settings")
        pump(0.5)
        shot("settings")
        scroll = win.settings_page.findChild(QScrollArea)
        if scroll is not None:
            scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
            pump(0.3)
            shot("settings_bottom")
        win.navigate("browse")
        pump(0.3)
        win.browse_page.filter_btn.setChecked(True)
        pump(0.5)
        shot("browse_filters")
        print("browse cards:", len(win.browse_page._cards), "models:", [m.id for m in win.browse_page._models[:3]])
        print("local cards:", len(win.local_page.cards_grid.items()))
        print("download rows:", len(win.downloads_page._rows))
    except Exception:
        traceback.print_exc()
    finally:
        app.quit()


import threading
def _watchdog() -> None:
    print("watchdog timeout", flush=True)
    os._exit(3)

_wd = threading.Timer(75.0, _watchdog)
_wd.daemon = True
_wd.start()

QTimer.singleShot(100, run)
rc = app.exec()
manager.shutdown()
print("exit", rc)
