# Agent 2 (Audio & TTS Studio) — Integration Notes (`feat/v4-agent2-audio`)

> **Owner:** `agent2-audio`  
> **Branch:** `feat/v4-agent2-audio`  
> **Owned Write Scope:** `vietsub/v4/audio/**`, `tests/v4/audio/**`, `docs/INTEGRATION_NOTES_AGENT2.md`  
> **Frozen Contracts Modified:** **NONE** (100% compatible with `vietsub/v4/contracts/*` and `vietsub/v4/interfaces/audio.py`)

---

## 1. Implemented Classes & Module Map (`vietsub/v4/audio/`)

| Frozen Interface / Capability | Module | Primary Classes & Functions | Notes |
|---|---|---|---|
| **Local Audio Model Manager** | `vietsub/v4/audio/model_manager.py` | `AudioModelManager`, `ModelSpec`, `ProviderProbeResult`, `DEFAULT_MODEL_REGISTRY` | Probes ONNX Runtime EPs in order `CUDAExecutionProvider` -> `DmlExecutionProvider` -> `CPUExecutionProvider` -> `"cpu_fallback"`. Lazy HTTPS download with `V4Event` progress (`stage="model_download"`), SHA-256 verification, and path-traversal refusal. |
| **`ISpeakerDiarizer`** + **LLM Voice Casting** | `vietsub/v4/audio/diarization.py` | `SpeakerDiarizer` (`ISpeakerDiarizer`), `VoiceCaster`, `SpeakerAcousticProfile`, `DiarizationResult`, `AvailableVoice`, `CastAssignment`, `CastingResult` | Uses ONNX WeSpeaker/CAM++ cosine clustering when installed; always-ready pure-stdlib DSP fallback (RMS energy, ZCR, autocorrelation `median_f0_hz` -> `male_deep` / `male_young` / `female` / `child_chibi`). `VoiceCaster` locks inherited `series_profile.voice_cast` first, invokes injectable LLM for unmapped speakers, and falls back to F0 heuristics offline. |
| **`IVocalIsolator`** + **Hybrid Gating** | `vietsub/v4/audio/vocal_separation.py` | `VocalSeparator` (`IVocalIsolator`), `ChunkedOverlapAddProcessor`, `HybridBedBuilder`, `HybridBedResult`, `VocalSeparationMetadata`, `compute_gating_intervals` | Chunked Overlap-Add ONNX (UVR MDX-NET / Mel-Band RoFormer, bounded VRAM for 60-min clips), optional Demucs external backend, FFmpeg center-channel/bandpass attenuation & stdlib DSP fallbacks (with explicit warning in `metadata.warnings`). SHA-256 disk stem cache (`vocals.wav`, `instrumental_sfx.wav`). `HybridBedBuilder` pads TTS cues (`-120ms`/`+180ms`), merges gaps `<= 500ms`, and applies S-curve crossfades (`gating_crossfade_ms`, default `150ms`) keeping 100% bit-exact original audio in gaps `> 500ms`. |
| **`IMultiVoiceTtsEngine`** + **Auto-Shorten & Proxy** | `vietsub/v4/audio/tts_engine.py` | `MultiVoiceTtsEngine` (`IMultiVoiceTtsEngine`), `TtsTimingOptimizer`, `ITtsProviderAdapter`, `EdgeTtsAdapter`, `LocalVoiceCloneAdapter`, `HttpTtsAdapter`, `ShortenRequestItem`, `SingleCueProxyResult` | Unified pluggable adapters (`edge_tts` with energy silence trim, `local_voice_clone` / `local_clone` for F5-TTS/CosyVoice with `clone_ref_audio_path`, `http_api` with no-redirect transport). `TtsTimingOptimizer` borrows up to `300ms` trailing gap, batches slow cues (`speed_ratio > max_tts_speed`) into 1 LLM call per round (max 2 rounds, budget `floor(available_sec * 4.5)`), applies FFmpeg `rubberband` / safe chained `atempo`, and marks `TTS_SPEED_CRITICAL` if still `> 1.65x`. `synthesize_single_cue()` hashes `(text, provider, voice, pitch, rate, clone_ref)` for sub-0.5s cached UI proxy playback. |
| **`IHybridAudioMixer`** + **Multi-Lane / Loudnorm** | `vietsub/v4/audio/mixer.py` | `HybridAudioMixer` (`IHybridAudioMixer`), `assign_multi_lane_cues`, `LaneAssignmentPlan`, `LanePlacement`, `MasterLoudnessStats`, `build_sidechain_mix_filter_script`, `measure_loudness_ffmpeg`, `parse_loudnorm_json` | Assigns overlapping different-speaker cues to `lane 0, 1, 2...`; gently nudges small same-speaker overlaps (`<= 200ms`) or flags `SAME_SPEAKER_OVERLAP`. Balances per-voice RMS loudness, applies Vietnamese vocal EQ (`highpass=f=85`, `equalizer=f=3500`), runs FFmpeg `sidechaincompress` (`attack=25ms`, `release=220ms`, `threshold=-26dB`, `ratio=4:1`) via Windows-safe `-filter_complex_script`, and masters with 2-pass linear EBU R128 `loudnorm` (`-14.0 LUFS` / `-1.0 dBTP`), returning actual `measured_lufs` and `peak_dbfs` (`measured_true_peak`). |
| **Mini Waveform Extractor** | `vietsub/v4/audio/waveform.py` | `WaveformPeakExtractor`, `WaveformPeaks`, `DualWaveformPeaks` | Streaming chunked peak extraction normalized to `[0.0..1.0]` at configurable `50–100` peaks/sec for both source audio and TTS track. |
| **Optional Flask Routes** | `vietsub/v4/audio/routes.py` | `AudioPipelineServices`, `create_default_audio_services`, `create_audio_blueprint` | Thin, strictly validated Flask Blueprint for `/api/v4/projects/<id>/audio/{diarize,isolate-vocals,synthesize-tts,mix,preview-cue,waveform}` and `GET /api/v4/audio/models`. |
| **Internal DSP & Process Layer** | `vietsub/v4/audio/_dsp.py` | `WavAudio`, `read_wav_pcm16`, `write_wav_pcm16`, `atempo_chain_safe`, `run_process`, `AudioPipelineError`, `AudioCancelledError` | Pure stdlib DSP + safe `shell=False` cancellable FFmpeg runner + symlink/junction path guards (`refuse_links`). |

---

## 2. Wiring Guide for Agent 5 (Integrator)

### 2.1 Replacing Mock Audio Services in `V4ServiceRegistry`
```python
from pathlib import Path
from vietsub.v4.audio import (
    AudioModelManager,
    HybridAudioMixer,
    HybridBedBuilder,
    MultiVoiceTtsEngine,
    SpeakerDiarizer,
    VocalSeparator,
)

audio_root = Path(config_dir) / "v4" / "audio"
model_manager = AudioModelManager(audio_root / "models")
bed_builder = HybridBedBuilder(ffmpeg_path=ffmpeg_bin)

diarizer = SpeakerDiarizer(model_manager=model_manager, ffmpeg_path=ffmpeg_bin)
vocal_isolator = VocalSeparator(
    model_manager=model_manager,
    cache_dir=audio_root / "stem_cache",
    ffmpeg_path=ffmpeg_bin,
)
tts_engine = MultiVoiceTtsEngine(
    cache_dir=audio_root / "tts_proxy_cache",
    ffmpeg_path=ffmpeg_bin,
    batch_shorten_callback=llm_batch_shorten_adapter,  # optional LLM batch hook
)
audio_mixer = HybridAudioMixer(
    bed_builder=bed_builder,
    ffmpeg_path=ffmpeg_bin,
)
```
Pass `diarizer`, `vocal_isolator`, `tts_engine`, and `audio_mixer` directly into `V4ServiceRegistry(...)` — all four classes inherit from the frozen ABCs in `vietsub/v4/interfaces/audio.py`.

### 2.2 Registering Flask Routes (`app.py`)
Either delegate the existing `/api/v4/projects/<id>/audio/*` routes through `V4ServiceRegistry` OR mount the ready-made Blueprint:
```python
from vietsub.v4.audio import create_audio_blueprint, create_default_audio_services

audio_services = create_default_audio_services(
    projects=registry.projects,
    series_profiles=registry.series_profiles,
    event_bus=registry.event_bus,
    work_root=Path(config_dir) / "v4" / "audio_work",
    ffmpeg_path=ffmpeg_bin,
)
app.register_blueprint(create_audio_blueprint(audio_services))
```
> **Note:** Remember to apply the loopback `X-VietSub-Token` middleware from `app.py` before dispatching requests to `/api/v4/*`.

### 2.3 `pyproject.toml` Pyright Strict Include Update
Add the new modules under `[tool.pyright] include` during integration:
- `"vietsub/v4/audio/_dsp.py"`
- `"vietsub/v4/audio/model_manager.py"`
- `"vietsub/v4/audio/diarization.py"`
- `"vietsub/v4/audio/vocal_separation.py"`
- `"vietsub/v4/audio/tts_engine.py"`
- `"vietsub/v4/audio/mixer.py"`
- `"vietsub/v4/audio/waveform.py"`
- `"vietsub/v4/audio/routes.py"`

### 2.4 Optional AI Runtime Packages (Zero Mandatory Dependencies)
No changes were made to `requirements.txt`. Users who want GPU-accelerated AI vocal separation, neural speaker embeddings, or local voice cloning can explicitly install optional packages into an external Python runtime:
- GPU/CPU ONNX Runtime on Windows: `onnxruntime-gpu` (NVIDIA CUDA) or `onnxruntime-directml` (AMD/Intel/NVIDIA DirectML) or `onnxruntime` (CPU) + `numpy`.
- Optional Edge TTS: `edge-tts`.
- Optional Demucs separator: `demucs`.
- Optional Zero-Shot Clone: `f5-tts` or `cosyvoice`.

Without any of those optional packages installed, every pipeline stage and unit test passes using the pure Python stdlib DSP + FFmpeg CLI fallbacks.

---

## 3. Contract & Endpoint Proposals for Agent 5 Review

## Proposal AGENT2-001: Expose Instant Cue Proxy & Waveform Peaks Endpoints in Canonical v4 API

- **Status:** PROPOSED
- **Target Contract / File:** `docs/V4_ARCHITECTURE.md` (Section 5.1) & `vietsub/v4/mocks/server.py`
- **Proposed Change:** Add official endpoints:
  - `POST /api/v4/projects/<project_id>/audio/preview-cue` returning `{ cue_id, audio_path, duration_ms, speed_ratio, cache_hit, voice_id, provider }`
  - `POST /api/v4/projects/<project_id>/audio/waveform` returning `{ peaks_per_second, source: { peaks[], duration_ms, count }, tts: ... }`
  - `GET /api/v4/audio/models` returning detected ONNX Runtime execution provider and installed model registry status
- **Backward Compatibility:** Purely additive endpoints; no existing v4 REST routes or dataclasses are modified.
- **Affected Agents:** `agent2-audio` (implemented in `vietsub/v4/audio/routes.py`), `agent3-ui` (Mini Waveform canvas & cue audition button), `agent5-integrator`.
- **Temporary Workaround Used Now:** Implemented cleanly inside `vietsub/v4/audio/routes.py` (`create_audio_blueprint`).
- **Rationale:** UI Mini Waveform rendering and `< 0.5s` single-cue proxy audition require dedicated lightweight endpoints separate from full-track TTS synthesis and mastering.

## Proposal AGENT2-002: Support Optional Batch Auto-Shorten Callback on `IMultiVoiceTtsEngine`

- **Status:** PROPOSED
- **Target Contract / File:** `vietsub/v4/interfaces/audio.py` (`IMultiVoiceTtsEngine`)
- **Proposed Change:** Allow an optional `batch_shorten_callback: BatchShortenFn | None = None` alongside the existing per-cue `shorten_callback: ShortenFn | None = None`, and allow `AudioMixResult` to expose an explicit alias/field `measured_true_peak` alongside `peak_dbfs`.
- **Backward Compatibility:** Optional keyword parameter with default `None`; all existing callers of `synthesize_cues(..., shorten_callback=...)` continue working identically.
- **Affected Agents:** `agent2-audio` (producer), `agent4-qc-mcp` (QC auto-fix caller), `agent5-integrator`.
- **Temporary Workaround Used Now:** `MultiVoiceTtsEngine.__init__(..., batch_shorten_callback=...)` accepts the batch callback at construction time while `synthesize_cues()` strictly honors the frozen `IMultiVoiceTtsEngine` signature; `HybridAudioMixer.last_stats.measured_true_peak` exposes the measured true peak alongside `AudioMixResult.peak_dbfs`.
- **Rationale:** Batching all slow cues into a single LLM prompt per auto-shorten round cuts latency and token overhead dramatically while preserving cross-cue pronoun and humor consistency.
