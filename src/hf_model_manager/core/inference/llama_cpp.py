"""llama.cpp adapter: llama serve (HTTP server) and llama-tts (speech CLI)."""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import time
from pathlib import Path
from urllib.parse import urlsplit

from ... import paths as app_paths
from ...config import Settings
from .base import (
    EngineAdapter, EngineMode, InferenceError, LaunchPlan, RunSpec, expand_path,
    register_engine,
)


def _executable_names(base: str) -> tuple[str, ...]:
    if os.name == "nt":
        return (base + ".exe", base)
    return (base,)


_QUANT_TOKEN_RE = re.compile(
    r"(?i)(?:^|[-_.])(?:iq\d+(?:_[a-z0-9]+)*|q\d+(?:_[a-z0-9]+)*|"
    r"f16|f32|bf16|fp16|fp32)(?=$|[-_.])"
)
_MMPROJ_IGNORED_TOKENS = frozenset({"mmproj", "gguf", "model", "projector"})


def is_mmproj_file(path_or_name: str | Path) -> bool:
    """True for GGUF projector files (``*mmproj*.gguf``, case-insensitive)."""
    name = Path(str(path_or_name)).name.lower()
    return name.endswith(".gguf") and "mmproj" in name


def _name_tokens(stem: str) -> set[str]:
    cleaned = _QUANT_TOKEN_RE.sub("-", stem).lower()
    tokens = re.findall(r"[a-z0-9]+(?:\.[0-9]+)?", cleaned)
    return {token for token in tokens if token not in _MMPROJ_IGNORED_TOKENS}


def _mmproj_score(model_stem: str, candidate_stem: str) -> int:
    shared = _name_tokens(model_stem) & _name_tokens(candidate_stem)
    return sum(len(token) for token in shared)


def find_mmproj_candidates(model_path: str | Path) -> list[Path]:
    """List mmproj GGUF files beside *model_path*, best match first.

    All ``*mmproj*.gguf`` files in the model's folder are eligible.  Candidates
    sharing more name tokens with the selected model (ignoring quantization
    tags such as ``Q4_K_M`` / ``F16``) are ranked first; remaining ties are
    resolved by case-insensitive filename.
    """
    model = Path(model_path)
    folder = model.parent
    if not folder.is_dir():
        return []
    model_name = model.name.casefold()
    try:
        entries = list(folder.iterdir())
    except OSError:
        return []
    candidates = [
        entry for entry in entries
        if entry.is_file() and is_mmproj_file(entry) and entry.name.casefold() != model_name
    ]
    candidates.sort(key=lambda p: (-_mmproj_score(model.stem, p.stem), p.name.casefold()))
    return candidates


def match_mmproj(model_path: str | Path) -> Path | None:
    """Return the automatically matched mmproj file for *model_path*, if any."""
    candidates = find_mmproj_candidates(model_path)
    return candidates[0] if candidates else None


def split_tts_prompts(text: str) -> list[str]:
    """Split a multi-line TTS prompt into ordered synthesis tasks.

    Leading/trailing whitespace is trimmed, CRLF/CR line endings are normalized,
    consecutive newlines collapse to one, and blank lines are dropped.  The
    original text is synthesized as a single task when the split option is off;
    this helper only prepares the split tasks.
    """
    normalized = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return []
    collapsed = re.sub(r"\n+", "\n", normalized)
    return [line.strip() for line in collapsed.split("\n") if line.strip()]


def numbered_output_path(output_path: str, index: int) -> str:
    """Insert a 1-based sequence number before the output file extension."""
    raw = (output_path or "").strip()
    if not raw:
        raise InferenceError("Output audio path is required for llama-tts")
    path = Path(raw)
    if path.suffix:
        name = f"{path.stem}_{index}{path.suffix}"
    else:
        name = f"{path.name}_{index}"
    return str(path.with_name(name))


def split_extra_args(text: str) -> list[str]:
    """Split the free-form extra-arguments field into argv tokens."""
    text = (text or "").strip()
    if not text:
        return []
    try:
        if os.name == "nt":
            # posix=False keeps backslashes in Windows paths intact; strip quotes.
            tokens = shlex.split(text, posix=False)
            return [
                token[1:-1] if len(token) >= 2 and token[0] == token[-1] and token[0] in ("'", '"') else token
                for token in tokens
            ]
        return shlex.split(text, posix=True)
    except ValueError as exc:
        raise InferenceError(f"Invalid extra arguments: {exc}") from exc


_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_DEVICE_LINE_RE = re.compile(r"^([A-Za-z][A-Za-z0-9_.+-]*)\s*:\s*(.+?)\s*$")
_SERVICE_PID_RE = re.compile(r"service is running \(pid (\d+)\)", re.IGNORECASE)
_SERVICE_ADDRESS_RE = re.compile(r"^\s*address:\s*(\S+)\s*$", re.MULTILINE | re.IGNORECASE)
_SERVICE_SOCKET_RE = re.compile(r"^\s*socket:\s*(.+?)\s*$", re.MULTILINE | re.IGNORECASE)
_SERVICE_STATUS_TIMEOUT = 5.0
_SERVICE_STOP_TIMEOUT = 10.0


def parse_service_status(output: str) -> bool | None:
    """Parse ``llama service status`` output: True/False, or None if unsupported."""
    text = (output or "").lower()
    if "service is not running" in text:
        return False
    if "service is running" in text:
        return True
    return None


def parse_service_pid(output: str) -> int | None:
    """Extract the service PID from ``llama service status`` output."""
    match = _SERVICE_PID_RE.search(output or "")
    if match is None:
        return None
    try:
        return int(match.group(1))
    except ValueError:
        return None


def parse_service_address(output: str) -> tuple[str, int] | None:
    """Extract the listening ``(host, port)`` from ``llama service status``."""
    if parse_service_status(output) is not True:
        return None
    match = _SERVICE_ADDRESS_RE.search(output or "")
    if match is None:
        return None
    try:
        parsed = urlsplit(match.group(1))
        host = parsed.hostname
        port = parsed.port
    except ValueError:
        return None
    if not host:
        return None
    if port is None:
        port = 443 if parsed.scheme.casefold() == "https" else 80
    if not 1 <= port <= 65535:
        return None
    return host, port


def parse_service_socket(output: str) -> str | None:
    """Extract the service socket path from ``llama service status``."""
    if parse_service_status(output) is not True:
        return None
    match = _SERVICE_SOCKET_RE.search(output or "")
    return match.group(1).strip() if match is not None else None


def _service_locked_host(output: str) -> str | None:
    """Read the host the running service was started with from its lock file.

    ``llama service status`` prints the display address, where llama.cpp may
    rewrite a loopback ``127.0.0.1``/``::1`` bind to ``localhost``.  The lock
    file beside the reported socket keeps the original service arguments, so
    reuse the real ``--host`` value instead of the display alias.
    """
    sock = parse_service_socket(output)
    if not sock:
        return None
    lock_path = Path(sock).parent / "service.json"
    try:
        if lock_path.stat().st_size > 1024 * 1024:
            return None
        data = json.loads(lock_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    status_pid = parse_service_pid(output)
    lock_pid = data.get("pid")
    if status_pid is not None and lock_pid is not None and lock_pid != status_pid:
        return None
    args = data.get("args")
    if not isinstance(args, list):
        return None
    host = ""
    for index, arg in enumerate(args):
        if not isinstance(arg, str):
            continue
        if arg == "--host" and index + 1 < len(args) and isinstance(args[index + 1], str):
            host = args[index + 1].strip()
        elif arg.startswith("--host="):
            host = arg.split("=", 1)[1].strip()
    return host or None


def parse_devices(output: str) -> list[tuple[str, str]]:
    """Parse ``llama-cli --list-devices`` text into ``(device_id, label)`` pairs."""
    text = (output or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [_ANSI_ESCAPE_RE.sub("", line).strip() for line in text.split("\n")]
    devices: list[tuple[str, str]] = []
    seen: set[str] = set()
    in_list = False
    for line in lines:
        if "available devices" in line.casefold():
            in_list = True
            continue
        if not in_list or not line:
            continue
        match = _DEVICE_LINE_RE.match(line)
        if match is None:
            continue
        ident, description = match.group(1), match.group(2)
        # Device identifiers in llama.cpp are upper-case backend names plus an
        # optional index (CUDA0, CPU, Metal, Vulkan0...); this filters out log
        # lines that happen to contain a colon.
        if not any(ch.isupper() for ch in ident) or ident in seen:
            continue
        seen.add(ident)
        devices.append((ident, f"{ident}: {description}"))
    return devices


def _as_int(value, label: str, minimum: int, maximum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise InferenceError(f"{label} must be an integer") from exc
    if number < minimum or number > maximum:
        raise InferenceError(f"{label} must be between {minimum} and {maximum}")
    return number


class LlamaCppAdapter(EngineAdapter):
    """Adapter for llama.cpp binaries."""

    id = "llama.cpp"
    name = "llama.cpp"
    supports_device = True

    def modes(self) -> tuple[EngineMode, ...]:
        return (
            EngineMode(
                "server", "llama serve", "engine.mode.server", "server",
                executable_name="llama", executable_label_key="engine.executable.llama",
            ),
            EngineMode("tts", "llama-tts", "engine.mode.tts", "tts"),
        )

    # ------------------------------------------------------------ executable
    def resolve_executable(self, settings: Settings, mode_id: str,
                           app_dir: Path | None = None) -> str:
        mode = self.mode(mode_id)
        if mode is None:
            raise InferenceError(f"Unsupported llama.cpp mode: {mode_id}")
        configured = (settings.engine_paths or {}).get(self.id, {}) or {}
        raw = str(configured.get(mode.executable_key) or configured.get(mode.id) or "").strip()
        names = _executable_names(mode.executable_name)
        if raw:
            path = expand_path(raw)
            if path.is_dir():
                for name in names:
                    candidate = path / name
                    if candidate.is_file():
                        return str(candidate.resolve())
                raise InferenceError(f"{mode.executable_name} executable not found in folder: {path}")
            if path.is_file():
                return str(path.resolve())
            found = shutil.which(raw)
            if found:
                return str(Path(found).resolve())
            raise InferenceError(f"Engine executable not found: {raw}")
        base_dir = Path(app_dir) if app_dir is not None else app_paths.app_dir()
        for name in names:
            candidate = base_dir / name
            if candidate.is_file():
                return str(candidate.resolve())
        for name in names:
            found = shutil.which(name)
            if found:
                return str(Path(found).resolve())
        raise InferenceError(
            f"{mode.executable_name} not found. Set its path in Settings > Inference Engine, "
            "or place it next to the program / on PATH."
        )

    def _cli_executable(self, settings: Settings, app_dir: Path | None = None) -> str:
        llama = Path(self.resolve_executable(settings, "server", app_dir))
        for name in _executable_names("llama-cli"):
            candidate = llama.parent / name
            if candidate.is_file():
                return str(candidate.resolve())
        raise InferenceError(f"llama-cli executable not found next to llama: {llama.parent}")

    def list_devices(self, settings: Settings,
                     app_dir: Path | None = None) -> list[tuple[str, str]]:
        """Run ``llama-cli --list-devices`` beside the configured llama binary."""
        cli = self._cli_executable(settings, app_dir)
        kwargs: dict = dict(
            cwd=str(Path(cli).parent), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", timeout=8.0,
        )
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            completed = subprocess.run([cli, "--list-devices"], **kwargs)
        except subprocess.TimeoutExpired as exc:
            raise InferenceError("Timed out listing llama.cpp devices") from exc
        except OSError as exc:
            raise InferenceError(f"Failed to run llama-cli: {exc}") from exc
        output = completed.stdout or ""
        if completed.returncode != 0:
            detail = next((line.strip() for line in reversed(output.splitlines()) if line.strip()), "")
            suffix = f": {detail}" if detail else ""
            raise InferenceError(f"llama-cli --list-devices failed (exit {completed.returncode}){suffix}")
        return parse_devices(output)

    # ------------------------------------------------------- background service
    @staticmethod
    def _invoke_service(exe: str, cwd: str, *args: str, timeout: float):
        kwargs: dict = dict(
            cwd=cwd or str(Path(exe).parent), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            encoding="utf-8", errors="replace", timeout=timeout,
        )
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        return subprocess.run([exe, "service", *args], **kwargs)

    @staticmethod
    def _service_command(plan: LaunchPlan, *args: str, timeout: float):
        return LlamaCppAdapter._invoke_service(
            plan.argv[0], plan.cwd or str(Path(plan.argv[0]).parent), *args, timeout=timeout,
        )

    def background_service_address(self, settings: Settings,
                                   app_dir: Path | None = None) -> tuple[str, int] | None:
        """Read the running llama service's address from ``service status``."""
        try:
            exe = self.resolve_executable(settings, "server", app_dir)
            completed = self._invoke_service(
                exe, str(Path(exe).parent), "status", timeout=_SERVICE_STATUS_TIMEOUT,
            )
        except (InferenceError, OSError, subprocess.SubprocessError):
            return None
        output = completed.stdout or ""
        address = parse_service_address(output)
        if address is None:
            return None
        host, port = address
        return _service_locked_host(output) or host, port

    def background_service_running(self, plan: LaunchPlan, settings: Settings,
                                   app_dir: Path | None = None) -> bool | None:
        """Probe llama's shared service; older builds lack the ``service`` command.

        Only server runs are probed: ``llama serve -m`` may start and attach to
        a background router, while ``llama-tts`` never uses a service.
        """
        if plan.port is None:
            return None
        try:
            completed = self._service_command(plan, "status", timeout=_SERVICE_STATUS_TIMEOUT)
        except (OSError, subprocess.SubprocessError):
            return None
        return parse_service_status(completed.stdout or "")

    def stop_background_service(self, plan: LaunchPlan, settings: Settings,
                                app_dir: Path | None = None) -> bool:
        """Stop llama's background router with ``llama service stop``.

        Falls back to terminating the PID reported by ``service status`` when
        the stop request times out or leaves the service running.
        """
        try:
            completed = self._service_command(plan, "stop", timeout=_SERVICE_STOP_TIMEOUT)
            output = completed.stdout or ""
            if parse_service_status(output) is False:
                return True
        except (OSError, subprocess.SubprocessError):
            pass
        try:
            status = self._service_command(plan, "status", timeout=_SERVICE_STATUS_TIMEOUT)
        except (OSError, subprocess.SubprocessError):
            return False
        if parse_service_status(status.stdout or "") is False:
            return True
        pid = parse_service_pid(status.stdout or "")
        if pid is None:
            return False
        self._kill_service_pid(pid)
        deadline = time.time() + 2.0
        while time.time() < deadline:
            try:
                check = self._service_command(plan, "status", timeout=_SERVICE_STATUS_TIMEOUT)
            except (OSError, subprocess.SubprocessError):
                return False
            if parse_service_status(check.stdout or "") is not True:
                return True
            time.sleep(0.1)
        return False

    @staticmethod
    def _kill_service_pid(pid: int) -> None:
        if pid <= 0:
            return
        try:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(pid), "/T", "/F"],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, timeout=5.0,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            else:
                os.kill(pid, signal.SIGTERM)
                time.sleep(0.5)
                os.kill(pid, signal.SIGKILL)
        except (OSError, subprocess.SubprocessError):
            pass

    # ---------------------------------------------------------------- launch
    def prepare(self, spec: RunSpec, settings: Settings,
                app_dir: Path | None = None) -> LaunchPlan:
        mode = self.mode(spec.mode)
        if mode is None:
            raise InferenceError(f"Unsupported llama.cpp mode: {spec.mode}")
        model = expand_path(spec.model_path)
        if not model.is_file():
            raise InferenceError(f"Model file not found: {model}")
        model = model.resolve()
        mmproj_args: list[str] = []
        mmproj_raw = (spec.mmproj_path or "").strip()
        if mmproj_raw:
            mmproj_path = expand_path(mmproj_raw, base=model.parent)
            if not mmproj_path.is_file():
                raise InferenceError(f"mmproj file not found: {mmproj_path}")
            mmproj_args = ["--mmproj", str(mmproj_path.resolve())]
        executable = self.resolve_executable(settings, spec.mode, app_dir)
        ngl = _as_int(spec.ngl, "GPU layers", 0, 100_000)
        threads = _as_int(spec.threads, "Threads", 0, 100_000)
        device = (spec.device or "").strip()
        if device and (device.startswith("-") or any(ch.isspace() for ch in device)):
            raise InferenceError(f"Invalid device: {device}")
        if device.casefold() == "none":
            # --device none disables GPU backends; never offload layers then.
            ngl = 0
        device_args = ["--device", device] if device else []
        extra = split_extra_args(spec.extra_args)
        cwd = str(Path(executable).parent)

        if spec.mode == "server":
            host = (spec.host or "").strip() or "127.0.0.1"
            if any(ch.isspace() for ch in host):
                raise InferenceError(f"Invalid host: {host}")
            port = _as_int(spec.port, "Port", 1, 65535)
            ctx_size = _as_int(spec.ctx_size, "Context size", 1, 10_000_000)
            argv = [
                executable, "serve", "-m", str(model), *mmproj_args, *device_args,
                "--host", host, "--port", str(port),
                "-c", str(ctx_size), "-ngl", str(ngl),
            ]
            if threads > 0:
                argv += ["-t", str(threads)]
            argv += extra
            return LaunchPlan(
                argv=tuple(argv), cwd=cwd, host=host, port=port,
            )

        # ---- tts: single-shot audio generation --------------------------
        prompt = (spec.prompt or "").strip()
        if not prompt:
            raise InferenceError("Text to synthesize is required for llama-tts")
        output_raw = (spec.output_path or "").strip()
        if not output_raw:
            raise InferenceError("Output audio path is required for llama-tts")
        output = expand_path(output_raw, base=model.parent)
        if output.exists() and output.is_dir():
            raise InferenceError(f"Output path is a directory: {output}")
        try:
            output.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise InferenceError(f"Cannot create output folder: {exc}") from exc
        output = output.resolve()
        speaker = ""
        if (spec.speaker_file or "").strip():
            speaker_path = expand_path(spec.speaker_file, base=model.parent)
            if not speaker_path.is_file():
                raise InferenceError(f"Speaker reference file not found: {speaker_path}")
            speaker = str(speaker_path.resolve())
        argv = [executable, "-m", str(model), *mmproj_args, *device_args, "-p", prompt, "--output", str(output),
                "-ngl", str(ngl)]
        if threads > 0:
            argv += ["-t", str(threads)]
        if speaker:
            argv += ["--tts-speaker-file", speaker]
        argv += extra
        return LaunchPlan(
            argv=tuple(argv), cwd=cwd, output_path=str(output),
        )


register_engine(LlamaCppAdapter())
