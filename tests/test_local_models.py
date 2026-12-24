from __future__ import annotations

import json

from conftest import build_gguf

from hf_model_manager.core.local_models import (
    delete_local_model,
    downloaded_repo_ids,
    format_bytes,
    format_duration,
    format_speed,
    gguf_files_in_dir,
    model_from_dir,
    read_gguf_cached,
    scan_local_models,
)
from hf_model_manager.paths import STATE_FILENAME


def write_model(root, repo_id, sizes, *, completed_at="2026-01-01T00:00:00+00:00", payloads=None):
    path = root / repo_id
    path.mkdir(parents=True, exist_ok=True)
    payloads = payloads or {}
    files = []
    for name, size in sizes.items():
        data = payloads.get(name, b"x" * size)
        target = path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        files.append({"filename": name, "size": size})
    state = {
        "app": "hf-model-manager",
        "repo_id": repo_id,
        "revision": "main",
        "sha": "deadbeef",
        "completed_at": completed_at,
        "total_bytes": sum(sizes.values()),
        "files": files,
    }
    (path / STATE_FILENAME).write_text(json.dumps(state), encoding="utf-8")
    return path


def test_model_from_dir_valid(tmp_path):
    root = tmp_path
    gguf = build_gguf(
        kvs=[("general.architecture", "str", "llama"), ("general.file_type", "u32", 15)],
        tensors=[("w", [10, 10], 12)],
    )
    path = write_model(root, "org/name", {"model.gguf": len(gguf), "config.json": 20}, payloads={"model.gguf": gguf})
    model = model_from_dir(path)
    assert model is not None
    assert model.repo_id == "org/name"
    assert model.name == "name"
    assert model.author == "org"
    assert model.revision == "main"
    assert model.sha == "deadbeef"
    assert model.completed_at == "2026-01-01T00:00:00+00:00"
    assert model.total_bytes == len(gguf) + 20
    assert model.expected_bytes == len(gguf) + 20
    assert model.valid
    assert model.missing == [] and model.size_mismatch == []
    assert model.gguf_files == ["model.gguf"]
    by_name = {f.filename: f for f in model.files}
    assert by_name["config.json"].exists and by_name["config.json"].size == 20


def test_model_from_dir_detects_missing_and_mismatch(tmp_path):
    path = write_model(tmp_path, "org/broken", {"a.bin": 10, "b.bin": 20})
    (path / "a.bin").unlink()
    (path / "b.bin").write_bytes(b"y" * 5)
    model = model_from_dir(path)
    assert model is not None
    assert not model.valid
    assert model.missing == ["a.bin"]
    assert model.size_mismatch == ["b.bin"]
    by_name = {f.filename: f for f in model.files}
    assert not by_name["a.bin"].exists
    assert by_name["b.bin"].size == 5
    assert model.total_bytes == 5


def test_model_from_dir_invalid_state(tmp_path):
    d = tmp_path / "empty" / "model"
    d.mkdir(parents=True)
    assert model_from_dir(d) is None

    (d / STATE_FILENAME).write_text("not json", encoding="utf-8")
    assert model_from_dir(d) is None

    (d / STATE_FILENAME).write_text("[]", encoding="utf-8")
    assert model_from_dir(d) is None

    (d / STATE_FILENAME).write_text(json.dumps({"repo_id": ""}), encoding="utf-8")
    assert model_from_dir(d) is None


def test_scan_layouts_sorting_and_ignores(tmp_path):
    write_model(tmp_path, "org-a/older", {"a.bin": 1}, completed_at="2026-01-01T00:00:00+00:00")
    write_model(tmp_path, "org-b/newer", {"b.bin": 1}, completed_at="2026-03-01T00:00:00+00:00")
    write_model(tmp_path, "single", {"c.bin": 1}, completed_at="2026-02-01T00:00:00+00:00")
    # ignored: hidden dir, native HF cache, plain folders
    write_model(tmp_path / ".hidden", "org/hidden", {"d.bin": 1})
    write_model(tmp_path, "models--org--cached/snapshots/abc", {"e.bin": 1})
    (tmp_path / "org-a" / "plain-folder").mkdir(parents=True)

    models = scan_local_models(tmp_path)
    assert [m.repo_id for m in models] == ["org-b/newer", "single", "org-a/older"]
    ids = downloaded_repo_ids(tmp_path)
    assert ids == {"org-a/older", "org-b/newer", "single"}

    # broken models are not reported as downloaded
    (tmp_path / "single" / "c.bin").unlink()
    assert downloaded_repo_ids(tmp_path) == {"org-a/older", "org-b/newer"}

    assert scan_local_models(tmp_path / "does-not-exist") == []


def test_read_gguf_cached(tmp_path):
    valid = tmp_path / "good.gguf"
    valid.write_bytes(build_gguf(kvs=[("general.file_type", "u32", 15)]))
    info = read_gguf_cached(valid)
    assert info is not None and info.quantization == "Q4_K_M"
    # cached: a second call returns the same object
    assert read_gguf_cached(valid) is info

    bad = tmp_path / "bad.gguf"
    bad.write_bytes(b"not a gguf")
    assert read_gguf_cached(bad) is None

    assert read_gguf_cached(tmp_path / "missing.gguf") is None


def test_gguf_files_in_dir(tmp_path):
    (tmp_path / "a.GGUF").write_bytes(b"")
    (tmp_path / "b.txt").write_bytes(b"")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "c.gguf").write_bytes(b"")
    (tmp_path / "sub" / "deep").mkdir()
    (tmp_path / "sub" / "deep" / "d.gguf").write_bytes(b"")
    (tmp_path / ".hidden").mkdir()
    (tmp_path / ".hidden" / "e.gguf").write_bytes(b"")

    found = [p.name for p in gguf_files_in_dir(tmp_path, max_depth=2)]
    assert "a.GGUF" in found
    assert "c.gguf" in found
    assert "e.gguf" not in found
    assert "b.txt" not in found
    # depth 0 only looks at the top level
    assert [p.name for p in gguf_files_in_dir(tmp_path, max_depth=0)] == ["a.GGUF"]
    assert gguf_files_in_dir(tmp_path / "nope") == []


def test_delete_local_model_prunes_empty_author_dir(tmp_path):
    only = write_model(tmp_path, "solo/model", {"a.bin": 1})
    model = model_from_dir(only)
    delete_local_model(model)
    assert not only.exists()
    assert not (tmp_path / "solo").exists()

    one = write_model(tmp_path, "author/one", {"a.bin": 1})
    two = write_model(tmp_path, "author/two", {"b.bin": 1})
    delete_local_model(model_from_dir(one))
    assert not one.exists()
    assert (tmp_path / "author").is_dir()
    assert two.is_dir()


def test_formatters():
    assert format_bytes(None) == "—"
    assert format_bytes(-1) == "—"
    assert format_bytes(0) == "0 B"
    assert format_bytes(1023) == "1023 B"
    assert format_bytes(1024) == "1.00 KB"
    assert format_bytes(10 * 1024) == "10.0 KB"
    assert format_bytes(1536) == "1.50 KB"
    assert format_bytes(5 * 1024 * 1024) == "5.00 MB"
    assert format_speed(0) == "—"
    assert format_speed(None) == "—"
    assert format_speed(1536) == "1.50 KB/s"
    assert format_duration(None) == "—"
    assert format_duration(-3) == "—"
    assert format_duration(59) == "59s"
    assert format_duration(61) == "1m 01s"
    assert format_duration(3600) == "1h 00m"
    assert format_duration(90000) == "1d 1h"
