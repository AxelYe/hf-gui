"""Discovery and management of locally downloaded models."""
from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..paths import STATE_FILENAME
from .gguf import GGUFError, GgufInfo, parse_gguf_file


@dataclass
class LocalFile:
    filename: str
    size: int
    exists: bool


@dataclass
class LocalModel:
    path: Path
    repo_id: str
    revision: str = "main"
    sha: str = ""
    completed_at: str = ""
    total_bytes: int = 0
    expected_bytes: int = 0
    files: list[LocalFile] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    size_mismatch: list[str] = field(default_factory=list)

    @property
    def name(self) -> str:
        return self.repo_id.split("/", 1)[-1]

    @property
    def author(self) -> str:
        return self.repo_id.split("/", 1)[0] if "/" in self.repo_id else ""

    @property
    def valid(self) -> bool:
        return not self.missing and not self.size_mismatch

    @property
    def gguf_files(self) -> list[str]:
        return [f.filename for f in self.files if f.filename.lower().endswith(".gguf")]


def _read_state(path: Path) -> dict[str, Any] | None:
    state_file = path / STATE_FILENAME
    if not state_file.is_file():
        return None
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not data.get("repo_id"):
        return None
    return data


def model_from_dir(path: Path) -> LocalModel | None:
    data = _read_state(path)
    if not data:
        return None
    repo_id = str(data.get("repo_id"))
    files: list[LocalFile] = []
    missing: list[str] = []
    mismatch: list[str] = []
    total = 0
    expected = 0
    for entry in data.get("files") or []:
        if not isinstance(entry, dict):
            continue
        filename = str(entry.get("filename") or "")
        if not filename:
            continue
        want = int(entry.get("size") or 0)
        expected += want
        file_path = path / filename
        if file_path.is_file():
            actual = file_path.stat().st_size
            total += actual
            files.append(LocalFile(filename, actual, True))
            if want and actual != want:
                mismatch.append(filename)
        else:
            files.append(LocalFile(filename, want, False))
            missing.append(filename)
    return LocalModel(
        path=path,
        repo_id=repo_id,
        revision=str(data.get("revision") or "main"),
        sha=str(data.get("sha") or ""),
        completed_at=str(data.get("completed_at") or ""),
        total_bytes=total,
        expected_bytes=expected,
        files=files,
        missing=missing,
        size_mismatch=mismatch,
    )


def scan_local_models(root: Path | str) -> list[LocalModel]:
    """Find models under `root`. Layout: <root>/<author>/<name>[/nested]."""
    root = Path(root)
    models: list[LocalModel] = []
    if not root.is_dir():
        return models
    try:
        children = sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith("."))
    except OSError:
        return models
    for child in children:
        model = model_from_dir(child)
        if model is not None:
            models.append(model)
            continue
        if child.name.startswith("models--"):
            continue  # native HF cache entries are not managed by this app
        try:
            grandchildren = sorted(p for p in child.iterdir() if p.is_dir() and not p.name.startswith("."))
        except OSError:
            continue
        for grandchild in grandchildren:
            model = model_from_dir(grandchild)
            if model is not None:
                models.append(model)
    models.sort(key=lambda m: m.completed_at, reverse=True)
    return models


def downloaded_repo_ids(root: Path | str) -> set[str]:
    return {m.repo_id for m in scan_local_models(root) if m.valid}


_GGUF_CACHE: dict[tuple[str, int, int], GgufInfo | None] = {}


def read_gguf_cached(path: Path | str) -> GgufInfo | None:
    path = Path(path)
    try:
        stat = path.stat()
    except OSError:
        return None
    key = (str(path), stat.st_size, stat.st_mtime_ns)
    if key in _GGUF_CACHE:
        return _GGUF_CACHE[key]
    try:
        info: GgufInfo | None = parse_gguf_file(path)
    except (GGUFError, OSError, ValueError):
        info = None
    _GGUF_CACHE[key] = info
    return info


def gguf_files_in_dir(directory: Path | str, max_depth: int = 3) -> list[Path]:
    directory = Path(directory)
    found: list[Path] = []
    if not directory.is_dir():
        return found

    def walk(current: Path, depth: int) -> None:
        try:
            entries = sorted(current.iterdir())
        except OSError:
            return
        for entry in entries:
            if entry.is_dir():
                if entry.name.startswith(".") or depth >= max_depth:
                    continue
                walk(entry, depth + 1)
            elif entry.is_file() and entry.name.lower().endswith(".gguf"):
                found.append(entry)

    walk(directory, 0)
    return found


def delete_local_model(model: LocalModel) -> None:
    """Remove a model directory and prune its now-empty author directory."""
    path = model.path
    if path.exists():
        shutil.rmtree(path)
    parent = path.parent
    try:
        if parent != path and parent.is_dir() and not any(parent.iterdir()):
            parent.rmdir()
    except OSError:
        pass


def format_bytes(num: float | int | None) -> str:
    if num is None:
        return "—"
    value = float(num)
    if value < 0:
        return "—"
    units = ("B", "KB", "MB", "GB", "TB", "PB")
    idx = 0
    while value >= 1024 and idx < len(units) - 1:
        value /= 1024.0
        idx += 1
    if idx == 0:
        return f"{int(value)} {units[idx]}"
    return f"{value:.2f} {units[idx]}" if value < 10 else f"{value:.1f} {units[idx]}"


def format_speed(bps: float | None) -> str:
    if not bps or bps <= 0:
        return "—"
    return format_bytes(bps) + "/s"


def format_duration(seconds: float | None) -> str:
    if seconds is None or seconds < 0:
        return "—"
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds}s"
    minutes, sec = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes}m {sec:02d}s"
    hours, minutes = divmod(minutes, 60)
    if hours < 24:
        return f"{hours}h {minutes:02d}m"
    days, hours = divmod(hours, 24)
    return f"{days}d {hours}h"
