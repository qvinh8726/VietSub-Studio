"""Speed/pitch chains for aligned audio, independent of the speech provider.

``audio_effects`` retains the legacy global-audio contract. New editor options
carry ``tts_change_pitch``; their background chain uses pitch-preserving tempo
and only speech receives the semitone / speed-linked pitch shift.
When FFmpeg provides ``librubberband`` (detected via ``detect_rubberband``),
speech pitch shifts preserve vocal formants instead of resampling into a
chipmunk/baby timbre; pure speed changes at neutral pitch (0 semitones) use
only pitch-preserving ``atempo`` with zero pitch stacking.
"""
import math
import os
import subprocess
import threading

from . import process
from .alignment import atempo_chain

_RUBBERBAND_CACHE = {}
_RUBBERBAND_LOCK = threading.Lock()


def aac_args():
    """FFmpeg's native AAC encoder with its "fast" coder, on every FFmpeg version.

    FFmpeg documents it as better and much faster than the default above 64 kbit/s. It also
    avoids a hang of FFmpeg 9.1, whose default coders loop forever on a near-silent band right
    before an onset (FFmpeg issue 25580): exactly how a TTS voice track starts.
    """
    return ("-c:a", "aac", "-aac_coder", "fast")


def detect_rubberband(ffmpeg, *, refresh=False):
    """Return True when ``ffmpeg`` can execute the formant-preserving ``rubberband`` filter."""
    if not ffmpeg:
        return False
    binary = os.fspath(ffmpeg)
    try:
        mtime = os.stat(binary).st_mtime_ns if os.path.isfile(binary) else 0
    except OSError:
        mtime = 0
    key = (binary, mtime)
    with _RUBBERBAND_LOCK:
        cached = _RUBBERBAND_CACHE.get(key)
        if cached is not None and not refresh:
            return cached
        try:
            process.capture([
                binary, "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono:d=0.05",
                "-af", "rubberband=tempo=1:pitch=1:formant=preserved:pitchq=quality",
                "-f", "null", "-",
            ], timeout=10)
            available = True
        except (OSError, RuntimeError, TimeoutError, subprocess.TimeoutExpired):
            available = False
        _RUBBERBAND_CACHE[key] = available
        return available


def _validate_speed_pitch(speed, pitch, sample_rate):
    for name, value, low, high in (("speed", speed, .5, 2), ("pitch_semitones", pitch, -12, 12)):
        if type(value) not in (int, float) or not low <= value <= high or not math.isfinite(value):
            raise ValueError(f"{name} must be a finite number between {low} and {high}")
    if type(sample_rate) is not int or not 8000 <= sample_rate <= 192000:
        raise ValueError("sample_rate must be an integer between 8000 and 192000")


def speech_effects(speed=1.0, pitch=0.0, *, sample_rate=24000, mono_s16=True, preserve_formant=False):
    """Build a canonical TTS cue filter chain: neutral pitch uses pure ``atempo`` only.

    When ``pitch`` is non-zero and ``preserve_formant`` is True (FFmpeg has
    ``rubberband``), vocal formants are preserved to avoid unnatural high/baby
    voice artifacts. Falls back to resampling + compensating ``atempo`` when
    ``rubberband`` is unavailable.
    """
    _validate_speed_pitch(speed, pitch, sample_rate)
    chain = [f"aresample={sample_rate}"]
    if mono_s16:
        chain.append("aformat=sample_fmts=s16:channel_layouts=mono")
    factor = 2 ** (pitch / 12)
    if math.isclose(factor, 1, rel_tol=1e-12):
        if not math.isclose(speed, 1, rel_tol=1e-12):
            chain.append(atempo_chain(speed))
        return ",".join(chain)
    if preserve_formant:
        chain.append(f"rubberband=tempo={speed:.12g}:pitch={factor:.12g}:formant=preserved:pitchq=quality")
        return ",".join(chain)
    chain += [f"asetrate={sample_rate}*{factor:.12g}", f"aresample={sample_rate}"]
    tempo = speed / factor
    if not math.isclose(tempo, 1, rel_tol=1e-12):
        chain.append(atempo_chain(tempo))
    return ",".join(chain)


def effective_tts_pitch_factor(options, *, pitch_speed=None):
    """Effective speech pitch multiplier for ``options`` (1.0 when neutral)."""
    pitch = options.get("pitch_semitones", 0.0)
    linked = options.get("tts_change_pitch", options.get("change_audio_pitch", False))
    speed = options.get("speed", 1.0)
    reference = speed if pitch_speed is None else pitch_speed
    return (reference if linked else 1.0) * (2 ** (pitch / 12))


def audio_effects(options, *, sample_rate=48000, preserve_formant=False):
    """Build a safe audio chain shared by original, instrumental and TTS tracks."""
    speed = options.get("speed", 1.0)
    pitch = options.get("pitch_semitones", 0.0)
    change_pitch = options.get("change_audio_pitch", False)
    _validate_speed_pitch(speed, pitch, sample_rate)
    if type(change_pitch) is not bool:
        raise ValueError("change_audio_pitch must be a boolean")
    factor = (speed if change_pitch else 1) * 2 ** (pitch / 12)
    return _chain(speed, factor, sample_rate, preserve_formant=preserve_formant)


def _chain(speed, factor, sample_rate, *, preserve_formant=False):
    chain = [f"aresample={sample_rate}"]
    if not math.isclose(factor, 1, rel_tol=1e-12):
        if preserve_formant:
            chain.append(f"rubberband=tempo={speed:.12g}:pitch={factor:.12g}:formant=preserved:pitchq=quality")
            chain.append("asetpts=N/SR/TB")
            return ",".join(chain)
        chain += [f"asetrate={sample_rate}*{factor:.12g}", f"aresample={sample_rate}"]
    tempo = speed / factor
    if not math.isclose(tempo, 1, rel_tol=1e-12):
        chain.append(atempo_chain(tempo))
    chain.append("asetpts=N/SR/TB")
    return ",".join(chain)


def track_audio_effects(options, *, track, sample_rate=48000, pitch_speed=None, preserve_formant=False):
    """Scope new pitch options to speech; preserve legacy callers unchanged.

    ``pitch_speed`` separates the pitch reference from the timeline speed when
    preparing a CapCut draft: bake the voice pitch at source duration, then let
    CapCut apply pitch-preserving native speed to the prepared mix exactly once.
    """
    if track not in {"tts", "background"}:
        raise ValueError("track must be tts or background")
    if "tts_change_pitch" not in options:
        return audio_effects(options, sample_rate=sample_rate,
                             preserve_formant=preserve_formant if track == "tts" else False)
    linked = options["tts_change_pitch"]
    if type(linked) is not bool:
        raise ValueError("tts_change_pitch must be a boolean")
    if track == "background":
        return audio_effects({**options, "change_audio_pitch": False, "pitch_semitones": 0},
                             sample_rate=sample_rate, preserve_formant=False)
    speed = options.get("speed", 1.0)
    reference = speed if pitch_speed is None else pitch_speed
    # Validate both speeds using the same strict bounds as the public helper.
    audio_effects({"speed": speed}, sample_rate=sample_rate)
    audio_effects({**options, "speed": reference, "change_audio_pitch": linked}, sample_rate=sample_rate)
    factor = (reference if linked else 1) * 2 ** (options.get("pitch_semitones", 0) / 12)
    return _chain(speed, factor, sample_rate, preserve_formant=preserve_formant)
