"""Backends connecting the VietSub Studio MCP server to local state or a running HTTP control plane.

Two backends are supported:
- ``DirectBackend`` reads SQLite ``jobs.sqlite3`` (WAL-safe across processes) and delegates
  control actions directly to the local VietSub Studio host module.
- ``HttpApiBackend`` talks to an already-running VietSub Studio loopback server using an
  explicit operator-supplied ``X-VietSub-Token`` (never scraping HTML or weakening the
  desktop WebView2 token boundary).
"""
from __future__ import annotations

import contextlib
import http.client
import inspect
import json
import math
import os
import sqlite3
import urllib.parse
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol, cast

from vietsub.core import jobstore, queue_filter, redaction
from vietsub.core.plugins import PluginManager
from vietsub.core.providers import PROVIDER_KINDS, ProviderKind
from vietsub.plugins import host as plugin_host
from vietsub.services.asr import registry as asr_registry
from vietsub.services.asr import settings as asr_settings
from vietsub.services.mcp_http import is_loopback_host
from vietsub.services.tts import settings as tts_settings
from vietsub.sources import registry as source_registry
from vietsub.sources import ytdlp_source

QUEUE_KINDS: tuple[str, ...] = ("vietsub", "editor", "upload")
MAX_API_RESPONSE_BYTES = 4 * 1024 * 1024
EDITOR_HISTORY_MAX_LIMIT = 200
_EDITOR_HISTORY_SCAN_CAP = 10_000


class McpBackend(Protocol):
    """Operations exposed by the MCP tools and resources."""

    def get_status(self) -> dict[str, Any]: ...

    def get_progress(self, after_log_index: int = 0) -> dict[str, Any]: ...

    def list_queue(
        self,
        *,
        kind: str = "vietsub",
        q: str = "",
        status: str = "",
        source: str = "",
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]: ...

    def get_job(self, job_id: str, *, kind: str = "vietsub") -> dict[str, Any]: ...

    def add_job(
        self,
        *,
        url: str,
        lang: str = "ch",
        name: str = "",
        channel_preset_id: str | None = None,
        autostart: bool = False,
    ) -> dict[str, Any]: ...

    def start_queue(self) -> dict[str, Any]: ...

    def run_workflow(
        self,
        *,
        url: str = "",
        lang: str = "ch",
        name: str = "",
        mode: str = "single",
    ) -> dict[str, Any]: ...

    def retry_job(self, job_id: str) -> dict[str, Any]: ...

    def cancel_workflow(self) -> dict[str, Any]: ...

    def list_providers(self, *, kind: str | None = None) -> dict[str, Any]: ...

    def get_asr_status(self) -> dict[str, Any]: ...


def _safe_editor_record(record: jobstore.JobRecord) -> dict[str, Any]:
    """Path-free metadata view of a stored Auto Edit task (matches PROGRESS.md security rule)."""
    payload = record.payload
    raw_percent = payload.get("percent")
    percent = (
        float(raw_percent)
        if isinstance(raw_percent, (int, float)) and not isinstance(raw_percent, bool) and math.isfinite(raw_percent)
        else 0.0
    )
    return {
        "id": record.id,
        "job_id": str(payload.get("job_id") or ""),
        "action": str(payload.get("action") or ""),
        "status": record.status,
        "state": record.state,
        "phase": str(payload.get("phase") or ""),
        "percent": percent,
        "error": str(payload.get("error") or ""),
        "output_kind": str(payload.get("output_kind") or ""),
        "encoder": str(payload.get("encoder") or ""),
        "created_at": record.created_at,
        "updated_at": record.updated_at,
    }


def _safe_upload_record(record: jobstore.JobRecord) -> dict[str, Any]:
    payload = record.payload
    raw_metadata: object = payload.get("metadata")
    metadata: Mapping[str, Any] = cast(Mapping[str, Any], raw_metadata) if isinstance(raw_metadata, dict) else {}
    return {
        "id": record.id,
        "platform": str(payload.get("platform") or ""),
        "profile_id": str(payload.get("profile_id") or ""),
        "title": str(metadata.get("title") or ""),
        "status": record.status,
        "state": record.state,
        "step": str(payload.get("step") or ""),
        "failed_step": str(payload.get("failed_step") or ""),
        "upload_mode": str(payload.get("upload_mode") or "auto"),
        "scheduled_at": payload.get("scheduled_at"),
        "error": str(payload.get("error") or ""),
        "created_at": record.created_at,
        "updated_at": record.updated_at,
    }


def _safe_vietsub_record(record: jobstore.JobRecord) -> dict[str, Any]:
    payload = record.payload
    raw_result: object = payload.get("result")
    result: Mapping[str, Any] = cast(Mapping[str, Any], raw_result) if isinstance(raw_result, dict) else {}
    return {
        "id": record.id,
        "source_url": str(payload.get("source_url") or ""),
        "video_id": str(payload.get("video_id") or ""),
        "video_title": str(payload.get("video_title") or ""),
        "project_name": str(payload.get("project_name") or ""),
        "ocr_lang": str(payload.get("ocr_lang") or "ch"),
        "source_type": str(payload.get("source_type") or "douyin"),
        "status": record.status,
        "state": record.state,
        "step": str(payload.get("step") or "resolve"),
        "error": str(payload.get("error") or ""),
        "error_code": str(payload.get("error_code") or ""),
        "result_ready": bool(payload.get("result_ready")),
        "result": dict(result),
        "channel_preset_id": str(payload.get("channel_preset_id") or ""),
        "created_at": record.created_at,
        "updated_at": record.updated_at,
    }


def _matches_generic_filter(item: Mapping[str, Any], *, q: str, statuses: frozenset[str]) -> bool:
    if statuses and str(item.get("status") or "") not in statuses and str(item.get("state") or "") not in statuses:
        return False
    words = tuple(queue_filter.fold(q).split()) if q.strip() else ()
    if not words:
        return True
    haystack = "\n".join(
        queue_filter.fold(str(item.get(field) or ""))
        for field in ("id", "job_id", "action", "title", "platform", "phase", "error")
        if item.get(field)
    )
    return all(word in haystack for word in words)


def _open_read_only_store(store_path: Path) -> jobstore.JobStore:
    """Open ``JobStore`` in read-only mode when supported, keeping compatibility with older signatures."""
    factory: Any = jobstore.JobStore
    params: Mapping[str, inspect.Parameter] = {}
    with contextlib.suppress(TypeError, ValueError):
        params = inspect.signature(factory).parameters
    if "read_only" in params or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
        try:
            return cast(jobstore.JobStore, factory(store_path, read_only=True))
        except TypeError:
            return jobstore.JobStore(store_path)
    return jobstore.JobStore(store_path)


def _store_counts(store_path: Path) -> dict[str, dict[str, int]]:
    if not store_path.is_file():
        return {kind: {} for kind in QUEUE_KINDS}
    summary: dict[str, dict[str, int]] = {}
    try:
        with _open_read_only_store(store_path) as store:
            for kind in QUEUE_KINDS:
                counts: dict[str, int] = {}
                for record in store.list_jobs(kind):
                    counts[record.status] = counts.get(record.status, 0) + 1
                summary[kind] = counts
    except (OSError, sqlite3.Error, RuntimeError):
        return {kind: {} for kind in QUEUE_KINDS}
    return summary


class DirectBackend:
    """In-process / SQLite WAL backend talking directly to VietSub Studio."""

    def __init__(
        self,
        *,
        app_module: Any = None,
        store_path: str | os.PathLike[str] | None = None,
        plugin_manager: PluginManager | None = None,
    ) -> None:
        self._app = app_module
        self._store_path = Path(store_path) if store_path is not None else None
        self._plugin_manager = plugin_manager

    def _host(self) -> Any:
        if self._app is None:
            import app as host_app
            self._app = host_app
        return self._app

    def _db_path(self) -> Path:
        if self._store_path is not None:
            return self._store_path
        return Path(self._host().CONFIG_DIR) / "jobs.sqlite3"

    def _ensure_queue_loaded(self) -> Any:
        host = self._host()
        if not getattr(host, "queue_state_initialized", False):
            host.initialize_queue_state()
        return host

    def get_status(self) -> dict[str, Any]:
        host = self._host()
        config: dict[str, Any] = host.load_app_config()
        try:
            runtime = host.get_translation_runtime_config(config, require_ready=True)
            translation_ok = True
            translation_provider = str(runtime.get("provider") or "notebook")
        except (OSError, UnicodeError, ValueError):
            translation_ok = False
            translation_provider = str(config.get("translation_provider") or "notebook")
        videocr_path = host.resolve_videocr_cli()
        checks = {
            "videocr": os.path.isfile(videocr_path),
            "ffmpeg": bool(host.resolve_ffmpeg_executable()),
            "ffprobe": bool(host.resolve_ffprobe_executable()),
            "translation": translation_ok,
            "ytdlp": bool(ytdlp_source.ytdlp_version()),
            "browser": bool(host.resolve_browser_executable(config)),
        }
        subtitle_source = asr_settings.subtitle_source(config)
        ready = checks["translation"] and (checks["videocr"] if subtitle_source == "ocr" else checks["ffmpeg"])
        return {
            "app_version": str(host.APP_VERSION),
            "ready": ready,
            "subtitle_source": subtitle_source,
            "translation_provider": translation_provider,
            "checks": checks,
            "queue_counts": _store_counts(self._db_path()),
            "running": bool(host.workflow_lock.locked()),
            "current_job_id": str(host.current_job_id or ""),
            "loaded_plugins": plugin_host.describe_loaded(self._plugin_manager),
        }

    def get_progress(self, after_log_index: int = 0) -> dict[str, Any]:
        host = self._host()
        snapshot = dict(host.progress_snapshot(max(0, int(after_log_index))))
        snapshot["queue_counts"] = _store_counts(self._db_path())
        return snapshot

    def list_queue(
        self,
        *,
        kind: str = "vietsub",
        q: str = "",
        status: str = "",
        source: str = "",
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]:
        if kind not in QUEUE_KINDS:
            raise ValueError(f"Unknown queue kind {kind!r}; expected one of {', '.join(QUEUE_KINDS)}.")
        if offset < 0 or not 1 <= limit <= 500:
            raise ValueError("offset must be >= 0 and limit must be between 1 and 500.")
        db = self._db_path()
        if not db.is_file():
            return {"kind": kind, "jobs": [], "total": 0, "matched": 0, "offset": offset, "limit": limit, "counts": {}}
        with _open_read_only_store(db) as store:
            records = store.list_jobs(kind, newest_first=(kind == "editor"), by_insertion=(kind == "vietsub"))
        counts: dict[str, int] = {}
        for rec in records:
            counts[rec.status] = counts.get(rec.status, 0) + 1
        if kind == "vietsub":
            parsed_filter = queue_filter.parse(
                {"q": q, "status": status, "source": source},
                {"local", *source_registry.DOWNLOADABLE_SOURCE_TYPES},
            )
            serialized = [_safe_vietsub_record(rec) for rec in records]
            matched = [job for job in serialized if parsed_filter.matches(job)] if parsed_filter.active else serialized
        else:
            status_set = frozenset(part.strip() for part in status.split(",") if part.strip())
            mapper = _safe_editor_record if kind == "editor" else _safe_upload_record
            serialized = [mapper(rec) for rec in records]
            matched = [job for job in serialized if _matches_generic_filter(job, q=q, statuses=status_set)]
        page = matched[offset:offset + limit]
        return {
            "kind": kind,
            "jobs": page,
            "total": len(records),
            "matched": len(matched),
            "offset": offset,
            "limit": limit,
            "counts": counts,
        }

    def get_job(self, job_id: str, *, kind: str = "vietsub") -> dict[str, Any]:
        if kind not in QUEUE_KINDS:
            raise ValueError(f"Unknown queue kind {kind!r}.")
        cleaned_id = job_id.strip()
        if not cleaned_id:
            raise ValueError("job_id is required.")
        db = self._db_path()
        if not db.is_file():
            raise KeyError(f"Job {cleaned_id!r} not found.")
        with _open_read_only_store(db) as store:
            record = store.get_job(kind, cleaned_id)
            if record is None:
                raise KeyError(f"Job {cleaned_id!r} ({kind}) not found.")
            steps = [
                {
                    "name": step.name,
                    "status": step.status,
                    "percent": step.percent,
                    "detail": step.detail,
                    "updated_at": step.updated_at,
                }
                for step in store.steps(kind, cleaned_id)
            ]
        mapper = (
            _safe_vietsub_record
            if kind == "vietsub"
            else _safe_editor_record if kind == "editor" else _safe_upload_record
        )
        return {"kind": kind, "job": mapper(record), "steps": steps}

    def add_job(
        self,
        *,
        url: str,
        lang: str = "ch",
        name: str = "",
        channel_preset_id: str | None = None,
        autostart: bool = False,
    ) -> dict[str, Any]:
        host = self._ensure_queue_loaded()
        job = host.enqueue_workflow(
            url,
            lang,
            name or None,
            autostart=autostart,
            channel_preset_id=channel_preset_id,
        )
        return {"job": job, "autostart": autostart}

    def start_queue(self) -> dict[str, Any]:
        host = self._ensure_queue_loaded()
        host.start_workflow_queue()
        return {"status": "started"}

    def run_workflow(
        self,
        *,
        url: str = "",
        lang: str = "ch",
        name: str = "",
        mode: str = "single",
    ) -> dict[str, Any]:
        if mode == "queue":
            return self.start_queue()
        if mode == "enqueue":
            if not url.strip():
                raise ValueError("url is required when mode is 'enqueue'.")
            return self.add_job(url=url, lang=lang, name=name, autostart=True)
        if mode != "single":
            raise ValueError("mode must be 'single', 'enqueue', or 'queue'.")
        if not url.strip():
            raise ValueError("url is required when mode is 'single'.")
        host = self._host()
        result = host.run_single_workflow(url, lang, name)
        return dict(result)

    def retry_job(self, job_id: str) -> dict[str, Any]:
        host = self._ensure_queue_loaded()
        return {"job": host.retry_queue_job(job_id.strip())}

    def cancel_workflow(self) -> dict[str, Any]:
        host = self._host()
        cancelled = bool(host.request_workflow_cancel())
        return {"cancelled": cancelled, "status": "cancelling" if cancelled else "idle"}

    def list_providers(self, *, kind: str | None = None) -> dict[str, Any]:
        host = self._host()
        typed_kind: ProviderKind | None = None
        if kind is not None:
            if kind not in PROVIDER_KINDS:
                raise ValueError(f"Unknown provider kind {kind!r}.")
            typed_kind = kind
        return {
            "providers": plugin_host.list_all_providers(host, kind=typed_kind),
            "plugins": plugin_host.describe_loaded(self._plugin_manager),
        }

    def get_asr_status(self) -> dict[str, Any]:
        host = self._host()
        config: dict[str, Any] = host.load_app_config()
        engine = asr_registry.create(
            asr_registry.DEFAULT_PROVIDER,
            settings=asr_settings.from_config(config),
            runtime_python=config.get("editor_runtime_python") or None,
        )
        return {
            "availability": engine.availability(),
            "asr": {**asr_settings.view(config), "providers": asr_registry.describe()},
            "tts": tts_settings.view(config),
        }


class HttpApiBackend:
    """Loopback-only bridge to a running VietSub Studio local API using an explicit X-VietSub-Token."""

    def __init__(self, base_url: str, token: str, *, timeout: float = 30.0) -> None:
        parsed = urllib.parse.urlparse(base_url.strip().rstrip("/"))
        if (
            parsed.scheme != "http"
            or parsed.username
            or parsed.password
            or not parsed.hostname
            or not is_loopback_host(parsed.hostname)
        ):
            raise ValueError("HttpApiBackend only connects to http://127.0.0.1, localhost, or [::1].")
        if not token or not token.strip():
            raise ValueError("HttpApiBackend requires an explicit VietSub API token (never scraped from HTML).")
        self._host = parsed.hostname
        self._port = parsed.port or 80
        self._prefix = parsed.path.rstrip("/")
        self._token = token.strip()
        self._timeout = float(timeout)
        redaction.register_secret(self._token, pinned=True)  # pyright: ignore[reportUnknownMemberType]

    def _request(self, method: str, path: str, *, body: Mapping[str, Any] | None = None) -> Any:
        host_header = f"[{self._host}]:{self._port}" if ":" in self._host else f"{self._host}:{self._port}"
        headers: dict[str, str] = {
            "Host": host_header,
            "X-VietSub-Token": self._token,
            "Accept": "application/json",
        }
        payload_bytes: bytes | None = None
        if body is not None:
            payload_bytes = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
            headers["Content-Length"] = str(len(payload_bytes))
        connection = http.client.HTTPConnection(self._host, self._port, timeout=self._timeout)
        try:
            connection.request(method, self._prefix + path, body=payload_bytes, headers=headers)
            response = connection.getresponse()
            raw = response.read(MAX_API_RESPONSE_BYTES + 1)
            if len(raw) > MAX_API_RESPONSE_BYTES:
                raise RuntimeError("Local VietSub API response exceeded size limit.")
            text = raw.decode("utf-8", "replace")
            decoded: Any = None
            if text.strip():
                try:
                    decoded = json.loads(text)
                except ValueError as error:
                    if response.status >= 400:
                        detail_text = " ".join(text.split())[:200] or response.reason
                        raise RuntimeError(f"HTTP {response.status}: {detail_text}") from None
                    raise RuntimeError(f"Local VietSub API returned invalid JSON: {error}") from None
            else:
                decoded = {}
            if response.status >= 400:
                detail: object = cast(Mapping[str, Any], decoded).get("error") if isinstance(decoded, dict) else text[:200]
                raise RuntimeError(f"HTTP {response.status}: {detail}")
            return decoded
        finally:
            connection.close()

    def get_status(self) -> dict[str, Any]:
        health = cast(dict[str, Any], self._request("GET", "/api/health"))
        queue = cast(dict[str, Any], self._request("GET", "/api/queue?limit=1"))
        return {
            "ready": bool(health.get("ready")),
            "checks": health.get("checks", {}),
            "running": bool(queue.get("running")),
            "current_job_id": str(queue.get("current_job_id") or ""),
            "queue_counts": queue.get("counts", {}),
        }

    def get_progress(self, after_log_index: int = 0) -> dict[str, Any]:
        return cast(dict[str, Any], self._request("GET", f"/api/progress?after={max(0, int(after_log_index))}"))

    def list_queue(
        self,
        *,
        kind: str = "vietsub",
        q: str = "",
        status: str = "",
        source: str = "",
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]:
        if kind == "vietsub":
            params: dict[str, str] = {"offset": str(max(0, offset)), "limit": str(limit)}
            if q:
                params["q"] = q
            if status:
                params["status"] = status
            if source:
                params["source"] = source
            query = urllib.parse.urlencode(params)
            data = cast(dict[str, Any], self._request("GET", f"/api/queue?{query}"))
            return {"kind": "vietsub", **data}
        if kind == "editor":
            page_limit = max(1, min(int(limit), EDITOR_HISTORY_MAX_LIMIT))
            data = cast(
                dict[str, Any],
                self._request("GET", f"/api/editor/history?offset={max(0, int(offset))}&limit={page_limit}"),
            )
            return {"kind": "editor", **data}
        if kind == "upload":
            data = cast(dict[str, Any], self._request("GET", "/api/uploader/queue"))
            return {"kind": "upload", **data}
        raise ValueError(f"Unknown queue kind {kind!r}.")

    def _find_paged_job(self, kind: str, job_id: str) -> dict[str, Any] | None:
        offset = 0
        while offset < _EDITOR_HISTORY_SCAN_CAP:
            listing = self.list_queue(kind=kind, offset=offset, limit=EDITOR_HISTORY_MAX_LIMIT)
            items = cast(list[dict[str, Any]], listing.get("tasks") or listing.get("jobs") or [])
            found = next((item for item in items if item.get("id") == job_id), None)
            if found is not None:
                return found
            raw_total: object = listing.get("total")
            total = raw_total if type(raw_total) is int else None
            offset += len(items)
            if not items or len(items) < EDITOR_HISTORY_MAX_LIMIT:
                break
            if total is not None and offset >= total:
                break
        return None

    def get_job(self, job_id: str, *, kind: str = "vietsub") -> dict[str, Any]:
        if kind not in QUEUE_KINDS:
            raise ValueError(f"Unknown queue kind {kind!r}.")
        cleaned_id = job_id.strip()
        if not cleaned_id:
            raise ValueError("job_id is required.")
        if kind == "vietsub":
            quoted = urllib.parse.quote(cleaned_id, safe="")
            try:
                return cast(dict[str, Any], self._request("GET", f"/api/projects/{quoted}"))
            except RuntimeError as error:
                if not str(error).startswith("HTTP 409:"):
                    raise
            found = self._find_paged_job("vietsub", cleaned_id)
            if found is not None:
                return {"kind": "vietsub", "job": found}
            raise KeyError(f"Job {cleaned_id!r} (vietsub) not found.")
        if kind == "editor":
            found = self._find_paged_job("editor", cleaned_id)
            if found is not None:
                return {"kind": "editor", "job": found}
            raise KeyError(f"Job {cleaned_id!r} (editor) not found.")
        listing = self.list_queue(kind=kind)
        items = cast(list[dict[str, Any]], listing.get("tasks") or listing.get("jobs") or [])
        found = next((item for item in items if item.get("id") == cleaned_id), None)
        if found is None:
            raise KeyError(f"Job {cleaned_id!r} ({kind}) not found.")
        return {"kind": kind, "job": found}

    def add_job(
        self,
        *,
        url: str,
        lang: str = "ch",
        name: str = "",
        channel_preset_id: str | None = None,
        autostart: bool = False,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"url": url, "lang": lang}
        if name:
            body["name"] = name
        if channel_preset_id is not None:
            body["channel_preset_id"] = channel_preset_id
        job = cast(dict[str, Any], self._request("POST", "/api/queue", body=body))
        if autostart:
            self._request("POST", "/api/queue/start", body={})
        return {"job": job, "autostart": autostart}

    def start_queue(self) -> dict[str, Any]:
        return cast(dict[str, Any], self._request("POST", "/api/queue/start", body={}))

    def run_workflow(
        self,
        *,
        url: str = "",
        lang: str = "ch",
        name: str = "",
        mode: str = "single",
    ) -> dict[str, Any]:
        if mode == "queue":
            return self.start_queue()
        if not url.strip():
            raise ValueError("url is required unless mode is 'queue'.")
        if mode == "enqueue":
            return self.add_job(url=url, lang=lang, name=name, autostart=True)
        return cast(dict[str, Any], self._request("POST", "/api/process", body={"url": url, "lang": lang, "name": name}))

    def retry_job(self, job_id: str) -> dict[str, Any]:
        cleaned = urllib.parse.quote(job_id.strip(), safe="")
        return cast(dict[str, Any], self._request("POST", f"/api/queue/{cleaned}/retry", body={}))

    def cancel_workflow(self) -> dict[str, Any]:
        return cast(dict[str, Any], self._request("POST", "/api/cancel", body={}))

    def list_providers(self, *, kind: str | None = None) -> dict[str, Any]:
        audio = cast(dict[str, Any], self._request("GET", "/api/audio/settings"))
        settings = cast(dict[str, Any], self._request("GET", "/api/settings"))
        presets = cast(dict[str, Any], settings.get("translation_provider_presets") or {})
        providers: dict[str, Any] = {
            "asr": cast(dict[str, Any], audio.get("asr") or {}).get("providers", []),
            "tts": cast(dict[str, Any], audio.get("tts") or {}).get("providers", []),
            "translation": [
                {"id": "notebook", "label": "Gemini Notebook"},
                *({"id": pid, "label": info.get("label", pid)} for pid, info in presets.items()),
            ],
        }
        if kind is not None:
            providers = {kind: providers.get(kind, [])}
        return {"providers": providers}

    def get_asr_status(self) -> dict[str, Any]:
        return cast(dict[str, Any], self._request("GET", "/api/asr/status"))
