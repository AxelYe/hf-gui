"""Minimal, dependency-free GGUF header reader.

Only the header, metadata key/value pairs and tensor infos are parsed (that is
all that is needed to show quantization type and parameter count), so files of
any size can be inspected by reading the first few megabytes.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO

GGUF_MAGIC = b"GGUF"
SUPPORTED_VERSIONS = (2, 3)
DEFAULT_HEADER_BYTES = 8 * 1024 * 1024  # 8 MiB is plenty for metadata + tensor infos

# GGUF metadata value types
(GGUF_TYPE_UINT8, GGUF_TYPE_INT8, GGUF_TYPE_UINT16, GGUF_TYPE_INT16,
 GGUF_TYPE_UINT32, GGUF_TYPE_INT32, GGUF_TYPE_FLOAT32, GGUF_TYPE_BOOL,
 GGUF_TYPE_STRING, GGUF_TYPE_ARRAY, GGUF_TYPE_UINT64, GGUF_TYPE_INT64,
 GGUF_TYPE_FLOAT64) = range(13)

# llama.cpp `llama_ftype` -> friendly quantization name
LLAMA_FTYPE_NAMES: dict[int, str] = {
    0: "F32", 1: "F16", 2: "Q4_0", 3: "Q4_1", 4: "Q4_1_SOME_F16",
    7: "Q8_0", 8: "Q5_0", 9: "Q5_1", 10: "Q2_K", 11: "Q3_K_S",
    12: "Q3_K_M", 13: "Q3_K_L", 14: "Q4_K_S", 15: "Q4_K_M",
    16: "Q5_K_S", 17: "Q5_K_M", 18: "Q6_K", 19: "IQ2_XXS",
    20: "IQ2_XS", 21: "Q2_K_S", 22: "IQ3_XS", 23: "IQ3_XXS",
    24: "IQ1_S", 25: "IQ4_NL", 26: "IQ3_S", 27: "IQ3_M",
    28: "IQ2_S", 29: "IQ2_M", 30: "IQ4_XS", 31: "IQ1_M",
    32: "BF16", 36: "Q4_0_4_4", 37: "Q4_0_4_8", 38: "Q4_0_8_8",
    39: "TQ1_0", 40: "TQ2_0", 41: "MXFP4_MOE",
}

# ggml tensor types -> quantization names (used when general.file_type is missing)
GGML_TYPE_NAMES: dict[int, str] = {
    0: "F32", 1: "F16", 2: "Q4_0", 3: "Q4_1", 6: "Q5_0", 7: "Q5_1",
    8: "Q8_0", 9: "Q8_1", 10: "Q2_K", 11: "Q3_K", 12: "Q4_K",
    13: "Q5_K", 14: "Q6_K", 15: "Q8_K", 16: "IQ2_XXS", 17: "IQ2_XS",
    18: "IQ3_XXS", 19: "IQ1_S", 20: "IQ4_NL", 21: "IQ3_S",
    22: "IQ2_S", 23: "IQ4_XS", 24: "I8", 25: "I16", 26: "I32",
    27: "I64", 28: "F64", 29: "IQ1_M", 30: "BF16", 31: "TQ1_0",
    32: "TQ2_0", 34: "IQ4_NL_4_4", 35: "IQ4_NL_4_8", 36: "IQ4_NL_8_8",
    37: "MXFP4", 38: "MXFP4_MOE",
}

_SCALAR_FORMATS = {
    GGUF_TYPE_UINT8: "<B", GGUF_TYPE_INT8: "<b",
    GGUF_TYPE_UINT16: "<H", GGUF_TYPE_INT16: "<h",
    GGUF_TYPE_UINT32: "<I", GGUF_TYPE_INT32: "<i",
    GGUF_TYPE_FLOAT32: "<f", GGUF_TYPE_BOOL: "<?",
    GGUF_TYPE_UINT64: "<Q", GGUF_TYPE_INT64: "<q",
    GGUF_TYPE_FLOAT64: "<d",
}
_SCALAR_SIZES = {t: struct.calcsize(fmt) for t, fmt in _SCALAR_FORMATS.items()}


class GGUFError(Exception):
    """Raised when the data is not a readable GGUF file."""


class _Truncated(GGUFError):
    pass


class _Reader:
    def __init__(self, data: bytes | bytearray | memoryview):
        self.buf = memoryview(data)
        self.pos = 0

    def read(self, n: int) -> bytes:
        end = self.pos + n
        if n < 0 or end > len(self.buf):
            raise _Truncated("unexpected end of GGUF header")
        chunk = self.buf[self.pos:end].tobytes()
        self.pos = end
        return chunk

    def skip(self, n: int) -> None:
        end = self.pos + n
        if n < 0 or end > len(self.buf):
            raise _Truncated("unexpected end of GGUF header")
        self.pos = end

    def unpack(self, fmt: str):
        size = struct.calcsize(fmt)
        return struct.unpack(fmt, self.read(size))[0]

    def string(self) -> str:
        length = self.unpack("<Q")
        if length > len(self.buf) - self.pos:
            raise _Truncated("string runs past end of header")
        return self.read(length).decode("utf-8", errors="replace")


@dataclass
class GgufInfo:
    path: str = ""
    file_size: int = 0
    version: int = 0
    tensor_count: int = 0
    architecture: str = ""
    name: str = ""
    quantization: str = ""
    file_type: int | None = None
    parameter_count: int | None = None
    size_label: str = ""
    context_length: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    complete: bool = True

    @property
    def param_label(self) -> str:
        """Human readable parameter count, e.g. '7.62B' or 'Qwen2.5 7B' label."""
        if self.parameter_count:
            return format_param_count(self.parameter_count)
        return self.size_label or ""


def format_param_count(count: int) -> str:
    if count >= 1_000_000_000:
        text = f"{count / 1_000_000_000:.2f}".rstrip("0").rstrip(".")
        return f"{text}B"
    if count >= 1_000_000:
        text = f"{count / 1_000_000:.1f}".rstrip("0").rstrip(".")
        return f"{text}M"
    if count >= 1_000:
        text = f"{count / 1_000:.1f}".rstrip("0").rstrip(".")
        return f"{text}K"
    return str(count)


def _read_value(reader: _Reader, value_type: int, *, keep: bool = True) -> Any:
    if value_type in _SCALAR_FORMATS:
        return reader.unpack(_SCALAR_FORMATS[value_type])
    if value_type == GGUF_TYPE_STRING:
        return reader.string()
    if value_type == GGUF_TYPE_ARRAY:
        elem_type = reader.unpack("<I")
        count = reader.unpack("<Q")
        if elem_type == GGUF_TYPE_STRING:
            # Reading every string of huge tokenizer vocabularies is wasteful;
            # keep short arrays, skip the rest.
            if not keep or count > 64:
                for _ in range(count):
                    length = reader.unpack("<Q")
                    reader.skip(length)
                return None
            return [reader.string() for _ in range(count)]
        if elem_type not in _SCALAR_FORMATS:
            raise GGUFError(f"unsupported array element type {elem_type}")
        size = _SCALAR_SIZES[elem_type] * count
        if not keep or count > 64:
            reader.skip(size)
            return None
        fmt = _SCALAR_FORMATS[elem_type]
        return [struct.unpack(fmt, reader.read(_SCALAR_SIZES[elem_type]))[0] for _ in range(count)]
    raise GGUFError(f"unsupported metadata value type {value_type}")


def _short_key(key: str) -> bool:
    """Metadata that is useful to show in the UI (skips tokenizer tables)."""
    if key.startswith("tokenizer."):
        return False
    lowered = key.lower()
    if any(part in lowered for part in (".tokens", ".token_types", ".merges", ".scores", ".token_ids")):
        return False
    return True


def parse_gguf_bytes(data: bytes | bytearray | memoryview, *, file_size: int = 0, path: str = "") -> GgufInfo:
    """Parse a GGUF header from the leading bytes of a file.

    Raises GGUFError when the data is not a GGUF file at all.  If the buffer is
    truncated, the information parsed so far is returned with `complete=False`.
    """
    reader = _Reader(data)
    try:
        magic = reader.read(4)
    except _Truncated as exc:
        raise GGUFError("not a GGUF file") from exc
    if magic != GGUF_MAGIC:
        raise GGUFError("not a GGUF file")
    info = GgufInfo(path=path, file_size=file_size)
    metadata: dict[str, Any] = {}
    tensor_param_count = 0
    type_weights: dict[int, int] = {}
    try:
        info.version = reader.unpack("<I")
        if info.version not in SUPPORTED_VERSIONS:
            raise GGUFError(f"unsupported GGUF version {info.version}")
        info.tensor_count = reader.unpack("<Q")
        kv_count = reader.unpack("<Q")
        for _ in range(kv_count):
            key = reader.string()
            value_type = reader.unpack("<I")
            value = _read_value(reader, value_type, keep=_short_key(key))
            if value is not None:
                metadata[key] = value
        if info.tensor_count > 0:
            for _ in range(info.tensor_count):
                reader.string()  # tensor name
                n_dims = reader.unpack("<I")
                if n_dims > 8:
                    raise GGUFError(f"implausible tensor rank {n_dims}")
                dims = [reader.unpack("<Q") for _ in range(n_dims)]
                ggml_type = reader.unpack("<I")
                reader.unpack("<Q")  # offset
                elements = 1
                for d in dims:
                    elements *= int(d)
                tensor_param_count += elements
                type_weights[ggml_type] = type_weights.get(ggml_type, 0) + elements
    except _Truncated:
        info.complete = False
    except (GGUFError, struct.error) as exc:
        if not metadata:
            raise GGUFError(str(exc)) from exc
        info.complete = False
    info.metadata = metadata
    info.architecture = str(metadata.get("general.architecture") or "")
    info.name = str(metadata.get("general.name") or metadata.get("general.basename") or "")
    info.size_label = str(metadata.get("general.size_label") or "")
    file_type = metadata.get("general.file_type")
    if isinstance(file_type, int):
        info.file_type = file_type
        info.quantization = LLAMA_FTYPE_NAMES.get(file_type, f"TYPE_{file_type}")
    if not info.quantization and type_weights:
        # Weighted by parameter count so the dominant weight format wins.
        dominant = max(type_weights.items(), key=lambda kv: kv[1])[0]
        info.quantization = GGML_TYPE_NAMES.get(dominant, f"GGML_{dominant}")
    param_count = metadata.get("general.parameter_count")
    if isinstance(param_count, int) and param_count > 0:
        info.parameter_count = param_count
    elif tensor_param_count > 0:
        info.parameter_count = tensor_param_count
    arch = info.architecture
    ctx = metadata.get(f"{arch}.context_length") if arch else None
    if isinstance(ctx, int):
        info.context_length = ctx
    return info


def parse_gguf_file(path: str | Path, max_bytes: int = DEFAULT_HEADER_BYTES) -> GgufInfo:
    """Read and parse the header of a local GGUF file."""
    p = Path(path)
    size = p.stat().st_size
    with p.open("rb") as fh:
        data = fh.read(max_bytes)
    return parse_gguf_bytes(data, file_size=size, path=str(p))


def parse_gguf_stream(stream: BinaryIO, max_bytes: int = DEFAULT_HEADER_BYTES) -> GgufInfo:
    data = stream.read(max_bytes)
    try:
        size = stream.seek(0, 2)
    except Exception:
        size = len(data)
    return parse_gguf_bytes(data, file_size=size)
