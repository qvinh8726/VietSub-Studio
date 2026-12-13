"""OCR bounding-box tracker, multi-zone mask resolver, and ``IMultiZoneOcrEngine`` implementation."""
from __future__ import annotations

import copy
import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from threading import Event
from typing import Literal

from vietsub.v4.contracts.project import BlurZone, CueV4, MaskType, OcrZone, VideoMeta
from vietsub.v4.interfaces.visual import IMultiZoneOcrEngine, ProgressFn
from vietsub.v4.visual.paths import validate_input_file

DEFAULT_PADDING_PX = 12
DEFAULT_HYSTERESIS_MS = 350
DEFAULT_FADE_MS = 100
DEFAULT_FEATHER_PX = 10

ZoneMaskMode = Literal["dynamic_ocr", "time_gated", "static"]
ZoneRole = Literal["main_subtitle", "top_annotation", "corner_overlay", "custom"]

_TIME_GATED_TAG_RE = re.compile(r"\[(?:time[_-]?gated|gated)\]", re.IGNORECASE)


@dataclass(frozen=True)
class PixelBox:
    """Axis-aligned rectangle ``[x, y, w, h]`` in source video pixel coordinates."""

    x: int
    y: int
    w: int
    h: int

    @property
    def right(self) -> int:
        return self.x + self.w

    @property
    def bottom(self) -> int:
        return self.y + self.h

    @property
    def area(self) -> int:
        return max(0, self.w) * max(0, self.h)

    @property
    def center(self) -> tuple[float, float]:
        return (self.x + self.w * 0.5, self.y + self.h * 0.5)

    def to_list(self) -> list[int]:
        return [self.x, self.y, self.w, self.h]

    @classmethod
    def from_list(cls, raw: Sequence[int]) -> PixelBox:
        if len(raw) != 4:
            raise ValueError("PixelBox requires exactly 4 integers [x, y, w, h]")
        x, y, w, h = int(raw[0]), int(raw[1]), int(raw[2]), int(raw[3])
        if w < 1 or h < 1:
            raise ValueError("PixelBox width and height must be >= 1")
        return cls(x=x, y=y, w=w, h=h)

    def clamp(self, frame_width: int, frame_height: int) -> PixelBox:
        """Clamp box safely inside ``(0..frame_width, 0..frame_height)`` preserving at least 1x1."""
        if frame_width < 1 or frame_height < 1:
            raise ValueError("Frame dimensions must be positive")
        left = max(0, min(frame_width - 1, self.x))
        top = max(0, min(frame_height - 1, self.y))
        right = max(left + 1, min(frame_width, self.right))
        bottom = max(top + 1, min(frame_height, self.bottom))
        return PixelBox(x=left, y=top, w=right - left, h=bottom - top)

    def expand(self, padding_px: int, frame_width: int, frame_height: int) -> PixelBox:
        """Expand outward by ``padding_px`` on every side and clamp safely to frame bounds."""
        pad = max(0, int(padding_px))
        expanded = PixelBox(
            x=self.x - pad,
            y=self.y - pad,
            w=self.w + 2 * pad,
            h=self.h + 2 * pad,
        )
        return expanded.clamp(frame_width, frame_height)

    def intersection_area(self, other: PixelBox) -> int:
        ix0 = max(self.x, other.x)
        iy0 = max(self.y, other.y)
        ix1 = min(self.right, other.right)
        iy1 = min(self.bottom, other.bottom)
        if ix1 <= ix0 or iy1 <= iy0:
            return 0
        return (ix1 - ix0) * (iy1 - iy0)

    def iou(self, other: PixelBox) -> float:
        inter = self.intersection_area(other)
        if inter <= 0:
            return 0.0
        union = self.area + other.area - inter
        return inter / union if union > 0 else 0.0

    def edge_distance(self, other: PixelBox) -> float:
        """Euclidean distance between nearest edges (0.0 if boxes touch or overlap)."""
        dx = max(0, other.x - self.right, self.x - other.right)
        dy = max(0, other.y - self.bottom, self.y - other.bottom)
        return math.hypot(dx, dy)

    def union(self, other: PixelBox) -> PixelBox:
        x0 = min(self.x, other.x)
        y0 = min(self.y, other.y)
        x1 = max(self.right, other.right)
        y1 = max(self.bottom, other.bottom)
        return PixelBox(x=x0, y=y0, w=max(1, x1 - x0), h=max(1, y1 - y0))


@dataclass(frozen=True)
class OcrWordBox:
    """Single word/span detected inside an OCR zone."""

    text: str
    bbox: PixelBox
    zone_id: str = ""
    confidence: float = 1.0


@dataclass(frozen=True)
class ZoneOcrCueDetection:
    """Raw OCR detection produced by a zone OCR backend before normalization."""

    start_ms: int
    end_ms: int
    text: str
    word_bboxes: tuple[PixelBox, ...] = ()
    zone_id: str = ""
    confidence: float = 1.0


@dataclass(frozen=True)
class ResolvedZoneSpan:
    """One resolved pixel-space blur interval emitted by ``MultiZoneMaskResolver``."""

    zone_id: str
    mode: ZoneMaskMode
    role: ZoneRole
    mask_type: MaskType
    start_ms: int
    end_ms: int
    bbox: PixelBox
    feather_px: int = DEFAULT_FEATHER_PX
    hysteresis_ms: int = DEFAULT_HYSTERESIS_MS
    fade_ms: int = DEFAULT_FADE_MS
    blur_sigma: float = 12.0
    solid_color: str = "#111318"
    solid_opacity: float = 0.75
    cue_ids: tuple[str, ...] = field(default_factory=tuple)


def normalized_zone_to_pixel_box(
    x: float,
    y: float,
    w: float,
    h: float,
    frame_width: int,
    frame_height: int,
    *,
    padding_px: int = 0,
) -> PixelBox:
    """Convert normalized ``0..1`` zone coordinates to a clamped pixel box."""
    if frame_width < 1 or frame_height < 1:
        raise ValueError("Frame dimensions must be positive")
    left = max(0, min(frame_width - 1, math.floor(x * frame_width + 1e-9)))
    top = max(0, min(frame_height - 1, math.floor(y * frame_height + 1e-9)))
    right = min(frame_width, max(left + 1, math.ceil(min(1.0, x + w) * frame_width - 1e-9)))
    bottom = min(frame_height, max(top + 1, math.ceil(min(1.0, y + h) * frame_height - 1e-9)))
    base = PixelBox(x=left, y=top, w=right - left, h=bottom - top)
    return base.expand(padding_px, frame_width, frame_height) if padding_px > 0 else base


def classify_zone_role(zone: BlurZone | OcrZone) -> ZoneRole:
    """Classify a zone as bottom main subtitle, top annotation, corner overlay, or custom."""
    cy = zone.y + zone.h * 0.5
    cx = zone.x + zone.w * 0.5
    if cy >= 0.60 and zone.w >= 0.35:
        return "main_subtitle"
    if cy <= 0.35:
        is_corner = zone.w <= 0.35 and (cx <= 0.28 or cx >= 0.72)
        return "corner_overlay" if is_corner else "top_annotation"
    if zone.w <= 0.30 and (cx <= 0.25 or cx >= 0.75):
        return "corner_overlay"
    return "custom"


class OcrBBoxTracker:
    """Tracks per-cue ``ocr_bboxes``, computes union boxes per zone with padding & clamping."""

    def __init__(self, *, default_padding_px: int = DEFAULT_PADDING_PX) -> None:
        self.default_padding_px = max(0, int(default_padding_px))

    def compute_union_bbox(
        self,
        boxes: Sequence[PixelBox | Sequence[int]],
        frame_width: int,
        frame_height: int,
        *,
        padding_px: int | None = None,
    ) -> PixelBox | None:
        """Compute the union bounding box over word boxes, add padding, and clamp into frame."""
        parsed: list[PixelBox] = [
            box if isinstance(box, PixelBox) else PixelBox.from_list(box)
            for box in boxes
        ]
        if not parsed:
            return None
        merged = parsed[0]
        for box in parsed[1:]:
            merged = merged.union(box)
        pad = self.default_padding_px if padding_px is None else max(0, int(padding_px))
        return merged.expand(pad, frame_width, frame_height)

    def normalize_cue_bboxes(
        self,
        cue: CueV4,
        frame_width: int,
        frame_height: int,
        *,
        padding_px: int = 0,
    ) -> list[list[int]]:
        """Clamp every box in ``cue.ocr_bboxes`` safely to frame dimensions."""
        normalized: list[list[int]] = []
        for raw in cue.ocr_bboxes:
            box = PixelBox.from_list(raw)
            clamped = box.expand(padding_px, frame_width, frame_height) if padding_px > 0 else box.clamp(
                frame_width, frame_height
            )
            normalized.append(clamped.to_list())
        return normalized

    def assign_boxes_to_zones(
        self,
        boxes: Sequence[PixelBox | Sequence[int]],
        zones: Sequence[BlurZone] | Sequence[OcrZone],
        frame_width: int,
        frame_height: int,
    ) -> dict[str, list[PixelBox]]:
        """Group pixel boxes by the zone that best contains or overlaps each box."""
        zone_rects: list[tuple[str, PixelBox]] = [
            (
                zone.id,
                normalized_zone_to_pixel_box(zone.x, zone.y, zone.w, zone.h, frame_width, frame_height),
            )
            for zone in zones
            if zone.enabled
        ]
        grouped: dict[str, list[PixelBox]] = {zone_id: [] for zone_id, _ in zone_rects}
        for raw in boxes:
            box = (raw if isinstance(raw, PixelBox) else PixelBox.from_list(raw)).clamp(frame_width, frame_height)
            best_id = _match_box_to_zone(box, zone_rects)
            if best_id is not None:
                grouped[best_id].append(box)
        return grouped

    def build_cue_zone_unions(
        self,
        cue: CueV4,
        zones: Sequence[BlurZone] | Sequence[OcrZone],
        frame_width: int,
        frame_height: int,
        *,
        padding_px: int | None = None,
    ) -> dict[str, PixelBox]:
        """Compute one padded, clamped ``union_bbox`` per zone for a single cue."""
        grouped = self.assign_boxes_to_zones(cue.ocr_bboxes, zones, frame_width, frame_height)
        result: dict[str, PixelBox] = {}
        zone_pad_map: dict[str, int] = {}
        for zone in zones:
            if isinstance(zone, BlurZone):
                zone_pad_map[zone.id] = zone.padding_px
        for zone_id, zone_boxes in grouped.items():
            if not zone_boxes:
                continue
            pad = (
                padding_px
                if padding_px is not None
                else zone_pad_map.get(zone_id, self.default_padding_px)
            )
            union = self.compute_union_bbox(zone_boxes, frame_width, frame_height, padding_px=pad)
            if union is not None:
                result[zone_id] = union
        return result


def _match_box_to_zone(box: PixelBox, zone_rects: Sequence[tuple[str, PixelBox]]) -> str | None:
    cx, cy = box.center
    best_zone_id: str | None = None
    best_score = 0.0
    box_area = max(1, box.area)
    for zone_id, zrect in zone_rects:
        inter = box.intersection_area(zrect)
        if inter <= 0:
            continue
        containment = inter / box_area
        center_inside = zrect.x <= cx <= zrect.right and zrect.y <= cy <= zrect.bottom
        score = containment + (1.0 if center_inside else 0.0)
        if score > best_score:
            best_score = score
            best_zone_id = zone_id
    return best_zone_id


class MultiZoneMaskResolver:
    """Resolves ``project.blur_zones`` + ``cues`` into time-bounded pixel mask spans.

    Supports all three zone behaviors cleanly against the frozen ``BlurZone`` contract:
    - ``dynamic_ocr``: tight union bbox around per-cue ``ocr_bboxes`` in that zone + ``padding_px``.
    - ``time_gated``: full padded zone box active only during cue intervals mapped to that zone.
    - ``static``: full padded zone box active across the entire video duration.
    """

    def __init__(self, tracker: OcrBBoxTracker | None = None) -> None:
        self.tracker = tracker or OcrBBoxTracker()

    def resolve_zone_mode(
        self,
        zone: BlurZone,
        *,
        has_zone_bboxes: bool,
        zone_mode_overrides: Mapping[str, ZoneMaskMode] | None = None,
    ) -> ZoneMaskMode:
        """Determine effective 3-way mask mode for a ``BlurZone``."""
        if zone_mode_overrides and zone.id in zone_mode_overrides:
            return zone_mode_overrides[zone.id]
        if zone.mode == "static":
            return "static"
        if zone.mode == "time_gated":
            return "time_gated"
        if _TIME_GATED_TAG_RE.search(zone.label):
            return "time_gated"
        return "dynamic_ocr" if has_zone_bboxes else "time_gated"

    def resolve(
        self,
        video_meta: VideoMeta,
        blur_zones: Sequence[BlurZone],
        cues: Sequence[CueV4],
        *,
        zone_mode_overrides: Mapping[str, ZoneMaskMode] | None = None,
    ) -> tuple[list[ResolvedZoneSpan], list[str]]:
        """Resolve all enabled blur zones into ordered ``ResolvedZoneSpan`` items and warnings."""
        width = video_meta.width if video_meta.width > 0 else 1920
        height = video_meta.height if video_meta.height > 0 else 1080
        duration_ms = _infer_duration_ms(video_meta, cues)
        enabled_zones = [zone for zone in blur_zones if zone.enabled]
        warnings: list[str] = []
        if not enabled_zones:
            return [], warnings

        per_cue_boxes = _group_all_cues_by_zone(self.tracker, enabled_zones, cues, width, height)
        spans: list[ResolvedZoneSpan] = []
        for zone in enabled_zones:
            zone_spans, zone_warnings = self._resolve_single_zone(
                zone,
                cues=cues,
                cue_boxes=per_cue_boxes.get(zone.id, {}),
                width=width,
                height=height,
                duration_ms=duration_ms,
                has_multiple_zones=len(enabled_zones) > 1,
                zone_mode_overrides=zone_mode_overrides,
            )
            spans.extend(zone_spans)
            warnings.extend(zone_warnings)
        spans.sort(key=lambda item: (item.start_ms, item.end_ms, item.zone_id))
        return spans, warnings

    def _resolve_single_zone(
        self,
        zone: BlurZone,
        *,
        cues: Sequence[CueV4],
        cue_boxes: Mapping[str, list[PixelBox]],
        width: int,
        height: int,
        duration_ms: int,
        has_multiple_zones: bool,
        zone_mode_overrides: Mapping[str, ZoneMaskMode] | None,
    ) -> tuple[list[ResolvedZoneSpan], list[str]]:
        role = classify_zone_role(zone)
        zone_box = normalized_zone_to_pixel_box(
            zone.x, zone.y, zone.w, zone.h, width, height, padding_px=zone.padding_px
        )
        has_zone_bboxes = any(bool(boxes) for boxes in cue_boxes.values())
        mode = self.resolve_zone_mode(
            zone,
            has_zone_bboxes=has_zone_bboxes,
            zone_mode_overrides=zone_mode_overrides,
        )
        warnings: list[str] = []
        if mode == "static":
            return [self._make_span(zone, mode, role, 0, duration_ms, zone_box, ())], warnings

        if not cues:
            warnings.append(
                f"Zone '{zone.id}' ({mode}) has no cues; skipping dynamic mask intervals."
            )
            return [], warnings

        if (
            zone.mode == "dynamic"
            and not has_zone_bboxes
            and mode == "time_gated"
            and not (zone_mode_overrides and zone_mode_overrides.get(zone.id) == "time_gated")
            and not _TIME_GATED_TAG_RE.search(zone.label)
        ):
            warnings.append(
                f"Dynamic zone '{zone.id}' has no per-cue ocr_bboxes; using time_gated zone bounds."
            )

        spans: list[ResolvedZoneSpan] = []
        for cue in cues:
            boxes = cue_boxes.get(cue.id, [])
            if mode == "dynamic_ocr":
                if not boxes:
                    continue
                bbox = self.tracker.compute_union_bbox(boxes, width, height, padding_px=zone.padding_px)
                if bbox is None:
                    continue
                spans.append(self._make_span(zone, mode, role, cue.start_ms, cue.end_ms, bbox, (cue.id,)))
            else:
                # time_gated: if cue has bboxes in another zone only, don't light up unrelated corner zones.
                if _cue_belongs_to_time_gated_zone(cue, boxes, role, has_multiple_zones):
                    spans.append(self._make_span(zone, mode, role, cue.start_ms, cue.end_ms, zone_box, (cue.id,)))
        return spans, warnings

    def _make_span(
        self,
        zone: BlurZone,
        mode: ZoneMaskMode,
        role: ZoneRole,
        start_ms: int,
        end_ms: int,
        bbox: PixelBox,
        cue_ids: tuple[str, ...],
    ) -> ResolvedZoneSpan:
        safe_end = max(start_ms + 1, end_ms)
        return ResolvedZoneSpan(
            zone_id=zone.id,
            mode=mode,
            role=role,
            mask_type=zone.mask_type,
            start_ms=max(0, start_ms),
            end_ms=safe_end,
            bbox=bbox,
            feather_px=zone.feather_px,
            hysteresis_ms=zone.hysteresis_ms,
            fade_ms=zone.fade_ms,
            blur_sigma=zone.blur_sigma,
            solid_color=zone.solid_color,
            solid_opacity=zone.solid_opacity,
            cue_ids=cue_ids,
        )


def _infer_duration_ms(video_meta: VideoMeta, cues: Sequence[CueV4]) -> int:
    cue_max = max((cue.end_ms for cue in cues), default=0)
    if video_meta.duration_ms > 0:
        return max(video_meta.duration_ms, cue_max)
    return max(1000, cue_max)


def _group_all_cues_by_zone(
    tracker: OcrBBoxTracker,
    zones: Sequence[BlurZone],
    cues: Sequence[CueV4],
    width: int,
    height: int,
) -> dict[str, dict[str, list[PixelBox]]]:
    by_zone: dict[str, dict[str, list[PixelBox]]] = {zone.id: {} for zone in zones}
    for cue in cues:
        if not cue.ocr_bboxes:
            continue
        assigned = tracker.assign_boxes_to_zones(cue.ocr_bboxes, zones, width, height)
        for zone_id, boxes in assigned.items():
            if boxes:
                by_zone[zone_id][cue.id] = boxes
    return by_zone


def _cue_belongs_to_time_gated_zone(
    cue: CueV4,
    zone_boxes: Sequence[PixelBox],
    role: ZoneRole,
    has_multiple_zones: bool,
) -> bool:
    if zone_boxes:
        return True
    if cue.ocr_bboxes:
        return False
    if not has_multiple_zones:
        return True
    return role == "main_subtitle"


ZoneOcrRunner = Callable[[str, OcrZone, Event | None], Sequence[ZoneOcrCueDetection]]


def _notify(callback: ProgressFn | None, pct: float, message: str) -> None:
    if callback is not None:
        callback(max(0.0, min(100.0, pct)), message)


class MultiZoneOcrEngine(IMultiZoneOcrEngine):
    """Multi-zone OCR orchestrator implementing ``IMultiZoneOcrEngine``.

    Delegates actual frame OCR to an injectable ``zone_runner`` backend so unit tests
    and external OCR processes (VideOCR / PaddleOCR / EasyOCR) plug in cleanly without
    adding hard dependencies.
    """

    def __init__(
        self,
        zone_runner: ZoneOcrRunner | None = None,
        *,
        video_meta_provider: Callable[[str], VideoMeta] | None = None,
        tracker: OcrBBoxTracker | None = None,
        dedup_overlap_ms: int = 250,
    ) -> None:
        self._zone_runner = zone_runner
        self._video_meta_provider = video_meta_provider
        self._tracker = tracker or OcrBBoxTracker(default_padding_px=0)
        self._dedup_overlap_ms = max(0, int(dedup_overlap_ms))

    def extract_cues(
        self,
        video_path: str,
        zones: Sequence[OcrZone],
        *,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> list[CueV4]:
        """Scan every enabled ``OcrZone`` by priority and return ordered, deduplicated ``CueV4`` items."""
        resolved_video = validate_input_file(video_path, field="video_path")
        if cancel is not None and cancel.is_set():
            return []

        enabled = sorted(
            (zone for zone in zones if zone.enabled),
            key=lambda item: (item.priority, item.id),
        )
        if not enabled:
            _notify(on_progress, 100.0, "No enabled OCR zones to scan.")
            return []

        meta = self._resolve_video_meta(str(resolved_video))
        width = meta.width if meta.width > 0 else 1920
        height = meta.height if meta.height > 0 else 1080
        raw_hits: list[tuple[int, ZoneOcrCueDetection, OcrZone]] = []

        for idx, zone in enumerate(enabled):
            if cancel is not None and cancel.is_set():
                return []
            _notify(
                on_progress,
                round((idx / len(enabled)) * 85.0, 1),
                f"Scanning OCR zone '{zone.id}' ({idx + 1}/{len(enabled)})",
            )
            detections = self._scan_zone(str(resolved_video), zone, cancel)
            for det in detections:
                raw_hits.append((zone.priority, det, zone))

        cues = self._build_deduplicated_cues(raw_hits, width, height)
        _notify(on_progress, 100.0, f"Multi-zone OCR completed ({len(cues)} cues).")
        return cues

    def _resolve_video_meta(self, video_path: str) -> VideoMeta:
        if self._video_meta_provider is not None:
            return self._video_meta_provider(video_path)
        return VideoMeta(width=1920, height=1080, fps=30.0, duration_ms=0)

    def _scan_zone(
        self,
        video_path: str,
        zone: OcrZone,
        cancel: Event | None,
    ) -> Sequence[ZoneOcrCueDetection]:
        if self._zone_runner is None:
            raise RuntimeError(
                "No OCR backend configured for MultiZoneOcrEngine; pass a zone_runner callable."
            )
        return self._zone_runner(video_path, zone, cancel)

    def _build_deduplicated_cues(
        self,
        raw_hits: Sequence[tuple[int, ZoneOcrCueDetection, OcrZone]],
        frame_width: int,
        frame_height: int,
    ) -> list[CueV4]:
        ordered = sorted(raw_hits, key=lambda item: (item[1].start_ms, item[1].end_ms, item[0]))
        merged: list[tuple[int, int, str, list[list[int]]]] = []
        for _priority, det, zone in ordered:
            text = det.text.strip()
            if not text or det.end_ms <= det.start_ms:
                continue
            boxes = _extract_detection_boxes(det, zone, frame_width, frame_height)
            if _try_merge_duplicate(merged, det.start_ms, det.end_ms, text, boxes, self._dedup_overlap_ms):
                continue
            merged.append((det.start_ms, det.end_ms, text, boxes))

        cues: list[CueV4] = []
        for idx, (start_ms, end_ms, text, boxes) in enumerate(merged, start=1):
            cue = CueV4(
                id=f"cue_{idx:04d}",
                index=idx,
                start_ms=max(0, start_ms),
                end_ms=max(start_ms + 1, end_ms),
                raw_text=text,
                translated_text="",
                ocr_bboxes=boxes,
            )
            cue.validate()
            cues.append(copy.deepcopy(cue))
        return cues


def _extract_detection_boxes(
    det: ZoneOcrCueDetection,
    zone: OcrZone,
    frame_width: int,
    frame_height: int,
) -> list[list[int]]:
    if det.word_bboxes:
        return [box.clamp(frame_width, frame_height).to_list() for box in det.word_bboxes]
    fallback = normalized_zone_to_pixel_box(zone.x, zone.y, zone.w, zone.h, frame_width, frame_height)
    return [fallback.to_list()]


def _try_merge_duplicate(
    merged: list[tuple[int, int, str, list[list[int]]]],
    start_ms: int,
    end_ms: int,
    text: str,
    boxes: list[list[int]],
    overlap_tolerance_ms: int,
) -> bool:
    norm_text = re.sub(r"\s+", " ", text).casefold()
    for pos in range(len(merged) - 1, -1, -1):
        prev_start, prev_end, prev_text, prev_boxes = merged[pos]
        if start_ms > prev_end + overlap_tolerance_ms:
            break
        if re.sub(r"\s+", " ", prev_text).casefold() == norm_text:
            combined_boxes = list(prev_boxes)
            for box in boxes:
                if box not in combined_boxes:
                    combined_boxes.append(box)
            merged[pos] = (min(prev_start, start_ms), max(prev_end, end_ms), prev_text, combined_boxes)
            return True
    return False


__all__ = [
    "DEFAULT_FADE_MS",
    "DEFAULT_FEATHER_PX",
    "DEFAULT_HYSTERESIS_MS",
    "DEFAULT_PADDING_PX",
    "MultiZoneMaskResolver",
    "MultiZoneOcrEngine",
    "OcrBBoxTracker",
    "OcrWordBox",
    "PixelBox",
    "ResolvedZoneSpan",
    "ZoneMaskMode",
    "ZoneOcrCueDetection",
    "ZoneOcrRunner",
    "ZoneRole",
    "classify_zone_role",
    "normalized_zone_to_pixel_box",
]
