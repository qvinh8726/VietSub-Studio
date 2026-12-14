<p align="center">
  <img src="avatar.jpg" width="132" alt="Biểu tượng VietSub Studio">
</p>

<h1 align="center">VietSub Studio</h1>

<p align="center">
  <strong>Từ video gốc đến phụ đề Việt, lồng tiếng, bản dựng và hàng đợi xuất bản đa nền tảng.</strong><br>
  <strong>3-in-1 Creator Workbench</strong> mã nguồn mở cho Windows: <strong>VietSub · Auto Edit · Publish Hub</strong>.
</p>

<p align="center">
  <a href="https://github.com/qvinh8726/VietSub-Studio/actions/workflows/tests.yml"><img alt="Trạng thái CI trên nhánh main" src="https://img.shields.io/github/actions/workflow/status/qvinh8726/VietSub-Studio/tests.yml?branch=main&amp;label=CI"></a>
  <a href="https://github.com/qvinh8726/VietSub-Studio/releases/latest"><img alt="Phiên bản v4.1.2" src="https://img.shields.io/badge/version-v4.1.2-4c8bf5"></a>
  <a href="https://github.com/qvinh8726/VietSub-Studio/releases/latest"><img alt="Bản phát hành mới nhất trên GitHub" src="https://img.shields.io/github/v/release/qvinh8726/VietSub-Studio?display_name=tag&amp;label=latest%20release"></a>
  <img alt="Nền tảng Windows 10 và 11 x64" src="https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-0078D4">
  <a href=".github/workflows/tests.yml"><img alt="Python 3.12+" src="https://img.shields.io/badge/Python-3.12%2B-3776ab"></a>
  <a href="LICENSE"><img alt="Giấy phép MIT" src="https://img.shields.io/badge/license-MIT-2ea44f"></a>
  <a href="https://github.com/qvinh8726/VietSub-Studio/stargazers"><img alt="Số sao trên GitHub" src="https://img.shields.io/github/stars/qvinh8726/VietSub-Studio?style=flat"></a>
</p>

<p align="center">
  <a href="https://github.com/qvinh8726/VietSub-Studio/releases/latest"><strong>Tải bản phát hành</strong></a> ·
  <a href="https://viet-sub-studio.vercel.app">Trang giới thiệu</a> ·
  <a href="docs/guides/asr-faster-whisper.md">Hướng dẫn ASR</a> ·
  <a href="docs/guides/official-tts-setup.md">Thiết lập TTS chính thức</a> ·
  <a href="docs/guides/troubleshooting-v3.md">Khắc phục sự cố</a>
</p>

> **VietSub Studio v4.1.0** tích hợp trọn bộ **100% Sakuga VFX v2** (`finktheartist/sakuga-vfx`, MIT — đủ **31/31 controls**, **38 chữ Katakana SFX**, công tắc **43-frame WebP vẽ tay**) với chủ đề **Dark Studio** không cắt hiệu ứng, cùng 4 module tương tác mới (**Command Palette `Ctrl+K`**, **Wind-Smear Swipe Deck**, **AI Quick Command Bar + Pull-to-Refresh**, **Sakuga Motion Lab**), bảo toàn 100% hiệu ứng cũ v3.3 & 115 legacy DOM IDs và công tắc bật/tắt tức thì. Kế thừa trọn vẹn nền tảng **Studio v4.0/v4.0.1**: **Multi-Zone OCR + Dynamic Adaptive Blur (`maskedmerge`, không chớp)**, **Ngắt dòng ngữ nghĩa tiếng Việt & CapCut ASS Keyword Highlight**, **Speaker Diarization & Multi-Voice Casting**, **AI Vocal Separation + Hybrid Gating**, **Multi-Lane TTS + Auto-Shorten + Mastering `-14 LUFS`**, **Mini Waveform Timeline 60fps**, **Series Profile & Continuity Memory (10 tập)**, **Batch Render Checkpoint**, **Pre-Publish QC Guard**, **FFmpeg 7/8/9+** và **MCP Autopilot Server (46 công cụ)**. Xem chi tiết tại [CHANGELOG.md](CHANGELOG.md) và [docs/V4_ARCHITECTURE.md](docs/V4_ARCHITECTURE.md).

VietSub Studio gom trọn chuỗi công cụ tải video, bóc phụ đề (OCR hoặc ASR), dịch thuật kèm Từ điển, biên tập FFmpeg/TTS và xếp hàng xuất bản vào một ứng dụng desktop cục bộ trên Windows. Video, phụ đề và thành phẩm được lưu tại máy; dịch thuật, TTS trực tuyến và xuất bản chỉ gửi dữ liệu khi bạn chủ động chọn dùng.

---

## Mục lục

- [Điểm mới nổi bật của v4.1.0 & v4.0](#whats-new-v4)
- [Kiến trúc hệ thống & Ba workspace](#architecture)
- [Tài liệu & Hướng dẫn chi tiết](#docs-index)
- [So sánh phương thức cài đặt](#install-methods)
- [Yêu cầu hệ thống](#requirements)
- [Khởi động nhanh](#quick-start)
- [Dữ liệu cục bộ, Bảo mật & Cập nhật](#data-security)
- [Phát triển, Kiểm thử & Đóng gói](#development)
- [Đóng góp, Giấy phép & Ghi nhận](#credits)

---

<a id="whats-new-v4"></a>
<a id="whats-new-v3"></a>
## Điểm mới nổi bật của v4.1.0 & v4.0

| Nhóm nâng cấp | Chi tiết chính |
|---|---|
| **Sakuga VFX v2 Anime-Reactive UI (v4.1)** | Tích hợp nguyên bản **31/31 controls Sakuga VFX v2** (19 mới ở v2 + 12 classic, **38 chữ Katakana SFX**, công tắc **43-frame WebP vẽ tay**) trong `static/v4/vendor/sakuga/` theo chủ đề **Dark Studio** không cắt hiệu ứng (`overflow` audit, 0 lỗi CSP `style-src 'self'`), kèm 4 module mới: **Command Palette (`Ctrl+K`)**, **Wind-Smear Swipe Deck** (duyệt Style Preset & Lỗi QC), **AI Quick Command Bar (`Beam-Launch` + `Pull-to-Refresh`)** và **Sakuga Motion Lab**. Có công tắc tổng bật/tắt tức thì (tôn trọng `prefers-reduced-motion`) và bảo toàn 100% hiệu ứng cũ v3.3 + 115 legacy DOM IDs. |
| **Studio v4.0 · Visual Engine (v4.0)** | **Multi-Zone OCR & BBox Tracker** hỗ trợ nhiều vùng phụ đề/chú thích; **Dynamic Adaptive Blur (`maskedmerge` + `-filter_complex_script`)** với hysteresis `350ms`, fade `100ms`, feather `10px` và tự chọn GPU (`h264_nvenc` / `h264_qsv` / `h264_amf` / `libx264`); **Ngắt dòng ngữ nghĩa tiếng Việt**, tô sáng 1–2 từ khóa đắt giá/câu, **CapCut ASS Engine** (pop-in, safe zone 16:9 & 9:16, chống đè đa nhân vật) và 5 Style Preset dựng sẵn có Import/Export JSON. |
| **Studio v4.0 · Multi-Voice Audio & `-14 LUFS` (v4.0)** | **Speaker Diarization & Auto Voice Casting** (ONNX WeSpeaker/CAM++ hoặc DSP fallback theo F0), **AI Vocal Separation & Hybrid Gating** (Chunked Overlap-Add ONNX UVR MDX-NET / Mel-Band RoFormer, giữ 100% âm thanh gốc ở khoảng lặng `> 500ms`), **Multi-Voice TTS** (`edge_tts`, `local_voice_clone` F5-TTS/CosyVoice, `http_api`) kèm **Auto-Shorten** và **Multi-Lane Sidechain Ducking + EBU R128 2-pass `-14.0 LUFS`**. |
| **Studio v4.0 · Interactive UI & Series Continuity (v4.0)** | Nút chuyển **✨ Studio v4.0** ngay trên thanh Tab Auto Edit gồm **Mini Waveform Timeline 60fps Canvas** (kéo mép snap `50ms`, proxy preview `< 0.5s`, AI rút gọn 1-click), **Voice Cast Panel**, **Interactive Multi-Zone Overlay**, **Series Profile Manager** (`series_profile.json` + **Continuity Memory** tự nhớ nhân vật, bảng xưng hô `A → B` và 10 tập gần nhất), **Batch Render Queue** (template `{series}`, `{ep}`, `{title}`, `{date}`, `{preset}`) và **Pre-Publish QC Panel**. |
| **Pre-Publish QC Guard & MCP Autopilot (v4.0)** | **QC Guard** chấm điểm 0–100 trên 6 nhóm luật (sót chữ Hán/CJK, tốc độ TTS, loudness `-14 LUFS` & True Peak, CPS/tràn dòng, từ điển, đồng bộ âm-hình) + **AI Auto-Fix** nhiều vòng; **Batch Render Orchestrator** lưu checkpoint atomic 6 giai đoạn khôi phục sau crash; mở rộng MCP Server cục bộ lên **46 công cụ** (22 v3 + 24 `v4_*`) và **9 tài nguyên** (`vietsub://*` + `vietsub://v4/*`). |
| **Multi-Project Tabs & Hợp nhất TTS Pitch (v3.3)** | Bổ sung **thanh Tab nhiều Project kiểu trình duyệt** ngay đầu Auto Edit (hiển thị tên project, chấm trạng thái trực tiếp `Đang chạy`/`Hoàn tất`/`Lỗi`/`Sẵn sàng`, dấu chưa lưu, nút `×`, nút `+` mở project mới và nút **Đóng tab đã xong**), tự động poll nền cho tab không active đang chạy và bảo toàn trạng thái riêng từng tab khi chuyển đổi; **bố cục 3 cột tối ưu** đặt **Video nguồn** và **Kết quả Auto Edit** song song trên cùng hàng với **Trình sửa SRT** ngay dưới; **hợp nhất Cao độ & Tốc độ TTS** về một cụm điều khiển đồng bộ hai chiều duy nhất (không còn lệch hoặc cộng dồn pitch). |
| **Chất lượng xuất bản & Phụ đề kiểu CapCut (v3.2)** | Bổ sung font **Anton** đầy đủ dấu tiếng Việt làm mặc định (`capcut`), chip chuyển chữ `Gốc`/`TT`/`tt`/`Tt`, tùy chỉnh **Màu chữ**, **Màu viền**, độ dày **Viền chữ**, **Kiểu viền / nền** (`Viền chữ nổi` / `Hộp nền mờ`), nút **Kiểu mặc định** & **Áp dụng cho tất cả phụ đề chính**; triệt tiêu lỗi đè sub 1 frame sau làm tròn centisecond; làm mềm biên dải `boxblur` bằng smoothstep alpha 1-frame. |
| **TTS giữ formant, chống cắt đuôi & AI rà SRT (v3.2)** | Pitch mặc định trung tính `0` và ưu tiên FFmpeg `rubberband` (`formant=preserved`) tránh méo giọng/Chipmunk; ưu tiên đọc hết câu thoại qua mượn khoảng lặng + tăng tốc `atempo` (`1.85×`) + giãn nhịp giới hạn, không cắt cụt câu cuối; tự lọc thán từ/tiếng cười thuần túy để giữ âm thanh gốc; thêm **Chuẩn hóa & rà SRT**, **AI rà xưng hô & thoại** (UI + API + CLI `tools/review_srt.py`, mặc định dry-run) và **Local MCP Bridge** cho Auto Edit/Crop/SRT. |
| **Đại trùng tu UI/UX & Sakuga VFX v3.1 (100% offline)** | Mở rộng Activity Rail (`92px` gọn / `200px` mở rộng) kèm sliding spring pill đồng bộ `0` lệch trên mọi tab & sub-tab (`VietSub`, `Auto Edit`, `Đăng`, `Thiết lập`), tooltip `?` nổi theo viewport không cắt mép, ngăn Thiết lập `680px` gọn mắt (4 badge `Crop OCR`, lưới 2×2 đăng nhập nền tảng, 3 thẻ `VFX Intensity` + nút **Thử hiệu ứng**), bộ **Sakuga VFX / Aura Clash / Rubber Hose** đầy đủ (0% CPU khi idle) và **43+ icon SVG động** không inline style. |
| **Provider Registry & Hiệu năng dịch/OCR** | Chuẩn hóa đăng ký backend OCR, ASR, Dịch thuật và TTS tại `vietsub/core/providers.py`. Dịch API chạy song song có điều tiết tốc độ (`RateLimit`/`RequestGate`, tự backoff khi HTTP 429/503 và tiếp tục từ `.parts` khi lỗi). Luồng OCR thường trú tự động OCR trước video kế tiếp trong hàng đợi khi job hiện tại đang dịch. |
| **Hàng đợi SQLite WAL + SSE** | Hàng đợi VietSub, hàng đợi Publish Hub và lịch sử Auto Edit lưu bền trong `jobs.sqlite3` (tự động nhập một lần từ `workflow_queue.json` / `upload_queue.json` và giữ bản sao lưu `*.migrated`). Giao diện cập nhật tức thì qua Server-Sent Events (`/api/events`), hiển thị tiến độ thực + ETA, phân trang 50 job/trang, tìm kiếm không dấu tiếng Việt và lọc theo trạng thái/nguồn. |
| **Nhận dạng giọng nói ASR (`faster-whisper`)** | Bóc băng trực tiếp từ track âm thanh video sang SRT cục bộ bằng `faster-whisper` (CTranslate2) trong Python runtime tách biệt. Hỗ trợ bật `subtitle_source = "asr"` cho hàng đợi VietSub hoặc chạy action `asr` độc lập trong Auto Edit; hỗ trợ CPU và GPU CUDA (tự fallback CPU `int8` khi `device = "auto"` thiếu thư viện CUDA). |
| **TTS chính thức ElevenLabs & Azure AI Speech** | Tích hợp trực tiếp API chính thức của **ElevenLabs** (`eleven_flash_v2_5`, `eleven_turbo_v2_5`, `eleven_multilingual_v2`, `eleven_v3`) và **Azure AI Speech** (dùng chung giọng neural `vi-VN-HoaiMyNeural` / `vi-VN-NamMinhNeural`), mã hóa API key bằng Windows DPAPI. Pipeline chia lô 200 câu hỗ trợ SRT dài tới **20.000 câu / 12 giờ / 2.000.000 ký tự / 8 MiB**. |
| **Trình sửa SRT ảo hóa & Công cụ phụ đề** | Chỉ render các dòng quanh viewport (với 2.500 câu: mở file từ 528 ms xuống **85 ms**, lọc tìm kiếm từ 351 ms xuống **6 ms**). Tích hợp menu **Công cụ**: kiểm tra dễ đọc (CPS, độ dài dòng, chồng mốc), giãn câu đọc nhanh, dời mốc hàng loạt (± ms), xuất WebVTT và SRT song ngữ. |
| **Đa ngôn ngữ giao diện i18n (`vi`/`en`)** | Toàn bộ chuỗi giao diện nằm trong `static/locales/vi.js` và `static/locales/en.js`; đổi ngôn ngữ sạch tại **Thiết lập → Chung** mà không làm gián đoạn job đang chạy. |
| **Tương thích FFmpeg 8 & 9 + Tăng tốc render** | Chuyển ghép audio TTS sang `-filter_complex` inline (tương thích FFmpeg 9 đã bỏ `-filter_complex_script`) và dùng `-aac_coder fast` (tránh lỗi treo AAC trên FFmpeg 9.1). Làm mờ nền reframe 9:16 trên bản thu nhỏ (nhanh 2,1–2,8×), bỏ giới hạn 1 luồng filter khi render (nhanh 1,4–1,9×), dò NVENC chuẩn ở khung `256×256` và hiển thị rõ `GPU NVENC` / `CPU x264`. |
| **Bảo mật, Chẩn đoán & API cục bộ** | Token API desktop cấp qua cầu nối native `pywebview` (không nhúng trong HTML), cổng DevTools ngẫu nhiên (gỡ `--remote-allow-origins=*`), gỡ `'unsafe-inline'` khỏi CSP, công tắc tự kiểm tra cập nhật, xuất/nhập Từ điển JSON, xuất gói chẩn đoán đã che bí mật và tài liệu OpenAPI 3.1 (`GET /api/openapi.json`). |

---

<a id="architecture"></a>
## Kiến trúc hệ thống & Ba workspace

Chuyển qua lại giữa 3 workspace ở thanh bên trái trên cùng một dự án mà không tải lại trang hay mất trạng thái preview, crop và hàng đợi.

```mermaid
flowchart LR
    SRC["Link video / nội dung chia sẻ / MP4, MKV"] --> VS["VietSub\nTải → OCR (VideOCR) hoặc ASR (faster-whisper)\n→ Dịch song song + Từ điển"]
    VS --> AE["Auto Edit\nTrình sửa SRT ảo hóa → Che chữ → Phụ đề ASS\n→ TTS (CapCut / Edge / ElevenLabs / Azure) → Render"]
    VS --> PH["Publish Hub\nAssisted Upload / YouTube API v3\n→ Metadata AI → Lịch cục bộ"]
    AE --> PH
    VS -.-> CORE["Tầng lõi v3.0.0\nProvider Registry · jobs.sqlite3 (WAL)\nSSE /api/events · DPAPI · OpenAPI"]
    AE -.-> CORE
    PH -.-> CORE
```

### Tóm tắt 3 workspace

| Workspace | Nhiệm vụ chính | Đầu ra |
|---|---|---|
| **VietSub** | Nhập link (Douyin, Kuaishou, Xiaohongshu, Bilibili, TikTok, YouTube) hoặc MP4/MKV cục bộ; bóc phụ đề bằng **VideOCR** hoặc **ASR `faster-whisper`**; dịch song song kèm Từ điển (Glossary) qua Gemini Notebook/API; hỗ trợ Hồ sơ Kênh & Auto Pipeline | Video, `.raw.srt`, `.vi.srt`, thumbnail, metadata & manifest dự án |
| **Auto Edit** | Trình sửa SRT ảo hóa đồng bộ 2 chiều + Live Preview + bộ công cụ hậu kỳ; bóc băng ASR độc lập; che chữ (`boxblur`/`delogo`/thanh màu); phụ đề động ASS (`static`, `karaoke_highlight`, `word_pop`); AI gợi ý Hook, banner, logo PNG; reframe 9:16; lồng tiếng TTS (CapCut, Edge, ElevenLabs, Azure) + ducking; xuất MP4 hoặc CapCut Draft ZIP thử nghiệm | Video MP4 đã dựng (NVENC / x264), track WAV/MP3, SRT từ ASR, WebVTT/song ngữ |
| **Publish Hub** | Quản lý profile độc lập cho 6 nền tảng (TikTok, YouTube Video/Shorts + YouTube Data API v3, Facebook Page/Meta Business Suite, Douyin, Bilibili, Xiaohongshu); chế độ **Bán tự động (`Assisted Upload`)** mặc định; `selectors.json` hỗ trợ ghi đè nóng; lên lịch cục bộ theo `Asia/Saigon` | Trạng thái đăng riêng từng tài khoản, log/trace chẩn đoán cục bộ |

### Bản đồ kiến trúc mã nguồn v3.0.0

| Lớp / Thư mục | Vai trò |
|---|---|
| `vietsub/core/` | Logic thuần không phụ thuộc Flask: `providers.py`, `jobstore.py` (SQLite WAL), `ratelimit.py`, `resources.py`, `fsio.py` (ghi atomic), `plugins.py` (manifest & cổng quyền SDK), `mcp.py` (giao thức JSON-RPC MCP), `srt_utils.py`, `subtitle_ops.py`, `transcript.py`, `queue_filter.py`, `ui_language.py`, `cache.py`, `context.py`, `manifest.py`, `storage.py`, `redaction.py` |
| `vietsub/services/` | Điều phối nghiệp vụ: `asr/` (`faster-whisper`), `tts/` (ElevenLabs, Azure AI Speech), `ocr/` (VideOCR + worker thường trú), `translate/` (API song song, Gemini Notebook), `workflow/` (hàng đợi, SSE, tiến độ/ETA, Auto Pipeline), `mcp_http.py` (Streamable HTTP loopback), `diagnostics.py`, `providers.py` |
| `vietsub/api/` | Flask Blueprint theo miền (`routes_vietsub.py`, `routes_settings.py`, `routes_system.py`, `routes_audio.py`), kiểm tra thân JSON khai báo (`schema.py`) và tự sinh OpenAPI 3.1 (`openapi.py`) |
| `vietsub/plugins/` | **Plugin SDK (API v1):** cầu nối nạp/gỡ plugin bên thứ ba vào `ProviderRegistry` (`host.py`, mô hình *trust-on-install*, xem [PLUGIN_SDK.md](docs/PLUGIN_SDK.md)) |
| `vietsub/mcp/` | **MCP Server cục bộ:** giao diện `stdio` và loopback HTTP (`__main__.py`, `tools.py`, `backend.py`, xem [MCP_SERVER.md](docs/MCP_SERVER.md)) để AI agent truy vấn hàng đợi và điều phối workflow |
| `vietsub/desktop/` | Tích hợp Windows & phát hành: `platform_win.py` (DPAPI), `secrets.py` (`SecretStore`), `updater.py` (xác thực Ed25519 fail-closed, kênh Stable & Beta) |
| `vietsub/v4/` | **Nền tảng Studio v4.0:** `contracts/` (`project.vss.json`, `series_profile.json`, `style_preset.json`, `migration.py`), `interfaces/`, `visual/` (OCR tracker, dynamic `maskedmerge` blur, Vietnamese line-breaker, CapCut ASS), `audio/` (diarization, vocal separation, hybrid gating, multi-voice TTS, `-14 LUFS` mixer, waveform), `qc_mcp/` (storage, QC guard, auto-fixer, continuity memory, batch checkpoints, 24 MCP `v4_*` tools), `runtime.py`, `api.py` (`/api/v4/*` & SSE), `pipeline_hooks.py` |
| `vietsub/editor/`, `vietsub/sources/`, `vietsub/uploader/` | Engine render/TTS/runtime Auto Edit, bộ tải video đa nền tảng & vòng đời trình duyệt, quản lý profile/adapter/queue Publish Hub |
| `templates/`, `static/` | Giao diện desktop Neutral Studio Dark (vanilla JS/CSS, font cục bộ, i18n `static/locales/vi.js` & `en.js`, `api-token.js`) |
| `app.py`, `automate.py` | Điểm khởi chạy desktop (`pywebview`) / `--browser` / `--server` và CLI một video |

---

<a id="docs-index"></a>
## Tài liệu & Hướng dẫn chi tiết

### Hướng dẫn người dùng v3.0.0

- **[Nhận dạng giọng nói ASR (`faster-whisper`)](docs/guides/asr-faster-whisper.md)** — Cài runtime CPU & GPU CUDA, bật `subtitle_source = "asr"`, chạy action `asr` trong Auto Edit và chọn model Whisper theo cấu hình máy.
- **[Thiết lập TTS chính thức (ElevenLabs & Azure AI Speech)](docs/guides/official-tts-setup.md)** — Lấy và lưu API key (DPAPI), cấu hình `voice_id`/model ElevenLabs và region/giọng `vi-VN` Azure, cơ chế xử lý SRT dài tới 20.000 câu theo lô.
- **[Khắc phục sự cố v3.0.0](docs/guides/troubleshooting-v3.md)** — Cách ly dữ liệu với `VIETSUB_STUDIO_CONFIG_DIR`, chuyển đổi hàng đợi sang SQLite `jobs.sqlite3`, lỗi FFmpeg 8/9 & NVENC, lỗi CUDA/ASR và rate-limit dịch thuật.

### Tài liệu chuyên sâu & Kỹ thuật

- **[Hướng dẫn Auto Edit & TTS](docs/AUTO_EDIT_GUIDE.md)** — Che chữ, phụ đề động ASS, tách nhạc nền, cao độ/tốc độ giọng đọc và CapCut Draft thử nghiệm.
- **[Hướng dẫn Publish Hub đa nền tảng](docs/PUBLISH_HUB_GUIDE.md)** — Ma trận hỗ trợ Public/Private/Draft cho 6 nền tảng, Assisted Upload và lịch đăng cục bộ.
- **[Plugin SDK (API v1)](docs/PLUGIN_SDK.md)** — Viết phần mở rộng provider (`translation`, `ocr`, `asr`, `tts`, `source`, `publish`), cấu trúc `vietsub-plugin.json`, cổng quyền và ranh giới tin cậy *trust-on-install*.
- **[MCP Server cục bộ](docs/MCP_SERVER.md)** — Kết nối AI agent qua `stdio` hoặc loopback Streamable HTTP với token riêng để kiểm tra trạng thái, hàng đợi và điều phối workflow.
- **[Kiến trúc Studio v4.0 & Frozen Contracts](docs/V4_ARCHITECTURE.md)** · **[Luồng MCP Autopilot v4](docs/MCP_AUTOPILOT_WORKFLOW.md)** — Đặc tả schema `project.vss.json` / `series_profile.json` / `style_preset.json`, toàn bộ endpoint `/api/v4/*` và kịch bản sản xuất tự động nhiều tập qua AI agent.
- **[Đặc tả OpenAPI cục bộ](docs/openapi.json)** — Danh sách toàn bộ endpoint cục bộ (126 đường dẫn, gồm `VietSub`, `Auto Edit`, `Publish Hub` và `Studio v4`), đồng bộ tự động qua CI.
- **[Lịch sử thay đổi (Changelog)](CHANGELOG.md)** · **[Chính sách bảo mật](SECURITY.md)** · **[Hướng dẫn đóng góp](CONTRIBUTING.md)** · **[Quy trình phát hành](RELEASING.md)** · **[Cấu hình mẫu](app_config.example.json)**.

---

<a id="install-methods"></a>
## So sánh phương thức cài đặt

| Tiêu chí | Portable (ZIP one-file) | Windows Installer (`onedir`) | Chạy từ mã nguồn (Dev) |
|---|---|---|---|
| **Đối tượng phù hợp** | Người dùng phổ thông muốn tải về giải nén và chạy ngay, dễ mang theo giữa các thư mục | Người dùng cài cố định trên máy Windows muốn khởi động nhanh và quản lý gọn | Lập trình viên, người đóng góp, hoặc người muốn tự tùy biến/chạy CLI & test |
| **Cách triển khai** | Giải nén `VietSub-Studio-Portable-v<version>.zip` vào thư mục có quyền ghi và mở `VietSub Studio.exe` | Cài từ `VietSub-Studio-Setup-v<version>.exe` (Inno Setup 6.3+, layout `onedir`, tắt UPX), cài nhanh bằng `winget install qvinh8726.VietSubStudio`, hoặc tự build bằng `build_installer.bat` | Clone repo, tạo `.venv` với Python 3.12+, cài `requirements.txt` và chạy `python app.py` |
| **Tốc độ mở app** | Cần giải nén tạm one-file ở mỗi lần khởi động | Khởi động nhanh hơn vì thư viện đã nằm sẵn trong thư mục cài | Khởi động trực tiếp qua Python `.venv` |
| **Cần cài Python sẵn?** | Không cần cho nhân ứng dụng (chỉ cần Python ngoài nếu bật `faster-whisper`, `edge-tts`, `audio-separator`) | Không cần cho nhân ứng dụng (cần Python ngoài cho runtime AI tùy chọn) | Bắt buộc **Python 3.12+ x64** (có thể dùng chung cho runtime tùy chọn) |
| **Cập nhật 1-click Ed25519** | Có (tự xác minh SHA-256 + chữ ký Ed25519 `.sig` fail-closed; hỗ trợ kênh Stable & Beta) | Đi kèm SHA-256; cập nhật bằng bộ cài `.exe` mới từ GitHub Releases hoặc `winget upgrade qvinh8726.VietSubStudio` | `git pull` + cập nhật gói theo `requirements.txt` |
| **Nơi lưu cấu hình & `jobs.sqlite3`** | `%APPDATA%\VietSub Studio` (đổi được bằng `VIETSUB_STUDIO_CONFIG_DIR`) | `%APPDATA%\VietSub Studio` (đổi được bằng `VIETSUB_STUDIO_CONFIG_DIR`) | Thư mục mã nguồn mặc định (đổi được bằng `VIETSUB_STUDIO_CONFIG_DIR`) |

> **Lưu ý:** Cả bản Portable và bản cài đặt đều đóng gói nhân ứng dụng, giao diện và `yt-dlp`; các công cụ hệ thống (`FFmpeg/FFprobe`, `VideOCR`, trình duyệt) và runtime AI nặng (`faster-whisper`, `edge-tts`, `audio-separator`, model) không được nhúng sẵn để giữ gói cài gọn nhẹ.

---

<a id="requirements"></a>
## Yêu cầu hệ thống

| Thành phần | Mức độ | Vai trò & Ghi chú |
|---|---|---|
| **Windows 10 / 11 (x64)** | Bắt buộc | Nền tảng hỗ trợ chính thức (cửa sổ desktop WebView2, mã hóa khóa Windows DPAPI) |
| **Microsoft Edge WebView2 Runtime** | Bắt buộc (Desktop) | Hiển thị cửa sổ desktop native; tải từ [Microsoft WebView2](https://developer.microsoft.com/microsoft-edge/webview2/) nếu máy chưa có |
| **FFmpeg & FFprobe (bản 8.x hoặc 9.x) trong `PATH`** | Bắt buộc cho Auto Edit / ASR / TTS | Xử lý video, render ASS/libx264/NVENC, tách audio ASR, ghép TTS; ứng dụng chỉ đọc từ `PATH` hệ thống |
| **Python 3.12+ (x64)** | Bắt buộc cho Dev / Runtime tùy chọn | Chạy từ mã nguồn (CI chạy 3.12) và làm interpreter ngoài cho `faster-whisper`, `edge-tts`, `audio-separator` |
| **VideOCR CLI** | Khi dùng OCR phụ đề cứng | Tự dò ở các nơi cài thông dụng hoặc chọn thủ công tại **Thiết lập → Chung → Thư mục VideOCR** |
| **Google Chrome / Microsoft Edge / Chromium** | Khi dùng Notebook, nguồn cần browser hoặc Publish Hub | Chạy trong profile riêng biệt của ứng dụng trên cổng DevTools ngẫu nhiên |
| **Deno 2.3+ hoặc Node.js 22+** | Khi tải YouTube / chạy test frontend | Xử lý JavaScript challenge cho YouTube (`yt-dlp`); CI chạy test frontend trên Node.js 24 |
| **GPU NVIDIA (CUDA) hoặc AMD/Intel (DirectML)** | Tùy chọn | Tăng tốc tách giọng AI (`UVR MDX-NET` / `Mel-Band RoFormer`), diarization ONNX, ASR (`faster-whisper`) và mã hóa video (`h264_nvenc` / `h264_qsv` / `h264_amf`); luôn có chế độ dự phòng CPU thuần |

### Gói tùy chọn tăng tốc AI Studio v4.0 trên Windows (giữ sạch `requirements.txt`)

Nhân ứng dụng chỉ cần đúng 6 gói gọn nhẹ trong `requirements.txt` và luôn hoạt động ổn định bằng FFmpeg + DSP thuần Python. Nếu muốn tăng tốc GPU cho tách vocal ONNX, nhận diện người nói neural hoặc nhân bản giọng nói cục bộ, cài thêm các gói tùy chọn vào môi trường Python của bạn:

```powershell
# 1. ONNX Runtime tăng tốc GPU (chọn 1 trong 3):
python -m pip install onnxruntime-gpu numpy         # GPU NVIDIA (CUDA)
python -m pip install onnxruntime-directml numpy    # GPU AMD / Intel / NVIDIA (DirectML trên Windows)
python -m pip install onnxruntime numpy             # Chỉ dùng CPU

# 2. Tùy chọn TTS & tách giọng mở rộng:
python -m pip install edge-tts                      # Giọng đọc neural Edge TTS (vi-VN)
# python -m pip install demucs                      # Tuỳ chọn tách nhạc nền Demucs
# python -m pip install f5-tts                      # Tuỳ chọn Zero-Shot Voice Cloning cục bộ
```

---

<a id="quick-start"></a>
## Khởi động nhanh

### 1. Cài bằng Windows Installer (.exe) hoặc Winget

- **Cài nhanh qua Winget** (Windows 10/11):
  ```powershell
  winget install qvinh8726.VietSubStudio
  ```
- **Hoặc tải thủ công:** tải `VietSub-Studio-Setup-v<version>.exe` cùng `.exe.sha256.txt` từ [GitHub Releases](https://github.com/qvinh8726/VietSub-Studio/releases/latest), đối chiếu mã băm `Get-FileHash -Algorithm SHA256` rồi chạy trình cài đặt (hỗ trợ cài theo người dùng hoặc toàn máy, tự dọn `_internal` khi nâng cấp đè).

### 2. Chạy từ bản Portable (.zip)

1. Tải `VietSub-Studio-Portable-v<version>.zip`, file checksum `.zip.sha256.txt` và file chữ ký `.zip.sig` từ [GitHub Releases](https://github.com/qvinh8726/VietSub-Studio/releases/latest).
2. Kiểm tra mã băm SHA-256 trước khi giải nén:
   ```powershell
   Get-FileHash -Algorithm SHA256 -LiteralPath ".\VietSub-Studio-Portable-v<version>.zip"
   ```
3. Giải nén ra thư mục có quyền ghi (tránh chạy trực tiếp trong cửa sổ ZIP) và mở `VietSub Studio\VietSub Studio.exe`.
4. Mở **Thiết lập** (3 tab: **Chung · Dịch thuật & Từ điển · Hồ sơ kênh**):
   - Chọn **Ngôn ngữ giao diện** (`Tiếng Việt` / `English`) và **Thư mục lưu project** (ưu tiên SSD ngoài OneDrive).
   - Kiểm tra **FFmpeg/FFprobe**, **Thư mục VideOCR** (hoặc thiết lập **ASR `faster-whisper`** theo [hướng dẫn ASR](docs/guides/asr-faster-whisper.md)).
   - Cấu hình nguồn dịch (**Gemini Notebook**, **DeepSeek API**, **OpenRouter** hoặc API OpenAI-compatible).
   - (Tùy chọn) Cấu hình **ElevenLabs** hoặc **Azure AI Speech** theo [hướng dẫn TTS chính thức](docs/guides/official-tts-setup.md).

### 3. Chạy từ mã nguồn (Developer)

```powershell
git clone https://github.com/qvinh8726/VietSub-Studio.git
cd VietSub-Studio
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip check
python app.py
```

Các chế độ khởi chạy khác:

```powershell
# Mở bằng trình duyệt mặc định trên cổng loopback ngẫu nhiên
python app.py --browser

# Chạy máy chủ cục bộ cố định tại http://127.0.0.1:5000
python app.py --server

# Chạy CLI cho một video dùng cấu hình đã lưu (--lang ch|en|ja|ko|vi)
python automate.py --url "https://www.douyin.com/video/<id>" --lang ch --name "Ten du an"
```

---

<a id="data-security"></a>
## Dữ liệu cục bộ, Bảo mật & Cập nhật

- **Cách ly môi trường linh hoạt:** Đặt biến môi trường `VIETSUB_STUDIO_CONFIG_DIR` để tách riêng cấu hình, `jobs.sqlite3`, log và profile trình duyệt (khi đặt biến này, bản EXE không tự ghi đè shortcut ngoài Desktop); đặt `VIETSUB_STUDIO_DOWNLOAD_DIR` để đổi thư mục tạm tải video.
- **Bảo vệ bí mật cục bộ:** API key dịch thuật, API key ElevenLabs/Azure AI Speech, Cookie header và OAuth2 token YouTube được mã hóa bằng **Windows DPAPI** gắn với tài khoản Windows hiện tại. Nhật ký, phản hồi lỗi và gói chẩn đoán đều đi qua bộ lọc ẩn bí mật (`vietsub/core/redaction.py`).
- **Khoá bề mặt điều khiển cục bộ:** API chỉ lắng nghe trên `127.0.0.1`, yêu cầu token phiên `X-VietSub-Token` (truyền qua cầu nối native `pywebview` ở cửa sổ desktop), kiểm tra `Host`/`Origin`/Fetch-Metadata và áp dụng CSP không `'unsafe-inline'`.
- **Cập nhật 1-click fail-closed & Kênh Beta:** Trình cập nhật 1-click (áp dụng cho bản Portable `.zip`) kiểm tra URL repo chính thức, giữ HTTPS sau redirect, đối chiếu SHA-256 của ZIP, kích thước/digest GitHub, chữ ký **Ed25519** (`.zip.sig`, khóa công khai nhúng `47fad5684b02ccba`) và `SHA256.txt` của EXE bên trong trước khi thay thế; bản Installer `.exe` đi kèm SHA-256 và cập nhật qua bộ cài mới hoặc Winget. Trong **Thiết lập → Chung → Cập nhật ứng dụng**, bạn có thể tắt tự kiểm tra khi mở app (`check_updates_on_start`) hoặc bật kênh **Beta (pre-release)** (`update_include_prereleases`, trong khi kênh Stable luôn từ chối bản `draft` và `prerelease`).

Chi tiết mô hình đe dọa và quy trình báo lỗ hổng xem tại [SECURITY.md](SECURITY.md).

---

<a id="development"></a>
## Phát triển, Kiểm thử & Đóng gói

### Chạy bộ kiểm thử & kiểm tra tĩnh

```powershell
# Kiểm tra cú pháp & chạy unit test Python + coverage tầng core/services (>= 85%)
python -m pip install -r requirements-test.txt -r requirements-dev.txt
python -m py_compile app.py automate.py tools/make_release.py
python -m compileall -q vietsub
python -m coverage run -m unittest discover -s tests -v
python -m coverage report

# Kiểm tra frontend (Node.js 24)
node --check static/api-token.js
node --check static/i18n.js
node --check static/app.js
node --check static/workbench.js
node --check static/editor.js
node --check static/uploader.js
node --check static/sakuga-vfx.js
node --test tests/*.js tests/frontend/*.test.mjs

# Kiểm tra tĩnh theo cổng CI (Ruff/Bandit baseline, Pyright strict, độ phức tạp, pip-audit)
python tools/lint_baseline.py
python -m pyright
python tools/complexity_gate.py
python -m pip_audit -r requirements-build.txt
```

### Đóng gói tại máy

```powershell
python -m pip install -r requirements-build.txt

# Đóng gói bản Portable (onefile) + subset font + tạo ZIP & SHA256 trong release/
.\build_portable.bat

# Đóng gói thư mục (onedir) từ cùng file VietSub Studio.spec (không nén UPX)
.\build_app.bat

# Đóng gói Windows Setup Installer (.exe, cần Inno Setup 6.3+) + sinh Winget manifests trong release_winget/
.\build_installer.bat
```

Các script dùng chung công thức [VietSub Studio.spec](VietSub%20Studio.spec) (chọn layout bằng `VIETSUB_BUILD_LAYOUT=onefile|onedir`, tắt UPX), [tools/subset_fonts.py](tools/subset_fonts.py), [tools/make_release.py](tools/make_release.py), [tools/build_installer.py](tools/build_installer.py) và [tools/generate_winget_manifest.py](tools/generate_winget_manifest.py) (mẫu Winget tại `packaging/winget/templates/`). Xem quy trình ký ngoại tuyến và phát hành tại [RELEASING.md](RELEASING.md).

---

<a id="credits"></a>
## Đóng góp, Giấy phép & Ghi nhận

Mã nguồn VietSub Studio phát hành theo [MIT License](LICENSE). Đọc [CONTRIBUTING.md](CONTRIBUTING.md) trước khi mở Pull Request.

| Thành phần | Ghi nhận |
|---|---|
| Hiệu ứng giao diện **Sakuga VFX v2 (31 controls)** | [finktheartist/sakuga-vfx](https://github.com/finktheartist/sakuga-vfx) (Justin Finkelman) · [Giấy phép MIT](THIRD_PARTY_NOTICES.md) & [static/sakuga-LICENSE.txt](static/sakuga-LICENSE.txt) |
| Tham chiếu giao thức CapCut TTS | [K07VN/capcut-tts-api](https://github.com/K07VN/capcut-tts-api/tree/7ab87fbd12cbafa60bea4a48903eddf42a939b07) · [Thông báo third-party](static/editor-THIRD-PARTY.txt) |
| Tham chiếu Publish Hub | [dreammis/social-auto-upload](https://github.com/dreammis/social-auto-upload/tree/3847fff01f5434a8a32829833163cd6723cabc59) · [Thông báo third-party](static/uploader-THIRD-PARTY.txt) |
| Font cục bộ | Be Vietnam Pro ([OFL](static/fonts/be-vietnam-pro-OFL.txt)), Noto Sans SC ([OFL](static/fonts/noto-sans-sc-OFL.txt)), JetBrains Mono ([OFL](static/fonts/jetbrains-mono-OFL.txt)) |
| Công cụ & thư viện nền tảng | [Flask](https://flask.palletsprojects.com/), [pywebview](https://pywebview.flowrl.com/), [Playwright](https://playwright.dev/python/), [yt-dlp](https://github.com/yt-dlp/yt-dlp), [Requests](https://requests.readthedocs.io/), [FFmpeg](https://ffmpeg.org/), [faster-whisper](https://github.com/SYSTRAN/faster-whisper), VideOCR |
