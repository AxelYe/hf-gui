from __future__ import annotations

import pytest
import requests
from conftest import build_gguf

import hf_model_manager.core.hub as hub_module
from hf_model_manager.core.hub import (
    HubError,
    HubService,
    make_detail,
    make_summary,
    strip_readme_front_matter,
)


class FakeResponse:
    def __init__(self, status: int = 200, payload=None, text: str = "", headers=None):
        self.status_code = status
        self._payload = payload
        self.text = text
        self.headers = headers or {}
        self.encoding = None
        self.closed = False

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload

    def close(self):
        self.closed = True


class Recorder:
    def __init__(self, responder):
        self.calls: list[dict] = []
        self.responder = responder

    def __call__(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, **kwargs})
        return self.responder(method, url, **kwargs)


@pytest.fixture
def token_off(monkeypatch):
    monkeypatch.setattr(hub_module, "get_token", lambda: None)


@pytest.fixture
def svc(token_off):
    return HubService("https://hf-mirror.com")


# ---- search ---------------------------------------------------------------
def test_search_passes_all_supported_fields(svc, monkeypatch):
    payload = [
        {
            "id": "org/model",
            "likes": 5,
            "downloads": 1234,
            "pipeline_tag": "text-generation",
            "library_name": "transformers",
            "tags": ["gguf", "license:apache-2.0", "text-generation"],
            "createdAt": "2026-01-01T00:00:00.000Z",
            "lastModified": "2026-02-01T00:00:00.000Z",
            "gated": "manual",
            "private": False,
            "trendingScore": 12.5,
        }
    ]
    rec = Recorder(lambda method, url, **kw: FakeResponse(200, payload=payload))
    monkeypatch.setattr(hub_module.requests, "request", rec)

    models = svc.search_models(
        search=" qwen ",
        author="org",
        filters=["gguf", "safetensors"],
        pipeline_tag="text-generation",
        library="transformers",
        language="zh",
        num_parameters="7B",
        trained_dataset="ds1, ds2",
        apps="ollama, vllm",
        gated=True,
        inference="true",
        sort="likes",
        direction=1,
        limit=12,
        skip=24,
    )
    assert len(rec.calls) == 1
    call = rec.calls[0]
    assert call["method"] == "GET"
    assert call["url"] == "https://hf-mirror.com/api/models"
    assert call["params"] == {
        "limit": 12,
        "full": "true",
        "search": "qwen",
        "author": "org",
        "pipeline_tag": "text-generation",
        "library": "transformers",
        "language": "zh",
        "num_parameters": "7B",
        "filter": ["gguf", "safetensors", "dataset:ds1", "dataset:ds2"],
        "apps": ["ollama", "vllm"],
        "gated": "true",
        "inference": "true",
        "sort": "likes",
        "direction": 1,
        "skip": 24,
    }
    assert call["proxies"] is None

    assert len(models) == 1
    m = models[0]
    assert m.id == "org/model"
    assert m.name == "model"
    assert m.author == "org"
    assert m.likes == 5 and m.downloads == 1234
    assert m.is_gguf is True
    assert m.is_gated is True
    assert m.trending_score == 12.5
    assert m.last_modified == "2026-02-01T00:00:00.000Z"


def test_search_defaults_and_optional_fields_omitted(svc, monkeypatch):
    rec = Recorder(lambda method, url, **kw: FakeResponse(200, payload=[]))
    monkeypatch.setattr(hub_module.requests, "request", rec)
    assert svc.search_models() == []
    params = rec.calls[0]["params"]
    assert params == {"limit": 24, "full": "true", "sort": "downloads", "direction": -1}
    assert "skip" not in params
    assert "filter" not in params

    svc.search_models(filters="a, b", gated=False, sort="unknown-sort", direction=0, full=False)
    params = rec.calls[1]["params"]
    assert params["filter"] == ["a", "b"]
    assert params["gated"] == "false"
    assert params["sort"] == "downloads"
    assert params["direction"] == 1
    assert params["full"] == "false"

    svc.search_models(gated="any")
    assert "gated" not in rec.calls[2]["params"]


def test_search_accepts_wrapped_and_rejects_bad_payload(svc, monkeypatch):
    wrapped = {"models": [{"id": "a/b"}]}
    monkeypatch.setattr(hub_module.requests, "request", lambda *a, **k: FakeResponse(200, payload=wrapped))
    assert [m.id for m in svc.search_models()] == ["a/b"]

    monkeypatch.setattr(hub_module.requests, "request", lambda *a, **k: FakeResponse(200, payload={"error": "nope"}))
    with pytest.raises(HubError) as exc:
        svc.search_models()
    assert exc.value.kind == "parse"

    monkeypatch.setattr(hub_module.requests, "request", lambda *a, **k: FakeResponse(200, payload="oops"))
    with pytest.raises(HubError) as exc:
        svc.search_models()
    assert exc.value.kind == "parse"

    monkeypatch.setattr(hub_module.requests, "request", lambda *a, **k: FakeResponse(200, payload=ValueError("bad")))
    with pytest.raises(HubError) as exc:
        svc.search_models()
    assert exc.value.kind == "parse"


@pytest.mark.parametrize(
    ("status", "kind"),
    [(401, "auth"), (403, "auth"), (404, "not_found"), (429, "rate_limit"), (500, "http"), (400, "http")],
)
def test_http_error_mapping(svc, monkeypatch, status, kind):
    resp = FakeResponse(status, text="x" * 500)
    monkeypatch.setattr(hub_module.requests, "request", lambda *a, **k: resp)
    with pytest.raises(HubError) as exc:
        svc.search_models()
    assert exc.value.kind == kind
    assert exc.value.status == status
    assert resp.closed
    if kind == "http":
        assert len(exc.value.detail) <= 304


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        (requests.exceptions.Timeout("t"), "timeout"),
        (requests.exceptions.ProxyError("p"), "proxy"),
        (requests.exceptions.InvalidSchema("Missing dependencies for SOCKS support."), "proxy"),
        (requests.exceptions.SSLError("s"), "ssl"),
        (requests.exceptions.ConnectionError("c"), "network"),
    ],
)
def test_network_error_mapping(svc, monkeypatch, error, kind):
    def boom(*a, **k):
        raise error

    monkeypatch.setattr(hub_module.requests, "request", boom)
    with pytest.raises(HubError) as exc:
        svc.search_models()
    assert exc.value.kind == kind


def test_headers_token_and_proxy(token_off, monkeypatch):
    monkeypatch.setattr(hub_module, "get_token", lambda: "hf_secret")
    rec = Recorder(lambda method, url, **kw: FakeResponse(200, payload=[]))
    monkeypatch.setattr(hub_module.requests, "request", rec)

    s = HubService("https://hf-mirror.com/", proxy="http://127.0.0.1:7890")
    assert s.endpoint == "https://hf-mirror.com"
    assert s.proxies == {"http": "http://127.0.0.1:7890", "https": "http://127.0.0.1:7890"}
    s.search_models()
    call = rec.calls[0]
    assert call["url"] == "https://hf-mirror.com/api/models"
    assert call["headers"]["Authorization"] == "Bearer hf_secret"
    assert call["proxies"] == {"http": "http://127.0.0.1:7890", "https": "http://127.0.0.1:7890"}
    assert call["headers"]["User-Agent"].startswith("hf-model-manager/")

    s.configure("https://huggingface.co", "")
    assert s.endpoint == "https://huggingface.co"
    assert s.proxies is None
    s.search_models()
    assert rec.calls[1]["url"] == "https://huggingface.co/api/models"
    assert rec.calls[1]["proxies"] is None


def test_configured_token_overrides_stored_token(token_off, monkeypatch):
    monkeypatch.setattr(hub_module, "get_token", lambda: "hf_env")
    rec = Recorder(lambda method, url, **kw: FakeResponse(200, payload=[]))
    monkeypatch.setattr(hub_module.requests, "request", rec)

    s = HubService("https://hf-mirror.com", token="hf_from_settings")
    assert s.access_token() == "hf_from_settings"
    s.search_models()
    assert rec.calls[0]["headers"]["Authorization"] == "Bearer hf_from_settings"

    # Empty token falls back to the environment / HF CLI token
    s.configure("https://hf-mirror.com", "", "")
    assert s.access_token() == "hf_env"
    s.search_models()
    assert rec.calls[1]["headers"]["Authorization"] == "Bearer hf_env"

    # token=None keeps the current token
    s.configure("https://hf-mirror.com", "", "hf_new")
    s.configure("https://hf-mirror.com", "")
    assert s.access_token() == "hf_new"
    s.configure("https://hf-mirror.com", "", "hf_changed")
    assert s.access_token() == "hf_changed"


def test_socks_proxy_passed_to_requests(token_off, monkeypatch):
    rec = Recorder(lambda method, url, **kw: FakeResponse(200, payload=[]))
    monkeypatch.setattr(hub_module.requests, "request", rec)
    proxy = "socks5h://user:pass@127.0.0.1:1080"
    s = HubService("https://hf-mirror.com", proxy=proxy)
    assert s.proxies == {"http": proxy, "https": proxy}
    s.search_models()
    assert rec.calls[0]["proxies"] == {"http": proxy, "https": proxy}


# ---- model detail -----------------------------------------------------------
def _detail_payload():
    return {
        "id": "org/gguf-model",
        "author": "org",
        "sha": "abc123",
        "pipeline_tag": "text-generation",
        "library_name": "gguf",
        "tags": ["gguf", "license:mit"],
        "likes": 10,
        "downloads": 200,
        "cardData": {"license": "mit"},
        "siblings": [
            {"rfilename": "model-Q4_K_M.gguf", "size": 1000},
            {"rfilename": "sub/config.json", "lfs": {"size": 50}},
            {"rfilename": "README.md"},
        ],
    }


def test_make_summary_and_detail_builders():
    summary = make_summary(
        {"id": "org/m", "tags": ["gguf"], "gated": "auto", "likes": "7", "downloads": None, "private": 1}
    )
    assert summary.author == "org"
    assert summary.likes == 7 and summary.downloads == 0
    assert summary.gated == "auto" and summary.is_gated
    assert summary.private is True
    assert summary.is_gguf is True

    assert make_summary({"id": "plain", "gated": False}).is_gated is False
    assert make_summary({"id": "plain", "gated": "false"}).is_gated is False
    assert make_summary({"id": "plain", "gated": True}).gated == "manual"

    detail = make_detail(_detail_payload())
    assert detail.id == "org/gguf-model"
    assert detail.sha == "abc123"
    assert detail.license == "mit"
    assert detail.total_size == 1050
    assert detail.is_gguf is True
    sizes = {f.filename: f.size for f in detail.files}
    assert sizes == {"model-Q4_K_M.gguf": 1000, "sub/config.json": 50, "README.md": None}
    assert [f.is_gguf for f in detail.files] == [True, False, False]

    # license from tags when cardData lacks it
    raw = _detail_payload()
    raw["cardData"] = {}
    assert make_detail(raw).license == "mit"
    # license list in cardData
    raw["cardData"] = {"license": ["mit", "apache-2.0"]}
    assert make_detail(raw).license == "mit, apache-2.0"
    # non-gguf model
    assert make_detail({"id": "a/b", "siblings": [{"rfilename": "x.bin"}]}).is_gguf is False


def test_get_model_detail_parses_and_caches(svc, monkeypatch):
    rec = Recorder(lambda method, url, **kw: FakeResponse(200, payload=_detail_payload()))
    monkeypatch.setattr(hub_module.requests, "request", rec)

    detail = svc.get_model_detail("org/gguf-model")
    assert detail.total_size == 1050
    assert detail.is_gguf
    assert len(rec.calls) == 1
    call = rec.calls[0]
    assert call["url"] == "https://hf-mirror.com/api/models/org/gguf-model"
    assert call["params"] == {"blobs": "true"}

    # cached
    again = svc.get_model_detail("org/gguf-model")
    assert again is detail
    assert len(rec.calls) == 1

    # explicit refresh bypasses the cache
    svc.get_model_detail("org/gguf-model", refresh=True)
    assert len(rec.calls) == 2

    # configure() with a different endpoint clears caches
    svc.configure("https://huggingface.co")
    svc.get_model_detail("org/gguf-model")
    assert len(rec.calls) == 3
    assert rec.calls[2]["url"].startswith("https://huggingface.co/api/models/")


def test_get_model_detail_retries_without_blobs_on_400(svc, monkeypatch):
    calls = []

    def responder(method, url, **kw):
        calls.append(kw.get("params"))
        if kw.get("params"):
            return FakeResponse(400, text="blobs unsupported")
        payload = _detail_payload()
        del payload["siblings"][0]["size"]
        return FakeResponse(200, payload=payload)

    monkeypatch.setattr(hub_module.requests, "request", responder)
    detail = svc.get_model_detail("org/gguf-model")
    assert calls == [{"blobs": "true"}, None]
    assert detail.total_size == 50  # file without size contributes 0


def test_get_model_detail_invalid_payload(svc, monkeypatch):
    monkeypatch.setattr(hub_module.requests, "request", lambda *a, **k: FakeResponse(200, payload={"siblings": []}))
    with pytest.raises(HubError) as exc:
        svc.get_model_detail("org/missing")
    assert exc.value.kind == "not_found"


# ---- README -----------------------------------------------------------------
def test_strip_front_matter_and_summarize():
    md = "---\nlicense: mit\ntags:\n  - x\n---\n# Title\n\nHello **world**"
    stripped = strip_readme_front_matter(md)
    assert stripped.startswith("# Title")
    assert not strip_readme_front_matter("no front matter").startswith("---")

    summary = HubService.summarize_readme(
        "---\ntitle: x\n---\n# Heading\n\n[![badge](http://img)](http://link)\n"
        "![image](http://img.png)\nSome <b>html</b> and [a link](http://x) with `code`.\n- bullet\n> quote\n"
    )
    assert "Heading" in summary
    assert "badge" not in summary
    assert "<b>" not in summary and "http://img.png" not in summary
    assert "Some html and a link with code." in summary
    assert "bullet" in summary and "quote" in summary
    assert "#" not in summary
    assert HubService.summarize_readme("x" * 50, max_chars=10).endswith("…")


def test_get_readme_and_cache(svc, monkeypatch):
    readme = "---\ntags: [x]\n---\n# My Model\nDetails"
    rec = Recorder(lambda method, url, **kw: FakeResponse(200, text=readme))
    monkeypatch.setattr(hub_module.requests, "request", rec)
    text = svc.get_readme("org/model")
    assert text == "# My Model\nDetails"
    assert rec.calls[0]["url"] == "https://hf-mirror.com/org/model/raw/main/README.md"
    assert rec.calls[0]["headers"]["Accept"] == "text/plain"
    svc.get_readme("org/model")
    assert len(rec.calls) == 1

    svc.get_readme("org/other", revision="dev")
    assert rec.calls[1]["url"] == "https://hf-mirror.com/org/other/raw/dev/README.md"

    # missing README is cached as empty string
    monkeypatch.setattr(hub_module.requests, "request", lambda *a, **k: FakeResponse(404, text="missing"))
    assert svc.get_readme("org/noreadme") == ""
    assert svc.get_readme("org/noreadme") == ""


# ---- URLs and remote GGUF ----------------------------------------------------
def test_resolve_and_open_url(svc):
    url = svc.resolve_url("org/name", "weights/model.bin")
    assert url.startswith("https://hf-mirror.com/org/name/resolve/main/")
    assert url.endswith("weights/model.bin")
    rev = svc.resolve_url("org/name", "model.bin", revision="v1.0")
    assert "/resolve/v1.0/" in rev
    assert svc.open_url("org/name") == "https://hf-mirror.com/org/name"
    assert svc.open_url("org/name", revision="dev") == "https://hf-mirror.com/org/name?revision=dev" or svc.open_url("org/name", revision="dev") == "https://hf-mirror.com/org/name"


def test_remote_gguf_info_uses_range_and_cache(svc, monkeypatch, token_off):
    data = build_gguf(
        kvs=[
            ("general.architecture", "str", "llama"),
            ("general.file_type", "u32", 15),
            ("general.size_label", "str", "7B"),
            ("llama.context_length", "u32", 32768),
        ]
    )
    calls = []

    def fake_range(url, max_bytes, timeout=(10, 25)):
        calls.append((url, max_bytes))
        return data[:max_bytes]

    monkeypatch.setattr(svc, "_get_range", fake_range)
    info = svc.remote_gguf_info("org/gguf", "model-q4.gguf")
    assert info is not None
    assert info.quantization == "Q4_K_M"
    assert info.param_label == "7B"
    assert info.context_length == 32768
    assert len(calls) == 1 and calls[0][1] == 256 * 1024
    assert calls[0][0].startswith("https://hf-mirror.com/org/gguf/resolve/main/")
    assert calls[0][0].endswith("model-q4.gguf")

    # cached
    assert svc.remote_gguf_info("org/gguf", "model-q4.gguf") is info
    assert len(calls) == 1

    # different revision is a distinct cache key
    svc.remote_gguf_info("org/gguf", "model-q4.gguf", revision="dev")
    assert len(calls) == 2

    svc.clear_cache()
    svc.remote_gguf_info("org/gguf", "model-q4.gguf")
    assert len(calls) == 3


def test_remote_gguf_info_failures_return_none_and_are_cached(svc, monkeypatch):
    calls = []

    def boom(url, max_bytes, timeout=(10, 25)):
        calls.append(1)
        raise HubError("http", "HTTP 500", 500)

    monkeypatch.setattr(svc, "_get_range", boom)
    assert svc.remote_gguf_info("org/x", "a.gguf") is None
    assert svc.remote_gguf_info("org/x", "a.gguf") is None
    assert len(calls) == 1

    monkeypatch.setattr(svc, "_get_range", lambda *a, **k: b"not gguf data")
    assert svc.remote_gguf_info("org/x", "b.gguf") is None
