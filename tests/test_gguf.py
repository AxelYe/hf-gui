from __future__ import annotations

import struct

import pytest
from conftest import build_gguf

from hf_model_manager.core.gguf import (
    GGUFError,
    LLAMA_FTYPE_NAMES,
    format_param_count,
    parse_gguf_bytes,
    parse_gguf_file,
    parse_gguf_stream,
)


def full_header():
    return build_gguf(
        kvs=[
            ("general.architecture", "str", "llama"),
            ("general.name", "str", "Test Model 7B"),
            ("general.file_type", "u32", 15),
            ("general.parameter_count", "u64", 7_615_616_512),
            ("general.size_label", "str", "7B"),
            ("llama.context_length", "u32", 131072),
            ("tokenizer.ggml.model", "str", "gpt2"),
            ("tokenizer.ggml.tokens", "arr", ("str", ["a", "b", "c"])),
            ("some.flag", "bool", True),
            ("some.ratio", "f32", 0.5),
            ("some.weights", "arr", ("f32", [1.0, 2.0])),
        ],
        tensors=[
            ("token_embd.weight", [4096, 32], 12),
            ("blk.0.attn_q.weight", [4096, 1024], 12),
        ],
    )


def test_parse_full_header():
    info = parse_gguf_bytes(full_header(), file_size=4_000_000_000, path="x.gguf")
    assert info.complete
    assert info.version == 3
    assert info.tensor_count == 2
    assert info.architecture == "llama"
    assert info.name == "Test Model 7B"
    assert info.quantization == "Q4_K_M" == LLAMA_FTYPE_NAMES[15]
    assert info.file_type == 15
    assert info.parameter_count == 7_615_616_512
    assert info.param_label == "7.62B"
    assert info.context_length == 131072
    assert info.size_label == "7B"
    assert info.file_size == 4_000_000_000
    assert info.path == "x.gguf"
    assert info.metadata["some.flag"] is True
    assert info.metadata["some.ratio"] == pytest.approx(0.5)
    assert info.metadata["some.weights"] == [1.0, 2.0]
    # tokenizer tables are not kept in metadata
    assert "tokenizer.ggml.tokens" not in info.metadata
    # small scalar tokenizer keys survive, large vocabulary arrays do not
    assert info.metadata["tokenizer.ggml.model"] == "gpt2"


def test_quantization_and_params_from_tensors():
    data = build_gguf(
        kvs=[("general.architecture", "str", "qwen2")],
        tensors=[
            ("big", [1000, 100], 12),   # 100_000 elements Q4_K
            ("small", [1000, 10], 1),   # 10_000 elements F16
        ],
    )
    info = parse_gguf_bytes(data)
    assert info.quantization == "Q4_K"
    assert info.parameter_count == 110_000
    assert info.param_label == "110K"
    assert info.complete


def test_size_label_fallback_for_param_label():
    data = build_gguf(
        kvs=[
            ("general.architecture", "str", "llama"),
            ("general.size_label", "str", "630M"),
            ("general.file_type", "u32", 999),
        ]
    )
    info = parse_gguf_bytes(data)
    assert info.quantization == "TYPE_999"
    assert info.parameter_count is None
    assert info.param_label == "630M"


def test_truncated_header_keeps_partial_metadata():
    data = full_header()
    info = parse_gguf_bytes(data[: len(data) // 2])
    assert info.complete is False
    assert info.version == 3
    # whatever was parsed before the cut is preserved
    assert info.architecture == "llama"


def test_tiny_truncated_header_does_not_crash():
    info = parse_gguf_bytes(b"GGUF" + b"\x03\x00")
    assert info.complete is False
    assert info.metadata == {}
    assert info.quantization == ""


def test_invalid_inputs_raise():
    with pytest.raises(GGUFError):
        parse_gguf_bytes(b"")
    with pytest.raises(GGUFError):
        parse_gguf_bytes(b"NOPE" + b"\x00" * 32)
    with pytest.raises(GGUFError):
        parse_gguf_bytes(build_gguf(version=1))
    with pytest.raises(GGUFError):
        parse_gguf_bytes(build_gguf(version=99))
    # unsupported metadata value type before any metadata was parsed
    broken = b"GGUF" + struct.pack("<IQQ", 3, 0, 1) + struct.pack("<Q", 1) + b"k" + struct.pack("<I", 99)
    with pytest.raises(GGUFError):
        parse_gguf_bytes(broken)


@pytest.mark.parametrize(
    ("count", "label"),
    [
        (0, "0"),
        (42, "42"),
        (999, "999"),
        (1_500, "1.5K"),
        (1_000_000, "1M"),
        (2_500_000, "2.5M"),
        (7_615_616_512, "7.62B"),
        (70_000_000_000, "70B"),
        (1_000_000_000, "1B"),
    ],
)
def test_format_param_count(count, label):
    assert format_param_count(count) == label


def test_parse_file_and_stream(tmp_path):
    data = full_header()
    path = tmp_path / "model.gguf"
    path.write_bytes(data + b"\x00" * 128)

    info = parse_gguf_file(path)
    assert info.complete
    assert info.file_size == len(data) + 128
    assert info.path == str(path)
    assert info.quantization == "Q4_K_M"

    truncated = parse_gguf_file(path, max_bytes=16)
    assert truncated.complete is False

    with path.open("rb") as fh:
        streamed = parse_gguf_stream(fh)
    assert streamed.complete
    assert streamed.file_size == len(data) + 128
    assert streamed.name == "Test Model 7B"
