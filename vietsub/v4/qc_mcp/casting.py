"""Multi-voice casting helper for MCP ``v4_cast_voices`` tool.

Combines speaker diarization (via ``AudioProvider``), inheritance from
``SeriesProfileV4`` voice cast & continuity characters, injectable ``LlmProvider``
casting with deterministic Vietnamese gender-aware fallback, and manual overrides.
"""
from __future__ import annotations

import copy
import json
from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any, cast

from vietsub.v4.contracts.project import CueV4, ProjectV4, VoiceCastEntry
from vietsub.v4.contracts.series import CharacterProfile, SeriesProfileV4
from vietsub.v4.qc_mcp.providers import (
    AudioProvider,
    LlmProvider,
    extract_json_object,
    now_iso,
)

DEFAULT_VOICE_POOL: tuple[dict[str, Any], ...] = (
    {"voice_id": "vi-VN-NamMinhNeural", "provider": "edge_tts", "gender": "male", "pitch": 0.0, "rate": 1.0},
    {"voice_id": "vi-VN-HoaiMyNeural", "provider": "edge_tts", "gender": "female", "pitch": 0.0, "rate": 1.0},
    {"voice_id": "vi-VN-NamMinhNeural", "provider": "edge_tts", "gender": "male", "pitch": -1.5, "rate": 0.96},
    {"voice_id": "vi-VN-HoaiMyNeural", "provider": "edge_tts", "gender": "female", "pitch": 1.2, "rate": 1.04},
)


def _speaker_samples(cues: Sequence[CueV4]) -> dict[str, dict[str, Any]]:
    grouped: dict[str, list[CueV4]] = defaultdict(list)
    for cue in cues:
        speaker_id = cue.speaker_id or "DEFAULT"
        grouped[speaker_id].append(cue)
    summary: dict[str, dict[str, Any]] = {}
    for speaker_id, items in sorted(grouped.items()):
        char_name = next((c.character_name for c in items if c.character_name), "")
        samples = [c.translated_text for c in items if c.translated_text.strip()][:4]
        summary[speaker_id] = {
            "speaker_id": speaker_id,
            "character_name": char_name,
            "cue_count": len(items),
            "sample_lines": samples,
        }
    return summary


def _find_character(
    speaker_id: str,
    character_name: str,
    profile: SeriesProfileV4 | None,
) -> CharacterProfile | None:
    if profile is None:
        return None
    for person in profile.continuity_memory.characters:
        if person.speaker_id == speaker_id:
            return person
        if character_name and person.name.casefold() == character_name.casefold():
            return person
    return None


def _llm_cast_speakers(
    llm: LlmProvider | None,
    unassigned: Mapping[str, dict[str, Any]],
    voice_pool: Sequence[Mapping[str, Any]],
    series_profile: SeriesProfileV4 | None,
) -> dict[str, VoiceCastEntry]:
    if llm is None or not unassigned:
        return {}
    system_prompt = (
        "Bạn là đạo diễn lồng tiếng tiếng Việt. Hãy chọn giọng phù hợp từ available_voices cho mỗi speaker_id. "
        "Chỉ trả về đúng một JSON object dạng {\"voice_cast\": {\"SPK_01\": {\"voice_id\": ..., \"provider\": ..., \"pitch\": 0.0, \"rate\": 1.0}}}."
    )
    payload: dict[str, Any] = {
        "series_name": series_profile.series_name if series_profile is not None else "",
        "speakers": list(unassigned.values()),
        "available_voices": list(voice_pool),
    }
    try:
        raw = llm.complete(system_prompt, json.dumps(payload, ensure_ascii=False))
        parsed = extract_json_object(raw, field="cast_voices_llm")
    except Exception:  # noqa: BLE001 — fallback cleanly to deterministic voice pool
        return {}
    raw_cast = parsed.get("voice_cast")
    if not isinstance(raw_cast, Mapping):
        return {}
    result: dict[str, VoiceCastEntry] = {}
    for speaker_id, spec in cast("Mapping[object, object]", raw_cast).items():
        if not isinstance(speaker_id, str) or speaker_id not in unassigned or not isinstance(spec, Mapping):
            continue
        spec_map = cast("Mapping[str, Any]", spec)
        try:
            entry = VoiceCastEntry.from_dict(
                {
                    "voice_id": spec_map.get("voice_id", "vi-VN-NamMinhNeural"),
                    "provider": spec_map.get("provider", "edge_tts"),
                    "pitch": spec_map.get("pitch", 0.0),
                    "rate": spec_map.get("rate", 1.0),
                    "volume_db": spec_map.get("volume_db", 0.0),
                    "clone_ref_audio_path": spec_map.get("clone_ref_audio_path", ""),
                },
                f"voice_cast[{speaker_id}]",
            )
            result[speaker_id] = entry
        except ValueError:
            continue
    return result


def _deterministic_cast_entry(
    speaker_id: str,
    info: Mapping[str, Any],
    profile: SeriesProfileV4 | None,
    voice_pool: Sequence[Mapping[str, Any]],
    slot_index: int,
) -> VoiceCastEntry:
    char_name = str(info.get("character_name") or "")
    person = _find_character(speaker_id, char_name, profile)
    gender = person.gender if person is not None else "unknown"
    matching = [v for v in voice_pool if str(v.get("gender") or "unknown") == gender] if gender != "unknown" else []
    pool = matching or list(voice_pool) or list(DEFAULT_VOICE_POOL)
    chosen = pool[slot_index % len(pool)]
    entry = VoiceCastEntry(
        voice_id=str(chosen.get("voice_id") or "vi-VN-NamMinhNeural"),
        provider=str(chosen.get("provider") or "edge_tts"),
        pitch=float(chosen.get("pitch", 0.0)),
        rate=float(chosen.get("rate", 1.0)),
        volume_db=float(chosen.get("volume_db", 0.0)),
        clone_ref_audio_path=str(chosen.get("clone_ref_audio_path") or ""),
    )
    entry.validate(f"voice_cast[{speaker_id}]")
    return entry


def cast_project_voices(
    project: ProjectV4,
    *,
    audio_provider: AudioProvider | None = None,
    llm_provider: LlmProvider | None = None,
    series_profile: SeriesProfileV4 | None = None,
    run_diarization: bool = True,
    use_llm_casting: bool = True,
    overrides: Mapping[str, Any] | None = None,
    available_voices: Sequence[Mapping[str, Any]] | None = None,
) -> tuple[ProjectV4, dict[str, Any]]:
    """Run diarization, inherit series cast, cast unassigned speakers, and apply manual overrides."""
    working = copy.deepcopy(project)
    working.validate()
    diarized = False

    if run_diarization and audio_provider is not None and working.cues:
        working.cues = audio_provider.diarize(working.source_video_path, working.cues)
        diarized = True

    if series_profile is not None:
        working.series_profile_id = series_profile.profile_id
        for cue in working.cues:
            if cue.speaker_id and not cue.character_name:
                person = _find_character(cue.speaker_id, "", series_profile)
                if person is not None:
                    cue.character_name = person.name

    speakers = _speaker_samples(working.cues)
    new_cast: dict[str, VoiceCastEntry] = copy.deepcopy(working.voice_cast)
    inherited_ids: list[str] = []

    if series_profile is not None:
        for speaker_id, entry in series_profile.voice_cast.items():
            if speaker_id in speakers or not speakers:
                new_cast[speaker_id] = copy.deepcopy(entry)
                inherited_ids.append(speaker_id)

    unassigned = {spk: info for spk, info in speakers.items() if spk not in new_cast}
    voice_pool: Sequence[Mapping[str, Any]] = available_voices if available_voices else DEFAULT_VOICE_POOL
    llm_cast = (
        _llm_cast_speakers(llm_provider, unassigned, voice_pool, series_profile)
        if use_llm_casting
        else {}
    )
    llm_assigned: list[str] = []
    fallback_assigned: list[str] = []
    for slot, (speaker_id, info) in enumerate(sorted(unassigned.items())):
        if speaker_id in llm_cast:
            new_cast[speaker_id] = llm_cast[speaker_id]
            llm_assigned.append(speaker_id)
        else:
            new_cast[speaker_id] = _deterministic_cast_entry(speaker_id, info, series_profile, voice_pool, slot)
            fallback_assigned.append(speaker_id)

    overridden: list[str] = []
    if overrides:
        for speaker_id, raw_entry in overrides.items():
            entry = VoiceCastEntry.from_dict(raw_entry, f"overrides[{speaker_id}]")
            new_cast[speaker_id] = entry
            overridden.append(speaker_id)

    working.voice_cast = new_cast
    working.updated_at = now_iso()
    working.validate()

    summary: dict[str, Any] = {
        "project_id": working.project_id,
        "series_profile_id": working.series_profile_id,
        "diarization_ran": diarized,
        "speakers_detected": sorted(speakers),
        "inherited_from_series": sorted(set(inherited_ids)),
        "llm_cast_speakers": sorted(llm_assigned),
        "fallback_cast_speakers": sorted(fallback_assigned),
        "overridden_speakers": sorted(overridden),
        "voice_cast": {key: val.to_dict() for key, val in sorted(working.voice_cast.items())},
    }
    return working, summary


__all__ = [
    "DEFAULT_VOICE_POOL",
    "cast_project_voices",
]
