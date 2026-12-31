"""Application settings persisted as JSON next to the executable."""
from __future__ import annotations

import json
import os
import threading
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from urllib.parse import urlparse

from huggingface_hub import constants as hf_constants

from .paths import settings_path

OFFICIAL_ENDPOINT = "https://huggingface.co"
MIRROR_ENDPOINT = "https://hf-mirror.com"
DEFAULT_ENDPOINT = MIRROR_ENDPOINT
CONCURRENCY_MIN = 1
CONCURRENCY_MAX = 8
#: Parallel file connections used inside one model download (snapshot_download's default).
FILE_WORKERS = 8
SUPPORTED_LANGUAGES = ("zh_CN", "en_US")
THEMES = ("dark", "light")
DEFAULT_THEME = "dark"
CLOSE_ACTION_TRAY = "tray"
CLOSE_ACTION_EXIT = "exit"
CLOSE_ACTIONS = (CLOSE_ACTION_TRAY, CLOSE_ACTION_EXIT)
DEFAULT_CLOSE_ACTION = CLOSE_ACTION_TRAY
#: Proxy URL schemes accepted by `normalize_proxy` (HTTP(S) and SOCKS via PySocks).
PROXY_SCHEMES = ("http", "https", "socks5", "socks5h", "socks4", "socks4a")


def normalize_endpoint(value: str) -> str:
    """Return a usable endpoint URL. Empty input means the official Hub."""
    value = (value or "").strip().rstrip("/")
    if not value:
        return OFFICIAL_ENDPOINT
    if "://" not in value:
        value = "https://" + value
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Invalid endpoint URL: {value}")
    return value


def normalize_proxy(value: str) -> str:
    """Normalise a proxy address such as 127.0.0.1:7890 or socks5://127.0.0.1:1080.

    A bare host:port is treated as an HTTP proxy. Accepted schemes are HTTP(S)
    and SOCKS (socks5, socks5h, socks4, socks4a).
    """
    value = (value or "").strip()
    if not value:
        return ""
    if any(ch.isspace() for ch in value):
        raise ValueError(f"Invalid proxy address: {value}")
    if "://" not in value:
        value = "http://" + value
    parsed = urlparse(value)
    if parsed.scheme not in PROXY_SCHEMES or not parsed.hostname:
        raise ValueError(f"Invalid proxy address: {value}")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError(f"Invalid proxy port: {value}") from exc
    if port is not None and not (0 < port < 65536):
        raise ValueError(f"Invalid proxy port: {value}")
    return parsed.geturl()


def normalize_token(value: str) -> str:
    """Return a clean Hugging Face token; a pasted 'Bearer ' prefix is tolerated."""
    value = (value or "").strip()
    if value[:7].lower() == "bearer ":
        value = value[7:].strip()
    return value


def split_proxy(value: str) -> tuple[str, str, str]:
    """Split a proxy URL into ``(scheme, host, port)`` for the settings form.

    Credentials and IPv6 literals are kept inside the host part so that
    ``build_proxy`` can round-trip them unchanged.
    """
    value = (value or "").strip()
    if not value:
        return "http", "", ""
    try:
        normalized = normalize_proxy(value)
    except ValueError:
        return "http", "", ""
    parsed = urlparse(normalized)
    scheme = parsed.scheme if parsed.scheme in PROXY_SCHEMES else "http"
    raw_host = parsed.hostname or ""
    if parsed.username is not None:
        userinfo = normalized.split("://", 1)[1].rsplit("@", 1)[0]
        host = f"{userinfo}@{raw_host}"
    else:
        host = raw_host
    literal = host.rsplit("@", 1)[-1]
    if ":" in literal and not literal.startswith("["):
        prefix, sep, address = host.rpartition("@")
        host = f"{prefix}{sep}[{address}]" if sep else f"[{address}]"
    return scheme, host, str(parsed.port or "")


def build_proxy(scheme: str, host: str, port: str) -> str:
    """Build and validate a proxy URL from the three settings fields."""
    scheme = (scheme or "http").strip().lower()
    host = (host or "").strip()
    port = (port or "").strip()
    if not host and not port:
        return ""
    if not host or not port:
        raise ValueError("Proxy host and port are both required")
    if scheme not in PROXY_SCHEMES:
        raise ValueError(f"Unsupported proxy scheme: {scheme}")
    literal = host.rsplit("@", 1)[-1]
    if ":" in literal and not literal.startswith("["):
        prefix, sep, address = host.rpartition("@")
        host = f"{prefix}{sep}[{address}]" if sep else f"[{address}]"
    return normalize_proxy(f"{scheme}://{host}:{port}")


def _hf_default_download_dir() -> str:
    return str(hf_constants.HF_HUB_CACHE)


def sanitize_engine_paths(value) -> dict[str, dict[str, str]]:
    """Return a clean {engine_id: {mode: path}} mapping."""
    if not isinstance(value, dict):
        return {}
    clean: dict[str, dict[str, str]] = {}
    for engine_id, modes in value.items():
        if not isinstance(engine_id, str) or not isinstance(modes, dict):
            continue
        entries = {
            str(mode): str(path).strip()
            for mode, path in modes.items()
            if isinstance(path, (str, os.PathLike)) and str(path).strip()
        }
        if entries:
            clean[engine_id.strip()] = entries
    return clean


@dataclass
class Settings:
    endpoint: str = DEFAULT_ENDPOINT
    download_dir: str = ""
    max_concurrent: int = 1
    speed_limit_kbps: int = 0
    proxy: str = ""
    hf_token: str = ""
    language: str = "zh_CN"
    theme: str = DEFAULT_THEME
    close_action: str = DEFAULT_CLOSE_ACTION
    inference_engine: str = ""
    engine_paths: dict = field(default_factory=dict)

    # ---- derived values -------------------------------------------------
    @property
    def effective_endpoint(self) -> str:
        try:
            return normalize_endpoint(self.endpoint)
        except ValueError:
            return OFFICIAL_ENDPOINT

    @property
    def effective_download_dir(self) -> Path:
        raw = (self.download_dir or "").strip()
        if raw:
            return Path(os.path.expandvars(os.path.expanduser(raw)))
        return Path(_hf_default_download_dir())

    @property
    def uses_default_download_dir(self) -> bool:
        return not (self.download_dir or "").strip()

    @property
    def effective_proxy(self) -> str:
        try:
            return normalize_proxy(self.proxy)
        except ValueError:
            return ""

    @property
    def effective_token(self) -> str:
        return normalize_token(self.hf_token)

    def sanitized(self) -> "Settings":
        """Clamp numbers and language to supported ranges."""
        try:
            concurrent = int(self.max_concurrent)
        except (TypeError, ValueError):
            concurrent = 1
        concurrent = max(CONCURRENCY_MIN, min(CONCURRENCY_MAX, concurrent))
        try:
            speed = int(self.speed_limit_kbps)
        except (TypeError, ValueError):
            speed = 0
        speed = max(0, speed)
        language = self.language if self.language in SUPPORTED_LANGUAGES else "zh_CN"
        theme = self.theme if self.theme in THEMES else DEFAULT_THEME
        close_action = self.close_action if self.close_action in CLOSE_ACTIONS else DEFAULT_CLOSE_ACTION
        return Settings(
            endpoint=(self.endpoint or "").strip(),
            download_dir=(self.download_dir or "").strip(),
            max_concurrent=concurrent,
            speed_limit_kbps=speed,
            proxy=(self.proxy or "").strip(),
            hf_token=normalize_token(self.hf_token),
            language=language,
            theme=theme,
            close_action=close_action,
            inference_engine=(self.inference_engine or "").strip(),
            engine_paths=sanitize_engine_paths(self.engine_paths),
        )


class SettingsStore:
    """Thread-safe loader/saver for settings.json."""

    def __init__(self, path: Path | None = None):
        self._path = Path(path) if path else settings_path()
        self._lock = threading.RLock()
        self._settings = Settings()
        self.load()

    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> Settings:
        with self._lock:
            data: dict = {}
            if self._path.exists():
                try:
                    data = json.loads(self._path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    data = {}
            known = {f.name for f in fields(Settings)}
            clean = {k: v for k, v in data.items() if k in known} if isinstance(data, dict) else {}
            try:
                self._settings = Settings(**clean).sanitized()
            except TypeError:
                self._settings = Settings()
            return self._settings

    def get(self) -> Settings:
        with self._lock:
            return self._settings

    def save(self, settings: Settings) -> Settings:
        clean = settings.sanitized()
        with self._lock:
            self._settings = clean
            self._path.parent.mkdir(parents=True, exist_ok=True)
            payload = asdict(clean)
            tmp = self._path.with_suffix(self._path.suffix + ".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, self._path)
        return clean

    def update(self, **changes) -> Settings:
        with self._lock:
            data = asdict(self._settings)
            data.update(changes)
            return self.save(Settings(**data))
