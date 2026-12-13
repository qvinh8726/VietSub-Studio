# VietSub Studio v4.0 — System Architecture & Parallel Engineering Blueprint

> **Status:** FROZEN FOUNDATION (`v4-foundation` branch, upgraded from `v3.3.0`)
> **Audience:** `agent1-visual`, `agent2-audio`, `agent3-ui`, `agent4-qc-mcp`, and `agent5-integrator`
> **Golden Rule:** Zero merge conflicts across 4 parallel Git Worktrees. Every agent writes ONLY inside its owned paths; frozen contracts are strictly **READ-ONLY** (see [`INTEGRATION_RULES.md`](../INTEGRATION_RULES.md)).

---

## 1. Current Repository Audit (v3.3.0 Ground Truth)

### 1.1 Tech Stack & Packaging
| Layer | Technology (v3.3.0 Verified) | Key Files | Constraints for v4.0 |
|---|---|---|---|
| **Backend Runtime** | Python >= 3.12 (CI: 3.12, Local dev: 3.14.3), **Flask 3.1.3** loopback server (`127.0.0.1`) | `app.py`, `vietsub/api/routes_*.py`, `vietsub/editor/api.py`, `vietsub/uploader/api.py` | Only 6 pinned runtime packages in `requirements.txt` (`flask`, `pywebview`, `playwright`, `yt-dlp[default]`, `requests`, `pycryptodomex`). **No Pydantic** — v4 contracts use stdlib `dataclasses` + strict `pyright` typing. |
| **Desktop Shell** | **pywebview 6.2.1** (Windows EdgeChromium WebView2) wrapping Flask on an ephemeral loopback port; falls back to browser (`--browser`) or headless (`--server` port `5000`) | `app.py` (`DesktopApi`, `run_desktop_app`), `vietsub/desktop/{platform_win,secrets,updater}.py` | Native window never embeds `API_TOKEN` in HTML; `static/api-token.js` fetches token via `window.pywebview.api.get_api_token()`. |
| **Frontend UI** | Jinja2 `templates/index.html` + deferred vanilla JS + CSS custom properties (NO React/Vite/Webpack in desktop app; only `landing-page/` is Next.js + TS) | `templates/index.html`, `static/{api-token,i18n,workbench,editor,uploader,app,sakuga-vfx,animated-icons}.js`, `static/locales/{vi,en}.js`, `static/{style,motion,fonts}.css` | Strict CSP: `default-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'` (zero inline styles/scripts). `static_asset()` allowlist in `vietsub/api/routes_system.py`. |
| **Persistence** | SQLite WAL `jobs.sqlite3` (`JobStore`), JSON sidecars (`<stem>.project.json`), `app_config.json`, `channel_presets.json`, `glossaries.json`, DPAPI secrets | `vietsub/core/{jobstore,manifest,fsio,storage}.py`, `vietsub/channel_presets.py`, `vietsub/glossary.py` | Every file write is atomic via `vietsub.core.fsio` and refuses symlinks/Windows junctions. |
| **Packaging & CI** | PyInstaller (`VietSub Studio.spec`), Inno Setup 6 (`packaging/installer/VietSubStudio.iss`), Winget, GitHub Actions (`tests.yml`, `release.yml`) | `pyproject.toml`, `.github/workflows/tests.yml`, `tools/{lint_baseline,complexity_gate,generate_openapi}.py` | CI gates: `unittest` + >=85% branch coverage (`vietsub/core`, `vietsub/services`), `node --test`, `pyright --strict`, `lint_baseline.py` (Ruff + Bandit), `complexity_gate.py` (Radon CC <= 40), `docs/openapi.json` freshness, DOM contract test. |

### 1.2 v3.3.0 Subsystem Audit & v4.0 Upgrade Delta

1. **Project Tabs Management (v3.3.0 → v4.0)**
   - **v3.3.0**: Lives purely in frontend Auto Edit (`static/editor.js` lines 1789–2150) using an in-memory `records = new Map()` + `openTabIds = []`, plus `localStorage` draft cache (`vietsub.editor.drafts.v1`, capped at 10 drafts, storing only unsaved form options). On disk, project state is fragmented across `<stem>.project.json` (`vietsub/core/manifest.py`, `SCHEMA_VERSION = 1`), `<stem>.raw.srt`, `<stem>.vi.srt`, and `jobs.sqlite3`.
   - **v4.0**: Introduces **`project.vss.json`** (`ProjectV4`) as the **Single Source of Truth (SSoT)** per Project Tab, while preserving full backward compatibility with v3 `<stem>.project.json` + `.raw.srt` + `.vi.srt` via `migrate_v3_to_v4()` and `migrate_v3_project_dir()`.

2. **OCR & ASR Pipeline (v3.3.0 → v4.0)**
   - **v3.3.0**: `vietsub/services/ocr/{videocr,runner,worker,ahead}.py` invokes external `videocr-cli.exe` on a single normalized `crop_coords` rectangle (with 10-min chunking for videos >45 min, H.264 transcode fallback on resolution change, and look-ahead `OCR_WORKER`). Alternative ASR path: `vietsub/services/asr/{base,faster_whisper,registry,service,settings}.py`.
   - **v4.0 (`agent1-visual`)**: Upgrades to multi-zone OCR (`ocr_zones[]`) with per-cue source-pixel bounding boxes (`ocr_bboxes[]` as `[x, y, w, h]`), feeding cue-accurate dynamic masking.

3. **Translation & Continuity Pipeline (v3.3.0 → v4.0)**
   - **v3.3.0**: `vietsub/services/translate/{api_client,api_translate,chunking,gemini,prompts,validation}.py` + `vietsub/glossary.py` + `vietsub/core/srt_review.py`. Supports Gemini Notebook (Playwright CDP) and OpenAI-compatible APIs (DeepSeek, OpenRouter, custom) with `RequestGate` parallel chunking and `.parts/` resume cache.
   - **v4.0 (`agent1-visual` + `agent4-qc-mcp`)**: Adds `SeriesProfileV4` (`series_profile.json`) with structured `continuity_memory` (`characters[]`, `pronoun_matrix[]`, rolling max-10 `episode_summaries[]`), semantic line breaking (`formatted_lines[]`), keyword emphasis (`keywords[]`), and TTS-speed-driven auto-shortening (`auto_shortened_count`).

4. **TTS & Audio Pipeline (v3.3.0 → v4.0)**
   - **v3.3.0**: `vietsub/editor/{tts,tts_pipeline,capcut_tts,compat_signer,providers,alignment,audio,separation}.py` + `vietsub/services/tts/{elevenlabs,azure_speech,http,settings}.py`. Single voice per project (`tts_voice`), parallel fetch with `AdaptiveThrottle`, FFmpeg `atempo`/`rubberband` fitting (`plan_cue_schedule`, default max speed 1.85x), optional external `audio-separator` (`UVR-MDX-NET-Inst_HQ_3.onnx`), basic `sidechaincompress` ducking.
   - **v4.0 (`agent2-audio`)**: Adds Speaker Diarization (`speaker_id`, `character_name`), Multi-Voice Casting (`voice_cast` with per-speaker `voice_id`, `provider`, `pitch`, `rate`, `volume_db`, `clone_ref_audio_path`), multi-lane TTS scheduling (`lane_index`, `max_tts_speed=1.35`), Vocal Isolation + Hybrid Gating (`hybrid_gating_enabled`, `gating_crossfade_ms`), precision ducking (`ducking_db`), and integrated EBU R128 loudness normalization (`target_lufs=-14.0`, `measured_lufs`).

5. **FFmpeg Render Pipeline (v3.3.0 → v4.0)**
   - **v3.3.0**: `vietsub/editor/{filters,subtitles,renderer,options,jobs,api}.py` + `vietsub/capcut_draft.py`. Single `crop_box` mask (`boxblur` with smoothstep feather, `delogo`, `solid_bar`), 9:16 vertical reframe with downsampled bg blur, `libass` burn (`static`, `karaoke_highlight`, `word_pop`), PNG watermark, `h264_nvenc` / `libx264` auto-selection.
   - **v4.0 (`agent1-visual`)**: Upgrades to Multi-Zone Masking (`blur_zones[]`, static or cue-driven dynamic with `feather_px`, `padding_px`, `hysteresis_ms`, `fade_ms`, `blur_sigma`), `safe_zone`-aware ASS layout, inline keyword highlighting, and shareable `style_preset.json` import/export.

6. **Event Bus & MCP Server (v3.3.0 → v4.0)**
   - **v3.3.0**: SSE stream `GET /api/events` (`vietsub/core/events.py` `ChangeSignal` + `vietsub/services/workflow/events.py`) covers VietSub queue only; Auto Edit polls `GET /api/editor/jobs/<id>`. MCP Server (`vietsub/core/mcp.py`, `vietsub/mcp/{tools,backend,proxy,__main__}.py`, `vietsub/services/{mcp_http,mcp_bridge}.py`) runs stdlib JSON-RPC 2.0 over `stdio` or loopback Streamable HTTP (`127.0.0.1:8765/mcp` with separate DPAPI bearer token), exposing 22 tools (14 `vietsub_*`, 8 `editor_*`) and 5 `vietsub://*` resources.
   - **v4.0 (`agent4-qc-mcp` + shared bus)**: Unified `V4EventBus` (`GET /api/v4/events` SSE with `V4Event` envelope + `after_seq` resumption), automated QC Engine (`qc_report` + `auto_fix`), and 15 new `v4_*` MCP tools + 4 `vietsub://v4/*` resources registered via `vietsub/v4/qc_mcp/tools_v4.py`.

---

## 2. Directory Map (v3.3.0 Existing + v4.0 Worktree-Isolated Tree)

```text
VietSub-Studio/
├── app.py                              # [v3.3.0 / Agent 5 ONLY] Flask host, DesktopApi, blueprint wiring
├── pyproject.toml                      # [FROZEN / Agent 5 ONLY] Ruff, Bandit, Coverage (>=85%), Pyright strict
├── INTEGRATION_RULES.md                # [FROZEN] Mandatory rules & proposal protocol for Agents 1–4
├── docs/
│   ├── V4_ARCHITECTURE.md              # [FROZEN] This architectural blueprint
│   ├── openapi.json                    # [v3.3.0 / Agent 5 ONLY] Generated OpenAPI snapshot
│   ├── INTEGRATION_NOTES_AGENT1_VISUAL.md   # [CREATE-ONLY by agent1-visual when proposing contract changes]
│   ├── INTEGRATION_NOTES_AGENT2_AUDIO.md    # [CREATE-ONLY by agent2-audio when proposing contract changes]
│   ├── INTEGRATION_NOTES_AGENT3_UI.md       # [CREATE-ONLY by agent3-ui when proposing contract changes]
│   └── INTEGRATION_NOTES_AGENT4_QC_MCP.md   # [CREATE-ONLY by agent4-qc-mcp when proposing contract changes]
├── templates/
│   └── index.html                      # [v3.3.0 / Agent 5 ONLY] Legacy DOM contract (115 locked IDs)
├── static/
│   ├── *.js, *.css, locales/*          # [v3.3.0 / READ-ONLY for Agents 1–4]
│   └── v4/
│       ├── contracts.d.ts              # [FROZEN] 1:1 TypeScript interfaces for v4 contracts & APIs
│       ├── contracts.js                # [FROZEN] Zero-dep vanilla JS factories, enums, validators, v3 preview migration
│       └── ui/                         # [OWNED BY agent3-ui] All v4 frontend JS/CSS/dev_harness.html
├── vietsub/
│   ├── api/                            # [v3.3.0 / READ-ONLY for Agents 1–4]
│   ├── core/                           # [v3.3.0 / READ-ONLY for Agents 1–4]
│   ├── desktop/                        # [v3.3.0 / READ-ONLY for Agents 1–4]
│   ├── editor/                         # [v3.3.0 / READ-ONLY for Agents 1–4]
│   ├── mcp/                            # [v3.3.0 / READ-ONLY for Agents 1–4]
│   ├── plugins/                        # [v3.3.0 / READ-ONLY for Agents 1–4]
│   ├── services/                       # [v3.3.0 / READ-ONLY for Agents 1–4]
│   ├── sources/                        # [v3.3.0 / READ-ONLY for Agents 1–4]
│   ├── uploader/                       # [v3.3.0 / READ-ONLY for Agents 1–4]
│   └── v4/
│       ├── __init__.py                 # [FROZEN] V4_SCHEMA_VERSION = "4.0"
│       ├── contracts/                  # [FROZEN - READ-ONLY for Agents 1–4]
│       │   ├── __init__.py             # Public re-exports
│       │   ├── common.py               # ContractValidationError, strict validators, atomic JSON I/O
│       │   ├── project.py              # ProjectV4 (project.vss.json) & all sub-dataclasses
│       │   ├── series.py               # SeriesProfileV4 (series_profile.json) & ContinuityMemory (max 10 eps)
│       │   ├── style_preset.py         # StylePresetFileV4 (style_preset.json)
│       │   ├── events.py               # V4Event, V4EventBus ABC, InMemoryEventBus
│       │   └── migration.py            # migrate_v3_to_v4(), migrate_v3_project_dir(), preset/style migrations
│       ├── interfaces/                 # [FROZEN - READ-ONLY for Agents 1–4]
│       │   ├── __init__.py
│       │   ├── visual.py               # IMultiZoneOcrEngine, IDynamicMaskBuilder, ISemanticLineBreaker, ISubtitleRendererV4
│       │   ├── audio.py                # ISpeakerDiarizer, IVocalIsolator, IMultiVoiceTtsEngine, IHybridAudioMixer
│       │   ├── qc.py                   # IQcAnalyzer, IQcAutoFixer, IContinuityMemoryManager
│       │   └── storage.py              # IProjectV4Repository, ISeriesProfileRepository, IStylePresetRepository
│       ├── mocks/                      # [FROZEN - READ-ONLY for Agents 1–4]
│       │   ├── __init__.py
│       │   ├── fixtures.py             # Realistic seeded ProjectV4, SeriesProfileV4, StylePresetFileV4, v3 manifest
│       │   ├── providers.py            # Mock* implementations of every ABC + InMemory* repos + V4ServiceRegistry
│       │   └── server.py               # Standalone loopback Flask mock server (`python -m vietsub.v4.mocks.server`)
│       ├── visual/                     # [OWNED BY agent1-visual] Real OCR/Mask/LineBreak/ASS/Render + routes.py
│       ├── audio/                      # [OWNED BY agent2-audio] Real Diarizer/Isolator/MultiVoiceTTS/Mixer + routes.py
│       └── qc_mcp/                     # [OWNED BY agent4-qc-mcp] Real QC/AutoFix/Continuity/MCP v4 tools + routes.py
└── tests/
    ├── test_*.py                       # [v3.3.0 / READ-ONLY for Agents 1–4]
    ├── frontend/
    │   ├── *.test.mjs                  # [v3.3.0 / READ-ONLY for Agents 1–4]
    │   └── v4-contracts.test.mjs       # [FROZEN] Node.js contract parity tests for static/v4/contracts.js
    └── v4/
        ├── __init__.py                 # [FROZEN]
        ├── test_contracts.py           # [FROZEN] Python contract validation & round-trip tests
        ├── test_migration.py           # [FROZEN] migrate_v3_to_v4() tests
        ├── test_mocks_and_api.py       # [FROZEN] Interface, EventBus & Mock HTTP/SSE endpoint tests
        ├── visual/                     # [OWNED BY agent1-visual]
        ├── audio/                      # [OWNED BY agent2-audio]
        ├── ui/                         # [OWNED BY agent3-ui]
        └── qc_mcp/                     # [OWNED BY agent4-qc-mcp]
```

---

## 3. File Ownership Matrix (Zero Merge Conflict Guarantee)

| Path / Pattern | `agent1-visual` | `agent2-audio` | `agent3-ui` | `agent4-qc-mcp` | `agent5-integrator` |
|---|---|---|---|---|---|
| `vietsub/v4/contracts/**` | READ-ONLY | READ-ONLY | READ-ONLY | READ-ONLY | READ-WRITE |
| `vietsub/v4/interfaces/**` | READ-ONLY | READ-ONLY | READ-ONLY | READ-ONLY | READ-WRITE |
| `vietsub/v4/mocks/**` | READ-ONLY | READ-ONLY | READ-ONLY | READ-ONLY | READ-WRITE |
| `static/v4/contracts.d.ts`, `static/v4/contracts.js` | READ-ONLY | READ-ONLY | READ-ONLY | READ-ONLY | READ-WRITE |
| `docs/V4_ARCHITECTURE.md`, `INTEGRATION_RULES.md` | READ-ONLY | READ-ONLY | READ-ONLY | READ-ONLY | READ-WRITE |
| `vietsub/v4/visual/**`, `tests/v4/visual/**` | **READ-WRITE** | READ-ONLY | READ-ONLY | READ-ONLY | MERGE |
| `vietsub/v4/audio/**`, `tests/v4/audio/**` | READ-ONLY | **READ-WRITE** | READ-ONLY | READ-ONLY | MERGE |
| `static/v4/ui/**`, `tests/v4/ui/**` | READ-ONLY | READ-ONLY | **READ-WRITE** | READ-ONLY | MERGE |
| `vietsub/v4/qc_mcp/**`, `tests/v4/qc_mcp/**` | READ-ONLY | READ-ONLY | READ-ONLY | **READ-WRITE** | MERGE |
| `docs/INTEGRATION_NOTES_AGENT1_VISUAL.md` | **CREATE/WRITE** | — | — | — | READ & ARCHIVE |
| `docs/INTEGRATION_NOTES_AGENT2_AUDIO.md` | — | **CREATE/WRITE** | — | — | READ & ARCHIVE |
| `docs/INTEGRATION_NOTES_AGENT3_UI.md` | — | — | **CREATE/WRITE** | — | READ & ARCHIVE |
| `docs/INTEGRATION_NOTES_AGENT4_QC_MCP.md` | — | — | — | **CREATE/WRITE** | READ & ARCHIVE |
| `app.py`, `pyproject.toml`, `templates/index.html`, `docs/openapi.json` | READ-ONLY | READ-ONLY | READ-ONLY | READ-ONLY | **READ-WRITE** |
| All other v3.3.0 files (`vietsub/{api,core,desktop,editor,mcp,plugins,services,sources,uploader}/**`, `static/*.{js,css}`, `tests/test_*.py`) | READ-ONLY | READ-ONLY | READ-ONLY | READ-ONLY | **READ-WRITE** |

### Git Worktree Setup (From `v4-foundation`)
```powershell
git worktree add ..\VietSub-w1-visual -b v4/agent1-visual v4-foundation
git worktree add ..\VietSub-w2-audio  -b v4/agent2-audio  v4-foundation
git worktree add ..\VietSub-w3-ui     -b v4/agent3-ui     v4-foundation
git worktree add ..\VietSub-w4-qc-mcp -b v4/agent4-qc-mcp v4-foundation
```
Because the 4 write sets are strictly pairwise disjoint, merging all 4 branches into `v4-integration` has **zero text-level merge conflicts by construction**.

---

## 4. Frozen Data Contracts & v3.3.0 Backward Compatibility

Canonical implementations:
- Python: `vietsub/v4/contracts/{common,project,series,style_preset,events,migration}.py`
- Frontend: `static/v4/contracts.d.ts` + `static/v4/contracts.js`

### 4.1 `project.vss.json` (`ProjectV4`)
Single Source of Truth stored per Project Tab (`<project_dir>/project.vss.json`):

```json
{
  "project_id": "proj_demo_ep01",
  "version": "4.0",
  "series_profile_id": "series_doupo",
  "episode_number": 1,
  "source_video_path": "C:/Videos/DouPo/ep01_raw.mp4",
  "video_meta": {
    "width": 1920,
    "height": 1080,
    "fps": 30.0,
    "duration_ms": 180000,
    "audio_sample_rate": 48000
  },
  "ocr_zones": [
    { "id": "ocr_main", "x": 0.08, "y": 0.78, "w": 0.84, "h": 0.16, "label": "Phụ đề chính", "lang": "ch", "enabled": true, "priority": 1 }
  ],
  "blur_zones": [
    {
      "id": "blur_main", "x": 0.06, "y": 0.77, "w": 0.88, "h": 0.18,
      "mode": "dynamic", "mask_type": "gaussian",
      "feather_px": 14, "padding_px": 10, "hysteresis_ms": 250, "fade_ms": 120, "blur_sigma": 14.0,
      "label": "Che sub gốc dưới", "enabled": true, "solid_color": "#111318", "solid_opacity": 0.75
    }
  ],
  "cues": [
    {
      "id": "cue_0001", "index": 1, "start_ms": 1200, "end_ms": 4200,
      "raw_text": "三十年河东，三十年河西！",
      "translated_text": "Ba mươi năm Hà Đông, ba mươi năm Hà Tây!",
      "formatted_lines": ["Ba mươi năm Hà Đông,", "ba mươi năm Hà Tây!"],
      "keywords": [{ "word": "Hà Đông", "style_tag": "emphasis", "color": "#ffd54a", "start_char": 13, "end_char": 20 }],
      "ocr_bboxes": [[320, 860, 1280, 74]],
      "speaker_id": "SPK_01",
      "character_name": "Tiêu Viêm",
      "tts": {
        "audio_path": "C:/Videos/DouPo/.v4/tts/cue_0001.wav",
        "duration_ms": 2650, "speed_ratio": 1.0, "lane_index": 0,
        "pitch_shift": 0.0, "status": "ready", "auto_shortened_count": 0
      },
      "qc_flags": []
    }
  ],
  "voice_cast": {
    "SPK_01": { "voice_id": "vi-VN-NamMinhNeural", "provider": "edge_tts", "pitch": 0.0, "rate": 1.05, "volume_db": 0.0, "clone_ref_audio_path": "" }
  },
  "subtitle_style_preset": {
    "preset_id": "preset_donghua_gold", "name": "Donghua Vàng Kim", "font": "Anton", "size": 52,
    "primary_color": "#ffffff", "secondary_color": "#ffd54a", "outline_color": "#111111",
    "shadow_color": "#000000", "back_color": "#000000", "outline": 3.5, "shadow": 1.5,
    "border_style": "outline", "alignment": 2, "margin_l": 48, "margin_r": 48, "margin_v": 68,
    "highlight_color": "#ffd54a", "pop_in_animation": "word_pop",
    "safe_zone": { "top_pct": 0.08, "bottom_pct": 0.14, "left_pct": 0.05, "right_pct": 0.05 },
    "case_mode": "original", "max_chars_per_line": 42, "max_lines": 2
  },
  "audio_config": {
    "vocal_isolation_enabled": true, "model_name": "UVR-MDX-NET-Inst_HQ_3.onnx",
    "hybrid_gating_enabled": true, "gating_crossfade_ms": 80,
    "ducking_db": -12.0, "target_lufs": -14.0, "max_tts_speed": 1.35,
    "audio_mode": "instrumental", "bgm_volume": 0.4, "tts_enabled": true, "diarization_enabled": true
  },
  "qc_report": {
    "score": 96.5, "passed": true, "measured_lufs": -14.1,
    "issues": [
      { "id": "qc_001", "severity": "info", "code": "READING_SPEED_NOTICE", "cue_id": "cue_0001", "timestamp_ms": 1200, "message": "...", "auto_fixable": false }
    ],
    "checked_at": "2026-12-01T10:15:00+00:00"
  },
  "render_state": { "status": "idle", "progress_pct": 0.0, "output_path": "", "error": "", "phase": "", "task_id": "", "encoder": "" },
  "project_name": "Đấu Phá Thương Khung - Tập 1",
  "source_url": "https://www.douyin.com/video/7400000000000000001",
  "legacy_v3_manifest_path": "",
  "created_at": "2026-12-01T10:00:00+00:00",
  "updated_at": "2026-12-01T10:15:00+00:00"
}
```

### 4.2 `series_profile.json` (`SeriesProfileV4`)
Persisted per series under `CONFIG_DIR/v4/series_profiles/<profile_id>.series_profile.json`:
- `profile_id`, `series_name`, `version: "4.0"`, `output_name_template` (default `"{series}_Tap{ep}_{title}.mp4"`, validated for Windows filename safety via `render_output_filename()`).
- Shared defaults applied to new episodes: `ocr_zones[]`, `blur_zones[]`, `subtitle_style_preset`, `glossary[]` (`GlossaryTerm`), `voice_cast`, `audio_config`, `style_note`.
- `continuity_memory`:
  - `characters[]`: `{ character_id, name, aliases[], gender, speaker_id, role_note }`
  - `pronoun_matrix[]`: `{ speaker, listener, self_pronoun, address_pronoun, tone_note }` (A calls B what)
  - `episode_summaries[]`: **strictly capped at 10 most recent episodes** (`MAX_EPISODE_SUMMARIES = 10`; `record_episode_summary()` upserts by `episode_number` and keeps `[-10:]`).

### 4.3 `style_preset.json` (`StylePresetFileV4`)
Portable sharing format for Import/Export:
- `format: "vietsub-style-preset"`, `version: "4.0"`, `preset_id`, `name`, `description`, `author`, `tags[]`, `preview_sample_text`, `style` (`SubtitleStylePreset`), `blur_zone_template[]` (`BlurZone[]`), `exported_at`.

### 4.4 Backward Compatibility Migration (`migrate_v3_to_v4()`)
All migration functions are **strictly non-destructive** (never overwrite v3 files on disk) and **idempotent** (passing a v4 payload returns it validated):

| v3.3.0 Source Field | v4.0 Destination Field | Conversion Rule |
|---|---|---|
| `<stem>.project.json` `project_id` / `project_name` | `project_id`, `project_name` | Sanitized ID (or deterministic SHA-256 fallback for v2 `project.json`) |
| `assets.video` / `source.url` | `source_video_path`, `source_url` | Direct string preservation |
| `source_resolution.{width,height}` | `video_meta.{width,height}` | Preserved; `fps`/`duration_ms`/`audio_sample_rate` default cleanly or read from `video_meta` override |
| `crop_box` or `crop_coords` (`x,y,width,height` or `crop_x,...`) | `ocr_zones[0]` (`id="ocr_legacy_main"`) + `blur_zones[0]` (`id="blur_legacy_main"`, when `mask_mode != "none"`) | Normalized `0..1` coordinates preserved; `blur_strength` → `blur_sigma`, `padding_px` → `padding_px`, `mode="static"` |
| `editor_options` subtitle fields | `subtitle_style_preset` | `subtitle_position`: `bottom→2`, `crop→5`, `top→8`; `subtitle_animation`: `static→none`, `word_pop→word_pop`, `karaoke_highlight→karaoke_highlight` |
| `editor_options` audio/TTS fields | `audio_config` + `voice_cast["DEFAULT"]` | `audio_mode == "instrumental"` → `vocal_isolation_enabled=True`; `ducking_enabled=False` → `ducking_db=0.0`; `target_lufs=-14.0`, `max_tts_speed=1.35`; non-empty `tts_voice` creates `voice_cast["DEFAULT"]` |
| `.raw.srt` + `.vi.srt` | `cues[]` (`CueV4`) | Maximum time-overlap pairing (`raw_text` + `translated_text`); `formatted_lines` initialized from `translated_text.splitlines()` |
| `stages.editor` + `assets.edited_video` | `render_state` | `not_started→idle`; preserves `output_path`, `task_id`, `error`, `percent` |
| `channel_presets.json` + `glossaries.json` | `SeriesProfileV4` via `migrate_v3_channel_preset_to_series_profile()` | Maps `editor_options`, `crop_box`, `glossary.entries`, `style_note` |

---

## 5. Complete API / IPC / Event Bus / MCP Surface

All `/api/v4/*` routes require `X-VietSub-Token` on loopback (`127.0.0.1`) and JSON bodies (`Content-Type: application/json`) for mutating methods (`POST`, `PUT`, `PATCH`, `DELETE`). Validation errors return HTTP `400 {"error": "..."}`; missing entities return HTTP `404 {"error": "..."}`; active-task conflicts return HTTP `409 {"error": "..."}`.

### 5.1 REST Endpoints (`/api/v4/*`)

#### Projects (`project.vss.json` — SSoT for Project Tabs)
| Method & URL | Request Payload | Response Payload & Status | Owner |
|---|---|---|---|
| `GET /api/v4/health` | — | `200 { ok, mode, schema_version, projects, series_profiles, style_presets }` | Shared / Agent 5 |
| `GET /api/v4/projects` | — | `200 { projects: ProjectSummaryV4[], total: int }` | Shared / Agent 5 |
| `POST /api/v4/projects` | `{ project: ProjectV4 }` **or** `{ migrate_from_v3_manifest, raw_cues?, translated_cues? }` | `201 { project: ProjectV4 }` | Shared / Agent 5 |
| `GET /api/v4/projects/<project_id>` | — | `200 { project: ProjectV4 }` | Shared / Agent 5 |
| `PUT /api/v4/projects/<project_id>` | `{ project: ProjectV4 }` (or bare `ProjectV4`) | `200 { project: ProjectV4 }` | Shared / Agent 5 |
| `DELETE /api/v4/projects/<project_id>` | — | `200 { deleted: true, project_id }` | Shared / Agent 5 |
| `PATCH /api/v4/projects/<project_id>/cues` | `{ cues: CueV4[] }` | `200 { project_id, cues: CueV4[] }` | Shared / Agent 5 |
| `PUT /api/v4/projects/<project_id>/zones` | `{ ocr_zones?: OcrZone[], blur_zones?: BlurZone[] }` | `200 { project_id, ocr_zones, blur_zones }` | Shared / Agent 1 |
| `PUT /api/v4/projects/<project_id>/voice-cast` | `{ voice_cast?: Record<string, VoiceCastEntry>, audio_config?: AudioConfig }` | `200 { project_id, voice_cast, audio_config }` | Shared / Agent 2 |
| `PUT /api/v4/projects/<project_id>/style` | `{ subtitle_style_preset: SubtitleStylePreset }` | `200 { project_id, subtitle_style_preset }` | Shared / Agent 1 |

#### Visual Pipeline (`agent1-visual`)
| Method & URL | Request Payload | Response Payload & Status | Progress Events |
|---|---|---|---|
| `POST /api/v4/projects/<project_id>/visual/ocr` | `{}` (optional zone override) | `202 { task_id, cues: CueV4[] }` | `v4.visual.progress` (`stage="ocr"`), `v4.visual.completed` |
| `POST /api/v4/projects/<project_id>/visual/mask-preview` | `{}` | `200 { project_id, filtergraph, active_zone_count, dynamic_zone_count, warnings[] }` | — |
| `POST /api/v4/projects/<project_id>/visual/format-subtitles` | `{}` | `200 { project_id, cues: CueV4[] }` | `v4.visual.completed` (`stage="format"`) |
| `POST /api/v4/projects/<project_id>/visual/render` | `{ output_path?: string }` | `202 { task_id, render_state: RenderState }` | `v4.render.progress`, `v4.render.completed`, `v4.error` |

#### Audio & Multi-Voice Pipeline (`agent2-audio`)
| Method & URL | Request Payload | Response Payload & Status | Progress Events |
|---|---|---|---|
| `POST /api/v4/projects/<project_id>/audio/diarize` | `{}` | `202 { task_id, cues: CueV4[] }` | `v4.audio.progress` (`stage="diarize"`), `v4.audio.completed` |
| `POST /api/v4/projects/<project_id>/audio/isolate-vocals` | `{}` | `202 { task_id, vocals_path, instrumental_path, model_name, duration_ms }` | `v4.audio.progress` (`stage="isolate"`), `v4.audio.completed` |
| `POST /api/v4/projects/<project_id>/audio/synthesize-tts` | `{}` | `202 { task_id, cues: CueV4[] }` | `v4.audio.progress` (`stage="tts"`), `v4.audio.completed` |
| `POST /api/v4/projects/<project_id>/audio/mix` | `{}` | `202 { task_id, output_path, measured_lufs, peak_dbfs, duration_ms }` | `v4.audio.progress` (`stage="mix"`), `v4.audio.completed` |

#### Auto-QC, Series Profiles & Style Presets (`agent4-qc-mcp`)
| Method & URL | Request Payload | Response Payload & Status | Progress Events |
|---|---|---|---|
| `POST /api/v4/projects/<project_id>/qc/analyze` | `{}` | `200 { project_id, qc_report: QcReport }` | `v4.qc.completed` (`stage="qc"`) |
| `POST /api/v4/projects/<project_id>/qc/autofix` | `{ issue_ids?: string[] \| null }` | `200 { project: ProjectV4, fixed_issue_ids: string[] }` | `v4.qc.completed` (`stage="autofix"`) |
| `GET /api/v4/series-profiles` | — | `200 { series_profiles: SeriesProfileV4[], total: int }` | — |
| `POST /api/v4/series-profiles` | `{ series_profile: SeriesProfileV4 }` | `201 { series_profile: SeriesProfileV4 }` | — |
| `GET /api/v4/series-profiles/<profile_id>` | — | `200 { series_profile: SeriesProfileV4 }` | — |
| `PUT /api/v4/series-profiles/<profile_id>` | `{ series_profile: SeriesProfileV4 }` | `200 { series_profile: SeriesProfileV4 }` | — |
| `DELETE /api/v4/series-profiles/<profile_id>` | — | `200 { deleted: true, profile_id }` | — |
| `POST /api/v4/series-profiles/<profile_id>/apply/<project_id>` | `{}` | `200 { project: ProjectV4 }` | `v4.project.updated` |
| `POST /api/v4/series-profiles/<profile_id>/continuity/sync` | `{ project_id: string }` | `200 { series_profile: SeriesProfileV4 }` | — |
| `GET /api/v4/style-presets` | — | `200 { style_presets: StylePresetFileV4[], total: int }` | — |
| `POST /api/v4/style-presets` | `{ style_preset: StylePresetFileV4 }` | `201 { style_preset: StylePresetFileV4 }` | — |
| `GET /api/v4/style-presets/<preset_id>/export` | — | `200 StylePresetFileV4` | — |
| `POST /api/v4/style-presets/import` | `{ style_preset: StylePresetFileV4 }` (or bare file JSON) | `201 { style_preset: StylePresetFileV4 }` | — |
| `DELETE /api/v4/style-presets/<preset_id>` | — | `200 { deleted: true, preset_id }` | — |

### 5.2 Unified Event Bus (`GET /api/v4/events` SSE + Python `V4EventBus`)
- **Transport**: Server-Sent Events (`text/event-stream`, zero external dependencies, matches v3.3.0 `/api/events` and CSP `connect-src 'self'`). The JSON envelope is also directly WebSocket-compatible if wrapped later.
- **Query Params**: `?project_id=<optional>&after_seq=<int>&once=<0|1>` (`once=1` flushes `v4.hello` + buffered events and closes cleanly for tests).
- **SSE Frame Format**:
  ```text
  id: 42
  event: v4.render.progress
  data: {"seq":42,"event_type":"v4.render.progress","project_id":"proj_demo_ep01","task_id":"ab12cd34","stage":"render","progress_pct":60.0,"message":"Encoding frame 1800/3000","payload":{},"timestamp":"2026-12-10T21:00:00+0700"}
  ```
- **Event Types**: `v4.hello`, `v4.project.updated`, `v4.visual.progress`, `v4.visual.completed`, `v4.audio.progress`, `v4.audio.completed`, `v4.qc.completed`, `v4.render.progress`, `v4.render.completed`, `v4.error`.
- **In-Process Callback**: Pipeline modules call `on_progress(progress_pct: float, message: str)`; route controllers bridge this onto `V4EventBus.publish(...)`.

### 5.3 Desktop Native IPC Bridge (`window.pywebview.api.*`)
- **Existing v3.3.0 methods (unchanged)**: `get_api_token()`, `select_output_directory(initial)`, `select_videocr_directory(initial)`, `choose_local_video()`, `choose_cookies_file()`, `choose_browser_executable()`.
- **Planned v4.0 additions (wired into `app.py::DesktopApi` by Agent 5)**:
  - `choose_clone_ref_audio() -> str` — native open dialog for `.wav`/`.mp3`/`.flac` voice-clone reference clips.
  - `choose_style_preset_file() -> str` — native open dialog for `*.style_preset.json` import.
  - `save_style_preset_file(suggested_name: str, content: str) -> str` — native save dialog for `style_preset.json` export.
  - `choose_vss_project_file() -> str` — native open dialog for `*.vss.json`.
- **Browser / Mock Fallback**: Agent 3 MUST gracefully feature-detect `window.pywebview?.api?.choose_style_preset_file` and fall back to `<input type="file">` / Blob download when running in browser or standalone mock harness.

### 5.4 MCP v4 Tools & Resources (`agent4-qc-mcp`)
Agent 4 implements `register_v4_tools(server: McpServer, registry: V4ServiceRegistry)` in `vietsub/v4/qc_mcp/tools_v4.py` (Agent 5 wires it into `vietsub/mcp/tools.py`):
- **Tools**:
  - Projects: `v4_project_list`, `v4_project_get`, `v4_project_update_cues`, `v4_project_set_zones`, `v4_project_set_voice_cast`, `v4_render_start`
  - QC: `v4_qc_analyze`, `v4_qc_autofix`
  - Series & Continuity: `v4_series_list`, `v4_series_get`, `v4_series_upsert`, `v4_series_apply`, `v4_series_sync_continuity`
  - Style Presets: `v4_style_list`, `v4_style_export`, `v4_style_import`
- **Resources**:
  - `vietsub://v4/projects`
  - `vietsub://v4/series-profiles`
  - `vietsub://v4/style-presets`
- **Security**: Follow v3.3.0 MCP rules (`vietsub/mcp/backend.py`): never expose raw secrets/tokens, validate all inputs strictly via `vietsub/v4/contracts`, bind HTTP strictly to loopback.

---

## 6. Independent Parallel Development & Agent 5 Integration Guide

### 6.1 Running Independently (Agents 1–4)
- **Agent 1 (`agent1-visual`)**: Implement ABCs in `vietsub/v4/visual/`, test against `sample_project_v4()` and `tests/v4/visual/`.
- **Agent 2 (`agent2-audio`)**: Implement ABCs in `vietsub/v4/audio/`, test against `sample_project_v4()` and `tests/v4/audio/`.
- **Agent 3 (`agent3-ui`)**: Start the frozen loopback mock server (`python -m vietsub.v4.mocks.server --port 5040`) and build all v4 UI modules under `static/v4/ui/` using `static/v4/contracts.js` + `dev_harness.html`, with Node unit tests in `tests/v4/ui/*.test.mjs`.
- **Agent 4 (`agent4-qc-mcp`)**: Implement QC/AutoFix/Continuity/MCP v4 under `vietsub/v4/qc_mcp/`, using `create_mock_registry()` to test end-to-end without real FFmpeg/OCR/TTS backends.

### 6.2 Agent 5 (Integrator) Merge Checklist
1. Read all `docs/INTEGRATION_NOTES_*.md` files; reconcile and apply approved contract additions in one commit to `vietsub/v4/contracts/*` and `static/v4/contracts.{d.ts,js}`.
2. Merge `v4/agent1-visual`, `v4/agent2-audio`, `v4/agent3-ui`, and `v4/agent4-qc-mcp` into `v4-integration`.
3. Replace mock services in `V4ServiceRegistry` with the real implementations from `visual/`, `audio/`, and `qc_mcp/`, plus filesystem-backed repositories (`project.vss.json`, `series_profile.json`, `style_preset.json`).
4. Wire the live v4 blueprint into `app.py`, add `static/v4/*` allowlist entries in `vietsub/api/routes_system.py`, mount v4 UI scripts in `templates/index.html`, wire `register_v4_tools()` in `vietsub/mcp/tools.py`, and add v4 `DesktopApi` dialogs in `app.py`.
5. Update `[tool.pyright]` in `pyproject.toml`, update `tests/test_services_layout.py` & `tests/frontend/dom-contract.test.mjs`, regenerate `docs/openapi.json` via `python tools/generate_openapi.py`, and run all CI gates.
