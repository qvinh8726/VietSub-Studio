# `vietsub/v4/visual/` — Owned by `agent1-visual`

## Responsibilities
Implement the frozen interfaces in `vietsub/v4/interfaces/visual.py`:
- `IMultiZoneOcrEngine` — multi-zone OCR extraction producing `CueV4` with per-cue pixel `ocr_bboxes[]`.
- `IDynamicMaskBuilder` — static & cue-driven dynamic Multi-Zone Mask FFmpeg filtergraph builder (`feather_px`, `padding_px`, `hysteresis_ms`, `fade_ms`, `blur_sigma`).
- `ISemanticLineBreaker` — Vietnamese semantic line breaking (`formatted_lines[]`) and keyword emphasis extraction (`keywords[]`).
- `ISubtitleRendererV4` — ASS generation (supporting `safe_zone`, keyword highlight colors, `pop_in_animation`) and FFmpeg video render orchestration.
- Optional `routes.py` exporting a Flask `Blueprint` for Agent 5 to wire into `app.py`.

## Ownership & Rules
- **READ-WRITE**: `vietsub/v4/visual/**`, `tests/v4/visual/**`, and `docs/INTEGRATION_NOTES_AGENT1_VISUAL.md` (create only if proposing contract updates).
- **READ-ONLY**: `vietsub/v4/contracts/**`, `vietsub/v4/interfaces/**`, `vietsub/v4/mocks/**`, all v3.3.0 files, and other agents' directories.
- See `INTEGRATION_RULES.md` and `docs/V4_ARCHITECTURE.md`.
