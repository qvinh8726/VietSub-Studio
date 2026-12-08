#!/usr/bin/env python3
"""CLI helper to audit, normalize, and optionally AI-review Vietnamese SRT files.

Reuses VietSub-Studio's existing translation API configuration (``app_config.json`` +
OS-protected API key) when ``--ai`` is enabled, or accepts explicit OpenAI-compatible
overrides via ``--base-url`` / ``--model`` / ``--api-key-env``.

By default runs in **dry-run / preview** mode and never modifies files unless
``--apply`` (or ``--output``) is explicitly passed.

Examples:
    # Preview local capitalization, pronoun fixes, interjection & tail-gap diagnostics:
    python tools/review_srt.py sub.vi.srt --raw sub.raw.srt --video video.mp4 \\
        --pronoun "Anh=Cô" --pronoun "anh ấy=cô ấy"

    # Preview full-file contextual AI review (dry-run by default):
    python tools/review_srt.py sub.vi.srt --raw sub.raw.srt --video video.mp4 \\
        --ai --context "Nhân vật chính là nữ, xưng Cô/Chị/Em"

    # Apply changes atomically (creates .bak backup):
    python tools/review_srt.py sub.vi.srt --raw sub.raw.srt --ai --apply
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from vietsub import redaction, srt_utils
from vietsub.core import srt_review
from vietsub.editor import renderer


def _format_ms(ms: int) -> str:
    total_sec, millis = divmod(max(0, int(ms)), 1000)
    minutes, seconds = divmod(total_sec, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{millis:03d}"
    return f"{minutes:02d}:{seconds:02d}.{millis:03d}"


def _parse_pronoun_args(items: list[str] | None) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for raw in items or []:
        if "=" not in raw:
            raise ValueError(f"Tham số --pronoun không hợp lệ ({raw!r}); dùng dạng 'Cũ=Mới', ví dụ 'Anh=Cô'.")
        src, dst = raw.split("=", 1)
        src, dst = src.strip(), dst.strip()
        if not src or not dst:
            raise ValueError(f"Tham số --pronoun không được để trống: {raw!r}.")
        mapping[src] = dst
    return mapping


def _probe_video_duration_ms(video_path: str | None) -> int | None:
    if not video_path:
        return None
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None
    info = renderer.probe_media(ffprobe, video_path)
    duration = float(info.get("duration") or 0)
    return round(duration * 1000) if duration > 0 else None


def _build_ai_caller(args: argparse.Namespace):
    """Build a callable(messages) -> str using explicit overrides or existing app_config.json."""
    if args.base_url or args.model:
        api_key = os.environ.get(args.api_key_env, "").strip()
        if not args.base_url or not args.model:
            raise ValueError("Khi ghi đè API thủ công cần truyền đủ cả --base-url và --model.")
        runtime_config = {
            "provider": "openai_compatible",
            "label": "OpenAI-compatible CLI",
            "base_url": args.base_url.strip(),
            "model": args.model.strip(),
            "api_key": api_key,
            "glossary": {},
        }
        import app as vietsub_app

        def call_api(messages):
            return vietsub_app.call_openai_compatible_api(
                runtime_config, messages, max_tokens=4096, stream=False, timeout=90.0
            )

        return runtime_config, call_api

    import app as vietsub_app

    runtime_config = vietsub_app.get_translation_runtime_config(require_ready=True)
    if runtime_config.get("provider") == "notebook":
        raise ValueError(
            "Cấu hình dịch hiện tại là Gemini Notebook; --ai cần API dịch (DeepSeek / OpenRouter / OpenAI-compatible) "
            "trong app_config.json hoặc truyền --base-url / --model / --api-key-env."
        )

    def call_api(messages):
        return vietsub_app.call_openai_compatible_api(
            runtime_config, messages, max_tokens=4096, stream=False, timeout=90.0
        )

    return runtime_config, call_api


def _print_report(report: dict[str, Any], *, applied: bool, target_path: str) -> None:
    diag = report["diagnostics"]
    print(f"=== VietSub SRT Review ({'APPLIED' if applied else 'DRY-RUN PREVIEW'}) ===")
    print(f"Target: {target_path} | Cues: {len(report['cues'])} | Modified: {len(report['changes'])} | Appended: {len(report['appended'])}")
    print(
        "Diagnostics: "
        f"interjections={len(diag['interjection_cues'])}, "
        f"lowercase_starts={len(diag['lowercase_start_cues'])}, "
        f"dense_tts={len(diag['dense_tts_cues'])}, "
        f"truncated={len(diag['truncated_cues'])}, "
        f"unmatched_raw={len(diag['unmatched_raw_cues'])}"
    )
    if diag.get("missing_tail"):
        tail = diag["missing_tail"]
        print(
            f"  [!] Missing trailing segment: {_format_ms(tail['last_cue_end_ms'])} -> "
            f"{_format_ms(tail['video_duration_ms'])} (gap {tail['gap_ms'] / 1000:.1f}s)"
        )
    if diag["interjection_cues"]:
        sample = ", ".join(f"#{item['index']}({item['text']})" for item in diag["interjection_cues"][:8])
        print(f"  [i] Pure interjections skipped by TTS: {sample}")
    if report["changes"]:
        print("\n--- Proposed cue edits ---")
        for ch in report["changes"]:
            reasons = ", ".join(ch.get("reasons") or [])
            print(f"  #{ch['index']} [{_format_ms(ch['start_ms'])} --> {_format_ms(ch['end_ms'])}] ({reasons})")
            print(f"    - {ch['before']}")
            print(f"    + {ch['after']}")
    if report["appended"]:
        print("\n--- Appended trailing cues ---")
        for cue in report["appended"]:
            print(f"  #{cue['index']} [{_format_ms(cue['start_ms'])} --> {_format_ms(cue['end_ms'])}] ({cue.get('reason', 'appended')})")
            print(f"    + {cue['text']}")
    if report["notes"]:
        print("\n--- AI Notes ---")
        for note in report["notes"]:
            print(f"  * {note}")
    if not applied:
        print("\n(Dry-run: no files were modified. Pass --apply or --output <path> to write.)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Rà soát, chuẩn hóa và gọi AI chỉnh ngữ cảnh cho file phụ đề SRT.")
    parser.add_argument("srt_path", help="Đường dẫn tới file phụ đề tiếng Việt (.srt).")
    parser.add_argument("--raw", dest="raw_srt", default="", help="Đường dẫn file SRT gốc (để đối chiếu ngữ cảnh & đoạn cuối thiếu).")
    parser.add_argument("--video", dest="video_path", default="", help="Đường dẫn file video để kiểm tra đoạn thoại cuối thiếu (dùng ffprobe).")
    parser.add_argument("--duration-ms", type=int, default=0, help="Thời lượng video (ms) nếu không truyền --video.")
    parser.add_argument("--ai", action="store_true", help="Gọi API dịch đã cấu hình để rà xưng hô, viết hoa và lấp đoạn thoại thiếu.")
    parser.add_argument("--context", default="", help="Ghi chú ngữ cảnh (ví dụ giới tính nhân vật, cách xưng hô).")
    parser.add_argument("--pronoun", action="append", default=[], help="Thay đại từ theo cặp 'Cũ=Mới' (có thể truyền nhiều lần).")
    parser.add_argument("--no-capitalize", action="store_true", help="Không tự viết hoa chữ cái đầu mỗi cue.")
    parser.add_argument("--case", choices=srt_review.CASE_MODES, default="original", help="Chuyển kiểu chữ hiển thị (upper/lower/sentence/title).")
    parser.add_argument("--base-url", default="", help="Ghi đè OpenAI-compatible Base URL (tuỳ chọn).")
    parser.add_argument("--model", default="", help="Ghi đè tên model (tuỳ chọn).")
    parser.add_argument("--api-key-env", default="VIETSUB_API_KEY", help="Biến môi trường chứa API key khi dùng --base-url.")
    parser.add_argument("--dry-run", action="store_true", help="Chỉ xem trước thay đổi, không ghi đè (mặc định).")
    parser.add_argument("--apply", action="store_true", help="Ghi đè file SRT gốc (có tạo bản sao lưu .bak).")
    parser.add_argument("--output", default="", help="Ghi kết quả ra file SRT mới thay vì ghi đè file gốc.")
    parser.add_argument("--json", action="store_true", help="Xuất báo cáo dạng JSON.")
    return parser


def run_cli(argv: list[str] | None = None, *, ai_caller=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.apply and args.dry_run:
        raise ValueError("Không thể dùng đồng thời --apply và --dry-run.")

    srt_path = os.path.abspath(args.srt_path)
    cues = srt_utils.read_srt_file(srt_path)
    raw_cues = srt_utils.read_srt_file(os.path.abspath(args.raw_srt), allow_empty=True) if args.raw_srt else None
    video_duration_ms = args.duration_ms if args.duration_ms > 0 else _probe_video_duration_ms(args.video_path or None)
    pronoun_map = _parse_pronoun_args(args.pronoun) or None
    capitalize = not args.no_capitalize

    if args.ai:
        if ai_caller is not None:
            runtime_config, call_api = {"label": "custom", "model": "custom", "glossary": {}}, ai_caller
        else:
            runtime_config, call_api = _build_ai_caller(args)
        style_note = (runtime_config.get("glossary") or {}).get("style_note", "") if isinstance(runtime_config, dict) else ""
        report = srt_review.review_cues_with_ai(
            cues,
            call_api,
            raw_cues=raw_cues,
            video_duration_ms=video_duration_ms,
            context_note=args.context,
            style_note=style_note,
            capitalize_start=capitalize,
            pronoun_map=pronoun_map,
        )
        report["provider"] = runtime_config.get("label", "") if isinstance(runtime_config, dict) else ""
        report["model"] = runtime_config.get("model", "") if isinstance(runtime_config, dict) else ""
    else:
        normalized, changes = srt_review.normalize_cues(
            cues,
            capitalize_start=capitalize,
            fix_spacing=True,
            pronoun_map=pronoun_map,
        )
        diagnostics = srt_review.analyze_dialogue(normalized, video_duration_ms=video_duration_ms, raw_cues=raw_cues)
        report = {
            "cues": normalized,
            "changes": changes,
            "appended": [],
            "notes": [],
            "diagnostics": diagnostics,
            "provider": "",
            "model": "",
        }

    if args.case != "original":
        for cue in report["cues"]:
            cue["text"] = srt_review.apply_case_mode(cue["text"], args.case)

    should_write = bool(args.apply or args.output)
    target_path = os.path.abspath(args.output) if args.output else srt_path
    if should_write:
        srt_utils.write_srt_atomic(target_path, report["cues"], backup=(target_path == srt_path))

    report["applied"] = should_write
    report["dry_run"] = not should_write
    report["target_path"] = target_path

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        _print_report(report, applied=should_write, target_path=target_path)
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        return run_cli(argv)
    except (ValueError, OSError, RuntimeError, srt_utils.SrtSyntaxError) as error:
        print(f"Error: {redaction.redact_error(error)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
