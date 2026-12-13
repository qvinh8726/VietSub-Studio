"""Pure v4 pipeline hooks bridging v3 OCR/Translation workflows with ``project.vss.json`` and Continuity Memory.

This module intentionally has zero Flask or ``app`` imports so ``vietsub/services/*``
can invoke it without violating repository layering rules.
"""
from __future__ import annotations

import logging
import os
import re
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, cast

from vietsub.core import srt_utils
from vietsub.v4.contracts.common import ContractValidationError, refuse_links
from vietsub.v4.contracts.project import BlurZone, CueV4, OcrZone, ProjectV4, VideoMeta
from vietsub.v4.qc_mcp.continuity import ContinuityMemoryService
from vietsub.v4.qc_mcp.providers import LlmProvider
from vietsub.v4.qc_mcp.storage import SeriesProfileStore, V4ProjectStore

_LOG = logging.getLogger(__name__)
_ID_UNSAFE = re.compile(r"[^A-Za-z0-9_.:-]+")
_EPISODE_RE = re.compile(r"(?:tập|tap|ep|episode|e)[_\s.-]*(\d{1,5})\b", flags=re.IGNORECASE)
_MAX_SRT_BYTES = 8 * 1024 * 1024


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _safe_project_id(raw_id: str) -> str:
    cleaned = _ID_UNSAFE.sub("_", raw_id.strip()).strip("._:-")
    if not cleaned:
        return "project_v4"
    if not cleaned[0].isalnum():
        cleaned = "p" + cleaned
    return cleaned[:128]


def _extract_episode_number(project_name: str) -> int | None:
    match = _EPISODE_RE.search(project_name)
    if match is None:
        return None
    try:
        return int(match.group(1))
    except ValueError:
        return None


def _parse_srt_file(srt_path: str | os.PathLike[str]) -> list[Mapping[str, Any]]:
    path = Path(srt_path)
    if not path.is_file():
        return []
    refuse_links(path)
    data = path.read_bytes()
    if len(data) > _MAX_SRT_BYTES:
        return []
    parser: Any = cast("Any", srt_utils).parse_cues
    try:
        return list(parser(data.decode("utf-8-sig")))
    except (UnicodeDecodeError, ValueError):
        return []


def _crop_to_pixel_bbox(
    crop_coords: Mapping[str, Any] | None,
    width: int,
    height: int,
) -> list[list[int]]:
    if not isinstance(crop_coords, Mapping) or width <= 0 or height <= 0:
        return []
    x_raw = crop_coords.get("x", crop_coords.get("crop_x"))
    y_raw = crop_coords.get("y", crop_coords.get("crop_y"))
    w_raw = crop_coords.get("width", crop_coords.get("crop_width"))
    h_raw = crop_coords.get("height", crop_coords.get("crop_height"))
    values = (x_raw, y_raw, w_raw, h_raw)
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values):
        return []
    fx, fy, fw, fh = (float(v) for v in values)
    if not (0.0 <= fx < 1.0 and 0.0 <= fy < 1.0 and 0.0 < fw <= 1.0 and 0.0 < fh <= 1.0):
        return []
    px = max(0, min(width - 1, round(fx * width)))
    py = max(0, min(height - 1, round(fy * height)))
    pw = max(1, min(width - px, round(fw * width)))
    ph = max(1, min(height - py, round(fh * height)))
    return [[px, py, pw, ph]]


def _crop_zones_from_project(project_dict: Mapping[str, Any]) -> tuple[list[OcrZone], list[BlurZone]]:
    raw_crop = project_dict.get("crop_box") or project_dict.get("crop_coords")
    if not isinstance(raw_crop, Mapping):
        return [], []
    crop_map = cast("Mapping[str, Any]", raw_crop)
    x_raw = crop_map.get("x", crop_map.get("crop_x"))
    y_raw = crop_map.get("y", crop_map.get("crop_y"))
    w_raw = crop_map.get("width", crop_map.get("crop_width"))
    h_raw = crop_map.get("height", crop_map.get("crop_height"))
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (x_raw, y_raw, w_raw, h_raw)):
        return [], []
    fx, fy, fw, fh = float(x_raw), float(y_raw), float(w_raw), float(h_raw)
    if not (0.0 <= fx < 1.0 and 0.0 <= fy < 1.0 and 0.0 < fw <= 1.0 and 0.0 < fh <= 1.0):
        return [], []
    fw = min(fw, 1.0 - fx)
    fh = min(fh, 1.0 - fy)
    if fw <= 0.0 or fh <= 0.0:
        return [], []
    ocr = [OcrZone(id="ocr_main", x=fx, y=fy, w=fw, h=fh, label="OCR crop")]
    blur = [BlurZone(id="blur_main", x=fx, y=fy, w=fw, h=fh, mode="dynamic", label="Dynamic subtitle blur")]
    return ocr, blur


def _video_meta_from_project(project_dict: Mapping[str, Any]) -> VideoMeta:
    raw_res = project_dict.get("source_resolution") or project_dict.get("video_resolution")
    if isinstance(raw_res, Mapping):
        res_map = cast("Mapping[str, Any]", raw_res)
        w = res_map.get("width", 0)
        h = res_map.get("height", 0)
        width = int(w) if isinstance(w, int) and not isinstance(w, bool) and 0 <= w <= 16384 else 0
        height = int(h) if isinstance(h, int) and not isinstance(h, bool) and 0 <= h <= 16384 else 0
        return VideoMeta(width=width, height=height)
    return VideoMeta()


def _sidecar_path(project_dir: str | os.PathLike[str]) -> Path:
    return Path(project_dir) / "project.vss.json"


def _load_or_init_project_v4(
    project_dict: Mapping[str, Any],
    sidecar: Path,
    *,
    series_profile_id: str | None = None,
) -> ProjectV4:
    if sidecar.is_file():
        try:
            loaded = ProjectV4.load(sidecar)
            if series_profile_id and not loaded.series_profile_id:
                loaded.series_profile_id = series_profile_id
            return loaded
        except (ContractValidationError, OSError, ValueError):
            _LOG.debug("Recreating unreadable v4 sidecar at %s", sidecar)

    project_name = str(project_dict.get("project_name") or Path(str(project_dict.get("project_dir") or "project")).name)
    raw_id = str(project_dict.get("project_id") or project_name)
    ocr_zones, blur_zones = _crop_zones_from_project(project_dict)
    stamp = _now_iso()
    return ProjectV4(
        project_id=_safe_project_id(raw_id),
        series_profile_id=series_profile_id or None,
        episode_number=_extract_episode_number(project_name),
        source_video_path=str(project_dict.get("video") or project_dict.get("source_video") or ""),
        video_meta=_video_meta_from_project(project_dict),
        ocr_zones=ocr_zones,
        blur_zones=blur_zones,
        project_name=project_name,
        created_at=stamp,
        updated_at=stamp,
    )


def _normalize_bboxes(raw_boxes: Sequence[Sequence[int]] | None) -> list[list[int]]:
    if not raw_boxes:
        return []
    normalized: list[list[int]] = []
    for box in raw_boxes:
        if len(box) != 4:
            continue
        x, y, w, h = (int(box[0]), int(box[1]), int(box[2]), int(box[3]))
        if x >= 0 and y >= 0 and w > 0 and h > 0:
            normalized.append([x, y, w, h])
    return normalized


def sync_v4_project_after_ocr(
    project_dict: Mapping[str, Any],
    raw_srt_path: str | os.PathLike[str],
    *,
    config_dir: str | os.PathLike[str] | None = None,
    ocr_bboxes_by_index: Mapping[int, Sequence[Sequence[int]]] | None = None,
    series_profile_id: str | None = None,
) -> ProjectV4 | None:
    """Persist OCR cues + ``ocr_bboxes`` into ``<project_dir>/project.vss.json`` without altering v3 files."""
    project_dir = str(project_dict.get("project_dir") or "").strip()
    if not project_dir or not os.path.isdir(project_dir):
        return None
    raw_cues = _parse_srt_file(raw_srt_path)
    if not raw_cues:
        return None

    sidecar = _sidecar_path(project_dir)
    project = _load_or_init_project_v4(project_dict, sidecar, series_profile_id=series_profile_id)
    meta = _video_meta_from_project(project_dict)
    if meta.width > 0 and project.video_meta.width == 0:
        project.video_meta = meta

    raw_crop = project_dict.get("crop_box") or project_dict.get("crop_coords")
    fallback_bbox = _crop_to_pixel_bbox(
        cast("Mapping[str, Any] | None", raw_crop) if isinstance(raw_crop, Mapping) else None,
        project.video_meta.width,
        project.video_meta.height,
    )

    cues: list[CueV4] = []
    for pos, item in enumerate(raw_cues, start=1):
        start_ms = int(item.get("start_ms", 0))
        end_ms = max(start_ms + 1, int(item.get("end_ms", start_ms + 1000)))
        text = str(item.get("text") or "").strip()
        explicit_boxes = _normalize_bboxes(ocr_bboxes_by_index.get(pos)) if ocr_bboxes_by_index else []
        cues.append(
            CueV4(
                id=f"cue_{pos:04d}",
                index=pos,
                start_ms=start_ms,
                end_ms=end_ms,
                raw_text=text,
                ocr_bboxes=explicit_boxes if explicit_boxes else [list(box) for box in fallback_bbox],
            )
        )
    project.cues = cues
    project.source_video_path = str(project_dict.get("video") or project.source_video_path)
    project.updated_at = _now_iso()
    project.save(sidecar)

    if config_dir:
        store = V4ProjectStore(Path(config_dir) / "v4" / "projects")
        store.save(project)
    return project


def build_series_translation_context(
    config_dir: str | os.PathLike[str],
    series_profile_id: str | None,
    *,
    max_tokens: int = 1500,
) -> str:
    """Return formatted Continuity Memory context for ``series_profile_id`` (empty string if unavailable)."""
    if not series_profile_id or not str(series_profile_id).strip():
        return ""
    profiles_dir = Path(config_dir) / "v4" / "series_profiles"
    if not profiles_dir.is_dir():
        return ""
    store = SeriesProfileStore(profiles_dir)
    profile = store.get(str(series_profile_id).strip())
    if profile is None:
        return ""
    return ContinuityMemoryService().build_translation_context(profile, max_tokens=max_tokens)


def sync_v4_project_and_continuity_after_translate(
    project_dict: Mapping[str, Any],
    translated_srt_path: str | os.PathLike[str],
    *,
    config_dir: str | os.PathLike[str] | None = None,
    series_profile_id: str | None = None,
    llm_provider: LlmProvider | None = None,
) -> ProjectV4 | None:
    """Update ``project.vss.json`` translated cues and advance Series Continuity Memory when linked."""
    project_dir = str(project_dict.get("project_dir") or "").strip()
    if not project_dir or not os.path.isdir(project_dir):
        return None
    translated_cues = _parse_srt_file(translated_srt_path)
    if not translated_cues:
        return None

    sidecar = _sidecar_path(project_dir)
    project = _load_or_init_project_v4(project_dict, sidecar, series_profile_id=series_profile_id)
    existing_by_idx = {cue.index: cue for cue in project.cues}
    merged: list[CueV4] = []
    for pos, item in enumerate(translated_cues, start=1):
        start_ms = int(item.get("start_ms", 0))
        end_ms = max(start_ms + 1, int(item.get("end_ms", start_ms + 1000)))
        vi_text = str(item.get("text") or "").strip()
        prev = existing_by_idx.get(pos)
        merged.append(
            CueV4(
                id=prev.id if prev is not None else f"cue_{pos:04d}",
                index=pos,
                start_ms=start_ms,
                end_ms=end_ms,
                raw_text=prev.raw_text if prev is not None else "",
                translated_text=vi_text,
                formatted_lines=[line.strip() for line in vi_text.splitlines() if line.strip()],
                keywords=list(prev.keywords) if prev is not None else [],
                ocr_bboxes=[list(b) for b in prev.ocr_bboxes] if prev is not None else [],
                speaker_id=prev.speaker_id if prev is not None else None,
                character_name=prev.character_name if prev is not None else None,
            )
        )
    project.cues = merged
    project.source_video_path = str(project_dict.get("video") or project.source_video_path)
    project.updated_at = _now_iso()
    project.save(sidecar)

    if config_dir:
        project_store = V4ProjectStore(Path(config_dir) / "v4" / "projects")
        project_store.save(project)
        active_profile_id = series_profile_id or project.series_profile_id
        if active_profile_id:
            profile_store = SeriesProfileStore(Path(config_dir) / "v4" / "series_profiles")
            profile = profile_store.get(active_profile_id)
            if profile is not None:
                updated_profile = ContinuityMemoryService(llm_provider=llm_provider).update_memory_from_episode(
                    profile,
                    project,
                )
                profile_store.save(updated_profile)
    return project


__all__ = [
    "build_series_translation_context",
    "sync_v4_project_after_ocr",
    "sync_v4_project_and_continuity_after_translate",
]
