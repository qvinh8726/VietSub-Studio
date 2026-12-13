"""End-to-end v4 visual renderer implementing ``ISubtitleRendererV4``."""
from __future__ import annotations

import json
import logging
import math
import os
import shutil
import subprocess
import tempfile
import time
from collections.abc import Mapping
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Event, Thread
from typing import cast

from vietsub.v4.contracts.project import ProjectV4, RenderState, VideoMeta
from vietsub.v4.interfaces.visual import ISubtitleRendererV4, ProgressFn
from vietsub.v4.visual.ass_engine import AssSubtitleEngine
from vietsub.v4.visual.mask_engine import (
    DynamicMaskGenerator,
    FfmpegVisualFilterBuilder,
    HardwareEncoderDetector,
)
from vietsub.v4.visual.ocr_tracker import ZoneMaskMode
from vietsub.v4.visual.paths import validate_input_file, validate_output_path

_LOG = logging.getLogger(__name__)


def _notify(callback: ProgressFn | None, pct: float, message: str) -> None:
    if callback is not None:
        callback(max(0.0, min(100.0, pct)), message)


def probe_video_meta(video_path: str | os.PathLike[str], *, ffprobe_path: str | None = None) -> VideoMeta:
    """Inspect video resolution, fps, and duration via FFprobe."""
    resolved = validate_input_file(video_path, field="source_video_path")
    binary = ffprobe_path or shutil.which("ffprobe")
    if not binary:
        raise RuntimeError("FFprobe executable not found on PATH.")
    cmd = [
        binary,
        "-v",
        "error",
        "-show_streams",
        "-show_format",
        "-of",
        "json",
        str(resolved),
    ]
    completed = subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if completed.returncode != 0:
        raise RuntimeError(f"FFprobe failed: {completed.stderr.strip()[:500]}")
    payload = json.loads(completed.stdout)
    return parse_ffprobe_payload(payload)


def parse_ffprobe_payload(payload: object) -> VideoMeta:
    if not isinstance(payload, dict):
        return VideoMeta(width=1920, height=1080, fps=30.0, duration_ms=1000)
    mapping = cast("dict[str, object]", payload)
    streams_raw = mapping.get("streams")
    streams: list[object] = list(cast("list[object]", streams_raw)) if isinstance(streams_raw, list) else []
    video_stream: dict[str, object] = {}
    audio_stream: dict[str, object] = {}
    for item in streams:
        if isinstance(item, dict):
            entry = cast("dict[str, object]", item)
            ctype = entry.get("codec_type")
            if ctype == "video" and not video_stream:
                video_stream = entry
            elif ctype == "audio" and not audio_stream:
                audio_stream = entry

    width = _safe_int(video_stream.get("width"), 1920)
    height = _safe_int(video_stream.get("height"), 1080)
    fps = _parse_frame_rate(video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate"))
    fmt_raw = mapping.get("format")
    fmt: dict[str, object] = cast("dict[str, object]", fmt_raw) if isinstance(fmt_raw, dict) else {}
    dur_sec = _safe_float(video_stream.get("duration") or fmt.get("duration"), 0.0)
    duration_ms = max(0, round(dur_sec * 1000.0))
    sample_rate = _safe_int(audio_stream.get("sample_rate"), 48000)
    if sample_rate != 0 and sample_rate < 8000:
        sample_rate = 48000
    meta = VideoMeta(
        width=max(0, min(16384, width)),
        height=max(0, min(16384, height)),
        fps=max(0.0, min(240.0, fps)),
        duration_ms=duration_ms,
        audio_sample_rate=min(192000, sample_rate),
    )
    meta.validate()
    return meta


def _parse_frame_rate(raw: object) -> float:
    if not isinstance(raw, str) or not raw:
        return 30.0
    if "/" in raw:
        num_s, _, den_s = raw.partition("/")
        num = _safe_float(num_s, 30.0)
        den = _safe_float(den_s, 1.0)
        rate = num / den if den > 0 else 30.0
    else:
        rate = _safe_float(raw, 30.0)
    return rate if math.isfinite(rate) and 0.1 <= rate <= 240.0 else 30.0


def _safe_int(value: object, default: int) -> int:
    try:
        return int(str(value))
    except (ValueError, TypeError):
        return default


def _safe_float(value: object, default: float) -> float:
    try:
        parsed = float(str(value))
        return parsed if math.isfinite(parsed) else default
    except (ValueError, TypeError):
        return default


class SubtitleRendererV4(ISubtitleRendererV4):
    """Full v4 ASS generator and FFmpeg ``maskedmerge`` + subtitle video renderer."""

    def __init__(
        self,
        *,
        ass_engine: AssSubtitleEngine | None = None,
        mask_generator: DynamicMaskGenerator | None = None,
        filter_builder: FfmpegVisualFilterBuilder | None = None,
        encoder_detector: HardwareEncoderDetector | None = None,
        ffmpeg_path: str | None = None,
        ffprobe_path: str | None = None,
        fonts_dir: str | os.PathLike[str] | None = None,
        preferred_encoder: str = "auto",
        zone_mode_overrides: Mapping[str, ZoneMaskMode] | None = None,
    ) -> None:
        self.ass_engine = ass_engine or AssSubtitleEngine()
        self.mask_generator = mask_generator or DynamicMaskGenerator()
        self.encoder_detector = encoder_detector or HardwareEncoderDetector()
        self.filter_builder = filter_builder or FfmpegVisualFilterBuilder(
            mask_generator=self.mask_generator,
            encoder_detector=self.encoder_detector,
        )
        self._ffmpeg_path = ffmpeg_path
        self._ffprobe_path = ffprobe_path
        self._fonts_dir = Path(fonts_dir) if fonts_dir is not None else None
        self._preferred_encoder = preferred_encoder
        self._zone_mode_overrides = dict(zone_mode_overrides) if zone_mode_overrides else None

    def generate_ass(self, project: ProjectV4, output_ass_path: str) -> str:
        """Write an injection-safe UTF-8-BOM ASS file from ``project``."""
        return self.ass_engine.write_ass_file(project, output_ass_path)

    def render_video(
        self,
        project: ProjectV4,
        output_path: str,
        *,
        extra_audio_path: str | os.PathLike[str] | None = None,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> RenderState:
        """Render masked + subtitled video via ``-filter_complex_script`` and return ``RenderState``."""
        project.validate()
        if cancel is not None and cancel.is_set():
            return RenderState(status="cancelled", progress_pct=0.0, phase="cancelled")

        ffmpeg_bin = self._ffmpeg_path or shutil.which("ffmpeg")
        if not ffmpeg_bin:
            return RenderState(
                status="error",
                progress_pct=0.0,
                phase="init",
                error="FFmpeg executable not found on PATH.",
            )

        try:
            source_path = validate_input_file(project.source_video_path, field="source_video_path")
            target_path = validate_output_path(output_path, field="output_path")
            resolved_extra_audio = (
                validate_input_file(extra_audio_path, field="extra_audio_path")
                if extra_audio_path is not None
                else None
            )
            target_path.parent.mkdir(parents=True, exist_ok=True)
            video_meta = self._resolve_video_meta(project, source_path)
            return self._execute_render(
                project=project,
                video_meta=video_meta,
                source_path=source_path,
                target_path=target_path,
                extra_audio_path=resolved_extra_audio,
                ffmpeg_bin=ffmpeg_bin,
                cancel=cancel,
                on_progress=on_progress,
            )
        except _RenderCancelled:
            return RenderState(status="cancelled", progress_pct=0.0, phase="cancelled")
        except Exception as exc:  # noqa: BLE001 — surface render failure in RenderState contract
            return RenderState(
                status="error",
                progress_pct=0.0,
                phase="error",
                error=str(exc)[:3800],
            )

    def _resolve_video_meta(self, project: ProjectV4, source_path: Path) -> VideoMeta:
        meta = project.video_meta
        if meta.width > 0 and meta.height > 0 and meta.duration_ms > 0:
            return meta
        probed = probe_video_meta(source_path, ffprobe_path=self._ffprobe_path)
        return VideoMeta(
            width=meta.width or probed.width,
            height=meta.height or probed.height,
            fps=meta.fps or probed.fps or 30.0,
            duration_ms=meta.duration_ms or probed.duration_ms,
            audio_sample_rate=meta.audio_sample_rate or probed.audio_sample_rate,
        )

    def _execute_render(
        self,
        *,
        project: ProjectV4,
        video_meta: VideoMeta,
        source_path: Path,
        target_path: Path,
        extra_audio_path: Path | None,
        ffmpeg_bin: str,
        cancel: Event | None,
        on_progress: ProgressFn | None,
    ) -> RenderState:
        with tempfile.TemporaryDirectory(prefix="vietsub-v4-visual-") as tmp_dir_str:
            work_dir = Path(tmp_dir_str)
            _check_cancel(cancel)
            _notify(on_progress, 5.0, "Generating ASS subtitle script")
            ass_path: Path | None = None
            if project.cues:
                ass_file = work_dir / "subtitles.ass"
                self.generate_ass(project, str(ass_file))
                ass_path = ass_file

            _check_cancel(cancel)
            _notify(on_progress, 12.0, "Compiling multi-zone mask timeline")
            spec = self.filter_builder.build_full_filtergraph(
                video_meta,
                project.blur_zones,
                project.cues,
                ass_path=ass_path,
                fonts_dir=self._fonts_dir,
                zone_mode_overrides=self._zone_mode_overrides,
            )

            mask_assets = self.mask_generator.generate_mask_assets(
                spec.timeline,
                work_dir,
                ffmpeg_path=ffmpeg_bin,
                cancel=cancel,
                on_progress=lambda pct, msg: _notify(on_progress, 12.0 + pct * 0.25, msg),
            )
            _check_cancel(cancel)

            script_path = self.filter_builder.write_filter_script(spec.filtergraph, work_dir)
            encoder_choice = self.encoder_detector.select_best(
                ffmpeg_bin,
                width=video_meta.width,
                height=video_meta.height,
                preferred=self._preferred_encoder,
            )

            temp_output = target_path.parent / f".v4-render-{os.getpid()}-{target_path.name}"
            cmd = self.filter_builder.build_ffmpeg_command(
                ffmpeg_path=ffmpeg_bin,
                source_video_path=source_path,
                mask_assets=mask_assets,
                filter_script_path=script_path,
                output_path=temp_output,
                encoder_choice=encoder_choice,
                output_pad=spec.output_pad,
                extra_audio_path=extra_audio_path,
                mute_audio=(project.audio_config.audio_mode == "mute" and extra_audio_path is None),
            )

            _notify(on_progress, 40.0, f"Encoding video with {encoder_choice.encoder}")
            duration_s = max(0.1, spec.timeline.duration_ms / 1000.0)
            try:
                _run_cancellable_ffmpeg(
                    cmd,
                    duration_s=duration_s,
                    cancel=cancel,
                    on_progress=on_progress,
                )
                os.replace(temp_output, target_path)
            finally:
                if temp_output.exists():
                    try:
                        temp_output.unlink()
                    except OSError as cleanup_err:
                        _LOG.debug("Failed to remove temporary render file %s: %s", temp_output, cleanup_err)

        _notify(on_progress, 100.0, "Render completed")
        state = RenderState(
            status="success",
            progress_pct=100.0,
            output_path=str(target_path),
            error="",
            phase="done",
            encoder=encoder_choice.encoder,
        )
        state.validate()
        return state


class _RenderCancelled(RuntimeError):
    """Internal sentinel raised when the caller signals cancellation."""


def _check_cancel(cancel: Event | None) -> None:
    if cancel is not None and cancel.is_set():
        raise _RenderCancelled("Render cancelled by caller.")


def _run_cancellable_ffmpeg(
    cmd: list[str],
    *,
    duration_s: float,
    cancel: Event | None,
    on_progress: ProgressFn | None,
    timeout_s: float = 3600.0,
) -> None:
    _check_cancel(cancel)
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    queue: Queue[str] = Queue(maxsize=1024)
    tail: list[str] = []

    def _reader() -> None:
        stdout = proc.stdout
        if stdout is None:
            return
        try:
            for line in stdout:
                try:
                    queue.put_nowait(line[:4096])
                except Full:
                    _LOG.debug("Dropping FFmpeg progress line because consumer queue is full.")
        finally:
            stdout.close()

    thread = Thread(target=_reader, daemon=True)
    thread.start()
    deadline = time.monotonic() + timeout_s
    try:
        while proc.poll() is None or thread.is_alive() or not queue.empty():
            _check_cancel(cancel)
            if time.monotonic() > deadline:
                raise TimeoutError("FFmpeg render exceeded timeout.")
            try:
                line = queue.get(timeout=0.1).strip()
            except Empty:
                continue
            tail.append(line)
            if len(tail) > 40:
                del tail[:-40]
            _emit_ffmpeg_progress(line, duration_s, on_progress)
        rc = proc.wait(timeout=5)
        if rc != 0:
            raise RuntimeError("FFmpeg render failed: " + "\n".join(tail)[-3000:])
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3)
        thread.join(timeout=2)


def _emit_ffmpeg_progress(line: str, duration_s: float, on_progress: ProgressFn | None) -> None:
    if on_progress is None:
        return
    key, sep, raw = line.partition("=")
    if not sep:
        return
    if key in ("out_time_us", "out_time_ms"):
        try:
            elapsed_s = max(0.0, float(raw) / 1_000_000.0)
        except ValueError:
            return
        pct = min(99.5, 40.0 + (elapsed_s / duration_s) * 59.5)
        _notify(on_progress, round(pct, 1), f"Encoding {elapsed_s:.1f}s / {duration_s:.1f}s")


__all__ = [
    "SubtitleRendererV4",
    "parse_ffprobe_payload",
    "probe_video_meta",
]
