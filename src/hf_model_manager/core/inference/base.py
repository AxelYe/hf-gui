"""Inference engine adapter interfaces and registry.

Every backend (llama.cpp, future engines) implements :class:`EngineAdapter`.
An adapter only validates a :class:`RunSpec` and turns it into a
:class:`LaunchPlan` (argv, working dir, metadata); process lifetime, logging
and UI events are handled by :class:`InferenceManager`.  Adding a new engine
means registering another adapter - no changes to the manager are required.
"""
from __future__ import annotations

import abc
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import ClassVar

from ...config import Settings

DEFAULT_ENGINE_ID = "llama.cpp"


class InferenceError(RuntimeError):
    """Raised when an engine cannot be resolved or a run cannot be started."""


def expand_path(value: str, base: Path | None = None) -> Path:
    """Expand variables and ``~``; relative paths may be anchored to *base*."""
    path = Path(os.path.expandvars(os.path.expanduser((value or "").strip())))
    if base is not None and not path.is_absolute():
        path = Path(base) / path
    return path


@dataclass(frozen=True)
class EngineMode:
    """One way of running an engine (for llama.cpp: server or tts)."""

    id: str
    title: str
    label_key: str
    executable_key: str = ""
    executable_name: str = ""
    executable_label_key: str = ""

    def __post_init__(self) -> None:
        if not self.executable_key:
            object.__setattr__(self, "executable_key", self.id)
        if not self.executable_name:
            object.__setattr__(self, "executable_name", self.title)
        if not self.executable_label_key:
            object.__setattr__(self, "executable_label_key", self.label_key)


@dataclass(frozen=True)
class LaunchPlan:
    """Fully validated process launch description produced by an adapter."""

    argv: tuple[str, ...]
    cwd: str = ""
    host: str = ""
    port: int | None = None
    output_path: str = ""


@dataclass(frozen=True)
class RunSpec:
    """User choices from the run-model dialog."""

    model_id: str
    model_name: str
    model_path: str
    mmproj_path: str = ""
    engine_id: str = ""
    mode: str = "server"
    ngl: int = 99
    ctx_size: int = 4096
    threads: int = 0
    host: str = "127.0.0.1"
    port: int = 8080
    prompt: str = ""
    output_path: str = ""
    speaker_file: str = ""
    extra_args: str = ""
    # Multi-task metadata (e.g. llama-tts split lines). batch_id is shared by
    # tasks started together; task_total > 1 marks a displayable batch.
    batch_id: str = ""
    task_index: int = 0
    task_total: int = 0
    # Optional llama.cpp device identifier from llama-cli --list-devices.
    device: str = ""


class EngineAdapter(abc.ABC):
    """Interface implemented by every inference engine adapter."""

    id: ClassVar[str] = ""
    name: ClassVar[str] = ""
    supports_device: ClassVar[bool] = False

    @abc.abstractmethod
    def modes(self) -> tuple[EngineMode, ...]:
        """Return the run modes supported by this engine in display order."""

    @abc.abstractmethod
    def resolve_executable(self, settings: Settings, mode_id: str,
                           app_dir: Path | None = None) -> str:
        """Return the absolute executable path for *mode_id* or raise."""

    @abc.abstractmethod
    def prepare(self, spec: RunSpec, settings: Settings,
                app_dir: Path | None = None) -> LaunchPlan:
        """Validate *spec* and build the command line."""

    def mode(self, mode_id: str) -> EngineMode | None:
        for mode in self.modes():
            if mode.id == mode_id:
                return mode
        return None

    def default_mode_id(self) -> str:
        modes = self.modes()
        return modes[0].id if modes else ""

    def list_devices(self, settings: Settings,
                     app_dir: Path | None = None) -> list[tuple[str, str]]:
        """Return selectable ``(device_id, label)`` pairs for engines using ``--device``."""
        return []

    def background_service_running(self, plan: LaunchPlan, settings: Settings,
                                   app_dir: Path | None = None) -> bool | None:
        """Report whether *plan* attaches to a shared background service.

        ``True`` means a service is already running (not owned by this run),
        ``False`` means the engine supports a service that is currently stopped
        (launching may start it, so the manager owns it), and ``None`` means the
        engine has no such service and stopping only terminates its process tree.
        """
        return None

    def background_service_address(self, settings: Settings,
                                   app_dir: Path | None = None) -> tuple[str, int] | None:
        """Return the ``(host, port)`` of an already running shared service.

        Adapters without a discoverable service return ``None``.  The result is
        only used when the service is running; callers still probe
        :meth:`background_service_running` to decide ownership.
        """
        return None

    def stop_background_service(self, plan: LaunchPlan, settings: Settings,
                                app_dir: Path | None = None) -> bool:
        """Best-effort stop of a background service started by *plan*.

        Return ``True`` once the service is no longer running.  Adapters must
        not raise; the manager treats any failure as a best-effort cleanup.
        """
        return False


_REGISTRY: dict[str, EngineAdapter] = {}


def register_engine(adapter: EngineAdapter) -> EngineAdapter:
    """Register (or replace) an adapter under its ``id``."""
    if not adapter.id:
        raise ValueError("Engine adapter must define a non-empty id")
    _REGISTRY[adapter.id] = adapter
    return adapter


def unregister_engine(engine_id: str) -> None:
    """Remove an adapter from the registry (mostly useful in tests)."""
    _REGISTRY.pop(engine_id, None)


def get_engine(engine_id: str) -> EngineAdapter:
    """Look up an adapter; raises :class:`InferenceError` when unknown."""
    adapter = _REGISTRY.get((engine_id or "").strip())
    if adapter is None:
        raise InferenceError(f"Unknown inference engine: {engine_id}")
    return adapter


def engine_adapters() -> tuple[EngineAdapter, ...]:
    """All registered adapters in registration order."""
    return tuple(_REGISTRY.values())


def engine_ids() -> tuple[str, ...]:
    return tuple(_REGISTRY)


def default_engine_id() -> str:
    """The preferred engine, falling back to the first registered one."""
    if DEFAULT_ENGINE_ID in _REGISTRY:
        return DEFAULT_ENGINE_ID
    return next(iter(_REGISTRY), DEFAULT_ENGINE_ID)


def _unused(_: object = None) -> None:  # pragma: no cover - keeps field import used
    pass
