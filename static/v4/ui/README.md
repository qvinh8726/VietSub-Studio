# `static/v4/ui/` — Owned by `agent3-ui`

## Responsibilities
Build the v4.0 Frontend Studio modules using zero-dependency vanilla JS + CSS (strict CSP: no inline scripts/styles, no `'unsafe-inline'`, no external CDNs) against the frozen contracts in `static/v4/contracts.js` / `static/v4/contracts.d.ts`:
- Project Tabs v4 state manager backed by `/api/v4/projects` (`project.vss.json` SSoT) + SSE client for `GET /api/v4/events`.
- Interactive Multi-Zone OCR & Blur Mask canvas overlay (`ocr_zones[]`, `blur_zones[]` static/dynamic controls).
- Multi-Voice Cast & Audio Mixer panel (`voice_cast`, `audio_config`, speaker badge per cue).
- Subtitle Style Preset editor + `style_preset.json` Import/Export modal.
- Series Profile & Continuity Memory editor (`series_profile.json`, pronoun matrix table, rolling 10-episode summaries).
- Auto-QC Inspector panel (`qc_report`, jump-to-timestamp, 1-click Auto-Fix).
- Standalone development harness `dev_harness.html` + `v4-studio.css` so UI works standalone against `python -m vietsub.v4.mocks.server --port 5040`.

## Ownership & Rules
- **READ-WRITE**: `static/v4/ui/**`, `tests/v4/ui/**`, and `docs/INTEGRATION_NOTES_AGENT3_UI.md`.
- **READ-ONLY**: `static/v4/contracts.js`, `static/v4/contracts.d.ts`, `templates/index.html`, `static/style.css`, all v3 `static/*.js`, and backend folders.
- Agent 5 will add the final `<link>` / `<script defer>` mounts into `templates/index.html` and `vietsub/api/routes_system.py` during integration.
