"""Hugging Face Hub access layer.

Metadata comes from the Hub REST API through the configured endpoint (mirror
or official), while `huggingface_hub` provides the endpoint-aware resolve URL
builder, stored access token and the default cache location.
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Iterable
from urllib.parse import quote

import requests
from huggingface_hub import get_token, hf_hub_url

from .gguf import GGUFError, GgufInfo, parse_gguf_bytes

USER_AGENT = "hf-model-manager/0.1.0"
SORT_FIELDS = ("downloads", "likes", "lastModified", "createdAt", "trendingScore")
#: API sort keys exposed by the UI, mapped to the query value.
SORT_QUERY = {
    "downloads": "downloads",
    "likes": "likes",
    "lastModified": "lastModified",
    "createdAt": "createdAt",
    "trendingScore": "trendingScore",
}
#: Friendly pipeline tags offered in the browse filter (users can type others).
COMMON_TASKS = (
    "text-generation", "text-classification", "token-classification",
    "question-answering", "summarization", "translation", "text2text-generation",
    "fill-mask", "sentence-similarity", "feature-extraction", "zero-shot-classification",
    "image-classification", "image-to-text", "text-to-image", "image-to-image",
    "image-segmentation", "object-detection", "text-to-speech", "automatic-speech-recognition",
    "audio-classification", "visual-question-answering", "image-text-to-text",
    "video-classification", "depth-estimation", "tabular-classification",
)
COMMON_LIBRARIES = (
    "transformers", "diffusers", "sentence-transformers", "timm", "gguf",
    "onnx", "safetensors", "peft", "vllm", "llama-cpp", "mlx", "openvino",
)


class HubError(Exception):
    """User-facing Hub error with a machine readable kind."""

    def __init__(self, kind: str, detail: str = "", status: int | None = None):
        super().__init__(detail or kind)
        self.kind = kind
        self.detail = detail
        self.status = status


@dataclass
class ModelSummary:
    id: str
    author: str = ""
    likes: int = 0
    downloads: int = 0
    pipeline_tag: str = ""
    library_name: str = ""
    tags: list[str] = field(default_factory=list)
    created_at: str = ""
    last_modified: str = ""
    gated: Any = False
    private: bool = False
    trending_score: float = 0.0
    is_gguf: bool = False
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.id.split("/", 1)[-1]

    @property
    def is_gated(self) -> bool:
        return bool(self.gated) and str(self.gated).lower() not in ("false", "none", "0")


@dataclass
class RepoFile:
    filename: str
    size: int | None = None
    is_gguf: bool = False


@dataclass
class ModelDetail:
    id: str
    author: str = ""
    sha: str = ""
    pipeline_tag: str = ""
    library_name: str = ""
    tags: list[str] = field(default_factory=list)
    likes: int = 0
    downloads: int = 0
    created_at: str = ""
    last_modified: str = ""
    gated: Any = False
    private: bool = False
    license: str = ""
    card_data: dict[str, Any] = field(default_factory=dict)
    files: list[RepoFile] = field(default_factory=list)
    total_size: int = 0
    is_gguf: bool = False
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.id.split("/", 1)[-1]

    @property
    def is_gated(self) -> bool:
        return bool(self.gated) and str(self.gated).lower() not in ("false", "none", "0")


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _extract_license(raw: dict[str, Any], card: dict[str, Any]) -> str:
    lic = card.get("license")
    if isinstance(lic, list):
        lic = ", ".join(str(x) for x in lic)
    if lic:
        return str(lic)
    for tag in raw.get("tags") or []:
        if isinstance(tag, str) and tag.startswith("license:"):
            return tag.split(":", 1)[1]
    return ""


def _normalize_gated(value: Any) -> Any:
    if value in (None, False, "false", "False", 0, "0", ""):
        return False
    if value in (True, "true", "True", 1, "1"):
        return "manual"
    return value


def make_summary(raw: dict[str, Any]) -> ModelSummary:
    tags = [str(t) for t in (raw.get("tags") or []) if isinstance(t, (str, int, float))]
    model_id = str(raw.get("id") or raw.get("modelId") or "")
    author = str(raw.get("author") or (model_id.split("/", 1)[0] if "/" in model_id else ""))
    return ModelSummary(
        id=model_id,
        author=author,
        likes=_as_int(raw.get("likes")),
        downloads=_as_int(raw.get("downloads")),
        pipeline_tag=str(raw.get("pipeline_tag") or ""),
        library_name=str(raw.get("library_name") or ""),
        tags=tags,
        created_at=str(raw.get("createdAt") or raw.get("created_at") or ""),
        last_modified=str(raw.get("lastModified") or raw.get("last_modified") or ""),
        gated=_normalize_gated(raw.get("gated")),
        private=bool(raw.get("private")),
        trending_score=_as_float(raw.get("trendingScore") or raw.get("trending_score")),
        is_gguf=bool(raw.get("gguf")) or "gguf" in tags,
        raw=raw,
    )


def make_detail(raw: dict[str, Any]) -> ModelDetail:
    tags = [str(t) for t in (raw.get("tags") or []) if isinstance(t, (str, int, float))]
    card = raw.get("cardData") or {}
    if not isinstance(card, dict):
        card = {}
    model_id = str(raw.get("id") or raw.get("modelId") or "")
    files: list[RepoFile] = []
    for item in raw.get("siblings") or []:
        if not isinstance(item, dict):
            continue
        fname = item.get("rfilename") or ""
        if not fname:
            continue
        size = item.get("size")
        lfs = item.get("lfs") or {}
        if size is None and isinstance(lfs, dict):
            size = lfs.get("size")
        files.append(RepoFile(filename=str(fname), size=_as_int(size) if size is not None else None,
                              is_gguf=str(fname).lower().endswith(".gguf")))
    return ModelDetail(
        id=model_id,
        author=str(raw.get("author") or (model_id.split("/", 1)[0] if "/" in model_id else "")),
        sha=str(raw.get("sha") or ""),
        pipeline_tag=str(raw.get("pipeline_tag") or ""),
        library_name=str(raw.get("library_name") or ""),
        tags=tags,
        likes=_as_int(raw.get("likes")),
        downloads=_as_int(raw.get("downloads")),
        created_at=str(raw.get("createdAt") or raw.get("created_at") or ""),
        last_modified=str(raw.get("lastModified") or raw.get("last_modified") or ""),
        gated=_normalize_gated(raw.get("gated")),
        private=bool(raw.get("private")),
        license=_extract_license(raw, card),
        card_data=card,
        files=files,
        total_size=sum(f.size or 0 for f in files),
        is_gguf=bool(raw.get("gguf")) or "gguf" in tags or any(f.is_gguf for f in files),
        raw=raw,
    )


def strip_readme_front_matter(text: str) -> str:
    if text.startswith("---"):
        match = re.match(r"^---\s*\n.*?\n---\s*\n?", text, flags=re.S)
        if match:
            return text[match.end():]
    return text


def _markdown_to_text(md: str, max_chars: int = 1200) -> str:
    """Crude README cleanup: drop HTML, badge lines, headings markers, links."""
    lines: list[str] = []
    for raw in md.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if not line:
            if lines and lines[-1] != "":
                lines.append("")
            continue
        if line.startswith("<!--") or line.startswith("!["):
            continue
        if re.fullmatch(r"(\[!\[[^\]]*\]\([^)]*\)\]\([^)]*\)\s*)+", line):
            continue
        if re.fullmatch(r"[=\-]{3,}", line):
            continue
        # strip html tags / images, convert links [text](url) -> text
        line = re.sub(r"<[^>]+>", "", line)
        line = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", line)
        line = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", line)
        line = re.sub(r"^#{1,6}\s*", "", line)
        line = re.sub(r"^[>*\-+]\s*", "", line)
        line = re.sub(r"`{1,3}", "", line)
        line = re.sub(r"\*{1,3}", "", line)
        line = re.sub(r"\s+", " ", line).strip()
        if line:
            lines.append(line)
        if sum(len(x) + 1 for x in lines) > max_chars * 2:
            break
    text = "\n".join(lines).strip()
    if len(text) > max_chars:
        text = text[:max_chars].rstrip() + "…"
    return text


class HubService:
    """Thread-safe client for searching models and reading repository metadata."""

    def __init__(self, endpoint: str = "https://hf-mirror.com", proxy: str = "", token: str = ""):
        self._lock = threading.RLock()
        self._endpoint = endpoint.rstrip("/")
        self._proxy = proxy
        self._token = token
        self._detail_cache: dict[str, tuple[float, ModelDetail]] = {}
        self._readme_cache: dict[str, str] = {}
        self._gguf_cache: dict[str, GgufInfo | None] = {}
        self._cache_ttl = 600.0

    # ---- configuration --------------------------------------------------
    def configure(self, endpoint: str, proxy: str = "", token: str | None = None) -> None:
        """Apply new connection settings. `token=None` keeps the current token."""
        with self._lock:
            new_token = self._token if token is None else (token or "")
            changed = (
                (endpoint.rstrip("/") != self._endpoint)
                or (proxy != self._proxy)
                or (new_token != self._token)
            )
            self._endpoint = endpoint.rstrip("/")
            self._proxy = proxy
            self._token = new_token
            if changed:
                self._detail_cache.clear()
                self._readme_cache.clear()
                self._gguf_cache.clear()

    @property
    def endpoint(self) -> str:
        with self._lock:
            return self._endpoint

    def _proxies(self) -> dict[str, str] | None:
        with self._lock:
            proxy = self._proxy
        if not proxy:
            return None
        return {"http": proxy, "https": proxy}

    @property
    def proxies(self) -> dict[str, str] | None:
        """requests-style proxy mapping for the configured HTTP(S)/SOCKS proxy."""
        return self._proxies()

    def access_token(self) -> str | None:
        """Token from settings, falling back to `hf auth login` / HF_TOKEN."""
        with self._lock:
            token = self._token
        if token:
            return token
        try:
            return get_token()
        except Exception:
            return None

    def _headers(self, *, json_response: bool = True) -> dict[str, str]:
        headers = {"User-Agent": USER_AGENT}
        if json_response:
            headers["Accept"] = "application/json"
        token = self.access_token()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    def clear_cache(self) -> None:
        with self._lock:
            self._detail_cache.clear()
            self._readme_cache.clear()
            self._gguf_cache.clear()

    # ---- HTTP helpers ---------------------------------------------------
    def _request(self, method: str, path: str, *, params: dict[str, Any] | None = None,
                 headers: dict[str, str] | None = None, timeout: tuple[float, float] = (10, 30),
                 stream: bool = False) -> requests.Response:
        url = f"{self.endpoint}{path}"
        merged = self._headers(json_response=not stream)
        if headers:
            merged.update(headers)
        try:
            response = requests.request(
                method, url, params=params, headers=merged, timeout=timeout,
                proxies=self._proxies(), stream=stream,
            )
        except requests.exceptions.ProxyError as exc:
            raise HubError("proxy", str(exc)) from exc
        except requests.exceptions.InvalidSchema as exc:
            # Missing PySocks or an unsupported proxy scheme.
            raise HubError("proxy", str(exc)) from exc
        except requests.exceptions.Timeout as exc:
            raise HubError("timeout", str(exc)) from exc
        except requests.exceptions.SSLError as exc:
            raise HubError("ssl", str(exc)) from exc
        except requests.exceptions.RequestException as exc:
            raise HubError("network", str(exc)) from exc
        if response.status_code >= 400:
            status = response.status_code
            body = ""
            try:
                body = response.text[:300]
            except Exception:
                pass
            response.close()
            if status in (401, 403):
                raise HubError("auth", body, status)
            if status == 404:
                raise HubError("not_found", body, status)
            if status == 429:
                raise HubError("rate_limit", body, status)
            raise HubError("http", f"{status} {body}", status)
        return response

    # ---- public API -----------------------------------------------------
    def search_models(
        self,
        *,
        search: str = "",
        author: str = "",
        filters: Iterable[str] | str | None = None,
        pipeline_tag: str = "",
        library: str = "",
        language: str = "",
        num_parameters: str = "",
        trained_dataset: str = "",
        apps: str = "",
        gated: str | bool | None = None,
        inference: str = "",
        sort: str = "downloads",
        direction: int = -1,
        limit: int = 24,
        skip: int = 0,
        full: bool = True,
        timeout: tuple[float, float] = (10, 30),
    ) -> list[ModelSummary]:
        params: dict[str, Any] = {"limit": int(limit), "full": "true" if full else "false"}
        if search.strip():
            params["search"] = search.strip()
        if author.strip():
            params["author"] = author.strip()
        if pipeline_tag.strip():
            params["pipeline_tag"] = pipeline_tag.strip()
        if library.strip():
            params["library"] = library.strip()
        if language.strip():
            params["language"] = language.strip()
        if num_parameters.strip():
            params["num_parameters"] = num_parameters.strip()
        filter_list: list[str] = []
        if isinstance(filters, str):
            filter_list.extend(x.strip() for x in filters.split(",") if x.strip())
        elif filters:
            filter_list.extend(str(x).strip() for x in filters if str(x).strip())
        for ds in re.split(r"[,\s]+", trained_dataset.strip()) if trained_dataset.strip() else []:
            filter_list.append(ds if ds.startswith("dataset:") else f"dataset:{ds}")
        if filter_list:
            params["filter"] = filter_list
        if apps.strip():
            params["apps"] = [x.strip() for x in re.split(r"[,\s]+", apps.strip()) if x.strip()]
        if gated not in (None, "", "any"):
            if isinstance(gated, bool):
                params["gated"] = "true" if gated else "false"
            elif str(gated).lower() in ("true", "false"):
                params["gated"] = str(gated).lower()
        if inference.strip():
            params["inference"] = inference.strip()
        sort_key = SORT_QUERY.get(sort, "downloads")
        params["sort"] = sort_key
        params["direction"] = -1 if int(direction) < 0 else 1
        if skip > 0:
            params["skip"] = int(skip)
        response = self._request("GET", "/api/models", params=params, timeout=timeout)
        try:
            data = response.json()
        except ValueError as exc:
            raise HubError("parse", "Invalid JSON from Hub API") from exc
        finally:
            response.close()
        if isinstance(data, dict):
            # Some proxies return {"models": [...]} or {"error": ...}
            if isinstance(data.get("models"), list):
                data = data["models"]
            else:
                raise HubError("parse", str(data.get("error") or "Unexpected API response"))
        if not isinstance(data, list):
            raise HubError("parse", "Unexpected API response")
        return [make_summary(item) for item in data if isinstance(item, dict) and item.get("id")]

    def get_model_detail(self, repo_id: str, *, refresh: bool = False,
                         timeout: tuple[float, float] = (10, 30)) -> ModelDetail:
        now = time.monotonic()
        with self._lock:
            cached = self._detail_cache.get(repo_id)
            if cached and not refresh and now - cached[0] < self._cache_ttl:
                return cached[1]
        path = "/api/models/" + quote(repo_id, safe="/")
        try:
            response = self._request("GET", path, params={"blobs": "true"}, timeout=timeout)
        except HubError as exc:
            # Older mirrors may not understand blobs=true; retry without it.
            if exc.status == 400:
                response = self._request("GET", path, timeout=timeout)
            else:
                raise
        try:
            raw = response.json()
        except ValueError as exc:
            raise HubError("parse", "Invalid JSON from Hub API") from exc
        finally:
            response.close()
        if not isinstance(raw, dict) or not (raw.get("id") or raw.get("modelId")):
            raise HubError("not_found", repo_id, 404)
        raw.setdefault("id", repo_id)
        detail = make_detail(raw)
        with self._lock:
            self._detail_cache[repo_id] = (now, detail)
        return detail

    def get_readme(self, repo_id: str, revision: str | None = None) -> str:
        """Fetch the repository README as plain text (empty string when absent)."""
        with self._lock:
            if repo_id in self._readme_cache:
                return self._readme_cache[repo_id]
        rev = quote(revision, safe="") if revision else "main"
        path = "/" + quote(repo_id, safe="/") + f"/raw/{rev}/README.md"
        try:
            response = self._request("GET", path, timeout=(10, 25),
                                     headers={"Accept": "text/plain"})
        except HubError as exc:
            if exc.status == 404:
                with self._lock:
                    self._readme_cache[repo_id] = ""
                return ""
            raise
        try:
            response.encoding = response.encoding or "utf-8"
            text = response.text
        finally:
            response.close()
        text = strip_readme_front_matter(text)
        with self._lock:
            self._readme_cache[repo_id] = text
        return text

    @staticmethod
    def summarize_readme(markdown: str, max_chars: int = 1200) -> str:
        return _markdown_to_text(markdown, max_chars=max_chars)

    def resolve_url(self, repo_id: str, filename: str, revision: str | None = None) -> str:
        """Endpoint-aware resolve URL for a repository file."""
        return hf_hub_url(repo_id=repo_id, filename=filename, revision=revision,
                          repo_type="model", endpoint=self.endpoint)

    def _get_range(self, url: str, max_bytes: int, timeout: tuple[float, float] = (10, 25)) -> bytes:
        headers = {
            "User-Agent": USER_AGENT,
            "Range": f"bytes=0-{max_bytes - 1}",
            "Accept-Encoding": "identity",
        }
        token = self.access_token()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        with requests.get(url, headers=headers, stream=True, timeout=timeout,
                          proxies=self._proxies()) as response:
            if response.status_code not in (200, 206):
                raise HubError("http", f"HTTP {response.status_code}", response.status_code)
            chunks: list[bytes] = []
            total = 0
            for chunk in response.iter_content(chunk_size=64 * 1024):
                if not chunk:
                    continue
                chunks.append(chunk)
                total += len(chunk)
                if total >= max_bytes:
                    break
            return b"".join(chunks)[:max_bytes]

    def remote_gguf_info(self, repo_id: str, filename: str, revision: str | None = None) -> GgufInfo | None:
        """Read GGUF metadata of a remote file through HTTP Range requests."""
        key = f"{repo_id}@{revision or 'main'}:{filename}"
        with self._lock:
            if key in self._gguf_cache:
                return self._gguf_cache[key]
        info: GgufInfo | None = None
        try:
            url = self.resolve_url(repo_id, filename, revision)
            data = self._get_range(url, 256 * 1024)
            try:
                info = parse_gguf_bytes(data, file_size=0)
                if info.complete is False and not (info.parameter_count or info.size_label):
                    data = self._get_range(url, 8 * 1024 * 1024)
                    info = parse_gguf_bytes(data, file_size=0)
            except GGUFError:
                info = None
        except (HubError, requests.exceptions.RequestException, OSError):
            info = None
        with self._lock:
            self._gguf_cache[key] = info
        return info

    def open_url(self, repo_id: str, revision: str | None = None) -> str:
        rev = quote(revision, safe="") if revision else "main"
        return f"{self.endpoint}/{quote(repo_id, safe='/')}"
