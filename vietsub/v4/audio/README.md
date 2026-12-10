# `vietsub/v4/audio/` — Owned by `agent2-audio`

## Responsibilities
Implement the frozen interfaces in `vietsub/v4/interfaces/audio.py`:
- `ISpeakerDiarizer` — speaker clustering assigning `speaker_id` (e.g. `SPK_01`, `SPK_02`) to `CueV4`.
- `IVocalIsolator` — external-runtime vocal/instrumental stem separation (`vocal_isolation_enabled`, `model_name`).
- `IMultiVoiceTtsEngine` — multi-speaker TTS synthesis using `voice_cast`, multi-lane non-overlapping scheduling (`lane_index`), speed cap (`max_tts_speed=1.35`), and LLM auto-shortening callback (`auto_shortened_count`).
- `IHybridAudioMixer` — hybrid gating (`hybrid_gating_enabled`, `gating_crossfade_ms`), sidechain ducking (`ducking_db`), and integrated EBU R128 loudness normalization (`target_lufs=-14.0`).
- Optional `routes.py` exporting a Flask `Blueprint` for Agent 5 to wire into `app.py`.

## Ownership & Rules
- **READ-WRITE**: `vietsub/v4/audio/**`, `tests/v4/audio/**`, and `docs/INTEGRATION_NOTES_AGENT2_AUDIO.md` (create only if proposing contract updates).
- **READ-ONLY**: `vietsub/v4/contracts/**`, `vietsub/v4/interfaces/**`, `vietsub/v4/mocks/**`, all v3.3.0 files, and other agents' directories.
- See `INTEGRATION_RULES.md` and `docs/V4_ARCHITECTURE.md`.
