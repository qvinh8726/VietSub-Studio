"""Dynamic adaptive blur mask generator and FFmpeg ``maskedmerge`` filter builder.

Uses lightweight grayscale alpha mask videos (10-15 fps) + FFmpeg ``maskedmerge`` and
``-filter_complex_script`` — strictly avoiding per-cue ``enable='between(t,...)'`` chains
that overflow Windows command-line limits on long videos.
"""
from __future__ import annotations

import math
import os
import shutil
import subprocess
import threading
from collections import OrderedDict
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event

from vietsub.v4.contracts.project import BlurZone, CueV4, MaskType, VideoMeta
from vietsub.v4.ffmpeg_compat import AAC_FAST_ARGS, filter_complex_file_flag
from vietsub.v4.interfaces.visual import (
    IDynamicMaskBuilder,
    MaskPreviewResult,
    ProgressFn,
)
from vietsub.v4.visual.ocr_tracker import (
    DEFAULT_FADE_MS,
    DEFAULT_FEATHER_PX,
    DEFAULT_HYSTERESIS_MS,
    MultiZoneMaskResolver,
    PixelBox,
    ResolvedZoneSpan,
    ZoneMaskMode,
)
from vietsub.v4.visual.paths import (
    atomic_write_bytes,
    atomic_write_text,
    escape_ffmpeg_filter_path,
    validate_output_path,
)

DEFAULT_MASK_FPS = 12.0
MIN_MASK_FPS = 10.0
MAX_MASK_FPS = 15.0
DEFAULT_MAX_MASK_DIM = 480
ENCODER_PROBE_SIZE = 256
ENCODER_PRIORITY: tuple[str, ...] = ("h264_nvenc", "h264_qsv", "h264_amf", "libx264")

EncoderProbeFn = Callable[[str, str], bool]


@dataclass(frozen=True)
class MaskInterval:
    """One hysteresis-processed alpha mask interval in source pixel coordinates."""

    zone_id: str
    start_ms: int
    end_ms: int
    bbox: PixelBox
    feather_px: int = DEFAULT_FEATHER_PX
    fade_in_ms: int = DEFAULT_FADE_MS
    fade_out_ms: int = DEFAULT_FADE_MS
    max_alpha: int = 255
    is_static: bool = False
    bridged_from_hysteresis: bool = False


@dataclass(frozen=True)
class MaskLayerSpec:
    """One blur/solid layer sharing the same FFmpeg filter parameters and one mask stream."""

    layer_index: int
    mask_type: MaskType
    blur_sigma: float
    solid_color: str
    solid_opacity: float
    zone_ids: tuple[str, ...]
    intervals: tuple[MaskInterval, ...]
    is_static_only: bool
    duration_ms: int


@dataclass(frozen=True)
class MaskTimeline:
    """Compiled multi-zone mask plan ready for frame rasterization and filtergraph building."""

    video_width: int
    video_height: int
    video_fps: float
    duration_ms: int
    mask_width: int
    mask_height: int
    mask_fps: float
    layers: tuple[MaskLayerSpec, ...]
    active_zone_count: int
    dynamic_zone_count: int
    hysteresis_bridge_count: int = 0
    warnings: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class GeneratedMaskAsset:
    """One materialized mask file (PGM for static layers or MP4 for dynamic layers)."""

    layer_index: int
    path: Path
    is_static_image: bool
    width: int
    height: int
    fps: float
    frame_count: int
    duration_ms: int = 0


@dataclass(frozen=True)
class EncoderChoice:
    """Selected H.264 video encoder and FFmpeg quality arguments."""

    encoder: str
    args: tuple[str, ...]
    availability: dict[str, bool]
    warnings: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class FullFiltergraphSpec:
    """Complete FFmpeg video filtergraph alongside layer metadata and mask input mapping."""

    filtergraph: str
    output_pad: str
    timeline: MaskTimeline
    mask_layer_indices: tuple[int, ...]
    warnings: tuple[str, ...] = field(default_factory=tuple)


def compute_mask_dimensions(
    video_width: int,
    video_height: int,
    *,
    max_dim: int = DEFAULT_MAX_MASK_DIM,
) -> tuple[int, int]:
    """Compute lightweight even mask dimensions preserving video aspect ratio."""
    src_w = max(2, int(video_width))
    src_h = max(2, int(video_height))
    limit = max(32, int(max_dim))
    longest = max(src_w, src_h)
    if longest <= limit:
        return (src_w + src_w % 2, src_h + src_h % 2)
    scale = limit / longest
    mw = max(16, round(src_w * scale) // 2 * 2)
    mh = max(16, round(src_h * scale) // 2 * 2)
    return (mw, mh)


def clamp_mask_fps(mask_fps: float) -> float:
    return max(MIN_MASK_FPS, min(MAX_MASK_FPS, float(mask_fps)))


def _boxes_are_near(first: PixelBox, second: PixelBox, threshold_px: float) -> bool:
    if first.intersection_area(second) > 0:
        return True
    return first.edge_distance(second) <= threshold_px


def apply_temporal_hysteresis(
    spans: Sequence[ResolvedZoneSpan],
    *,
    default_hysteresis_ms: int = DEFAULT_HYSTERESIS_MS,
    default_fade_ms: int = DEFAULT_FADE_MS,
) -> tuple[list[MaskInterval], int]:
    """Bridge short gaps (< ``hysteresis_ms``) between spatially near spans to eliminate flicker."""
    if not spans:
        return [], 0

    static_intervals: list[MaskInterval] = []
    by_zone: dict[str, list[ResolvedZoneSpan]] = {}
    for span in spans:
        max_alpha = _span_max_alpha(span)
        if span.mode == "static":
            static_intervals.append(
                MaskInterval(
                    zone_id=span.zone_id,
                    start_ms=span.start_ms,
                    end_ms=span.end_ms,
                    bbox=span.bbox,
                    feather_px=span.feather_px,
                    fade_in_ms=0,
                    fade_out_ms=0,
                    max_alpha=max_alpha,
                    is_static=True,
                )
            )
        else:
            by_zone.setdefault(span.zone_id, []).append(span)

    dynamic_intervals: list[MaskInterval] = []
    bridge_count = 0
    for zone_spans in by_zone.values():
        ordered = sorted(zone_spans, key=lambda item: (item.start_ms, item.end_ms))
        zone_out, zone_bridges = _hysteresis_for_zone(
            ordered,
            default_hysteresis_ms=default_hysteresis_ms,
            default_fade_ms=default_fade_ms,
        )
        dynamic_intervals.extend(zone_out)
        bridge_count += zone_bridges

    combined = static_intervals + dynamic_intervals
    combined.sort(key=lambda item: (0 if item.is_static else 1, item.start_ms, item.end_ms, item.zone_id))
    return combined, bridge_count


def _span_max_alpha(span: ResolvedZoneSpan) -> int:
    if span.mask_type == "solid_bar":
        return max(0, min(255, round(span.solid_opacity * 255)))
    return 255


def _hysteresis_for_zone(
    ordered: Sequence[ResolvedZoneSpan],
    *,
    default_hysteresis_ms: int,
    default_fade_ms: int,
) -> tuple[list[MaskInterval], int]:
    result: list[MaskInterval] = []
    bridges = 0
    for span in ordered:
        fade_ms = span.fade_ms if span.fade_ms >= 0 else default_fade_ms
        current = MaskInterval(
            zone_id=span.zone_id,
            start_ms=span.start_ms,
            end_ms=span.end_ms,
            bbox=span.bbox,
            feather_px=span.feather_px,
            fade_in_ms=fade_ms,
            fade_out_ms=fade_ms,
            max_alpha=_span_max_alpha(span),
            is_static=False,
        )
        if not result:
            result.append(current)
            continue

        prev = result[-1]
        hyst = span.hysteresis_ms if span.hysteresis_ms >= 0 else default_hysteresis_ms
        gap_ms = current.start_ms - prev.end_ms
        near_threshold = max(32.0, float(max(prev.feather_px, current.feather_px) * 2 + 24))
        if hyst > 0 and gap_ms <= hyst and _boxes_are_near(prev.bbox, current.bbox, near_threshold):
            bridges += 1
            result[-1:] = _merge_or_bridge_pair(prev, current, gap_ms)
        else:
            result.append(current)
    return result, bridges


def _merge_or_bridge_pair(prev: MaskInterval, curr: MaskInterval, gap_ms: int) -> list[MaskInterval]:
    union_box = prev.bbox.union(curr.bbox)
    if prev.bbox.iou(curr.bbox) >= 0.80 or gap_ms < 0:
        merged = MaskInterval(
            zone_id=prev.zone_id,
            start_ms=min(prev.start_ms, curr.start_ms),
            end_ms=max(prev.end_ms, curr.end_ms),
            bbox=union_box,
            feather_px=max(prev.feather_px, curr.feather_px),
            fade_in_ms=prev.fade_in_ms,
            fade_out_ms=curr.fade_out_ms,
            max_alpha=max(prev.max_alpha, curr.max_alpha),
            is_static=False,
            bridged_from_hysteresis=True,
        )
        return [merged]

    updated_prev = MaskInterval(
        zone_id=prev.zone_id,
        start_ms=prev.start_ms,
        end_ms=prev.end_ms,
        bbox=prev.bbox,
        feather_px=prev.feather_px,
        fade_in_ms=prev.fade_in_ms,
        fade_out_ms=0,
        max_alpha=prev.max_alpha,
        is_static=False,
        bridged_from_hysteresis=prev.bridged_from_hysteresis,
    )
    updated_curr = MaskInterval(
        zone_id=curr.zone_id,
        start_ms=curr.start_ms,
        end_ms=curr.end_ms,
        bbox=curr.bbox,
        feather_px=curr.feather_px,
        fade_in_ms=0,
        fade_out_ms=curr.fade_out_ms,
        max_alpha=curr.max_alpha,
        is_static=False,
        bridged_from_hysteresis=False,
    )
    if gap_ms == 0:
        return [updated_prev, updated_curr]
    bridge = MaskInterval(
        zone_id=prev.zone_id,
        start_ms=prev.end_ms,
        end_ms=curr.start_ms,
        bbox=union_box,
        feather_px=max(prev.feather_px, curr.feather_px),
        fade_in_ms=0,
        fade_out_ms=0,
        max_alpha=max(prev.max_alpha, curr.max_alpha),
        is_static=False,
        bridged_from_hysteresis=True,
    )
    return [updated_prev, bridge, updated_curr]


def _smoothstep(u: float) -> float:
    clamped = max(0.0, min(1.0, u))
    return clamped * clamped * (3.0 - 2.0 * clamped)


def compute_interval_alpha(interval: MaskInterval, time_ms: float) -> int:
    """Compute smooth fade-in / fade-out alpha byte ``0..255`` at ``time_ms``."""
    if interval.is_static:
        return interval.max_alpha
    if time_ms < interval.start_ms or time_ms > interval.end_ms:
        return 0
    duration = max(1.0, float(interval.end_ms - interval.start_ms))
    half = duration * 0.5
    fi = min(float(interval.fade_in_ms), half)
    fo = min(float(interval.fade_out_ms), half)
    factor = 1.0
    if fi > 0.0 and time_ms < interval.start_ms + fi:
        factor = min(factor, _smoothstep((time_ms - interval.start_ms) / fi))
    if fo > 0.0 and time_ms > interval.end_ms - fo:
        factor = min(factor, _smoothstep((interval.end_ms - time_ms) / fo))
    return max(0, min(255, round(interval.max_alpha * factor)))


def box_blur_gray_plane(plane: bytearray, width: int, height: int, radius: int) -> bytearray:
    """Pure-stdlib separable O(W*H) box blur on a 1-channel grayscale byte plane."""
    rad = max(0, int(radius))
    if rad == 0 or width < 2 or height < 2:
        return bytearray(plane)
    temp = _box_blur_horizontal(plane, width, height, min(rad, width - 1))
    return _box_blur_vertical(temp, width, height, min(rad, height - 1))


def _box_blur_horizontal(plane: bytearray, width: int, height: int, radius: int) -> bytearray:
    out = bytearray(width * height)
    for y in range(height):
        row_off = y * width
        prefix = [0] * (width + 1)
        acc = 0
        for x in range(width):
            acc += plane[row_off + x]
            prefix[x + 1] = acc
        for x in range(width):
            lo = x - radius if x > radius else 0
            hi = min(width, x + radius + 1)
            out[row_off + x] = (prefix[hi] - prefix[lo]) // (hi - lo)
    return out


def _box_blur_vertical(plane: bytearray, width: int, height: int, radius: int) -> bytearray:
    out = bytearray(width * height)
    prefix = [0] * (height + 1)
    for x in range(width):
        acc = 0
        for y in range(height):
            acc += plane[y * width + x]
            prefix[y + 1] = acc
        for y in range(height):
            lo = y - radius if y > radius else 0
            hi = min(height, y + radius + 1)
            out[y * width + x] = (prefix[hi] - prefix[lo]) // (hi - lo)
    return out


def _build_1d_ramp(start: int, end: int, limit: int, feather: int) -> list[float]:
    length = end - start
    if feather <= 0 or length <= 1:
        return [1.0] * length
    fade_lo = start > 0
    fade_hi = end < limit
    eff = min(feather, max(1, length // 2))
    ramp: list[float] = []
    for idx in range(length):
        factor = 1.0
        if fade_lo and idx < eff:
            factor = min(factor, _smoothstep((idx + 0.5) / eff))
        dist_hi = length - 1 - idx
        if fade_hi and dist_hi < eff:
            factor = min(factor, _smoothstep((dist_hi + 0.5) / eff))
        ramp.append(factor)
    return ramp


def _draw_feathered_rect(
    frame: bytearray,
    frame_w: int,
    frame_h: int,
    box: PixelBox,
    feather_px: int,
    alpha: int,
    *,
    is_first_box: bool,
) -> None:
    if alpha <= 0:
        return
    clamped = box.clamp(frame_w, frame_h)
    x0, y0, x1, y1 = clamped.x, clamped.y, clamped.right, clamped.bottom
    bw = x1 - x0
    rx = _build_1d_ramp(x0, x1, frame_w, feather_px)
    ry = _build_1d_ramp(y0, y1, frame_h, feather_px)
    full_row = bytes(round(alpha * f) for f in rx)

    for dy, fy in enumerate(ry):
        row_off = (y0 + dy) * frame_w + x0
        if fy >= 0.9999:
            row_bytes = full_row
        else:
            scale = alpha * fy
            row_bytes = bytes(round(scale * fx) for fx in rx)

        if is_first_box:
            frame[row_off : row_off + bw] = row_bytes
        else:
            for dx, val in enumerate(row_bytes):
                pos = row_off + dx
                frame[pos] = max(frame[pos], val)


def _scale_box(box: PixelBox, src_w: int, src_h: int, dst_w: int, dst_h: int) -> PixelBox:
    if src_w == dst_w and src_h == dst_h:
        return box.clamp(dst_w, dst_h)
    sx = dst_w / src_w
    sy = dst_h / src_h
    x0 = max(0, min(dst_w - 1, math.floor(box.x * sx)))
    y0 = max(0, min(dst_h - 1, math.floor(box.y * sy)))
    x1 = max(x0 + 1, min(dst_w, math.ceil(box.right * sx)))
    y1 = max(y0 + 1, min(dst_h, math.ceil(box.bottom * sy)))
    return PixelBox(x=x0, y=y0, w=x1 - x0, h=y1 - y0)


def _scale_feather(feather_px: int, src_w: int, dst_w: int) -> int:
    if feather_px <= 0:
        return 0
    if src_w <= dst_w:
        return feather_px
    return max(1, round(feather_px * (dst_w / src_w)))


def _notify(callback: ProgressFn | None, pct: float, message: str) -> None:
    if callback is not None:
        callback(max(0.0, min(100.0, pct)), message)


class DynamicMaskGenerator:
    """Compiles multi-zone masks with temporal hysteresis, smooth fade, and edge feathering.

    Renders lightweight grayscale alpha mask frames using pure stdlib (zero mandatory
    dependencies) and streams them to FFmpeg to build compact mask assets inside a
    temporary working directory.
    """

    def __init__(
        self,
        *,
        resolver: MultiZoneMaskResolver | None = None,
        mask_fps: float = DEFAULT_MASK_FPS,
        max_mask_dim: int = DEFAULT_MAX_MASK_DIM,
        default_hysteresis_ms: int = DEFAULT_HYSTERESIS_MS,
        default_fade_ms: int = DEFAULT_FADE_MS,
        frame_cache_size: int = 512,
    ) -> None:
        self.resolver = resolver or MultiZoneMaskResolver()
        self.mask_fps = clamp_mask_fps(mask_fps)
        self.max_mask_dim = max(32, int(max_mask_dim))
        self.default_hysteresis_ms = max(0, int(default_hysteresis_ms))
        self.default_fade_ms = max(0, int(default_fade_ms))
        self._frame_cache_size = max(16, int(frame_cache_size))

    def build_timeline(
        self,
        video_meta: VideoMeta,
        blur_zones: Sequence[BlurZone],
        cues: Sequence[CueV4],
        *,
        zone_mode_overrides: Mapping[str, ZoneMaskMode] | None = None,
    ) -> MaskTimeline:
        """Compile blur zones and cues into a ``MaskTimeline`` with hysteresis applied."""
        width = video_meta.width if video_meta.width > 0 else 1920
        height = video_meta.height if video_meta.height > 0 else 1080
        video_fps = video_meta.fps if video_meta.fps > 0 else 30.0
        cue_max = max((cue.end_ms for cue in cues), default=0)
        duration_ms = max(video_meta.duration_ms, cue_max, 1000)
        mask_w, mask_h = compute_mask_dimensions(width, height, max_dim=self.max_mask_dim)

        enabled = [zone for zone in blur_zones if zone.enabled]
        dynamic_count = sum(1 for zone in enabled if zone.mode == "dynamic")
        spans, warnings = self.resolver.resolve(
            video_meta, blur_zones, cues, zone_mode_overrides=zone_mode_overrides
        )
        layers, total_bridges = _group_spans_into_layers(
            spans,
            duration_ms=duration_ms,
            default_hysteresis_ms=self.default_hysteresis_ms,
            default_fade_ms=self.default_fade_ms,
        )
        return MaskTimeline(
            video_width=width,
            video_height=height,
            video_fps=video_fps,
            duration_ms=duration_ms,
            mask_width=mask_w,
            mask_height=mask_h,
            mask_fps=self.mask_fps,
            layers=tuple(layers),
            active_zone_count=len(enabled),
            dynamic_zone_count=dynamic_count,
            hysteresis_bridge_count=total_bridges,
            warnings=tuple(warnings),
        )

    def render_layer_frame(
        self,
        timeline: MaskTimeline,
        layer: MaskLayerSpec,
        time_ms: float,
        *,
        scaled_intervals: Sequence[tuple[MaskInterval, PixelBox, int]] | None = None,
        cache: OrderedDict[tuple[tuple[int, int, int, int, int, int], ...], bytes] | None = None,
        blank_frame: bytes | None = None,
    ) -> bytes:
        """Rasterize one grayscale ``mask_width x mask_height`` alpha frame at ``time_ms``."""
        prepared = scaled_intervals if scaled_intervals is not None else _prescale_layer_intervals(timeline, layer)
        active: list[tuple[PixelBox, int, int]] = []
        for interval, sbox, sfeather in prepared:
            alpha = compute_interval_alpha(interval, time_ms)
            if alpha > 0:
                active.append((sbox, sfeather, alpha))
        if not active:
            return blank_frame if blank_frame is not None else bytes(timeline.mask_width * timeline.mask_height)

        key = tuple((box.x, box.y, box.w, box.h, feather, alpha) for box, feather, alpha in active)
        if cache is not None and key in cache:
            cache.move_to_end(key)
            return cache[key]

        buf = bytearray(timeline.mask_width * timeline.mask_height)
        for idx, (box, feather, alpha) in enumerate(active):
            _draw_feathered_rect(
                buf,
                timeline.mask_width,
                timeline.mask_height,
                box,
                feather,
                alpha,
                is_first_box=(idx == 0),
            )
        rendered = bytes(buf)
        if cache is not None:
            cache[key] = rendered
            while len(cache) > self._frame_cache_size:
                cache.popitem(last=False)
        return rendered

    def iter_layer_frames(
        self,
        timeline: MaskTimeline,
        layer: MaskLayerSpec,
        *,
        cancel: Event | None = None,
    ) -> Iterator[bytes]:
        """Yield raw grayscale frames for ``layer`` at ``timeline.mask_fps``."""
        frame_count = max(1, math.ceil((timeline.duration_ms / 1000.0) * timeline.mask_fps) + 1)
        prepared = _prescale_layer_intervals(timeline, layer)
        cache: OrderedDict[tuple[tuple[int, int, int, int, int, int], ...], bytes] = OrderedDict()
        blank = bytes(timeline.mask_width * timeline.mask_height)
        step_ms = 1000.0 / timeline.mask_fps

        if layer.is_static_only:
            yield self.render_layer_frame(
                timeline, layer, 0.0, scaled_intervals=prepared, cache=cache, blank_frame=blank
            )
            return

        for frame_idx in range(frame_count):
            if cancel is not None and cancel.is_set():
                return
            t_ms = (frame_idx + 0.5) * step_ms
            yield self.render_layer_frame(
                timeline, layer, t_ms, scaled_intervals=prepared, cache=cache, blank_frame=blank
            )

    def generate_mask_assets(
        self,
        timeline: MaskTimeline,
        work_dir: str | os.PathLike[str],
        *,
        ffmpeg_path: str | None = None,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> list[GeneratedMaskAsset]:
        """Write static PGM or lightweight H.264 grayscale mask videos inside ``work_dir``."""
        base_dir = Path(work_dir)
        assets: list[GeneratedMaskAsset] = []
        total_layers = max(1, len(timeline.layers))

        for pos, layer in enumerate(timeline.layers):
            if cancel is not None and cancel.is_set():
                break
            if layer.mask_type == "delogo" and layer.is_static_only:
                continue
            if layer.is_static_only:
                asset = self._write_static_pgm(timeline, layer, base_dir / f"mask_layer_{layer.layer_index}.pgm")
            else:
                asset = self._encode_dynamic_mask_video(
                    timeline,
                    layer,
                    base_dir / f"mask_layer_{layer.layer_index}.mp4",
                    ffmpeg_path=ffmpeg_path,
                    cancel=cancel,
                )
            assets.append(asset)
            _notify(
                on_progress,
                round(((pos + 1) / total_layers) * 100.0, 1),
                f"Generated mask asset for layer {layer.layer_index}",
            )
        return assets

    def _write_static_pgm(
        self,
        timeline: MaskTimeline,
        layer: MaskLayerSpec,
        target_path: Path,
    ) -> GeneratedMaskAsset:
        frame = next(self.iter_layer_frames(timeline, layer))
        header = f"P5\n{timeline.mask_width} {timeline.mask_height}\n255\n".encode("ascii")
        written = atomic_write_bytes(target_path, header + frame, prefix=".v4-mask-")
        return GeneratedMaskAsset(
            layer_index=layer.layer_index,
            path=written,
            is_static_image=True,
            width=timeline.mask_width,
            height=timeline.mask_height,
            fps=timeline.mask_fps,
            frame_count=1,
            duration_ms=timeline.duration_ms,
        )

    def _encode_dynamic_mask_video(
        self,
        timeline: MaskTimeline,
        layer: MaskLayerSpec,
        target_path: Path,
        *,
        ffmpeg_path: str | None = None,
        cancel: Event | None = None,
    ) -> GeneratedMaskAsset:
        binary = ffmpeg_path or shutil.which("ffmpeg")
        if not binary:
            raise RuntimeError("FFmpeg executable not found on PATH for dynamic mask video generation.")
        validated = validate_output_path(target_path, field="mask_video_path")
        validated.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            binary,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "gray",
            "-s",
            f"{timeline.mask_width}x{timeline.mask_height}",
            "-r",
            f"{timeline.mask_fps:g}",
            "-i",
            "pipe:0",
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "18",
            "-color_range",
            "pc",
            "-pix_fmt",
            "yuv420p",
            str(validated),
        ]
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        written_frames = 0
        stderr_data = b""
        try:
            stdin = proc.stdin
            if stdin is None:
                raise RuntimeError("Failed to open stdin pipe to FFmpeg mask encoder.")
            for frame in self.iter_layer_frames(timeline, layer, cancel=cancel):
                stdin.write(frame)
                written_frames += 1
            stdin.close()
            stderr_data = proc.stderr.read() if proc.stderr is not None else b""
            rc = proc.wait(timeout=120)
            if cancel is not None and cancel.is_set():
                raise RuntimeError("Dynamic mask generation cancelled.")
            if rc != 0:
                detail = stderr_data.decode("utf-8", errors="replace").strip()[-1000:]
                raise RuntimeError(f"FFmpeg mask encoding failed (exit {rc}): {detail}")
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)
            if proc.stderr is not None:
                proc.stderr.close()

        return GeneratedMaskAsset(
            layer_index=layer.layer_index,
            path=validated,
            is_static_image=False,
            width=timeline.mask_width,
            height=timeline.mask_height,
            fps=timeline.mask_fps,
            frame_count=written_frames,
            duration_ms=timeline.duration_ms,
        )


def _prescale_layer_intervals(
    timeline: MaskTimeline,
    layer: MaskLayerSpec,
) -> list[tuple[MaskInterval, PixelBox, int]]:
    return [
        (
            interval,
            _scale_box(interval.bbox, timeline.video_width, timeline.video_height, timeline.mask_width, timeline.mask_height),
            _scale_feather(interval.feather_px, timeline.video_width, timeline.mask_width),
        )
        for interval in layer.intervals
    ]


def _group_spans_into_layers(
    spans: Sequence[ResolvedZoneSpan],
    *,
    duration_ms: int,
    default_hysteresis_ms: int,
    default_fade_ms: int,
) -> tuple[list[MaskLayerSpec], int]:
    buckets: OrderedDict[tuple[str, bool, float, str, float], list[ResolvedZoneSpan]] = OrderedDict()
    for span in spans:
        # Keep static delogo separated from dynamic delogo so static delogo can use native delogo filter.
        static_flag = (span.mode == "static") if span.mask_type == "delogo" else False
        key = (
            span.mask_type,
            static_flag,
            round(span.blur_sigma, 2),
            span.solid_color.lower(),
            round(span.solid_opacity, 3),
        )
        buckets.setdefault(key, []).append(span)

    layers: list[MaskLayerSpec] = []
    total_bridges = 0
    for idx, ((mask_type_str, _static_flag, blur_sigma, solid_color, solid_opacity), group_spans) in enumerate(
        buckets.items()
    ):
        intervals, bridges = apply_temporal_hysteresis(
            group_spans,
            default_hysteresis_ms=default_hysteresis_ms,
            default_fade_ms=default_fade_ms,
        )
        total_bridges += bridges
        zone_ids = tuple(dict.fromkeys(span.zone_id for span in group_spans))
        is_static_only = all(item.is_static for item in intervals)
        mask_type: MaskType = group_spans[0].mask_type
        _ = mask_type_str
        layers.append(
            MaskLayerSpec(
                layer_index=idx,
                mask_type=mask_type,
                blur_sigma=blur_sigma,
                solid_color=solid_color,
                solid_opacity=solid_opacity,
                zone_ids=zone_ids,
                intervals=tuple(intervals),
                is_static_only=is_static_only,
                duration_ms=duration_ms,
            )
        )
    return layers, total_bridges


class HardwareEncoderDetector:
    """Probes Windows GPU H.264 encoders in priority order: NVENC -> QSV -> AMF -> libx264."""

    def __init__(self, *, probe_fn: EncoderProbeFn | None = None) -> None:
        self._probe_fn = probe_fn or _probe_ffmpeg_encoder
        self._lock = threading.Lock()
        self._cache: dict[tuple[str, int], dict[str, bool]] = {}

    def detect_available(self, ffmpeg_path: str | None, *, refresh: bool = False) -> dict[str, bool]:
        if not ffmpeg_path:
            return {name: False for name in ENCODER_PRIORITY}
        mtime = os.stat(ffmpeg_path).st_mtime_ns if os.path.isfile(ffmpeg_path) else 0
        key = (ffmpeg_path, mtime)
        with self._lock:
            if not refresh and key in self._cache:
                return dict(self._cache[key])
        found = {encoder: self._probe_fn(ffmpeg_path, encoder) for encoder in ENCODER_PRIORITY}
        with self._lock:
            self._cache[key] = dict(found)
        return found

    def select_best(
        self,
        ffmpeg_path: str | None,
        *,
        width: int = 1920,
        height: int = 1080,
        preferred: str = "auto",
        refresh: bool = False,
    ) -> EncoderChoice:
        availability = self.detect_available(ffmpeg_path, refresh=refresh)
        warnings: list[str] = []
        small_frame = min(width, height) < ENCODER_PROBE_SIZE

        if preferred != "auto" and preferred in ENCODER_PRIORITY:
            if availability.get(preferred):
                return EncoderChoice(preferred, encoder_quality_args(preferred), availability, ())
            warnings.append(f"Requested encoder '{preferred}' unavailable; falling back automatically.")

        for candidate in ENCODER_PRIORITY:
            if small_frame and candidate != "libx264":
                continue
            if availability.get(candidate):
                return EncoderChoice(candidate, encoder_quality_args(candidate), availability, tuple(warnings))

        if availability.get("libx264"):
            return EncoderChoice("libx264", encoder_quality_args("libx264"), availability, tuple(warnings))
        raise RuntimeError("No working H.264 encoder found in FFmpeg (checked nvenc, qsv, amf, libx264).")


def encoder_quality_args(encoder: str) -> tuple[str, ...]:
    """Return balanced production encoding flags per H.264 encoder."""
    if encoder == "h264_nvenc":
        return ("-c:v", "h264_nvenc", "-preset", "p4", "-cq", "23")
    if encoder == "h264_qsv":
        return ("-c:v", "h264_qsv", "-preset", "medium", "-global_quality", "23")
    if encoder == "h264_amf":
        return ("-c:v", "h264_amf", "-quality", "balanced", "-rc", "cqp", "-qp_i", "23", "-qp_p", "23")
    return ("-c:v", "libx264", "-preset", "veryfast", "-crf", "20")


def _probe_ffmpeg_encoder(ffmpeg_path: str, encoder: str) -> bool:
    cmd = [
        ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"color=c=black:s={ENCODER_PROBE_SIZE}x{ENCODER_PROBE_SIZE}:r=1:d=1",
        "-frames:v",
        "1",
        "-an",
        "-c:v",
        encoder,
        "-pix_fmt",
        "yuv420p",
        "-f",
        "null",
        "-",
    ]
    try:
        completed = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=12,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return completed.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


class FfmpegVisualFilterBuilder(IDynamicMaskBuilder):
    """Builds FFmpeg ``maskedmerge`` filtergraphs and script-backed commands implementing ``IDynamicMaskBuilder``."""

    def __init__(
        self,
        *,
        mask_generator: DynamicMaskGenerator | None = None,
        encoder_detector: HardwareEncoderDetector | None = None,
    ) -> None:
        self.mask_generator = mask_generator or DynamicMaskGenerator()
        self.encoder_detector = encoder_detector or HardwareEncoderDetector()

    def build_mask_filtergraph(
        self,
        video_meta: VideoMeta,
        blur_zones: Sequence[BlurZone],
        cues: Sequence[CueV4],
    ) -> MaskPreviewResult:
        """Implement ``IDynamicMaskBuilder.build_mask_filtergraph`` with pure ``maskedmerge``."""
        spec = self.build_full_filtergraph(video_meta, blur_zones, cues)
        return MaskPreviewResult(
            filtergraph=spec.filtergraph,
            active_zone_count=spec.timeline.active_zone_count,
            dynamic_zone_count=spec.timeline.dynamic_zone_count,
            warnings=list(spec.warnings),
        )

    def build_full_filtergraph(
        self,
        video_meta: VideoMeta,
        blur_zones: Sequence[BlurZone],
        cues: Sequence[CueV4],
        *,
        ass_path: str | os.PathLike[str] | None = None,
        fonts_dir: str | os.PathLike[str] | None = None,
        mask_input_start_index: int = 1,
        zone_mode_overrides: Mapping[str, ZoneMaskMode] | None = None,
    ) -> FullFiltergraphSpec:
        """Build complete ``maskedmerge`` + optional ASS subtitle burn filtergraph."""
        timeline = self.mask_generator.build_timeline(
            video_meta, blur_zones, cues, zone_mode_overrides=zone_mode_overrides
        )
        warnings = list(timeline.warnings)
        segments: list[str] = []
        mask_layer_indices: list[int] = []

        even_w = timeline.video_width + timeline.video_width % 2
        even_h = timeline.video_height + timeline.video_height % 2
        current_pad = "[0:v]"

        if timeline.layers:
            pad_filter = _even_pad_filter(timeline.video_width, timeline.video_height, even_w, even_h)
            prefix = f"{pad_filter}," if pad_filter else ""
            segments.append(f"{current_pad}{prefix}format=gbrp,setsar=1[v_base_0]")
            current_pad = "[v_base_0]"
            next_input = mask_input_start_index

            for step_idx, layer in enumerate(timeline.layers):
                next_pad = f"[v_step_{step_idx + 1}]"
                if layer.mask_type == "delogo" and layer.is_static_only:
                    current_pad = _append_static_delogo(segments, current_pad, layer, even_w, even_h, next_pad)
                    continue
                if layer.mask_type == "delogo":
                    warnings.append(
                        f"Dynamic delogo on layer {layer.layer_index} uses gblur+maskedmerge to avoid enable='between(...)'."
                    )
                _append_maskedmerge_layer(
                    segments,
                    current_pad=current_pad,
                    mask_input_idx=next_input,
                    layer=layer,
                    width=even_w,
                    height=even_h,
                    video_fps=timeline.video_fps,
                    out_pad=next_pad,
                )
                mask_layer_indices.append(layer.layer_index)
                next_input += 1
                current_pad = next_pad

            segments.append(f"{current_pad}format=yuv420p[v_masked]")
            current_pad = "[v_masked]"
        elif ass_path is not None:
            pad_filter = _even_pad_filter(timeline.video_width, timeline.video_height, even_w, even_h)
            if pad_filter:
                segments.append(f"{current_pad}{pad_filter},setsar=1[v_even]")
                current_pad = "[v_even]"

        if ass_path is not None:
            sub_filter = _build_subtitles_filter(ass_path, fonts_dir=fonts_dir)
            segments.append(f"{current_pad}{sub_filter},format=yuv420p[vout]")
            current_pad = "[vout]"
        elif segments:
            segments[-1] = segments[-1].rsplit("[", 1)[0] + "[vout]"
            current_pad = "[vout]"
        else:
            segments.append("[0:v]null[vout]")
            current_pad = "[vout]"

        return FullFiltergraphSpec(
            filtergraph=";\n".join(segments),
            output_pad=current_pad,
            timeline=timeline,
            mask_layer_indices=tuple(mask_layer_indices),
            warnings=tuple(warnings),
        )

    def write_filter_script(
        self,
        filtergraph: str,
        work_dir: str | os.PathLike[str],
        *,
        filename: str = "filter_complex.txt",
    ) -> Path:
        """Write filtergraph safely to a UTF-8 script file for ``-filter_complex_script``."""
        target = Path(work_dir) / filename
        return atomic_write_text(target, filtergraph, encoding="utf-8", newline="\n", prefix=".v4-fc-")

    def build_ffmpeg_command(
        self,
        *,
        ffmpeg_path: str,
        source_video_path: str | os.PathLike[str],
        mask_assets: Sequence[GeneratedMaskAsset],
        filter_script_path: str | os.PathLike[str],
        output_path: str | os.PathLike[str],
        encoder_choice: EncoderChoice,
        output_pad: str = "[vout]",
        extra_audio_path: str | os.PathLike[str] | None = None,
        mute_audio: bool = False,
    ) -> list[str]:
        """Assemble safe argv-only FFmpeg render command using ``-filter_complex_script``."""
        cmd: list[str] = [ffmpeg_path, "-hide_banner", "-y", "-i", str(source_video_path)]
        for asset in mask_assets:
            if asset.is_static_image:
                dur_s = max(0.1, (asset.duration_ms / 1000.0) if asset.duration_ms > 0 else 1.0)
                cmd.extend(["-loop", "1", "-framerate", f"{asset.fps:g}", "-t", f"{dur_s:.3f}", "-i", str(asset.path)])
            else:
                cmd.extend(["-i", str(asset.path)])

        audio_input_idx: int | None = None
        if extra_audio_path is not None:
            audio_input_idx = 1 + len(mask_assets)
            cmd.extend(["-i", str(extra_audio_path)])

        cmd.extend([filter_complex_file_flag(ffmpeg_path), str(filter_script_path)])
        cmd.extend(["-map", output_pad])
        if mute_audio:
            cmd.append("-an")
        elif audio_input_idx is not None:
            cmd.extend(["-map", f"{audio_input_idx}:a:0", *AAC_FAST_ARGS, "-b:a", "192k", "-shortest"])
        else:
            cmd.extend(["-map", "0:a?", "-c:a", "copy"])

        cmd.extend(encoder_choice.args)
        cmd.extend(["-pix_fmt", "yuv420p", "-movflags", "+faststart", "-progress", "pipe:1", "-nostats"])
        cmd.append(str(output_path))
        return cmd


def _even_pad_filter(src_w: int, src_h: int, even_w: int, even_h: int) -> str:
    if src_w == even_w and src_h == even_h:
        return ""
    return f"pad={even_w}:{even_h}:0:0"


def _append_static_delogo(
    segments: list[str],
    current_pad: str,
    layer: MaskLayerSpec,
    width: int,
    height: int,
    out_pad: str,
) -> str:
    filters: list[str] = []
    for interval in layer.intervals:
        bx = max(1, min(width - 2, interval.bbox.x))
        by = max(1, min(height - 2, interval.bbox.y))
        bw = max(1, min(width - bx - 1, interval.bbox.w))
        bh = max(1, min(height - by - 1, interval.bbox.h))
        filters.append(f"delogo=x={bx}:y={by}:w={bw}:h={bh}")
    if not filters:
        segments.append(f"{current_pad}null{out_pad}")
    else:
        segments.append(f"{current_pad}{','.join(filters)}{out_pad}")
    return out_pad


def _append_maskedmerge_layer(
    segments: list[str],
    *,
    current_pad: str,
    mask_input_idx: int,
    layer: MaskLayerSpec,
    width: int,
    height: int,
    video_fps: float,
    out_pad: str,
) -> None:
    idx = layer.layer_index
    base_pad = f"[base_{idx}]"
    src_pad = f"[src_{idx}]"
    blur_pad = f"[blur_{idx}]"
    mask_pad = f"[mask_{idx}]"

    if layer.mask_type == "solid_bar":
        hex_rgb = layer.solid_color.lstrip("#").upper()
        dur_s = max(0.1, layer.duration_ms / 1000.0)
        segments.append(
            f"color=c=0x{hex_rgb}:s={width}x{height}:r={video_fps:g}:d={dur_s:.3f},format=gbrp,setsar=1{blur_pad}"
        )
        base_input = current_pad
    else:
        segments.append(f"{current_pad}split=2{base_pad}{src_pad}")
        blur_filter = _blur_filter_for_layer(layer, width, height)
        segments.append(f"{src_pad}{blur_filter}{blur_pad}")
        base_input = base_pad

    segments.append(
        f"[{mask_input_idx}:v]fps={video_fps:g},scale={width}:{height}:flags=bilinear,"
        f"setsar=1,format=gray,format=gbrp{mask_pad}"
    )
    segments.append(f"{base_input}{blur_pad}{mask_pad}maskedmerge{out_pad}")


def _blur_filter_for_layer(layer: MaskLayerSpec, width: int, height: int) -> str:
    if layer.mask_type == "boxblur":
        max_rad = max(1, min(width, height) // 4)
        rad = max(1, min(max_rad, round(layer.blur_sigma)))
        return f"boxblur=luma_radius={rad}:luma_power=2:chroma_radius={rad}:chroma_power=2"
    sigma = max(0.5, min(100.0, layer.blur_sigma))
    return f"gblur=sigma={sigma:g}"


def _build_subtitles_filter(
    ass_path: str | os.PathLike[str],
    *,
    fonts_dir: str | os.PathLike[str] | None = None,
) -> str:
    escaped = escape_ffmpeg_filter_path(ass_path)
    parts = [f"filename={escaped}", "charenc=UTF-8"]
    if fonts_dir is not None:
        parts.append(f"fontsdir={escape_ffmpeg_filter_path(fonts_dir)}")
    return "subtitles=" + ":".join(parts)


__all__ = [
    "DEFAULT_MASK_FPS",
    "DEFAULT_MAX_MASK_DIM",
    "ENCODER_PRIORITY",
    "ENCODER_PROBE_SIZE",
    "DynamicMaskGenerator",
    "EncoderChoice",
    "EncoderProbeFn",
    "FfmpegVisualFilterBuilder",
    "FullFiltergraphSpec",
    "GeneratedMaskAsset",
    "HardwareEncoderDetector",
    "MaskInterval",
    "MaskLayerSpec",
    "MaskTimeline",
    "apply_temporal_hysteresis",
    "box_blur_gray_plane",
    "clamp_mask_fps",
    "compute_interval_alpha",
    "compute_mask_dimensions",
    "encoder_quality_args",
]
