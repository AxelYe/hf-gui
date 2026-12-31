"""Shared application context passed to pages and dialogs."""
from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices

from ..config import Settings, SettingsStore
from ..core.download import DownloadManager
from ..core.hub import HubService
from ..core.inference import InferenceManager
from ..i18n import Translator


def open_local_path(path: str | Path) -> str:
    """Open a folder/file in the system file manager. Returns an error text or ''."""
    target = Path(path)
    try:
        if sys.platform == "win32":
            if target.is_file():
                subprocess.Popen(["explorer", "/select,", str(target)])
            else:
                os.startfile(str(target))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            if target.is_file():
                subprocess.Popen(["open", "-R", str(target)])
            else:
                subprocess.Popen(["open", str(target)])
        else:
            folder = target.parent if target.is_file() else target
            subprocess.Popen(["xdg-open", str(folder)])
    except Exception as exc:  # noqa: BLE001
        return str(exc)
    return ""


def open_url(url: str) -> str:
    try:
        if not QDesktopServices.openUrl(QUrl(url)):
            return "no handler"
    except Exception as exc:  # noqa: BLE001
        return str(exc)
    return ""


@dataclass
class AppContext:
    hub: HubService
    manager: DownloadManager
    store: SettingsStore
    i18n: Translator
    inference: InferenceManager | None = None
    window: object | None = None
    toast: Callable[[str, str], None] = lambda text, kind="info": None
    navigate: Callable[[str], None] = lambda page: None
    tray: object | None = None

    @property
    def settings(self) -> Settings:
        return self.store.get()

    def tr(self, key: str, **kwargs) -> str:
        return self.i18n.tr(key, **kwargs)

    def download_dir(self) -> Path:
        return self.settings.effective_download_dir

    def target_dir(self, repo_id: str) -> Path:
        return self.download_dir() / Path(*repo_id.split("/"))

    def enqueue(self, repo_id: str, *, files: list[tuple[str, int]] | None = None,
                sha: str = "", revision: str | None = None) -> tuple[str, bool]:
        """Queue a download; returns (task_id, created). created=False if already active."""
        before = {t.id for t in self.manager.snapshot()}
        target = self.target_dir(repo_id)
        task_id = self.manager.enqueue(
            repo_id, revision=revision, files=files, sha=sha, target_dir=target,
        )
        return task_id, task_id not in before
