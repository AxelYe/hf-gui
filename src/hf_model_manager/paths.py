"""Filesystem locations used by the application.

Settings and language files live next to the executable (single-file build) or
next to the project root (development).  Frozen builds may extract code into a
temporary directory, so we never rely on `__file__` when frozen.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "HF Model Manager"
APP_ID = "hf-model-manager"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False)) or "__compiled__" in globals()


def app_dir() -> Path:
    """Directory that contains the executable (or the project root in dev)."""
    if is_frozen():
        # Nuitka exposes the directory of the original binary even for onefile
        # builds, on every platform (Windows, Linux and macOS).
        compiled = globals().get("__compiled__")
        containing = getattr(compiled, "containing_dir", None) if compiled is not None else None
        if containing:
            try:
                directory = Path(containing).resolve()
                if directory.is_dir():
                    return directory
            except OSError:
                pass
        candidates: list[str] = []
        # Nuitka onefile exposes the original binary through this variable.
        binary = os.environ.get("NUITKA_ONEFILE_BINARY")
        if binary:
            candidates.append(binary)
        if sys.argv and sys.argv[0]:
            candidates.append(sys.argv[0])
        if sys.executable:
            candidates.append(sys.executable)
        for cand in candidates:
            try:
                p = Path(cand).resolve()
            except OSError:
                continue
            if not p.is_file():
                continue
            # Inside a onefile extraction sys.argv[0] may be the temp copy;
            # on Windows only a real .exe can be the original binary.
            if sys.platform == "win32" and p.suffix.lower() != ".exe":
                continue
            return p.parent
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def locale_dir() -> Path:
    return app_dir() / "locale"


def settings_path() -> Path:
    return app_dir() / "settings.json"


def logs_dir() -> Path:
    """Directory for inference engine run logs (next to the executable)."""
    return app_dir() / "logs"


def downloads_state_filename() -> str:
    return ".hf-model-manager.json"


STATE_FILENAME = ".hf-model-manager.json"
