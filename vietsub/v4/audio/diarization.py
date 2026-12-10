"""Speaker diarization (ONNX embedding + pure-stdlib F0 fallback) and LLM multi-speaker casting."""
from __future__ import annotations

import copy
import json
import logging
import math
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event
from typing import Any, Literal, cast

from vietsub.v4.audio._dsp import (
    VOICE_SAMPLE_RATE,
    check_cancel,
    cosine_similarity,
    ensure_pcm16_wav,
    estimate_median_f0_hz,
    is_wav_file,
    notify_progress,
    read_wav_pcm16,
    rms_energy,
    slice_mono_ms,
    to_mono_floats,
    try_import,
    zero_crossing_rate,
)
from vietsub.v4.audio.model_manager import AudioModelManager
from vietsub.v4.contracts.project import CueV4, VoiceCastEntry
from vietsub.v4.contracts.series import SeriesProfileV4
from vietsub.v4.interfaces.audio import ISpeakerDiarizer
from vietsub.v4.interfaces.visual import ProgressFn

_LOG = logging.getLogger(__name__)

VoiceTrait = Literal["male_deep", "male_young", "female", "child_chibi"]
CastSource = Literal["series_inherited", "existing_locked", "llm", "heuristic"]
EmbeddingFn = Callable[[Sequence[float], int], Sequence[float] | None]
CastLlmFn = Callable[[str, Mapping[str, Any]], Mapping[str, Any] | str]


@dataclass(frozen=True)
class CueAcousticFeatures:
    """Per-cue acoustic descriptors extracted from the vocal track."""

    cue_id: str
    duration_ms: int
    rms_energy: float
    zero_crossing_rate: float
    median_f0_hz: float
    embedding: tuple[float, ...] | None = None


@dataclass(frozen=True)
class SpeakerAcousticProfile:
    """Aggregated acoustic profile for one diarized speaker cluster."""

    speaker_id: str
    cue_ids: tuple[str, ...]
    cue_count: int
    total_duration_ms: int
    median_f0_hz: float
    mean_energy: float
    mean_zcr: float
    voice_trait: VoiceTrait
    sample_texts: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "speaker_id": self.speaker_id,
            "cue_ids": list(self.cue_ids),
            "cue_count": self.cue_count,
            "total_duration_ms": self.total_duration_ms,
            "median_f0_hz": round(self.median_f0_hz, 2),
            "mean_energy": round(self.mean_energy, 4),
            "mean_zcr": round(self.mean_zcr, 4),
            "voice_trait": self.voice_trait,
            "sample_texts": list(self.sample_texts),
        }


@dataclass(frozen=True)
class DiarizationResult:
    """Full output of :class:`SpeakerDiarizer` including cluster profiles and backend metadata."""

    cues: list[CueV4]
    profiles: dict[str, SpeakerAcousticProfile]
    backend: str


@dataclass(frozen=True)
class AvailableVoice:
    """Descriptor for an available Vietnamese TTS voice used during voice casting."""

    voice_id: str
    provider: str
    trait: VoiceTrait
    display_name: str
    default_pitch: float = 0.0
    default_rate: float = 1.0
    default_volume_db: float = 0.0
    clone_ref_audio_path: str = ""


@dataclass(frozen=True)
class CastAssignment:
    """One locked mapping ``SPK_ID -> character_name -> VoiceCastEntry``."""

    speaker_id: str
    character_name: str
    voice_entry: VoiceCastEntry
    source: CastSource
    voice_trait: VoiceTrait


@dataclass(frozen=True)
class CastingResult:
    """Output of :class:`VoiceCaster` with locked voice cast and updated cues."""

    voice_cast: dict[str, VoiceCastEntry]
    speaker_characters: dict[str, str]
    assignments: dict[str, CastAssignment]
    cues: list[CueV4] = field(default_factory=list[CueV4])


DEFAULT_VIETNAMESE_VOICES: tuple[AvailableVoice, ...] = (
    AvailableVoice(
        voice_id="vi-VN-NamMinhNeural",
        provider="edge_tts",
        trait="male_deep",
        display_name="Nam Minh (Trầm ấm)",
        default_pitch=-1.5,
        default_rate=0.98,
    ),
    AvailableVoice(
        voice_id="vi-VN-NamMinhNeural",
        provider="edge_tts",
        trait="male_young",
        display_name="Nam Minh (Thanh niên)",
        default_pitch=0.5,
        default_rate=1.05,
    ),
    AvailableVoice(
        voice_id="vi-VN-HoaiMyNeural",
        provider="edge_tts",
        trait="female",
        display_name="Hoài My (Nữ chính)",
        default_pitch=0.0,
        default_rate=1.02,
    ),
    AvailableVoice(
        voice_id="vi-VN-HoaiMyNeural",
        provider="edge_tts",
        trait="child_chibi",
        display_name="Hoài My (Trẻ em / Chibi)",
        default_pitch=3.0,
        default_rate=1.10,
    ),
)


def classify_voice_trait(median_f0_hz: float, *, mean_zcr: float = 0.0) -> VoiceTrait:
    """Classify speaker acoustic profile into a coarse voice trait."""
    if median_f0_hz <= 0.0:
        return "male_young" if mean_zcr < 0.06 else "female"
    if median_f0_hz < 135.0:
        return "male_deep"
    if median_f0_hz < 175.0:
        return "male_young"
    if median_f0_hz < 265.0:
        return "female"
    return "child_chibi"


def _median(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2 == 1:
        return ordered[mid]
    return 0.5 * (ordered[mid - 1] + ordered[mid])


def _mean_vector(vectors: Sequence[Sequence[float]]) -> list[float]:
    if not vectors:
        return []
    dim = len(vectors[0])
    accum = [0.0] * dim
    for vec in vectors:
        for idx in range(dim):
            accum[idx] += vec[idx]
    inv = 1.0 / len(vectors)
    return [val * inv for val in accum]


def _cluster_embeddings_cosine(
    embeddings: Sequence[tuple[float, ...] | None],
    *,
    similarity_threshold: float,
    max_speakers: int,
) -> list[int]:
    """Greedy + agglomerative cosine clustering returning 0-based cluster IDs."""
    clusters: list[list[tuple[float, ...]]] = []
    centroids: list[list[float]] = []
    labels: list[int] = []

    for vec in embeddings:
        if vec is None or not vec:
            labels.append(-1)
            continue
        best_idx = -1
        best_sim = -2.0
        for idx, centroid in enumerate(centroids):
            sim = cosine_similarity(vec, centroid)
            if sim > best_sim:
                best_sim = sim
                best_idx = idx
        if best_idx >= 0 and best_sim >= similarity_threshold:
            clusters[best_idx].append(vec)
            centroids[best_idx] = _mean_vector(clusters[best_idx])
            labels.append(best_idx)
        else:
            clusters.append([vec])
            centroids.append(list(vec))
            labels.append(len(clusters) - 1)

    while len(clusters) > max_speakers:
        pair = _closest_cosine_pair(centroids)
        if pair is None:
            break
        keep, drop = pair
        clusters[keep].extend(clusters[drop])
        centroids[keep] = _mean_vector(clusters[keep])
        del clusters[drop]
        del centroids[drop]
        labels = [
            keep if cid == drop else (cid - 1 if cid > drop else cid)
            for cid in labels
        ]

    return _fill_unassigned_labels(labels)


def _closest_cosine_pair(centroids: Sequence[Sequence[float]]) -> tuple[int, int] | None:
    best_pair: tuple[int, int] | None = None
    best_sim = -2.0
    for i in range(len(centroids)):
        for j in range(i + 1, len(centroids)):
            sim = cosine_similarity(centroids[i], centroids[j])
            if sim > best_sim:
                best_sim = sim
                best_pair = (i, j)
    return best_pair


def _pitch_distance_semitones(f0_a: float, zcr_a: float, f0_b: float, zcr_b: float) -> float:
    semitones = abs(12.0 * math.log2(f0_a / f0_b))
    return semitones + 8.0 * abs(zcr_a - zcr_b)


def _cluster_dsp_features(
    features: Sequence[CueAcousticFeatures],
    *,
    semitone_threshold: float,
    max_speakers: int,
) -> list[int]:
    """Cluster cues purely from F0 (semitone distance) and ZCR without ML dependencies."""
    cluster_f0s: list[list[float]] = []
    cluster_zcrs: list[list[float]] = []
    labels: list[int] = []

    for feat in features:
        if feat.median_f0_hz <= 0.0:
            labels.append(-1)
            continue
        best_idx = -1
        best_dist = float("inf")
        for idx, (f0_list, zcr_list) in enumerate(zip(cluster_f0s, cluster_zcrs, strict=True)):
            dist = _pitch_distance_semitones(
                feat.median_f0_hz,
                feat.zero_crossing_rate,
                _median(f0_list),
                sum(zcr_list) / len(zcr_list),
            )
            if dist < best_dist:
                best_dist = dist
                best_idx = idx
        if best_idx >= 0 and best_dist <= semitone_threshold:
            cluster_f0s[best_idx].append(feat.median_f0_hz)
            cluster_zcrs[best_idx].append(feat.zero_crossing_rate)
            labels.append(best_idx)
        else:
            cluster_f0s.append([feat.median_f0_hz])
            cluster_zcrs.append([feat.zero_crossing_rate])
            labels.append(len(cluster_f0s) - 1)

    while len(cluster_f0s) > max_speakers:
        pair = _closest_pitch_pair(cluster_f0s, cluster_zcrs)
        if pair is None:
            break
        keep, drop = pair
        cluster_f0s[keep].extend(cluster_f0s[drop])
        cluster_zcrs[keep].extend(cluster_zcrs[drop])
        del cluster_f0s[drop]
        del cluster_zcrs[drop]
        labels = [
            keep if cid == drop else (cid - 1 if cid > drop else cid)
            for cid in labels
        ]

    return _fill_unassigned_labels(labels)


def _closest_pitch_pair(
    cluster_f0s: Sequence[Sequence[float]],
    cluster_zcrs: Sequence[Sequence[float]],
) -> tuple[int, int] | None:
    best_pair: tuple[int, int] | None = None
    best_dist = float("inf")
    for i in range(len(cluster_f0s)):
        f0_i = _median(cluster_f0s[i])
        zcr_i = sum(cluster_zcrs[i]) / len(cluster_zcrs[i])
        for j in range(i + 1, len(cluster_f0s)):
            dist = _pitch_distance_semitones(f0_i, zcr_i, _median(cluster_f0s[j]), sum(cluster_zcrs[j]) / len(cluster_zcrs[j]))
            if dist < best_dist:
                best_dist = dist
                best_pair = (i, j)
    return best_pair


def _fill_unassigned_labels(labels: Sequence[int]) -> list[int]:
    """Attach unvoiced/silent cues to the most recent active speaker (or cluster 0)."""
    filled: list[int] = []
    last_valid = next((cid for cid in labels if cid >= 0), 0)
    for cid in labels:
        if cid >= 0:
            last_valid = cid
            filled.append(cid)
        else:
            filled.append(last_valid)
    return _renumber_by_first_appearance(filled)


def _renumber_by_first_appearance(labels: Sequence[int]) -> list[int]:
    mapping: dict[int, int] = {}
    ordered: list[int] = []
    for cid in labels:
        if cid not in mapping:
            mapping[cid] = len(mapping)
        ordered.append(mapping[cid])
    return ordered


def _try_onnx_speaker_embedding(session: Any, samples: Sequence[float], sample_rate: int) -> tuple[float, ...] | None:
    """Run an optional WeSpeaker/CAM++ ONNX session if ``numpy`` is available."""
    np_mod = try_import("numpy")
    if np_mod is None or not samples:
        return None
    try:
        np_any: Any = np_mod
        inputs = cast("list[Any]", session.get_inputs())
        if not inputs:
            return None
        input_name = str(inputs[0].name)
        input_shape = list(cast("Sequence[Any]", inputs[0].shape))
        if len(input_shape) == 3:
            num_bins = int(input_shape[2]) if isinstance(input_shape[2], int) and input_shape[2] > 0 else 80
            tensor = _compute_log_mel_fbank_numpy(np_any, samples, sample_rate, num_bins=num_bins)
        else:
            arr = np_any.asarray(samples, dtype=np_any.float32)
            tensor = arr.reshape(1, -1)
        outputs = cast("list[Any]", session.run(None, {input_name: tensor}))
        if not outputs:
            return None
        flat = cast("list[float]", np_any.asarray(outputs[0], dtype=np_any.float32).reshape(-1).tolist())
        return tuple(float(v) for v in flat) if flat else None
    except Exception:  # noqa: BLE001 — shape/runtime mismatch falls back cleanly to DSP
        _LOG.debug("ONNX speaker embedding inference failed; using DSP fallback.", exc_info=True)
        return None


def _compute_log_mel_fbank_numpy(np_any: Any, samples: Sequence[float], sample_rate: int, *, num_bins: int = 80) -> Any:
    """Compute a lightweight log-energy filterbank matrix ``(1, T, num_bins)`` using NumPy."""
    wav = np_any.asarray(samples, dtype=np_any.float32)
    frame_len = max(256, int(sample_rate * 0.025))
    hop_len = max(128, int(sample_rate * 0.010))
    n_fft = 1
    while n_fft < frame_len:
        n_fft *= 2
    if len(wav) < frame_len:
        wav = np_any.pad(wav, (0, frame_len - len(wav)))
    n_frames = 1 + (len(wav) - frame_len) // hop_len
    window = np_any.hanning(frame_len).astype(np_any.float32)
    frames = np_any.stack([wav[i * hop_len : i * hop_len + frame_len] * window for i in range(n_frames)], axis=0)
    spec = np_any.abs(np_any.fft.rfft(frames, n=n_fft)) ** 2
    n_freq = int(spec.shape[1])
    edges = np_any.linspace(0, n_freq - 1, num_bins + 2, dtype=np_any.int32)
    feats = np_any.zeros((n_frames, num_bins), dtype=np_any.float32)
    for b in range(num_bins):
        lo = int(edges[b])
        hi = max(lo + 1, int(edges[b + 2]))
        feats[:, b] = np_any.log(np_any.mean(spec[:, lo:hi], axis=1) + 1e-6)
    feats = feats - np_any.mean(feats, axis=0, keepdims=True)
    return feats.reshape(1, n_frames, num_bins)


class SpeakerDiarizer(ISpeakerDiarizer):
    """Clusters cue vocal segments into stable ``SPK_01``, ``SPK_02``... speaker IDs.

    Uses ONNX Runtime + WeSpeaker/CAM++ embeddings when installed, and always provides
    a pure-stdlib autocorrelation F0 + energy + ZCR clustering fallback.
    """

    def __init__(
        self,
        *,
        model_manager: AudioModelManager | None = None,
        embedding_model: str = "wespeaker_resnet34",
        cosine_threshold: float = 0.72,
        pitch_threshold_semitones: float = 4.5,
        max_speakers: int = 8,
        ffmpeg_path: str | None = None,
        extract_embedding_fn: EmbeddingFn | None = None,
    ) -> None:
        self._model_manager = model_manager
        self._embedding_model = embedding_model
        self._cosine_threshold = cosine_threshold
        self._pitch_threshold_semitones = pitch_threshold_semitones
        self._max_speakers = max(1, max_speakers)
        self._ffmpeg_path = ffmpeg_path
        self._extract_embedding_fn = extract_embedding_fn
        self._last_result: DiarizationResult | None = None

    @property
    def last_profiles(self) -> dict[str, SpeakerAcousticProfile]:
        """Acoustic profiles captured during the most recent :meth:`diarize` call."""
        return dict(self._last_result.profiles) if self._last_result is not None else {}

    @property
    def last_backend(self) -> str:
        return self._last_result.backend if self._last_result is not None else ""

    def _load_mono_audio(self, audio_path: str, cancel: Event | None) -> tuple[list[float], int]:
        if is_wav_file(audio_path):
            wav = read_wav_pcm16(audio_path)
            return to_mono_floats(wav), wav.sample_rate
        with tempfile.TemporaryDirectory(prefix="v4-diarize-") as tmp_dir:
            wav_path = Path(tmp_dir) / "vocal_16k.wav"
            ensure_pcm16_wav(
                audio_path,
                wav_path,
                sample_rate=VOICE_SAMPLE_RATE,
                channels=1,
                ffmpeg_path=self._ffmpeg_path,
                cancel=cancel,
            )
            wav = read_wav_pcm16(wav_path)
            return to_mono_floats(wav), wav.sample_rate

    def _resolve_onnx_session(self) -> Any | None:
        if self._extract_embedding_fn is not None or self._model_manager is None:
            return None
        if not self._model_manager.is_model_installed(self._embedding_model):
            return None
        model_path = self._model_manager.get_model_path(self._embedding_model)
        return self._model_manager.create_onnx_session(model_path)

    def diarize_with_profiles(
        self,
        audio_path: str,
        cues: Sequence[CueV4],
        *,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> DiarizationResult:
        """Assign ``speaker_id`` to cloned cues and return full speaker acoustic profiles."""
        check_cancel(cancel)
        if not cues:
            empty = DiarizationResult(cues=[], profiles={}, backend="none")
            self._last_result = empty
            notify_progress(on_progress, 100.0, "No cues to diarize.")
            return empty

        notify_progress(on_progress, 10.0, "Loading vocal audio for diarization")
        mono, sample_rate = self._load_mono_audio(audio_path, cancel)
        onnx_session = self._resolve_onnx_session()

        features: list[CueAcousticFeatures] = []
        total = len(cues)
        for idx, cue in enumerate(cues, start=1):
            check_cancel(cancel)
            seg = slice_mono_ms(mono, sample_rate, cue.start_ms, cue.end_ms)
            energy = rms_energy(seg)
            zcr = zero_crossing_rate(seg)
            f0_hz = estimate_median_f0_hz(seg, sample_rate)
            embedding: tuple[float, ...] | None = None
            if self._extract_embedding_fn is not None:
                raw_vec = self._extract_embedding_fn(seg, sample_rate)
                embedding = tuple(float(v) for v in raw_vec) if raw_vec else None
            elif onnx_session is not None:
                embedding = _try_onnx_speaker_embedding(onnx_session, seg, sample_rate)
            features.append(
                CueAcousticFeatures(
                    cue_id=cue.id,
                    duration_ms=max(0, cue.end_ms - cue.start_ms),
                    rms_energy=energy,
                    zero_crossing_rate=zcr,
                    median_f0_hz=f0_hz,
                    embedding=embedding,
                )
            )
            notify_progress(on_progress, 10.0 + (idx / total) * 65.0, f"Analyzed cue {idx}/{total}")

        has_embeddings = any(item.embedding is not None for item in features)
        if has_embeddings:
            cluster_ids = _cluster_embeddings_cosine(
                [item.embedding for item in features],
                similarity_threshold=self._cosine_threshold,
                max_speakers=self._max_speakers,
            )
            backend = "onnx_embedding" if onnx_session is not None else "custom_embedding"
        else:
            cluster_ids = _cluster_dsp_features(
                features,
                semitone_threshold=self._pitch_threshold_semitones,
                max_speakers=self._max_speakers,
            )
            backend = "stdlib_dsp_f0"

        updated_cues, profiles = _build_diarized_output(cues, features, cluster_ids)
        result = DiarizationResult(cues=updated_cues, profiles=profiles, backend=backend)
        self._last_result = result
        notify_progress(on_progress, 100.0, f"Diarization complete ({len(profiles)} speakers via {backend})")
        return result

    def diarize(
        self,
        audio_path: str,
        cues: Sequence[CueV4],
        *,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> list[CueV4]:
        """Implement :meth:`ISpeakerDiarizer.diarize` returning updated cues."""
        return self.diarize_with_profiles(audio_path, cues, cancel=cancel, on_progress=on_progress).cues


def _build_diarized_output(
    cues: Sequence[CueV4],
    features: Sequence[CueAcousticFeatures],
    cluster_ids: Sequence[int],
) -> tuple[list[CueV4], dict[str, SpeakerAcousticProfile]]:
    updated: list[CueV4] = []
    buckets: dict[str, list[tuple[CueV4, CueAcousticFeatures]]] = {}

    for cue, feat, cid in zip(cues, features, cluster_ids, strict=True):
        cloned = copy.deepcopy(cue)
        speaker_id = f"SPK_{cid + 1:02d}"
        cloned.speaker_id = speaker_id
        cloned.validate()
        updated.append(cloned)
        buckets.setdefault(speaker_id, []).append((cloned, feat))

    profiles: dict[str, SpeakerAcousticProfile] = {}
    for speaker_id, items in buckets.items():
        voiced_f0s = [feat.median_f0_hz for _, feat in items if feat.median_f0_hz > 0.0]
        med_f0 = _median(voiced_f0s)
        mean_energy = sum(feat.rms_energy for _, feat in items) / len(items)
        mean_zcr = sum(feat.zero_crossing_rate for _, feat in items) / len(items)
        samples = tuple(
            (cue.translated_text or cue.raw_text).strip()
            for cue, _ in items
            if (cue.translated_text or cue.raw_text).strip()
        )[:5]
        profiles[speaker_id] = SpeakerAcousticProfile(
            speaker_id=speaker_id,
            cue_ids=tuple(cue.id for cue, _ in items),
            cue_count=len(items),
            total_duration_ms=sum(feat.duration_ms for _, feat in items),
            median_f0_hz=med_f0,
            mean_energy=mean_energy,
            mean_zcr=mean_zcr,
            voice_trait=classify_voice_trait(med_f0, mean_zcr=mean_zcr),
            sample_texts=samples,
        )
    return updated, profiles


def _build_casting_prompt(
    unmapped_profiles: Sequence[SpeakerAcousticProfile],
    voices: Sequence[AvailableVoice],
    series_profile: SeriesProfileV4 | None,
    script_context: str,
) -> tuple[str, dict[str, Any]]:
    characters_payload = (
        [
            {
                "name": ch.name,
                "gender": ch.gender,
                "speaker_id": ch.speaker_id,
                "role_note": ch.role_note,
            }
            for ch in series_profile.continuity_memory.characters
        ]
        if series_profile is not None
        else []
    )
    payload: dict[str, Any] = {
        "speakers": [profile.to_dict() for profile in unmapped_profiles],
        "available_voices": [
            {
                "voice_id": v.voice_id,
                "provider": v.provider,
                "trait": v.trait,
                "display_name": v.display_name,
                "default_pitch": v.default_pitch,
                "default_rate": v.default_rate,
            }
            for v in voices
        ],
        "series_characters": characters_payload,
        "script_context": script_context[:4000],
    }
    prompt = (
        "Assign each SPK_ID to a character_name and Vietnamese TTS voice from available_voices. "
        "Return strict JSON mapping SPK_ID -> {character_name, voice_id, provider, pitch, rate, volume_db}."
    )
    return prompt, payload


def _parse_llm_casting_response(raw: Mapping[str, Any] | str) -> dict[str, Mapping[str, Any]]:
    parsed: object
    if isinstance(raw, str):
        text = raw.strip()
        if text.startswith("```"):
            lines = [line for line in text.splitlines() if not line.strip().startswith("```")]
            text = "\n".join(lines).strip()
        try:
            parsed = json.loads(text)
        except ValueError:
            return {}
    else:
        parsed = raw
    if not isinstance(parsed, Mapping):
        return {}
    root = cast("Mapping[str, Any]", parsed)
    mapping_obj = root.get("cast", root)
    if not isinstance(mapping_obj, Mapping):
        return {}
    result: dict[str, Mapping[str, Any]] = {}
    for key, val in cast("Mapping[object, Any]", mapping_obj).items():
        if isinstance(key, str) and isinstance(val, Mapping):
            result[key] = cast("Mapping[str, Any]", val)
    return result


def _entry_from_llm_item(
    item: Mapping[str, Any],
    voices: Sequence[AvailableVoice],
    fallback_trait: VoiceTrait,
) -> tuple[str, VoiceCastEntry] | None:
    voice_id = item.get("voice_id")
    if not isinstance(voice_id, str) or not voice_id.strip():
        return None
    matched = next((v for v in voices if v.voice_id == voice_id), None)
    provider_raw = item.get("provider")
    provider = str(provider_raw).strip() if isinstance(provider_raw, str) and provider_raw.strip() else (
        matched.provider if matched is not None else "edge_tts"
    )
    pitch = _safe_float(item.get("pitch"), matched.default_pitch if matched else 0.0, -12.0, 12.0)
    rate = _safe_float(item.get("rate"), matched.default_rate if matched else 1.0, 0.5, 2.0)
    volume_db = _safe_float(item.get("volume_db"), matched.default_volume_db if matched else 0.0, -40.0, 20.0)
    clone_ref = str(item.get("clone_ref_audio_path") or (matched.clone_ref_audio_path if matched else ""))
    entry = VoiceCastEntry(
        voice_id=voice_id.strip(),
        provider=provider,
        pitch=pitch,
        rate=rate,
        volume_db=volume_db,
        clone_ref_audio_path=clone_ref,
    )
    try:
        entry.validate()
    except ValueError:
        return None
    char_raw = item.get("character_name")
    char_name = str(char_raw).strip() if isinstance(char_raw, str) and char_raw.strip() else f"Nhân vật ({fallback_trait})"
    return char_name, entry


def _safe_float(value: object, default: float, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    num = float(value)
    if not math.isfinite(num):
        return default
    return max(low, min(high, num))


class VoiceCaster:
    """Locks ``SPK_ID -> character_name -> VoiceCastEntry`` across episodes using series memory, LLM, or F0 heuristics."""

    def __init__(
        self,
        *,
        available_voices: Sequence[AvailableVoice] | None = None,
        llm_provider: CastLlmFn | None = None,
    ) -> None:
        self._available_voices: tuple[AvailableVoice, ...] = (
            tuple(available_voices) if available_voices else DEFAULT_VIETNAMESE_VOICES
        )
        self._llm_provider = llm_provider

    def _series_character_name(self, speaker_id: str, series_profile: SeriesProfileV4 | None) -> str:
        if series_profile is None:
            return speaker_id
        for character in series_profile.continuity_memory.characters:
            if character.speaker_id == speaker_id and character.name.strip():
                return character.name.strip()
        return speaker_id

    def _heuristic_entry(
        self,
        profile: SpeakerAcousticProfile,
        voices: Sequence[AvailableVoice],
        trait_usage: dict[VoiceTrait, int],
    ) -> VoiceCastEntry:
        trait = profile.voice_trait
        candidates = [v for v in voices if v.trait == trait]
        if not candidates:
            is_male = trait in ("male_deep", "male_young")
            candidates = [
                v for v in voices if (v.trait in ("male_deep", "male_young")) == is_male
            ] or list(voices)
        count = trait_usage.get(trait, 0)
        trait_usage[trait] = count + 1
        chosen = candidates[count % len(candidates)]
        pitch_offsets = (0.0, 1.0, -1.0, 2.0, -2.0)
        pitch_delta = pitch_offsets[count % len(pitch_offsets)] if count >= len(candidates) else 0.0
        entry = VoiceCastEntry(
            voice_id=chosen.voice_id,
            provider=chosen.provider,
            pitch=max(-12.0, min(12.0, chosen.default_pitch + pitch_delta)),
            rate=chosen.default_rate,
            volume_db=chosen.default_volume_db,
            clone_ref_audio_path=chosen.clone_ref_audio_path,
        )
        entry.validate()
        return entry

    def cast_speakers(
        self,
        speaker_profiles: Mapping[str, SpeakerAcousticProfile],
        cues: Sequence[CueV4],
        *,
        series_profile: SeriesProfileV4 | None = None,
        existing_voice_cast: Mapping[str, VoiceCastEntry] | None = None,
        available_voices: Sequence[AvailableVoice] | None = None,
        script_context: str = "",
        llm_provider: CastLlmFn | None = None,
    ) -> CastingResult:
        """Produce a locked multi-speaker voice cast and assign ``character_name`` to cues."""
        voices = tuple(available_voices) if available_voices else self._available_voices
        provider_fn = llm_provider if llm_provider is not None else self._llm_provider
        series_cast = series_profile.voice_cast if series_profile is not None else {}
        locked_existing = existing_voice_cast or {}

        assignments: dict[str, CastAssignment] = {}
        unmapped: list[SpeakerAcousticProfile] = []

        for speaker_id in sorted(speaker_profiles):
            profile = speaker_profiles[speaker_id]
            if speaker_id in series_cast:
                entry = copy.deepcopy(series_cast[speaker_id])
                entry.validate()
                assignments[speaker_id] = CastAssignment(
                    speaker_id=speaker_id,
                    character_name=self._series_character_name(speaker_id, series_profile),
                    voice_entry=entry,
                    source="series_inherited",
                    voice_trait=profile.voice_trait,
                )
            elif speaker_id in locked_existing:
                entry = copy.deepcopy(locked_existing[speaker_id])
                entry.validate()
                assignments[speaker_id] = CastAssignment(
                    speaker_id=speaker_id,
                    character_name=self._series_character_name(speaker_id, series_profile),
                    voice_entry=entry,
                    source="existing_locked",
                    voice_trait=profile.voice_trait,
                )
            else:
                unmapped.append(profile)

        if unmapped and provider_fn is not None:
            prompt, payload = _build_casting_prompt(unmapped, voices, series_profile, script_context)
            try:
                raw_reply = provider_fn(prompt, payload)
                llm_map = _parse_llm_casting_response(raw_reply)
            except Exception:  # noqa: BLE001 — offline or broken LLM falls back to acoustic heuristics
                _LOG.warning("VoiceCaster LLM provider failed; falling back to heuristic casting.", exc_info=True)
                llm_map = {}
            for profile in unmapped:
                if profile.speaker_id not in llm_map:
                    continue
                parsed = _entry_from_llm_item(llm_map[profile.speaker_id], voices, profile.voice_trait)
                if parsed is not None:
                    char_name, entry = parsed
                    assignments[profile.speaker_id] = CastAssignment(
                        speaker_id=profile.speaker_id,
                        character_name=char_name,
                        voice_entry=entry,
                        source="llm",
                        voice_trait=profile.voice_trait,
                    )

        trait_usage: dict[VoiceTrait, int] = {}
        for profile in unmapped:
            if profile.speaker_id in assignments:
                continue
            entry = self._heuristic_entry(profile, voices, trait_usage)
            char_name = self._series_character_name(profile.speaker_id, series_profile)
            if char_name == profile.speaker_id:
                char_name = f"Nhân vật {profile.speaker_id.removeprefix('SPK_')}"
            assignments[profile.speaker_id] = CastAssignment(
                speaker_id=profile.speaker_id,
                character_name=char_name,
                voice_entry=entry,
                source="heuristic",
                voice_trait=profile.voice_trait,
            )

        voice_cast: dict[str, VoiceCastEntry] = {
            spk_id: copy.deepcopy(entry) for spk_id, entry in series_cast.items()
        }
        for spk_id, entry in locked_existing.items():
            voice_cast.setdefault(spk_id, copy.deepcopy(entry))
        speaker_characters: dict[str, str] = {}
        for spk_id, assign in assignments.items():
            voice_cast[spk_id] = assign.voice_entry
            speaker_characters[spk_id] = assign.character_name

        updated_cues: list[CueV4] = []
        for cue in cues:
            cloned = copy.deepcopy(cue)
            if cloned.speaker_id and cloned.speaker_id in speaker_characters and not cloned.character_name:
                cloned.character_name = speaker_characters[cloned.speaker_id]
            cloned.validate()
            updated_cues.append(cloned)

        return CastingResult(
            voice_cast=voice_cast,
            speaker_characters=speaker_characters,
            assignments=assignments,
            cues=updated_cues,
        )


__all__ = [
    "DEFAULT_VIETNAMESE_VOICES",
    "AvailableVoice",
    "CastAssignment",
    "CastLlmFn",
    "CastSource",
    "CastingResult",
    "CueAcousticFeatures",
    "DiarizationResult",
    "EmbeddingFn",
    "SpeakerAcousticProfile",
    "SpeakerDiarizer",
    "VoiceCaster",
    "VoiceTrait",
    "classify_voice_trait",
]
