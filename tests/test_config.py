from __future__ import annotations

import json
from pathlib import Path

import pytest
from huggingface_hub import constants as hf_constants

from hf_model_manager.config import (
    CLOSE_ACTION_EXIT,
    CLOSE_ACTIONS,
    CONCURRENCY_MAX,
    DEFAULT_CLOSE_ACTION,
    DEFAULT_ENDPOINT,
    DEFAULT_THEME,
    MIRROR_ENDPOINT,
    OFFICIAL_ENDPOINT,
    Settings,
    SettingsStore,
    THEMES,
    build_proxy,
    normalize_endpoint,
    normalize_proxy,
    normalize_token,
    split_proxy,
)


def test_defaults_match_spec():
    s = Settings()
    assert s.endpoint == MIRROR_ENDPOINT == DEFAULT_ENDPOINT == "https://hf-mirror.com"
    assert s.max_concurrent == 1
    assert s.speed_limit_kbps == 0
    assert s.proxy == ""
    assert s.hf_token == ""
    assert s.effective_token == ""
    assert s.language == "zh_CN"
    assert s.theme == DEFAULT_THEME == "dark"
    assert s.close_action == DEFAULT_CLOSE_ACTION == "tray"
    assert CLOSE_ACTIONS == ("tray", "exit")
    assert s.uses_default_download_dir
    assert s.effective_download_dir == Path(hf_constants.HF_HUB_CACHE)


def test_empty_endpoint_falls_back_to_official():
    assert normalize_endpoint("") == OFFICIAL_ENDPOINT
    assert normalize_endpoint("   ") == OFFICIAL_ENDPOINT
    assert Settings(endpoint="").effective_endpoint == OFFICIAL_ENDPOINT
    assert Settings(endpoint="ftp://example.com").effective_endpoint == OFFICIAL_ENDPOINT


def test_normalize_endpoint():
    assert normalize_endpoint("hf-mirror.com/") == "https://hf-mirror.com"
    assert normalize_endpoint("http://localhost:8000/") == "http://localhost:8000"
    with pytest.raises(ValueError):
        normalize_endpoint("ftp://example.com")


def test_normalize_proxy():
    assert normalize_proxy("") == ""
    assert normalize_proxy("  ") == ""
    assert normalize_proxy("127.0.0.1:7890") == "http://127.0.0.1:7890"
    assert normalize_proxy("http://user:pass@proxy.local:8080") == "http://user:pass@proxy.local:8080"
    assert normalize_proxy("https://proxy.local:443") == "https://proxy.local:443"
    assert normalize_proxy("socks5://127.0.0.1:1080") == "socks5://127.0.0.1:1080"
    assert normalize_proxy("socks5h://user:pass@127.0.0.1:1080") == "socks5h://user:pass@127.0.0.1:1080"
    assert normalize_proxy("socks4://127.0.0.1:1080") == "socks4://127.0.0.1:1080"
    assert normalize_proxy("socks4a://127.0.0.1:1080") == "socks4a://127.0.0.1:1080"
    assert normalize_proxy("SOCKS5://127.0.0.1:1080") == "socks5://127.0.0.1:1080"
    with pytest.raises(ValueError):
        normalize_proxy("ftp://127.0.0.1:21")
    with pytest.raises(ValueError):
        normalize_proxy("http://host:99999")
    with pytest.raises(ValueError):
        normalize_proxy("http://")


def test_normalize_token():
    assert normalize_token("") == ""
    assert normalize_token("  hf_abc  ") == "hf_abc"
    assert normalize_token("Bearer hf_abc") == "hf_abc"
    assert normalize_token("bearer   hf_abc") == "hf_abc"
    assert Settings(hf_token=" Bearer hf_x ").effective_token == "hf_x"


def test_split_and_build_proxy_roundtrip():
    assert split_proxy("") == ("http", "", "")
    assert split_proxy("not a proxy") == ("http", "", "")
    assert split_proxy("http://127.0.0.1:7890") == ("http", "127.0.0.1", "7890")
    assert split_proxy("socks5h://user:pass@proxy.local:1080") == ("socks5h", "user:pass@proxy.local", "1080")
    assert split_proxy("socks5://[::1]:1080") == ("socks5", "[::1]", "1080")

    assert build_proxy("http", "", "") == ""
    assert build_proxy("HTTP", " 127.0.0.1 ", " 7890 ") == "http://127.0.0.1:7890"
    assert build_proxy("socks5", "::1", "1080") == "socks5://[::1]:1080"
    assert build_proxy("socks5h", "user:pass@proxy.local", "1080") == "socks5h://user:pass@proxy.local:1080"
    for scheme, host, port in (("http", "", "7890"), ("http", "127.0.0.1", ""),
                               ("http", "127.0.0.1", "70000"), ("ftp", "127.0.0.1", "21"),
                               ("http", "127.0.0.1", "abc")):
        with pytest.raises(ValueError):
            build_proxy(scheme, host, port)

    for value in ("http://127.0.0.1:7890", "socks5://[::1]:1080", "socks4a://u:p@host:1080"):
        scheme, host, port = split_proxy(value)
        assert build_proxy(scheme, host, port) == value


def test_effective_values_are_tolerant():
    s = Settings(proxy="ftp://bad", endpoint="ftp://bad")
    assert s.effective_proxy == ""
    assert s.effective_endpoint == OFFICIAL_ENDPOINT


def test_download_dir_expands_vars_and_user(tmp_path, monkeypatch):
    monkeypatch.setenv("HFG_TEST_DIR", str(tmp_path))
    assert Settings(download_dir="$HFG_TEST_DIR/models").effective_download_dir == tmp_path / "models"
    assert Settings(download_dir="~/hf-models").effective_download_dir.name == "hf-models"
    assert not Settings(download_dir=str(tmp_path)).uses_default_download_dir


def test_sanitized_clamps_and_filters():
    s = Settings(
        endpoint=" https://example.com ",
        download_dir="  ",
        max_concurrent=99,
        speed_limit_kbps=-5,
        proxy=" 127.0.0.1:7890 ",
        hf_token=" Bearer hf_x ",
        language="fr_FR",
        theme="neon",
        close_action="invalid",
    ).sanitized()
    assert s.endpoint == "https://example.com"
    assert s.download_dir == ""
    assert s.max_concurrent == CONCURRENCY_MAX
    assert s.speed_limit_kbps == 0
    assert s.proxy == "127.0.0.1:7890"
    assert s.hf_token == "hf_x"
    assert s.language == "zh_CN"
    assert s.theme == DEFAULT_THEME
    assert s.close_action == DEFAULT_CLOSE_ACTION
    assert Settings(close_action=CLOSE_ACTION_EXIT).sanitized().close_action == CLOSE_ACTION_EXIT
    assert THEMES == ("dark", "light")
    assert Settings(theme="light").sanitized().theme == "light"
    assert Settings(max_concurrent=0, speed_limit_kbps="abc").sanitized().max_concurrent == 1
    assert Settings(max_concurrent="4", speed_limit_kbps="512").sanitized().speed_limit_kbps == 512


def test_store_roundtrip_and_atomic_write(tmp_path):
    path = tmp_path / "sub" / "settings.json"
    store = SettingsStore(path)
    assert store.path == path
    assert store.get().endpoint == MIRROR_ENDPOINT
    saved = store.save(
        Settings(
            endpoint=OFFICIAL_ENDPOINT,
            download_dir=str(tmp_path / "models"),
            max_concurrent=3,
            speed_limit_kbps=2048,
            proxy="http://127.0.0.1:7890",
            hf_token="hf_roundtrip",
            language="en_US",
            theme="light",
            close_action="exit",
        )
    )
    assert saved.language == "en_US"
    assert path.is_file()
    assert not path.with_suffix(".json.tmp").exists()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["max_concurrent"] == 3
    assert data["language"] == "en_US"
    assert data["theme"] == "light"
    assert data["close_action"] == "exit"
    assert data["hf_token"] == "hf_roundtrip"

    reloaded = SettingsStore(path).get()
    assert reloaded == saved

    updated = store.update(max_concurrent=2, language="zh_CN")
    assert updated.max_concurrent == 2
    assert SettingsStore(path).get().language == "zh_CN"


def test_store_ignores_unknown_keys_and_bad_json(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"endpoint": "https://x.test", "unknown": 1}), encoding="utf-8")
    store = SettingsStore(path)
    assert store.get().endpoint == "https://x.test"

    path.write_text("{not json", encoding="utf-8")
    assert SettingsStore(path).get() == Settings()

    path.write_text("[1, 2, 3]", encoding="utf-8")
    assert SettingsStore(path).get() == Settings()
