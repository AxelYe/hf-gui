"""Lightweight JSON based internationalisation.

Language files live in `<app dir>/locale/<code>.json` so users can edit or add
translations without rebuilding the application.  Built-in copies are written
there on first start.
"""
from __future__ import annotations

import json
import shutil
import sys
from importlib import resources
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from .config import SUPPORTED_LANGUAGES
from .paths import app_dir, locale_dir

FALLBACK_LANGUAGE = "en_US"
LANGUAGE_NAMES = {"zh_CN": "简体中文", "en_US": "English"}


def bundled_locale_dir() -> Path | None:
    candidates: list[Path] = []
    try:
        root = resources.files("hf_model_manager").joinpath("resources/locale")
        with resources.as_file(root) as path:
            candidates.append(Path(path))
    except Exception:  # noqa: BLE001 - compiled/frozen loaders may not support resources
        pass
    # Nuitka: data dirs land next to the runtime files (onefile temp dir or
    # the binary directory for standalone builds).
    compiled = globals().get("__compiled__")
    runtime = getattr(compiled, "python_runtime_dir", None) if compiled is not None else None
    if runtime:
        candidates.append(Path(str(runtime)) / "locale")
    if sys.executable:
        candidates.append(Path(sys.executable).resolve().parent / "locale")
    # Nuitka onefile extracts bundled data dirs next to the main script.
    main_file = getattr(sys.modules.get("__main__"), "__file__", "") or ""
    if main_file:
        candidates.append(Path(main_file).resolve().parent / "locale")
    # Development fallback: <project>/locale
    candidates.append(app_dir() / "locale")
    for candidate in candidates:
        try:
            if candidate.is_dir():
                return candidate
        except OSError:
            continue
    return None


def ensure_locale_files(target_dir: Path | None = None) -> None:
    """Copy bundled translations next to the executable when missing."""
    target = target_dir or locale_dir()
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError:
        return
    source = bundled_locale_dir()
    if not source or source.resolve() == target.resolve():
        return
    for code in SUPPORTED_LANGUAGES:
        name = f"{code}.json"
        dst = target / name
        src = source / name
        if not dst.exists() and src.exists():
            try:
                shutil.copyfile(src, dst)
            except OSError:
                pass


class Translator(QObject):
    languageChanged = Signal(str)

    def __init__(self, language: str = "zh_CN"):
        super().__init__()
        self._language = language
        self._strings: dict[str, str] = {}
        self._fallback: dict[str, str] = {}
        self.last_error: str = ""
        self.load(language)

    # ---- files ----------------------------------------------------------
    @staticmethod
    def _read_file(path: Path) -> dict[str, str]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict):
            return {}
        return {str(k): str(v) for k, v in data.items() if not str(k).startswith("_") and isinstance(v, (str, int, float))}

    def _read_language(self, lang: str) -> dict[str, str]:
        data = self._read_file(locale_dir() / f"{lang}.json")
        source = bundled_locale_dir()
        bundled = self._read_file(source / f"{lang}.json") if source else {}
        if data:
            # Older external files may miss keys added in a newer release:
            # fill the gaps from the built-in copy while keeping user edits.
            for key, value in bundled.items():
                data.setdefault(key, value)
        else:
            # Built-in copy (e.g. the external file was removed or is broken)
            data = bundled
        return data

    def load(self, language: str) -> None:
        if language not in SUPPORTED_LANGUAGES:
            language = "zh_CN"
        self._language = language
        self._fallback = self._read_language(FALLBACK_LANGUAGE) if language != FALLBACK_LANGUAGE else {}
        self._strings = self._read_language(language)
        if not self._fallback and language == FALLBACK_LANGUAGE:
            self._fallback = {}

    def set_language(self, language: str) -> None:
        if language == self._language:
            return
        self.load(language)
        self.languageChanged.emit(self._language)

    def reload(self) -> None:
        self.load(self._language)
        self.languageChanged.emit(self._language)

    @property
    def language(self) -> str:
        return self._language

    def available_languages(self) -> list[tuple[str, str]]:
        result: list[tuple[str, str]] = []
        for code in SUPPORTED_LANGUAGES:
            if (locale_dir() / f"{code}.json").exists() or self._read_language(code):
                result.append((code, LANGUAGE_NAMES.get(code, code)))
        return result

    # ---- lookup ---------------------------------------------------------
    def tr(self, key: str, **kwargs) -> str:
        text = self._strings.get(key)
        if text is None:
            text = self._fallback.get(key)
        if text is None:
            return key
        if kwargs:
            try:
                return text.format(**kwargs)
            except (KeyError, IndexError, ValueError):
                return text
        return text

    def __call__(self, key: str, **kwargs) -> str:
        return self.tr(key, **kwargs)


# Global translator instance used by the UI.
i18n = Translator()
