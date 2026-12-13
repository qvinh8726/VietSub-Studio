"""Multi-lane TTS overlap mixing, sidechain envelope ducking, Vietnamese EQ, and 2-pass -14 LUFS mastering."""
from __future__ import annotations

import array
import copy
import json
import logging
import math
import os
import re
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event
from typing import Any, cast

from vietsub.core import fsio
from vietsub.v4.audio._dsp import (
    DEFAULT_SAMPLE_RATE,
    PCM16_MAX,
    AudioPipelineError,
    WavAudio,
    check_cancel,
    clamp_pcm16,
    db_to_linear,
    ensure_pcm16_wav,
    linear_to_db,
    notify_progress,
    read_wav_pcm16,
    resolve_ffmpeg,
    rms_energy,
    run_process,
    to_mono_floats,
    validate_input_file,
    validate_output_path,
    wav_duration_ms,
    write_wav_pcm16,
)
from vietsub.v4.audio.vocal_separation import HybridBedBuilder
from vietsub.v4.contracts.common import refuse_links
from vietsub.v4.contracts.project import AudioConfig, CueV4, VoiceCastEntry
from vietsub.v4.ffmpeg_compat import filter_complex_file_flag
from vietsub.v4.interfaces.audio import AudioMixResult, IHybridAudioMixer
from vietsub.v4.interfaces.visual import ProgressFn

_LOG = logging.getLogger(__name__)

QC_FLAG_SAME_SPEAKER_OVERLAP = "SAME_SPEAKER_OVERLAP"
SIDECHAIN_ATTACK_MS = 25.0
SIDECHAIN_RELEASE_MS = 220.0
SIDECHAIN_THRESHOLD_DB = -26.0
SIDECHAIN_RATIO = 4.0
DEFAULT_TARGET_TRUE_PEAK_DBTP = -1.0
DEFAULT_TARGET_LRA = 11.0
VOICE_TARGET_RMS_DBFS = -18.0
MAX_SAME_SPEAKER_NUDGE_MS = 200
MIN_SAME_SPEAKER_GAP_MS = 20
_LOUDNORM_JSON_RE = re.compile(r"\{[^{}]*\"input_i\"[^{}]*\}", re.DOTALL)


@dataclass(frozen=True)
class LanePlacement:
    """Resolved timeline placement for one spoken TTS cue on a multi-lane bus."""

    cue_id: str
    speaker_id: str | None
    audio_path: str
    play_start_ms: int
    duration_ms: int
    lane_index: int
    nudged_ms: int = 0
    volume_db: float = 0.0


@dataclass(frozen=True)
class LaneAssignmentPlan:
    """Result of multi-lane assignment across all active cues."""

    cues: list[CueV4]
    placements: tuple[LanePlacement, ...]
    lane_count: int
    same_speaker_overlaps: tuple[str, ...] = ()


@dataclass(frozen=True)
class MasterLoudnessStats:
    """Detailed metering and filtergraph diagnostics from :class:`HybridAudioMixer`."""

    measured_lufs: float
    measured_true_peak: float
    target_lufs: float
    target_true_peak: float
    pass1_input_lufs: float | None = None
    normalization_type: str = "linear"
    lane_count: int = 0
    filter_script: str = ""
    used_ffmpeg: bool = True
    warnings: tuple[str, ...] = field(default_factory=tuple)


def _cue_audio_duration_ms(cue: CueV4) -> int:
    if cue.tts.duration_ms > 0:
        return cue.tts.duration_ms
    if cue.tts.audio_path and Path(cue.tts.audio_path).is_file():
        try:
            return max(1, wav_duration_ms(cue.tts.audio_path))
        except (OSError, ValueError):
            pass
    return max(1, cue.end_ms - cue.start_ms)


def _find_free_lane(lane_ends: list[int], start_ms: int) -> int:
    for lane_idx, end_ms in enumerate(lane_ends):
        if start_ms >= end_ms:
            return lane_idx
    if len(lane_ends) < 64:
        lane_ends.append(0)
        return len(lane_ends) - 1
    # Overflow above 64 lanes picks the earliest-finishing lane.
    return min(range(len(lane_ends)), key=lambda idx: lane_ends[idx])


def assign_multi_lane_cues(
    cues: Sequence[CueV4],
    *,
    voice_cast: Mapping[str, VoiceCastEntry] | None = None,
    max_same_speaker_nudge_ms: int = MAX_SAME_SPEAKER_NUDGE_MS,
    min_same_speaker_gap_ms: int = MIN_SAME_SPEAKER_GAP_MS,
) -> LaneAssignmentPlan:
    """Assign TTS cues onto overlap-safe multi-speaker lanes (lane 0, 1, 2...).

    - Different ``speaker_id`` cues overlapping in time are placed on distinct lanes so they
      speak naturally over one another.
    - Same ``speaker_id`` cues overlapping in time are gently nudged forward when within
      ``max_same_speaker_nudge_ms``; larger overlaps are flagged with ``SAME_SPEAKER_OVERLAP``.
    """
    cloned = [copy.deepcopy(cue) for cue in cues]
    ordered_indices = sorted(range(len(cloned)), key=lambda i: (cloned[i].start_ms, cloned[i].index))

    lane_ends: list[int] = []
    speaker_state: dict[str, tuple[int, int]] = {}  # speaker_id -> (last_end_ms, last_lane_idx)
    placements: list[LanePlacement] = []
    overlaps: list[str] = []

    for idx in ordered_indices:
        cue = cloned[idx]
        if cue.tts.status == "skipped" or not cue.tts.audio_path:
            cue.tts.lane_index = 0
            continue
        dur_ms = _cue_audio_duration_ms(cue)
        play_start = cue.start_ms
        nudged = 0
        spk = cue.speaker_id
        chosen_lane: int | None = None

        if spk and spk in speaker_state:
            prev_end, prev_lane = speaker_state[spk]
            if play_start < prev_end:
                overlap_ms = prev_end - play_start
                if overlap_ms <= max_same_speaker_nudge_ms:
                    nudged = overlap_ms + min_same_speaker_gap_ms
                    play_start = prev_end + min_same_speaker_gap_ms
                    if play_start >= lane_ends[prev_lane]:
                        chosen_lane = prev_lane
                else:
                    overlaps.append(cue.id)
                    if QC_FLAG_SAME_SPEAKER_OVERLAP not in cue.qc_flags:
                        cue.qc_flags.append(QC_FLAG_SAME_SPEAKER_OVERLAP)

        if chosen_lane is None:
            chosen_lane = _find_free_lane(lane_ends, play_start)

        play_end = play_start + dur_ms
        lane_ends[chosen_lane] = max(lane_ends[chosen_lane], play_end)
        if spk:
            speaker_state[spk] = (max(speaker_state.get(spk, (0, chosen_lane))[0], play_end), chosen_lane)

        cue.tts.lane_index = chosen_lane
        cue.validate()

        vol_db = 0.0
        if voice_cast and spk and spk in voice_cast:
            vol_db = voice_cast[spk].volume_db
        placements.append(
            LanePlacement(
                cue_id=cue.id,
                speaker_id=spk,
                audio_path=cue.tts.audio_path,
                play_start_ms=play_start,
                duration_ms=dur_ms,
                lane_index=chosen_lane,
                nudged_ms=nudged,
                volume_db=vol_db,
            )
        )

    return LaneAssignmentPlan(
        cues=cloned,
        placements=tuple(placements),
        lane_count=len(lane_ends),
        same_speaker_overlaps=tuple(overlaps),
    )


def _compute_voice_gain_linear(mono_samples: Sequence[float], extra_volume_db: float) -> float:
    """Compute per-cue loudness-balancing linear gain toward ``VOICE_TARGET_RMS_DBFS``."""
    rms = rms_energy(mono_samples)
    if rms < 1e-5:
        return db_to_linear(extra_volume_db)
    current_db = linear_to_db(rms)
    adjust_db = max(-12.0, min(12.0, VOICE_TARGET_RMS_DBFS - current_db))
    return db_to_linear(adjust_db + extra_volume_db)


def _render_lane_wavs(
    placements: Sequence[LanePlacement],
    total_duration_ms: int,
    work_dir: Path,
    *,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    ffmpeg_path: str | None = None,
    cancel: Event | None = None,
) -> list[Path]:
    """Render each TTS lane to a loudness-balanced 48 kHz stereo PCM16 WAV."""
    valid_placements = [p for p in placements if p.audio_path and Path(p.audio_path).is_file()]
    if not valid_placements:
        return []
    by_lane: dict[int, list[LanePlacement]] = {}
    for item in valid_placements:
        by_lane.setdefault(item.lane_index, []).append(item)

    max_end_ms = max(
        total_duration_ms,
        max((p.play_start_ms + p.duration_ms for p in valid_placements), default=0),
    )
    total_frames = max(1, round(max_end_ms * sample_rate / 1000.0))
    lane_paths: list[Path] = []

    for lane_idx in sorted(by_lane):
        check_cancel(cancel)
        buf = [0.0] * total_frames
        for placement in by_lane[lane_idx]:
            check_cancel(cancel)
            cue_wav_path = work_dir / f"cue_{placement.cue_id}.48k.wav"
            ensure_pcm16_wav(
                placement.audio_path,
                cue_wav_path,
                sample_rate=sample_rate,
                channels=1,
                ffmpeg_path=ffmpeg_path,
                cancel=cancel,
            )
            wav = read_wav_pcm16(cue_wav_path)
            mono = to_mono_floats(wav)
            gain = _compute_voice_gain_linear(mono, placement.volume_db)
            start_frame = max(0, round(placement.play_start_ms * sample_rate / 1000.0))
            for offset, sample in enumerate(mono):
                pos = start_frame + offset
                if pos >= total_frames:
                    break
                buf[pos] += sample * gain

        stereo = array.array("h")
        for sample in buf:
            val = clamp_pcm16(max(-0.98, min(0.98, sample)) * PCM16_MAX)
            stereo.append(val)
            stereo.append(val)
        lane_path = work_dir / f"lane_{lane_idx}.wav"
        write_wav_pcm16(lane_path, stereo, sample_rate, channels=2)
        lane_paths.append(lane_path)

    return lane_paths


def build_sidechain_mix_filter_script(
    lane_count: int,
    config: AudioConfig,
    *,
    attack_ms: float = SIDECHAIN_ATTACK_MS,
    release_ms: float = SIDECHAIN_RELEASE_MS,
    threshold_db: float = SIDECHAIN_THRESHOLD_DB,
    ratio: float = SIDECHAIN_RATIO,
) -> str:
    """Build the FFmpeg ``-filter_complex_script`` mixing hybrid bed with multi-lane TTS.

    Input ``0`` is the hybrid bed WAV; inputs ``1..lane_count`` are TTS lane WAVs.
    Output pad is ``[premaster]``.
    """
    bgm_gain = max(0.0, min(2.0, config.bgm_volume))
    if lane_count <= 0:
        return f"[0:a]volume={bgm_gain:.6g},alimiter=limit=0.95[premaster]"

    lines: list[str] = []
    if lane_count == 1:
        lines.append("[1:a]anull[tts_raw]")
    else:
        inputs_expr = "".join(f"[{idx}:a]" for idx in range(1, lane_count + 1))
        lines.append(f"{inputs_expr}amix=inputs={lane_count}:duration=longest:normalize=0[tts_raw]")

    # Vietnamese vocal clarity EQ: clean rumble below 85 Hz + gentle 3.5 kHz presence lift.
    has_bed = config.audio_mode != "mute" and bgm_gain > 1e-6
    use_ducking = has_bed and config.ducking_db < 0.0
    if use_ducking:
        lines.append(
            "[tts_raw]highpass=f=85,equalizer=f=3500:t=q:w=1.2:g=2.5,asplit=2[tts_sc][tts_mix]"
        )
    else:
        lines.append("[tts_raw]highpass=f=85,equalizer=f=3500:t=q:w=1.2:g=2.5[tts_mix]")

    if not has_bed:
        lines.append("[tts_mix]alimiter=limit=0.95[premaster]")
        return ";\n".join(lines)

    lines.append(f"[0:a]volume={bgm_gain:.6g}[bed_in]")
    if use_ducking:
        threshold_lin = max(0.000976563, min(1.0, db_to_linear(threshold_db)))
        eff_ratio = max(1.0, min(20.0, ratio))
        lines.append(
            f"[bed_in][tts_sc]sidechaincompress="
            f"threshold={threshold_lin:.8g}:ratio={eff_ratio:.6g}:"
            f"attack={attack_ms:.6g}:release={release_ms:.6g}:"
            f"knee=2.82843:detection=rms:link=average[bed_ducked]"
        )
        bed_label = "bed_ducked"
    else:
        bed_label = "bed_in"

    lines.append(
        f"[{bed_label}][tts_mix]amix=inputs=2:duration=longest:normalize=0,"
        "alimiter=limit=0.95[premaster]"
    )
    return ";\n".join(lines)


def parse_loudnorm_json(stderr_text: str) -> dict[str, Any] | None:
    """Extract the JSON summary emitted by FFmpeg ``loudnorm=...:print_format=json``."""
    matches = _LOUDNORM_JSON_RE.findall(stderr_text)
    if not matches:
        return None
    try:
        parsed = json.loads(matches[-1])
        return cast("dict[str, Any]", parsed) if isinstance(parsed, dict) else None
    except ValueError:
        return None


def _parse_finite_float(raw: object) -> float | None:
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        val = float(raw)
        return val if math.isfinite(val) else None
    if isinstance(raw, str):
        try:
            val = float(raw.strip())
            return val if math.isfinite(val) else None
        except ValueError:
            return None
    return None


def measure_loudness_ffmpeg(
    audio_path: Path,
    ffmpeg: str,
    *,
    target_lufs: float = -14.0,
    target_tp: float = DEFAULT_TARGET_TRUE_PEAK_DBTP,
    target_lra: float = DEFAULT_TARGET_LRA,
    cancel: Event | None = None,
) -> dict[str, Any] | None:
    """Run Pass 1 EBU R128 analysis on ``audio_path`` and return the parsed JSON block."""
    af = f"loudnorm=I={target_lufs:.4g}:TP={target_tp:.4g}:LRA={target_lra:.4g}:print_format=json"
    _, stderr_bytes = run_process(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "info",
            "-nostdin",
            "-i",
            str(audio_path),
            "-af",
            af,
            "-f",
            "null",
            "-",
        ],
        cancel=cancel,
        timeout=300.0,
    )
    return parse_loudnorm_json(stderr_bytes.decode("utf-8", errors="replace"))


def _run_two_pass_loudnorm_ffmpeg(
    premaster_wav: Path,
    output_wav: Path,
    ffmpeg: str,
    *,
    target_lufs: float,
    target_tp: float,
    target_lra: float,
    cancel: Event | None,
) -> tuple[float, float, float | None, str]:
    """Execute 2-pass linear EBU R128 loudnorm and return ``(measured_lufs, measured_tp, input_lufs, norm_type)``."""
    pass1 = measure_loudness_ffmpeg(
        premaster_wav,
        ffmpeg,
        target_lufs=target_lufs,
        target_tp=target_tp,
        target_lra=target_lra,
        cancel=cancel,
    )
    if pass1 is None:
        raise AudioPipelineError("FFmpeg loudnorm pass 1 did not emit JSON loudness statistics.")

    in_i = _parse_finite_float(pass1.get("input_i"))
    in_tp = _parse_finite_float(pass1.get("input_tp"))
    in_lra = _parse_finite_float(pass1.get("input_lra"))
    in_thresh = _parse_finite_float(pass1.get("input_thresh"))
    offset = _parse_finite_float(pass1.get("target_offset"))

    if in_i is None or in_tp is None or in_lra is None or in_thresh is None or offset is None or in_i <= -70.0:
        fsio.write_bytes_atomic(output_wav, premaster_wav.read_bytes(), prefix=".v4-mst-", guard=refuse_links)
        return (-70.0, -99.0, in_i, "passthrough_silent")

    in_i = max(-99.0, min(0.0, in_i))
    in_tp = max(-99.0, min(99.0, in_tp))
    in_lra = max(0.0, min(99.0, in_lra))
    in_thresh = max(-99.0, min(0.0, in_thresh))
    offset = max(-99.0, min(99.0, offset))

    af_pass2 = (
        f"loudnorm=I={target_lufs:.4g}:TP={target_tp:.4g}:LRA={target_lra:.4g}:"
        f"measured_I={in_i:.4f}:measured_TP={in_tp:.4f}:measured_LRA={in_lra:.4f}:"
        f"measured_thresh={in_thresh:.4f}:offset={offset:.4f}:linear=true:print_format=json"
    )
    with tempfile.TemporaryDirectory(dir=output_wav.parent, prefix=".v4-ln2-") as tmp_dir:
        tmp_out = Path(tmp_dir) / "master.wav"
        _, stderr2 = run_process(
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "info",
                "-nostdin",
                "-y",
                "-i",
                str(premaster_wav),
                "-af",
                af_pass2,
                "-ar",
                str(DEFAULT_SAMPLE_RATE),
                "-ac",
                "2",
                "-c:a",
                "pcm_s16le",
                str(tmp_out),
            ],
            cancel=cancel,
            timeout=300.0,
        )
        os.replace(tmp_out, output_wav)

    pass2 = parse_loudnorm_json(stderr2.decode("utf-8", errors="replace")) or {}
    out_i = _parse_finite_float(pass2.get("output_i"))
    out_tp = _parse_finite_float(pass2.get("output_tp"))
    norm_type = str(pass2.get("normalization_type") or "linear")

    if out_i is None or out_tp is None:
        verify = measure_loudness_ffmpeg(output_wav, ffmpeg, target_lufs=target_lufs, target_tp=target_tp, cancel=cancel)
        if verify is not None:
            out_i = _parse_finite_float(verify.get("input_i"))
            out_tp = _parse_finite_float(verify.get("input_tp"))

    return (
        round(out_i if out_i is not None else target_lufs, 2),
        round(out_tp if out_tp is not None else target_tp, 2),
        round(in_i, 2),
        norm_type,
    )


def _mix_and_master_stdlib_fallback(
    bed_wav_path: Path,
    lane_paths: Sequence[Path],
    output_wav: Path,
    config: AudioConfig,
) -> tuple[float, float, int]:
    """Pure-stdlib fallback mixer + RMS normalizer when FFmpeg is absent."""
    bed = read_wav_pcm16(bed_wav_path)
    sr = bed.sample_rate
    bed_mono = to_mono_floats(bed)
    lane_monos = [to_mono_floats(read_wav_pcm16(lp)) for lp in lane_paths]
    total_frames = max([len(bed_mono), *(len(m) for m in lane_monos)], default=0)

    bgm_gain = 0.0 if config.audio_mode == "mute" else max(0.0, min(2.0, config.bgm_volume))
    duck_factor = db_to_linear(config.ducking_db) if config.ducking_db < 0.0 else 1.0
    threshold = db_to_linear(SIDECHAIN_THRESHOLD_DB)

    mixed: list[float] = [0.0] * total_frames
    env = 0.0
    for idx in range(total_frames):
        tts_sum = sum(m[idx] for m in lane_monos if idx < len(m))
        level = abs(tts_sum)
        coeff = 0.05 if level > env else 0.002
        env = env + coeff * (level - env)
        bed_val = (bed_mono[idx] if idx < len(bed_mono) else 0.0) * bgm_gain
        if env > threshold:
            bed_val *= duck_factor
        mixed[idx] = bed_val + tts_sum

    cur_rms = rms_energy(mixed)
    if cur_rms > 1e-6:
        cur_db = linear_to_db(cur_rms)
        gain = db_to_linear(max(-24.0, min(24.0, config.target_lufs - cur_db)))
    else:
        gain = 1.0

    peak_limit = db_to_linear(DEFAULT_TARGET_TRUE_PEAK_DBTP)
    scaled = [max(-peak_limit, min(peak_limit, s * gain)) for s in mixed]
    final_rms = rms_energy(scaled)
    final_peak = max((abs(s) for s in scaled), default=0.0)

    stereo = array.array("h")
    for s in scaled:
        sample = clamp_pcm16(s * PCM16_MAX)
        stereo.append(sample)
        stereo.append(sample)
    write_wav_pcm16(output_wav, stereo, sr, channels=2)
    dur_ms = WavAudio(samples=stereo, sample_rate=sr, channels=2).duration_ms
    return round(linear_to_db(final_rms), 2), round(linear_to_db(final_peak), 2), dur_ms


class HybridAudioMixer(IHybridAudioMixer):
    """Full v4 mastering mixer: Hybrid Bed + Multi-Lane TTS + Sidechain Ducking + 2-Pass -14 LUFS."""

    def __init__(
        self,
        *,
        bed_builder: HybridBedBuilder | None = None,
        ffmpeg_path: str | None = None,
        voice_cast: Mapping[str, VoiceCastEntry] | None = None,
        target_true_peak_dbtp: float = DEFAULT_TARGET_TRUE_PEAK_DBTP,
        target_lra: float = DEFAULT_TARGET_LRA,
    ) -> None:
        self._ffmpeg_path = ffmpeg_path
        self._bed_builder = bed_builder or HybridBedBuilder(ffmpeg_path=ffmpeg_path)
        self._voice_cast = dict(voice_cast) if voice_cast else None
        self._target_tp = target_true_peak_dbtp
        self._target_lra = target_lra
        self._last_stats: MasterLoudnessStats | None = None
        self._last_lane_plan: LaneAssignmentPlan | None = None

    @property
    def last_stats(self) -> MasterLoudnessStats | None:
        """Detailed loudness & filtergraph metadata from the most recent :meth:`mix_tracks` call."""
        return self._last_stats

    @property
    def last_lane_plan(self) -> LaneAssignmentPlan | None:
        """Multi-lane cue placement plan from the most recent :meth:`mix_tracks` call."""
        return self._last_lane_plan

    def mix_tracks(
        self,
        source_audio_path: str,
        instrumental_path: str | None,
        cues: Sequence[CueV4],
        config: AudioConfig,
        output_wav_path: str,
        *,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> AudioMixResult:
        """Implement :meth:`IHybridAudioMixer.mix_tracks`."""
        check_cancel(cancel)
        config.validate()
        validate_input_file(source_audio_path)
        target = validate_output_path(output_wav_path)
        target.parent.mkdir(parents=True, exist_ok=True)

        notify_progress(on_progress, 5.0, "Assigning multi-speaker TTS lanes")
        lane_plan = assign_multi_lane_cues(cues, voice_cast=self._voice_cast)
        self._last_lane_plan = lane_plan

        with tempfile.TemporaryDirectory(dir=target.parent, prefix=".v4-mix-") as tmp_dir:
            work = Path(tmp_dir)
            bed_wav = work / "hybrid_bed.wav"
            notify_progress(on_progress, 15.0, "Building hybrid background bed")
            bed_result = self._bed_builder.build_hybrid_bed(
                source_audio_path,
                instrumental_path,
                lane_plan.cues,
                str(bed_wav),
                config=config,
                cancel=cancel,
            )

            bed_48k = work / "hybrid_bed_48k.wav"
            ensure_pcm16_wav(
                bed_wav,
                bed_48k,
                sample_rate=DEFAULT_SAMPLE_RATE,
                channels=2,
                ffmpeg_path=self._ffmpeg_path,
                cancel=cancel,
            )

            notify_progress(on_progress, 35.0, "Normalizing and assembling TTS lanes")
            lane_paths = _render_lane_wavs(
                lane_plan.placements,
                bed_result.duration_ms,
                work,
                sample_rate=DEFAULT_SAMPLE_RATE,
                ffmpeg_path=self._ffmpeg_path,
                cancel=cancel,
            )

            ffmpeg = resolve_ffmpeg(self._ffmpeg_path)
            filter_script = build_sidechain_mix_filter_script(len(lane_paths), config)
            if ffmpeg:
                measured_lufs, measured_tp, duration_ms, pass1_i, norm_type = self._mix_with_ffmpeg(
                    bed_48k,
                    lane_paths,
                    filter_script,
                    target,
                    work,
                    ffmpeg,
                    config,
                    cancel,
                    on_progress,
                )
                self._last_stats = MasterLoudnessStats(
                    measured_lufs=measured_lufs,
                    measured_true_peak=measured_tp,
                    target_lufs=config.target_lufs,
                    target_true_peak=self._target_tp,
                    pass1_input_lufs=pass1_i,
                    normalization_type=norm_type,
                    lane_count=len(lane_paths),
                    filter_script=filter_script,
                    used_ffmpeg=True,
                )
            else:
                notify_progress(on_progress, 65.0, "Mixing tracks with pure-stdlib DSP fallback")
                measured_lufs, measured_tp, duration_ms = _mix_and_master_stdlib_fallback(
                    bed_48k, lane_paths, target, config
                )
                self._last_stats = MasterLoudnessStats(
                    measured_lufs=measured_lufs,
                    measured_true_peak=measured_tp,
                    target_lufs=config.target_lufs,
                    target_true_peak=self._target_tp,
                    normalization_type="stdlib_rms_fallback",
                    lane_count=len(lane_paths),
                    filter_script=filter_script,
                    used_ffmpeg=False,
                    warnings=("FFmpeg unavailable; used pure-stdlib RMS mastering fallback.",),
                )

        notify_progress(
            on_progress,
            100.0,
            f"Audio master ready ({measured_lufs:.1f} LUFS / {measured_tp:.1f} dBTP)",
        )
        return AudioMixResult(
            output_path=str(target),
            measured_lufs=measured_lufs,
            peak_dbfs=measured_tp,
            duration_ms=duration_ms,
        )

    def _mix_with_ffmpeg(
        self,
        bed_48k: Path,
        lane_paths: Sequence[Path],
        filter_script: str,
        target: Path,
        work: Path,
        ffmpeg: str,
        config: AudioConfig,
        cancel: Event | None,
        on_progress: ProgressFn | None,
    ) -> tuple[float, float, int, float | None, str]:
        script_file = work / "mix_filter.ffscript"
        script_file.write_text(filter_script, encoding="utf-8")
        premaster_wav = work / "premaster.wav"

        notify_progress(on_progress, 55.0, "Applying sidechain ducking and Vietnamese vocal EQ")
        cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(bed_48k)]
        for lane_wav in lane_paths:
            cmd.extend(["-i", str(lane_wav)])
        cmd.extend([
            filter_complex_file_flag(ffmpeg),
            str(script_file),
            "-map",
            "[premaster]",
            "-ar",
            str(DEFAULT_SAMPLE_RATE),
            "-ac",
            "2",
            "-c:a",
            "pcm_s16le",
            str(premaster_wav),
        ])
        run_process(cmd, cancel=cancel, timeout=300.0)

        notify_progress(on_progress, 80.0, f"Mastering 2-pass loudnorm ({config.target_lufs:.1f} LUFS)")
        measured_lufs, measured_tp, pass1_i, norm_type = _run_two_pass_loudnorm_ffmpeg(
            premaster_wav,
            target,
            ffmpeg,
            target_lufs=config.target_lufs,
            target_tp=self._target_tp,
            target_lra=self._target_lra,
            cancel=cancel,
        )
        duration_ms = wav_duration_ms(target)
        return measured_lufs, measured_tp, duration_ms, pass1_i, norm_type


__all__ = [
    "DEFAULT_TARGET_LRA",
    "DEFAULT_TARGET_TRUE_PEAK_DBTP",
    "MAX_SAME_SPEAKER_NUDGE_MS",
    "MIN_SAME_SPEAKER_GAP_MS",
    "QC_FLAG_SAME_SPEAKER_OVERLAP",
    "SIDECHAIN_ATTACK_MS",
    "SIDECHAIN_RATIO",
    "SIDECHAIN_RELEASE_MS",
    "SIDECHAIN_THRESHOLD_DB",
    "VOICE_TARGET_RMS_DBFS",
    "HybridAudioMixer",
    "LaneAssignmentPlan",
    "LanePlacement",
    "MasterLoudnessStats",
    "assign_multi_lane_cues",
    "build_sidechain_mix_filter_script",
    "measure_loudness_ffmpeg",
    "parse_loudnorm_json",
]
