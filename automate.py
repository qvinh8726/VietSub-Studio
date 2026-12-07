"""Command-line interface for VietSub Studio v3 workflows, SQLite queues, ASR/TTS, plugins, and MCP.

Legacy invocation remains fully supported:
    python automate.py --url <URL> [--lang ch] [--name <name>]

v3 subcommands:
    python automate.py run --url <URL> [--lang ch] [--name <name>] [--json]
    python automate.py queue {list,summary,show,add,start,retry,delete} ...
    python automate.py progress [--job-id <id>] [--api-url <url>] [--json]
    python automate.py asr {status,transcribe} ...
    python automate.py tts {providers,voices,synthesize} ...
    python automate.py plugins {list,inspect,providers} ...
    python automate.py mcp [--transport stdio|http] ...
    python automate.py health [--json]
"""
from __future__ import annotations

import argparse
import contextlib
import dataclasses
import json
import os
import sys
import tempfile
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import app
from app import (
    acquire_instance_lock,
    release_instance_lock,
    run_single_workflow,
    shutdown_automation_browser,
)
from vietsub.core.plugins import (
    DEFAULT_ALLOWED_PERMISSIONS,
    PERMISSIONS,
    PluginError,
    PluginManager,
    load_manifest,
)
from vietsub.core.providers import PROVIDER_KINDS, ProviderRegistry
from vietsub.editor import providers as tts_providers
from vietsub.mcp import __main__ as mcp_cli
from vietsub.mcp.backend import QUEUE_KINDS, DirectBackend, HttpApiBackend
from vietsub.plugins import host as plugin_host
from vietsub.services.asr import registry as asr_registry
from vietsub.services.asr import service as asr_service
from vietsub.services.asr import settings as asr_settings
from vietsub.services.mcp_http import read_token_file
from vietsub.services.tts import settings as tts_settings

SUBCOMMANDS: frozenset[str] = frozenset({
    "run", "queue", "progress", "asr", "tts", "plugins", "mcp", "health",
})


def configure_console_encoding() -> None:
    # A redirected stdout/stderr on Windows uses the ANSI code page, which cannot
    # encode Vietnamese. UTF-8 keeps every message readable whatever the code page.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="backslashreplace")
        except (OSError, ValueError):
            pass


def _emit_json(payload: Any) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _format_error_message(error: BaseException) -> str:
    if isinstance(error, KeyError) and len(error.args) == 1 and isinstance(error.args[0], str):
        return error.args[0]
    return str(error)


@contextlib.contextmanager
def _exclusive_session(*, close_browser: bool = True) -> Iterator[None]:
    if not acquire_instance_lock():
        raise RuntimeError("VietSub Studio đang chạy ở một tiến trình khác.")
    try:
        yield
    finally:
        try:
            if close_browser:
                shutdown_automation_browser()
        finally:
            release_instance_lock()


def _normalize_argv(argv: Sequence[str]) -> list[str]:
    args = list(argv)
    if not args:
        return args
    first = args[0]
    if first in SUBCOMMANDS or first in {"-h", "--help"}:
        return args
    if any(token in {"-u", "--url"} or token.startswith("--url=") for token in args):
        return ["run", *args]
    return args


def _direct_backend(db_path: str = "") -> DirectBackend:
    return DirectBackend(app_module=app, store_path=db_path or None)


def _cmd_run(args: argparse.Namespace) -> int:
    with _exclusive_session(close_browser=True):
        result = run_single_workflow(args.url, args.lang, args.name)
    if args.json:
        _emit_json(result)
        return 0 if result.get("status") == "success" else 1
    if result.get("status") != "success":
        print(f"Lỗi: {result.get('error')}", file=sys.stderr)
        return 1
    print(f"Video gốc: {result['result']['video']}")
    print(f"Phụ đề OCR: {result['result']['raw_srt']}")
    print(f"Phụ đề dịch: {result['result']['translated_srt']}")
    return 0


def _cmd_queue_list(args: argparse.Namespace) -> int:
    backend = _direct_backend(args.db)
    data = backend.list_queue(
        kind=args.kind,
        q=args.q,
        status=args.status,
        source=args.source,
        offset=args.offset,
        limit=args.limit,
    )
    if args.json:
        _emit_json(data)
        return 0
    jobs = data["jobs"]
    print(f"Hàng đợi {data['kind']}: {data['matched']}/{data['total']} job (hiển thị {len(jobs)}).")
    for item in jobs:
        title = item.get("project_name") or item.get("video_title") or item.get("title") or item.get("action") or "-"
        step = item.get("step") or item.get("phase") or ""
        step_text = f" · {step}" if step else ""
        print(f"  [{item.get('status')}] {item.get('id')} | {title}{step_text}")
    return 0


def _cmd_queue_summary(args: argparse.Namespace) -> int:
    backend = _direct_backend(args.db)
    status = backend.get_status()
    counts = status["queue_counts"]
    payload = {
        "counts": counts,
        "totals": {kind: sum(kind_counts.values()) for kind, kind_counts in counts.items()},
    }
    if args.json:
        _emit_json(payload)
        return 0
    for kind in QUEUE_KINDS:
        parts = ", ".join(f"{name}={count}" for name, count in sorted(counts.get(kind, {}).items())) or "trống"
        print(f"{kind}: {payload['totals'].get(kind, 0)} ({parts})")
    return 0


def _cmd_queue_show(args: argparse.Namespace) -> int:
    backend = _direct_backend(args.db)
    detail = backend.get_job(args.job_id, kind=args.kind)
    if args.json:
        _emit_json(detail)
        return 0
    job = detail["job"]
    print(f"Job {job['id']} ({detail['kind']}): status={job.get('status')} state={job.get('state')}")
    if job.get("project_name"):
        print(f"  Dự án: {job['project_name']}")
    if job.get("source_url"):
        print(f"  Nguồn: {job['source_url']} ({job.get('source_type')})")
    if job.get("error"):
        print(f"  Lỗi: {job['error']}")
    for step in detail["steps"]:
        print(f"  Step {step['name']}: {step['status']} ({step['percent']:.0f}%) {step['detail']}".rstrip())
    return 0


def _wait_queue_worker() -> None:
    worker = app.start_workflow_queue()
    if worker is not None and worker.is_alive():
        worker.join()


def _cmd_queue_add(args: argparse.Namespace) -> int:
    with _exclusive_session(close_browser=args.start):
        app.initialize_queue_state()
        job = app.enqueue_workflow(
            args.url,
            args.lang,
            args.name or None,
            autostart=False,
            channel_preset_id=args.channel_preset,
        )
        if args.start:
            _wait_queue_worker()
            refreshed = next((item for item in app.queue_snapshot() if item["id"] == job["id"]), job)
            job = refreshed
    payload = {"job": job, "started": bool(args.start)}
    if args.json:
        _emit_json(payload)
        return 0
    print(f"Đã thêm job {job['id']} ({job.get('source_type')}, trạng thái: {job.get('status')}).")
    return 0


def _cmd_queue_start(args: argparse.Namespace) -> int:
    with _exclusive_session(close_browser=True):
        app.initialize_queue_state()
        _wait_queue_worker()
        snapshot = app.queue_snapshot()
    counts: dict[str, int] = {}
    for job in snapshot:
        status = str(job.get("status") or "unknown")
        counts[status] = counts.get(status, 0) + 1
    payload = {"completed": True, "total": len(snapshot), "counts": counts}
    if args.json:
        _emit_json(payload)
        return 0
    print(f"Đã xử lý xong hàng đợi ({len(snapshot)} job, thống kê: {counts}).")
    return 0


def _cmd_queue_retry(args: argparse.Namespace) -> int:
    with _exclusive_session(close_browser=args.start):
        app.initialize_queue_state()
        job = app.retry_queue_job(args.job_id)
        if args.start:
            _wait_queue_worker()
            job = next((item for item in app.queue_snapshot() if item["id"] == job["id"]), job)
    payload = {"job": job, "started": bool(args.start)}
    if args.json:
        _emit_json(payload)
        return 0
    print(f"Đã đưa job {job['id']} trở lại hàng đợi (trạng thái: {job.get('status')}).")
    return 0


def _cmd_queue_delete(args: argparse.Namespace) -> int:
    with _exclusive_session(close_browser=False):
        app.initialize_queue_state()
        outcome = app.bulk_delete_jobs(
            [args.job_id],
            delete_files=bool(args.delete_files),
            keep_srt=not bool(args.drop_srt),
            dry_run=bool(args.dry_run),
        )
    if args.json:
        _emit_json(outcome)
        return 0 if not outcome.get("failures") else 1
    if outcome.get("failures"):
        print(f"Lỗi: {outcome['failures'][0].get('error')}", file=sys.stderr)
        return 1
    if args.dry_run:
        print(f"[Dry-run] Có thể giải phóng {outcome.get('reclaimable_bytes', 0)} byte.")
    else:
        print(f"Đã xoá job {args.job_id} (giải phóng {outcome.get('freed_bytes', 0)} byte).")
    return 0


def _cmd_progress(args: argparse.Namespace) -> int:
    if args.api_url:
        token = args.api_token or os.environ.get("VIETSUB_API_TOKEN", "")
        if not token and args.api_token_file:
            token = read_token_file(args.api_token_file)
        backend: DirectBackend | HttpApiBackend = HttpApiBackend(args.api_url, token)
    else:
        backend = _direct_backend(args.db)
    if args.job_id:
        data = backend.get_job(args.job_id, kind=args.kind)
    else:
        data = backend.get_progress(args.after)
        latest = backend.list_queue(kind=args.kind, limit=5)
        raw_items = latest.get("jobs") if "jobs" in latest else latest.get("tasks")
        data["recent_jobs"] = list(raw_items[:5]) if isinstance(raw_items, list) else []
    if args.json:
        _emit_json(data)
        return 0
    if "job" in data:
        job = data["job"]
        kind_label = data.get("kind") or args.kind
        print(f"Job {job['id']} ({kind_label}): {job.get('status')} · bước {job.get('step') or job.get('phase') or '-'}")
        return 0
    if "manifest" in data and data.get("job_id"):
        manifest = data["manifest"] if isinstance(data["manifest"], dict) else {}
        status = manifest.get("status") or ("ready" if data.get("ready") else "unknown")
        print(f"Job {data['job_id']} ({args.kind}): {status}")
        return 0
    progress_info = data.get("progress")
    pct_text = f" ({progress_info.get('percent')}%)" if isinstance(progress_info, dict) and progress_info.get("percent") is not None else ""
    print(f"Trạng thái: {data.get('status')} · bước {data.get('step') or '-'}{pct_text}")
    if data.get("current_job_id") or data.get("job_id"):
        print(f"Job hiện tại: {data.get('job_id') or data.get('current_job_id')}")
    if data.get("error"):
        print(f"Lỗi: {data['error']}")
    return 0


def _cmd_asr_status(args: argparse.Namespace) -> int:
    backend = _direct_backend()
    data = backend.get_asr_status()
    if args.json:
        _emit_json(data)
        return 0
    avail = data["availability"]
    asr_view = data["asr"]
    state = "sẵn sàng" if avail.get("available") else f"chưa sẵn sàng ({avail.get('reason') or 'thiếu faster-whisper'})"
    print(f"ASR ({asr_registry.DEFAULT_PROVIDER}): {state}")
    print(f"  Nguồn phụ đề mặc định: {asr_view.get('subtitle_source')}")
    print(f"  Model: {asr_view.get('asr_model')} | Device: {asr_view.get('asr_device')} | Compute: {asr_view.get('asr_compute_type')}")
    return 0


def _cmd_asr_transcribe(args: argparse.Namespace) -> int:
    config = app.load_app_config()
    base_settings = asr_settings.from_config(config)
    effective = dataclasses.replace(
        base_settings,
        model=asr_settings.validate_model(args.model) if args.model else base_settings.model,
        language=asr_settings.validate_language(args.language) if args.language is not None else base_settings.language,
        device=asr_settings.validate_device(args.device) if args.device else base_settings.device,
        compute_type=asr_settings.validate_compute_type(args.compute_type) if args.compute_type else base_settings.compute_type,
        beam_size=asr_settings.validate_beam_size(args.beam_size) if args.beam_size is not None else base_settings.beam_size,
        vad_filter=False if args.no_vad else base_settings.vad_filter,
        local_files_only=True if args.local_only else base_settings.local_files_only,
    )
    result = asr_service.transcribe_media(
        args.input,
        args.output,
        ffmpeg=app.resolve_ffmpeg_executable(),
        settings=effective,
        runtime_python=config.get("editor_runtime_python") or None,
        language=effective.language or None,
        provider=args.provider,
    )
    if args.json:
        _emit_json(result)
        return 0
    print(f"SRT: {result['path']} ({result['cues']} câu, ngôn ngữ: {result['language'] or 'auto'}, {result['elapsed']}s)")
    return 0


def _tts_runtime_config(provider: str) -> dict[str, Any]:
    config = app.load_app_config()
    spec = tts_providers.tts_spec(provider)
    if not tts_providers.requires_key(spec):
        return config
    key = tts_settings.credential(config, provider, app.unprotect_config_secret)
    if not key:
        raise ValueError(f"Chưa cấu hình API key cho {spec.label}.")
    if provider == "azure_speech" and not tts_settings.azure_region(config):
        raise ValueError(f"Chưa cấu hình region cho {spec.label}.")
    return {**config, tts_providers.CREDENTIALS: {provider: key}}


def _cmd_tts_providers(args: argparse.Namespace) -> int:
    config = app.load_app_config()
    saved_keys = tts_settings.saved_keys(config)
    azure_region = tts_settings.azure_region(config)
    items = [
        {
            **tts_providers.describe(spec),
            "configured": (
                not tts_providers.requires_key(spec)
                or (spec.id in saved_keys and (spec.id != "azure_speech" or bool(azure_region)))
            ),
            "default_voice": tts_settings.default_voice(config, spec.id),
        }
        for spec in tts_providers.TTS_PROVIDERS.specs("tts")
    ]
    payload = {"providers": items}
    if args.json:
        _emit_json(payload)
        return 0
    for item in items:
        badge = "official" if item["official"] else "unofficial"
        if item["configured"]:
            ready = "đã cấu hình"
        elif item["name"] == "azure_speech" and "azure_speech" in saved_keys:
            ready = "thiếu region"
        else:
            ready = "chưa có API key"
        print(f"  {item['name']} ({item['label']}, {badge}) — {ready}")
    return 0


def _cmd_tts_voices(args: argparse.Namespace) -> int:
    runtime_cfg = _tts_runtime_config(args.provider)
    with tempfile.TemporaryDirectory(prefix="vietsub-cli-tts-") as cache_dir:
        svc = tts_providers.service(
            app.resolve_ffmpeg_executable(),
            app.resolve_ffprobe_executable(),
            cache_dir,
            runtime_python=runtime_cfg.get("editor_runtime_python") or None,
            config=runtime_cfg,
        )
        voices = svc.voices(args.provider, language=args.language or None)
    payload = {"provider": args.provider, "voices": voices}
    if args.json:
        _emit_json(payload)
        return 0
    print(f"Giọng đọc {args.provider}: {len(voices)} giọng.")
    for voice in voices[:30]:
        print(f"  {voice.get('id')} | {voice.get('name')} ({voice.get('language', '')})")
    return 0


def _cmd_tts_synthesize(args: argparse.Namespace) -> int:
    runtime_cfg = _tts_runtime_config(args.provider)
    voice = args.voice or tts_settings.default_voice(runtime_cfg, args.provider)
    if not voice:
        raise ValueError("Hãy chỉ định --voice (hoặc lưu giọng mặc định cho provider này).")
    with tempfile.TemporaryDirectory(prefix="vietsub-cli-tts-") as cache_dir:
        svc = tts_providers.service(
            app.resolve_ffmpeg_executable(),
            app.resolve_ffprobe_executable(),
            cache_dir,
            runtime_python=runtime_cfg.get("editor_runtime_python") or None,
            config=runtime_cfg,
        )
        if args.srt:
            result = svc.synthesize_srt(
                args.srt,
                args.output,
                voice=voice,
                provider=args.provider,
                speed=args.speed,
                pitch=args.pitch,
            )
        else:
            result = svc.synthesize(
                args.text,
                voice,
                args.output,
                provider=args.provider,
                speed=args.speed,
                pitch=args.pitch,
            )
    if args.json:
        _emit_json(result)
        return 0
    print(f"Audio TTS: {result.get('path')} (provider: {result.get('provider')})")
    return 0


def _cmd_plugins_list(args: argparse.Namespace) -> int:
    target = Path(args.dir) if args.dir else plugin_host.default_plugins_dir(app.CONFIG_DIR)
    items = plugin_host.discover_host_plugins(app, plugins_dir=target)
    payload = {
        "directory": str(target),
        "plugins": [
            {
                "path": str(item.path),
                "ok": item.ok,
                "manifest": item.manifest.to_dict() if item.manifest is not None else None,
                "error": item.error,
            }
            for item in items
        ],
    }
    if args.json:
        _emit_json(payload)
        return 0
    if not items:
        print(f"Chưa có plugin nào trong {target}.")
        return 0
    for item in items:
        if item.ok and item.manifest is not None:
            kinds = ", ".join(item.manifest.provider_kinds)
            print(f"  [OK] {item.manifest.id} v{item.manifest.version} ({kinds}) — {item.manifest.name}")
        else:
            print(f"  [LỖI] {item.path.name}: {item.error}")
    return 0


def _cmd_plugins_inspect(args: argparse.Namespace) -> int:
    target = Path(args.plugin_dir)
    manifest = load_manifest(target)
    payload: dict[str, Any] = {"manifest": manifest.to_dict(), "loaded": False, "providers": []}
    if args.load:
        allowed = set(DEFAULT_ALLOWED_PERMISSIONS) | set(args.allow or ())
        manager = PluginManager(ProviderRegistry(), allowed_permissions=allowed)
        redirect_ctx = contextlib.redirect_stdout(sys.stderr) if args.json else contextlib.nullcontext()
        with redirect_ctx:
            record = manager.load_plugin(target, allow_permissions=allowed)
            try:
                payload["loaded"] = True
                payload["providers"] = record.to_dict()["providers"]
            finally:
                manager.unload(manifest.id)
    if args.json:
        _emit_json(payload)
        return 0
    print(f"Plugin {manifest.id} v{manifest.version} (API v{manifest.api_version}): {manifest.name}")
    print(f"  Loại provider: {', '.join(manifest.provider_kinds)}")
    print(f"  Quyền khai báo: {', '.join(sorted(manifest.permissions)) or '(không)'}")
    if payload["loaded"]:
        names = ", ".join(f"{p['kind']}:{p['id']}" for p in payload["providers"])
        print(f"  Nạp thử thành công: {names}")
    return 0


def _cmd_plugins_providers(args: argparse.Namespace) -> int:
    target = Path(args.dir) if args.dir else plugin_host.default_plugins_dir(app.CONFIG_DIR)
    allowed = set(DEFAULT_ALLOWED_PERMISSIONS) | set(args.allow or ())
    redirect_ctx = contextlib.redirect_stdout(sys.stderr) if args.json else contextlib.nullcontext()
    with redirect_ctx:
        manager, report = plugin_host.load_host_plugins(
            app,
            plugins_dir=target,
            allowed_permissions=allowed,
            quiet=bool(args.json),
        )
        try:
            data = plugin_host.list_all_providers(app, kind=args.kind)
            loaded_plugins = plugin_host.describe_loaded(manager)
            report_dict = report.to_dict()
        finally:
            plugin_host.unload_all_host_plugins(app, manager)
    payload = {
        "directory": str(target),
        "providers": data,
        "plugins": loaded_plugins,
        "plugin_report": report_dict,
    }
    if args.json:
        _emit_json(payload)
        return 0
    for kind, items in data.items():
        summary = ", ".join(f"{item['id']} ({item['label']})" for item in items) or "(trống)"
        print(f"  {kind}: {summary}")
    for name, err in report.errors:
        print(f"  [CẢNH BÁO PLUGIN] {name}: {err}", file=sys.stderr)
    return 0


def _cmd_health(args: argparse.Namespace) -> int:
    data = _direct_backend(args.db).get_status()
    if args.json:
        _emit_json(data)
        return 0
    print(f"VietSub Studio v{data['app_version']} — {'Sẵn sàng' if data['ready'] else 'Chưa sẵn sàng'}")
    print(f"  Nguồn phụ đề: {data['subtitle_source']} | Dịch: {data['translation_provider']}")
    for name, ok in data["checks"].items():
        print(f"  {name}: {'OK' if ok else 'THIẾU'}")
    return 0


def _add_queue_parser(subparsers: Any) -> None:
    queue_parser = subparsers.add_parser("queue", help="Quản lý và lọc hàng đợi SQLite (vietsub/editor/upload)")
    q_sub = queue_parser.add_subparsers(dest="queue_cmd", required=True)

    p_list = q_sub.add_parser("list", help="Liệt kê và lọc job trong hàng đợi SQLite")
    p_list.add_argument("--kind", choices=QUEUE_KINDS, default="vietsub")
    p_list.add_argument("-q", default="", help="Tìm kiếm không phân biệt dấu/hoa thường")
    p_list.add_argument("--status", default="", help="Lọc trạng thái, phân cách bằng dấu phẩy")
    p_list.add_argument("--source", default="", help="Lọc nguồn video (douyin, youtube, local...)")
    p_list.add_argument("--offset", type=int, default=0)
    p_list.add_argument("--limit", type=int, default=50)
    p_list.add_argument("--db", default="", help="Đường dẫn tới jobs.sqlite3 (mặc định theo thư mục cấu hình)")
    p_list.add_argument("--json", action="store_true")
    p_list.set_defaults(handler=_cmd_queue_list)

    p_summary = q_sub.add_parser("summary", help="Thống kê nhanh số job theo từng workspace")
    p_summary.add_argument("--db", default="")
    p_summary.add_argument("--json", action="store_true")
    p_summary.set_defaults(handler=_cmd_queue_summary)

    p_show = q_sub.add_parser("show", help="Xem chi tiết một job và các bước đã ghi trong SQLite")
    p_show.add_argument("job_id")
    p_show.add_argument("--kind", choices=QUEUE_KINDS, default="vietsub")
    p_show.add_argument("--db", default="")
    p_show.add_argument("--json", action="store_true")
    p_show.set_defaults(handler=_cmd_queue_show)

    p_add = q_sub.add_parser("add", help="Thêm video vào hàng đợi VietSub (tuỳ chọn chạy ngay)")
    p_add.add_argument("-u", "--url", required=True)
    p_add.add_argument("-l", "--lang", default="ch")
    p_add.add_argument("-n", "--name", default="")
    p_add.add_argument("--channel-preset", default=None)
    p_add.add_argument("--start", action="store_true", help="Chạy hàng đợi ngay sau khi thêm")
    p_add.add_argument("--json", action="store_true")
    p_add.set_defaults(handler=_cmd_queue_add)

    p_start = q_sub.add_parser("start", help="Chạy tất cả job đang chờ trong hàng đợi VietSub")
    p_start.add_argument("--json", action="store_true")
    p_start.set_defaults(handler=_cmd_queue_start)

    p_retry = q_sub.add_parser("retry", help="Đưa job lỗi/đã huỷ trở lại hàng đợi")
    p_retry.add_argument("job_id")
    p_retry.add_argument("--start", action="store_true")
    p_retry.add_argument("--json", action="store_true")
    p_retry.set_defaults(handler=_cmd_queue_retry)

    p_delete = q_sub.add_parser("delete", help="Xoá một job khỏi hàng đợi VietSub")
    p_delete.add_argument("job_id")
    p_delete.add_argument("--delete-files", action="store_true")
    p_delete.add_argument("--drop-srt", action="store_true")
    p_delete.add_argument("--dry-run", action="store_true")
    p_delete.add_argument("--json", action="store_true")
    p_delete.set_defaults(handler=_cmd_queue_delete)


def _add_asr_and_tts_parsers(subparsers: Any) -> None:
    asr_parser = subparsers.add_parser("asr", help="Nhận dạng giọng nói cục bộ (ASR / faster-whisper)")
    a_sub = asr_parser.add_subparsers(dest="asr_cmd", required=True)

    p_asr_status = a_sub.add_parser("status", help="Kiểm tra trạng thái và thiết lập ASR")
    p_asr_status.add_argument("--json", action="store_true")
    p_asr_status.set_defaults(handler=_cmd_asr_status)

    p_asr_run = a_sub.add_parser("transcribe", help="Tạo phụ đề SRT từ giọng nói của video/audio")
    p_asr_run.add_argument("-i", "--input", required=True, help="File video hoặc audio đầu vào")
    p_asr_run.add_argument("-o", "--output", required=True, help="File .srt đầu ra")
    p_asr_run.add_argument("--provider", default=asr_registry.DEFAULT_PROVIDER)
    p_asr_run.add_argument("--model", default="")
    p_asr_run.add_argument("--language", default=None)
    p_asr_run.add_argument("--device", default="")
    p_asr_run.add_argument("--compute-type", default="")
    p_asr_run.add_argument("--beam-size", type=int, default=None)
    p_asr_run.add_argument("--no-vad", action="store_true")
    p_asr_run.add_argument("--local-only", action="store_true")
    p_asr_run.add_argument("--json", action="store_true")
    p_asr_run.set_defaults(handler=_cmd_asr_transcribe)

    tts_parser = subparsers.add_parser("tts", help="Tổng hợp giọng đọc (TTS) qua Provider Registry")
    t_sub = tts_parser.add_subparsers(dest="tts_cmd", required=True)

    p_tts_prov = t_sub.add_parser("providers", help="Liệt kê các nhà cung cấp TTS và trạng thái cấu hình")
    p_tts_prov.add_argument("--json", action="store_true")
    p_tts_prov.set_defaults(handler=_cmd_tts_providers)

    p_tts_voices = t_sub.add_parser("voices", help="Liệt kê danh sách giọng đọc của một nhà cung cấp TTS")
    p_tts_voices.add_argument("--provider", required=True)
    p_tts_voices.add_argument("--language", default="")
    p_tts_voices.add_argument("--json", action="store_true")
    p_tts_voices.set_defaults(handler=_cmd_tts_voices)

    p_tts_synth = t_sub.add_parser("synthesize", help="Đọc một câu hoặc toàn bộ file SRT ra file WAV")
    src = p_tts_synth.add_mutually_exclusive_group(required=True)
    src.add_argument("--text", help="Nội dung văn bản cần đọc")
    src.add_argument("--srt", help="File .srt cần đọc thành track audio")
    p_tts_synth.add_argument("-o", "--output", required=True, help="Đường dẫn file WAV đầu ra")
    p_tts_synth.add_argument("--provider", required=True)
    p_tts_synth.add_argument("--voice", default="")
    p_tts_synth.add_argument("--speed", type=float, default=1.0)
    p_tts_synth.add_argument("--pitch", type=float, default=0.0)
    p_tts_synth.add_argument("--json", action="store_true")
    p_tts_synth.set_defaults(handler=_cmd_tts_synthesize)


def _add_plugin_and_mcp_parsers(subparsers: Any) -> None:
    plug_parser = subparsers.add_parser("plugins", help="Khám phá, kiểm tra plugin bên thứ ba và Provider Registry")
    p_sub = plug_parser.add_subparsers(dest="plugin_cmd", required=True)

    p_list = p_sub.add_parser("list", help="Liệt kê các plugin trong thư mục plugins")
    p_list.add_argument("--dir", default="")
    p_list.add_argument("--json", action="store_true")
    p_list.set_defaults(handler=_cmd_plugins_list)

    p_inspect = p_sub.add_parser("inspect", help="Kiểm tra manifest và (tuỳ chọn) nạp thử plugin trong registry cô lập")
    p_inspect.add_argument("plugin_dir")
    p_inspect.add_argument("--load", action="store_true", help="Nạp thử entry_point vào một ProviderRegistry cô lập")
    p_inspect.add_argument("--allow", action="append", choices=PERMISSIONS, help="Cấp thêm quyền khi nạp thử")
    p_inspect.add_argument("--json", action="store_true")
    p_inspect.set_defaults(handler=_cmd_plugins_inspect)

    p_providers = p_sub.add_parser("providers", help="Liệt kê toàn bộ provider đã đăng ký trong hệ thống")
    p_providers.add_argument("--kind", choices=PROVIDER_KINDS, default=None)
    p_providers.add_argument("--dir", default="", help="Thư mục chứa plugin (mặc định: <CONFIG_DIR>/plugins)")
    p_providers.add_argument("--allow", action="append", choices=PERMISSIONS, help="Cấp thêm quyền khi nạp plugin")
    p_providers.add_argument("--json", action="store_true")
    p_providers.set_defaults(handler=_cmd_plugins_providers)

    mcp_parser = subparsers.add_parser("mcp", help="Chạy MCP server cục bộ (stdio hoặc loopback HTTP)")
    mcp_parser.add_argument("mcp_args", nargs=argparse.REMAINDER, help="Tham số chuyển tiếp tới vietsub.mcp")
    mcp_parser.set_defaults(handler=lambda parsed: mcp_cli.main(parsed.mcp_args))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="automate.py",
        description=(
            "CLI tự động hoá VietSub Studio v3 (tải video, OCR/ASR, dịch, TTS, hàng đợi SQLite, "
            "plugin SDK và MCP server). Hỗ trợ cả cú pháp cũ: automate.py --url <URL> [--lang ch] [--name ...]."
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_run = subparsers.add_parser("run", help="Chạy trực tiếp một video (tương thích cú pháp cũ --url)")
    p_run.add_argument("-u", "--url", required=True, help="Link video hoặc nguyên đoạn chia sẻ từ app điện thoại")
    p_run.add_argument("-l", "--lang", default="ch", help="Ngôn ngữ OCR: ch, en, ja, ko hoặc vi")
    p_run.add_argument("-n", "--name", default="", help="Tên dùng chung cho video và hai file phụ đề")
    p_run.add_argument("--json", action="store_true")
    p_run.set_defaults(handler=_cmd_run)

    _add_queue_parser(subparsers)

    p_progress = subparsers.add_parser("progress", help="Kiểm tra tiến độ trực tiếp hoặc trạng thái job trong SQLite")
    p_progress.add_argument("--job-id", default="")
    p_progress.add_argument("--kind", choices=QUEUE_KINDS, default="vietsub")
    p_progress.add_argument("--after", type=int, default=0)
    p_progress.add_argument("--api-url", default="", help="URL loopback của server VietSub Studio đang chạy")
    p_progress.add_argument("--api-token", default="")
    p_progress.add_argument("--api-token-file", default="")
    p_progress.add_argument("--db", default="")
    p_progress.add_argument("--json", action="store_true")
    p_progress.set_defaults(handler=_cmd_progress)

    _add_asr_and_tts_parsers(subparsers)
    _add_plugin_and_mcp_parsers(subparsers)

    p_health = subparsers.add_parser("health", help="Kiểm tra nhanh tình trạng công cụ và hàng đợi")
    p_health.add_argument("--db", default="")
    p_health.add_argument("--json", action="store_true")
    p_health.set_defaults(handler=_cmd_health)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    configure_console_encoding()
    raw_argv = sys.argv[1:] if argv is None else list(argv)
    normalized = _normalize_argv(raw_argv)
    if normalized and normalized[0] == "mcp":
        return int(mcp_cli.main(normalized[1:]))
    parser = build_parser()
    args = parser.parse_args(normalized)
    try:
        return int(args.handler(args))
    except (RuntimeError, ValueError, KeyError, LookupError, FileNotFoundError, OSError, PluginError) as error:
        message = _format_error_message(error)
        if getattr(args, "json", False):
            _emit_json({"ok": False, "error": message})
        else:
            print(f"Lỗi: {message}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
