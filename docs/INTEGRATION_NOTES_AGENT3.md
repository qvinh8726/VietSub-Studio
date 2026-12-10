# VietSub Studio v4.0 — Integration Notes (Agent 3: Interactive UI & Workflow)

> **Branch:** `feat/v4-agent3-ui`
> **Owned Paths:** `static/v4/ui/**`, `tests/v4/ui/**`, `docs/INTEGRATION_NOTES_AGENT3.md`
> **Target Consumer:** Agent 5 (`agent5-integrator`)

---

## 1. Inventory of Delivered UI Modules (`static/v4/ui/`)

All files are zero-dependency vanilla JavaScript (classic deferred `<script>` IIFE compatible with pywebview EdgeChromium WebView2, `file://`, loopback HTTP, strict CSP `'self'`, and Node.js `vm` tests) and scoped CSS (`.v4-*`):

| File | Responsibility | Global / Export |
|---|---|---|
| `static/v4/ui/v4-utils.js` | Safe DOM builders (`el()`, `clearNode()`, zero `innerHTML`), timecode utils, Windows filename sanitizer (`formatOutputFilename`), 5 built-in Style Presets, CSV glossary parser/serializer, local proxy WAV generator, EventBus | `window.VietSubV4UIModules.utils` |
| `static/v4/ui/v4-api.js` | 1:1 REST client for `/api/v4/*` (`X-VietSub-Token` via `window.VietSubToken`), streaming Fetch SSE client (`V4EventStream` + `createSseParser` with `after_seq` resumption), graceful 404/network fallbacks, offline demo sandbox store | `window.VietSubV4UIModules.api` |
| `static/v4/ui/waveform-timeline.js` | 60fps HiDPI HTML5 Canvas Mini Waveform Timeline: dual toggleable waves (Original + VI TTS), Dynamic Blur Active Bar, auto multi-lane cue blocks, speed badges & 1-click AI Shorten, 50ms edge snap resize, instant proxy WAV preview (`Play` / `P`), double-click quick popover | `window.VietSubV4UIModules.waveformTimeline` |
| `static/v4/ui/voice-cast-panel.js` | Multi-Voice Cast table/cards, acoustic diarization tags, side-by-side Source vs Vietnamese preview, inline Provider/Voice/Pitch/Rate/Volume/Voice Clone ref picker, AI Auto-Cast, Save to Series Profile, Audio v2 switches | `window.VietSubV4UIModules.voiceCastPanel` |
| `static/v4/ui/zone-overlay.js` | Interactive Multi-Zone Overlay on Video Preview (Red = Crop OCR, Blue = Blur Dynamic, Purple = Blur Static), drag-to-draw/move/resize, Safe Zone 16:9 & 9:16 toggle, XSS-safe live subtitle preview | `window.VietSubV4UIModules.zoneOverlay` |
| `static/v4/ui/series-profile-manager.js` | Header Series Selector + 1-click "Áp dụng Hồ sơ", Series CRUD + Duplicate Drawer, 5 Style Presets + live preview + validated JSON Import/Export, Glossary CSV/JSON editor, Continuity Memory editor (characters, `A -> B` pronoun matrix, max-10 episode summaries) | `window.VietSubV4UIModules.seriesProfileManager` |
| `static/v4/ui/batch-render-queue.js` | Project Tabs status strip (`Chờ` / `Đang chạy %` / `QC Đạt` / `QC Cảnh báo`), Batch Render Drawer with checkbox + drag-and-drop priority reorder, filename template (`{series}`, `{ep}`, `{title}`, `{date}`, `{preset}`) + Windows-safe live preview, SSE 5-stage progress tracker (`Tách vocal` → `TTS & Mix` → `Mask Blur` → `Render GPU` → `QC`) | `window.VietSubV4UIModules.batchRenderQueue` |
| `static/v4/ui/qc-panel.js` | Pre-publish QC score badge (`96/100 — Sẵn sàng đăng` / `72/100 — Cần xử lý`) + `-14.0 LUFS` pill, Error/Warning/Info groups, click-to-jump (`qc:jump` → seek Video Preview & highlight Timeline cue), 1-click AI Auto-Fix (`/qc/autofix`) | `window.VietSubV4UIModules.qcPanel` |
| `static/v4/ui/v4-studio-shell.js` | Entry point `window.VietSubV4UI.mount(container, options)` mounting the full v4 Studio workspace | `window.VietSubV4UI` |
| `static/v4/ui/v4-studio.css` | Neutral Studio Dark stylesheet synced to v3.3.0 CSS variables, scoped to `.v4-*` | — |
| `static/v4/ui/demo.html` & `demo-bootstrap.js` | Zero-inline-script standalone sandbox harness against Mock Server or Offline Sandbox | — |

---

## 2. Hướng dẫn Mount vào v3.3.0 (`templates/index.html` & `vietsub/api/routes_system.py`)

### 2.1 Thêm Static Asset Allowlist trong `vietsub/api/routes_system.py`
Trong hàm `static_asset(filename)` (`vietsub/api/routes_system.py`), thêm các đường dẫn sau vào set allowlist:

```python
"v4/contracts.js",
"v4/ui/v4-studio.css",
"v4/ui/v4-utils.js",
"v4/ui/v4-api.js",
"v4/ui/waveform-timeline.js",
"v4/ui/voice-cast-panel.js",
"v4/ui/zone-overlay.js",
"v4/ui/series-profile-manager.js",
"v4/ui/batch-render-queue.js",
"v4/ui/qc-panel.js",
"v4/ui/v4-studio-shell.js",
```

### 2.2 Nhúng CSS và Deferred Scripts trong `templates/index.html`
> **Lưu ý:** Giữ nguyên toàn bộ 115 legacy DOM IDs và thứ tự 10 script v3 (kiểm tra bởi `tests/frontend/dom-contract.test.mjs`). Chỉ thêm các thẻ sau **sau** danh sách script v3 hiện tại (và cập nhật assertion script list trong `dom-contract.test.mjs` khi Agent 5 tích hợp):

```html
<!-- Trong <head> sau /static/style.css -->
<link rel="stylesheet" href="/static/v4/ui/v4-studio.css">

<!-- Trong <head> sau /static/app.js (giữ đúng thứ tự phụ thuộc) -->
<script defer src="/static/v4/contracts.js"></script>
<script defer src="/static/v4/ui/v4-utils.js"></script>
<script defer src="/static/v4/ui/v4-api.js"></script>
<script defer src="/static/v4/ui/waveform-timeline.js"></script>
<script defer src="/static/v4/ui/voice-cast-panel.js"></script>
<script defer src="/static/v4/ui/zone-overlay.js"></script>
<script defer src="/static/v4/ui/series-profile-manager.js"></script>
<script defer src="/static/v4/ui/batch-render-queue.js"></script>
<script defer src="/static/v4/ui/qc-panel.js"></script>
<script defer src="/static/v4/ui/v4-studio-shell.js"></script>
```

### 2.3 Khởi tạo (Mount) vào Workspace v4 / Auto Edit
Thêm một container `<div id="v4-studio-mount"></div>` trong tab workspace mới (hoặc chế độ v4 của Auto Edit) và mount từ module khởi tạo (không dùng inline `<script>` để giữ strict CSP `'self'`):

```js
const v4Controller = window.VietSubV4UI.mount(
    document.getElementById('v4-studio-mount'),
    {
        apiBaseUrl: '',              // Same-origin loopback Flask server (app.py)
        offlineFallback: false,      // Bật strict API trong app thật
        videoElement: document.getElementById('editor-video'), // (Tùy chọn) đồng bộ 2 chiều với <video> v3
        onEvent(eventName, payload) {
            if (eventName === 'qc:jump') {
                // payload = { issueId, cueId, timestampMs, severity, code }
            }
        },
    }
);
```

### 2.4 Chạy Sandbox Demo độc lập với Mock Server
```powershell
# Lưu ý trên Windows 10/11: dịch vụ CDPSvc thường chiếm sẵn port 5040.
# Nếu port 5040 bị lỗi WinError 10013, dùng --port 15040 và nhập http://127.0.0.1:15040 trên thanh Demo.
py -3 -m vietsub.v4.mocks.server --port 15040
```
Sau đó mở `static/v4/ui/demo.html` (hoặc serve qua `py -3 -m http.server 8080` và truy cập `http://127.0.0.1:8080/static/v4/ui/demo.html`). Nếu mở trực tiếp không chạy Mock Server, UI tự động chuyển mượt sang chế độ **Sandbox Ngoại tuyến** với đầy đủ dữ liệu mẫu và mô phỏng SSE.

### 2.5 Native Desktop Dialogs (`app.py::DesktopApi`)
Agent 3 đã feature-detect các phương thức pywebview sau (và tự động fallback sang `<input type="file">` / Blob download trên trình duyệt):
- `window.pywebview.api.choose_clone_ref_audio()`
- `window.pywebview.api.choose_style_preset_file()`
- `window.pywebview.api.save_style_preset_file(suggestedName, content)`
- `window.pywebview.api.select_output_directory(initialDir)`

---

## 3. Contract & Endpoint Proposals for Agent 5

## Proposal AGENT3-001: Single-Cue Proxy Audio Preview & Shorten Endpoints

- **Status:** PROPOSED
- **Target Contract / File:** `docs/V4_ARCHITECTURE.md` (Section 5.1) & `vietsub/v4/audio/routes.py`
- **Proposed Change:** Add three low-latency interactive cue endpoints:
  1. `POST /api/v4/projects/<project_id>/cues/<cue_id>/preview-tts` — returns `audio/wav` bytes (or `{ audio_url }`) synthesized for a single cue in < 500ms without video re-mux.
  2. `GET /api/v4/projects/<project_id>/cues/<cue_id>/source-audio` — returns a clipped `audio/wav` slice of the original video's vocal/source track for that cue's `[start_ms, end_ms]` window ("Nghe giọng gốc").
  3. `POST /api/v4/projects/<project_id>/cues/<cue_id>/shorten` — runs LLM/rule-based Vietnamese shortening on a single over-speed cue and returns `{ cues: CueV4[], cue: CueV4 }`.
- **Backward Compatibility:** Purely additive endpoints; no existing contract schema or route is modified.
- **Affected Agents:** `agent2-audio` (TTS/source clip producers), `agent4-qc-mcp` (shorten helper), `agent3-ui` (consumer).
- **Temporary Workaround Used Now:** `V4ApiClient.previewCueTts()` and `previewSourceAudio()` call these paths first and gracefully fall back on HTTP 404 to an instant (<50ms) pure-JS PCM WAV Blob synthesizer (`createProxySpeechWavBlob`); `shortenCueAi()` falls back on HTTP 404 to local Vietnamese filler condensing + `PATCH /api/v4/projects/<id>/cues`.
- **Rationale:** Instant single-cue preview and 1-click timeline shortening cannot be expressed cleanly via full-project batch endpoints (`/audio/synthesize-tts`) without adding unacceptable latency.

## Proposal AGENT3-002: Expand `output_name_template` Variables with `{date}` and `{preset}`

- **Status:** PROPOSED
- **Target Contract / File:** `vietsub/v4/contracts/series.py` (`_TEMPLATE_FIELDS`, `SeriesProfileV4.render_output_filename`)
- **Proposed Change:** Expand `_TEMPLATE_FIELDS` from `{"series", "ep", "title"}` to `{"series", "ep", "title", "date", "preset"}`.
- **Backward Compatibility:** Strictly backward-compatible; existing templates using `{series}`, `{ep}`, `{title}` remain 100% valid.
- **Affected Agents:** `agent3-ui` (Batch Render Drawer template pills), `agent5-integrator` (contract update).
- **Temporary Workaround Used Now:** Batch Render Queue formats all 5 variables `{series}`, `{ep}`, `{title}`, `{date}`, `{preset}` client-side with full Windows sanitization before passing the resolved `output_path` to `POST /api/v4/projects/<id>/visual/render`, while `SeriesProfileV4.output_name_template` defaults to `{series}_Tap{ep}_{title}.mp4` so server validation passes cleanly.
- **Rationale:** Creators frequently include render date (`{date}`) or style preset slug (`{preset}`) in batch export filenames.

## Proposal AGENT3-003: Persist `auto_shorten_enabled` on `AudioConfig`

- **Status:** PROPOSED
- **Target Contract / File:** `vietsub/v4/contracts/project.py` (`AudioConfig`) & `static/v4/contracts.{d.ts,js}`
- **Proposed Change:** Add optional boolean field `auto_shorten_enabled: bool = True` to `AudioConfig`.
- **Backward Compatibility:** Optional with default `True`; existing `project.vss.json` and `series_profile.json` remain valid.
- **Affected Agents:** `agent2-audio` (TTS pipeline consumer), `agent3-ui` (Audio v2 switch in `voice-cast-panel.js`).
- **Temporary Workaround Used Now:** Managed in `VoiceCastPanel.autoShortenEnabled` UI state alongside `audio_config.max_tts_speed`.
- **Rationale:** Allows persisting the user's "Auto-Rút gọn câu dài" toggle inside `project.vss.json` and `series_profile.json` across sessions.

## Proposal AGENT3-004: Optional CORS Headers on Standalone Mock Server for `demo.html`

- **Status:** PROPOSED
- **Target Contract / File:** `vietsub/v4/mocks/server.py`
- **Proposed Change:** Add an opt-in `--cors` CLI flag (default off, loopback origins only) on `vietsub.v4.mocks.server` so developers can open `static/v4/ui/demo.html` over `file://` or `http://127.0.0.1:8080` directly against the mock server without a reverse proxy.
- **Backward Compatibility:** Opt-in CLI flag; does not affect production `app.py` (which serves UI and API same-origin).
- **Affected Agents:** `agent3-ui`, `agent5-integrator`.
- **Temporary Workaround Used Now:** `V4ApiClient` supports automatic offline sandbox fallback when cross-origin browser fetch is blocked, and live Node verification confirms 100% HTTP/SSE parity directly against `vietsub.v4.mocks.server`.
- **Rationale:** Streamlines standalone frontend development in browsers.
