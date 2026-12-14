# Changelog

Mọi thay đổi đáng chú ý của **VietSub Studio** được ghi nhận tại đây.

Định dạng tuân thủ [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) và đánh số phiên bản theo [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [4.1.2] - 2026-12-14

### Fixed

- **Sửa triệt để 6 lỗi bố cục, tỉ lệ & hiển thị trên giao diện Studio v4 (giữ nguyên 100% Sakuga VFX v2 và 0 byte chỉnh sửa vendor `static/v4/vendor/sakuga/`):**
  - **Thu gọn đầu trang & cố định Header Studio v4 trên 1 hàng (`height: 48px`, `44px` trên màn hình gọn):** Gộp nút `← Về Auto Edit v3` cùng hàng với thanh Tab Studio v4, loại bỏ lặp tên project ở 2 thanh liên tiếp, căn thẳng tâm trục ngang cho toàn bộ `v4.1 STUDIO`, `Agent Status`, `Hồ sơ Series`, `Thao tác ▾`, `Lưu Project`, `Giữ để Render v4`; ẩn các nút demo thừa (`Simulate full charge ►`, `Calm | Turbo | Overdrive ►`) trong workspace chính (vẫn giữ nguyên trong `Sakuga Lab`).
  - **Sửa trạng thái mặc định `<sakuga-agent-status>` & huy hiệu Tab:** Bỏ qua sự kiện metadata (`v4.project.*`, `v4.series.*`, `v4.style.*`, `v4.connected`, `v4.heartbeat`) để `Agent Status` mặc định ở `idle` (`Sẵn sàng`) thay vì kẹt `Thinking...`, và tab mới hiển thị đúng `Chờ` thay vì `Đang chạy 0%`; chỉ bật `thinking`/`tool`/`streaming` khi thực sự có job chạy.
  - **Đưa Sakuga VFX v2 về chuẩn Desktop Pro-App qua lớp theme & Shadow DOM adopted stylesheet (`sakuga-v2-theme.css`, `sakuga-v2-csp-patch.js`):** Giảm độ chói viền trắng dày sang viền tối hài hòa `#3b4358` (`1.5px`) bật sáng `#7c6cff`/`#a78bfa` khi hover/focus, thu gọn chiều cao chuẩn về `30–34px`, đồng bộ đầy đủ 4 nhãn tab Inspector không bị cắt chữ.
  - **Căn thẳng hàng mọi nút `?` (`<sakuga-tooltip>`):** Đưa về `20x20px`, `inline-flex`, `margin: 0` nằm thẳng tâm cạnh `Safe Zone` và tiêu đề `Overdrive Dial`.
  - **Cân lại tỷ lệ khung chính (`Preview` + `Mini Waveform Timeline` + `Inspector`):** Khung Preview co giãn thông minh theo tỉ lệ khung hình hiển thị trọn vẹn 100% hộp `Safe Zone` và `Blur Dynamic: blur_main`; ghim cố định `Mini Waveform Timeline` (`128–136px`) ngay bên dưới Preview không bị cắt đáy ở cả `1920x1080` và `1366x768`; Inspector cố định độ rộng `402–416px` cuộn dọc độc lập mượt mà.
  - **Thu gọn card `Overdrive Dial` (`<= 120px`) & đồng bộ số liệu thật:** Chuyển sang bố cục ngang gọn đẹp với mặt đồng hồ `118px` hiển thị chính xác tốc độ TTS (`1.00x · Calm` → `2.00x · MAX`) thay vì lệch `0.0 · Calm`.
  - **Sửa triệt để `<sakuga-select>` & giữ `idle_raf_callbacks = 0`:** Khóa trạng thái đóng mặc định, nâng `z-index` + tự động đảo hướng `drop-up` khi chạm đáy `#editor-footer` kèm `max-height: 220px` và phím `Escape`/click ngoài để đóng; bổ sung auto-sleep cho `<sakuga-progress>`, `<sakuga-toast>` và chuyển canvas `WaveformTimeline` sang cơ chế vẽ on-demand.
- **Kiểm chứng hình học tự động bằng Playwright (`tests/v4/test_sakuga_vfx_playwright.py`):** Bổ sung bài kiểm tra bounding-box ở cả `1920x1080` và `1366x768`, xác nhận `idle_raf_callbacks = 0`, 115 legacy DOM IDs, strict CSP và 0 lỗi console/page.

## [4.1.1] - 2026-12-14

### Added

- **Tự cập nhật 1-click ngay trong app cho bản cài đặt Windows Setup (`.exe` — Inno Setup) song song bản Portable (`.zip`):**
  - Bổ sung `detect_install_mode()` trong `vietsub/desktop/updater.py` nhận diện chính xác chế độ `"source"`, `"portable"`, `"installer"` (qua tệp dấu `.vietsub-installer` hoặc `unins000.exe`) và `"onedir"`.
  - Hỗ trợ kiểm tra, tải về và xác thực fail-closed **HTTPS GitHub chính chủ + SHA-256 + GitHub API digest/size + chữ ký Ed25519 (`.exe.sig`)** bằng `RELEASE_PUBLIC_KEYS` nhúng cứng trước khi chạy bộ cài cập nhật.
  - Bổ sung luồng khởi chạy helper tách tiến trình (`PYINSTALLER_RESET_ENVIRONMENT=1`, không `shell=True`) đợi tiến trình hiện tại thoát sạch, chạy `Setup.exe` với bộ cờ Inno Setup chuẩn (`/SP- /SILENT /SUPPRESSMSGBOXES /CLOSEAPPLICATIONS /RESTARTAPPLICATIONS /NORESTART`), tự mở lại app phiên bản mới và tự dọn tệp tạm cài đặt.
  - Nâng cấp công thức Inno Setup (`packaging/installer/VietSubStudio.iss`) với `CloseApplications=force`, `CloseApplicationsFilter=*.exe,*.dll,*.pyd`, `RestartApplications=yes`, `UsePreviousPrivileges=yes` và tệp dấu `.vietsub-installer`.
  - Cập nhật giao diện banner cập nhật và từ điển song ngữ `vi`/`en` cho cả bản Portable lẫn bản cài đặt Windows Setup.
- **Tự động hóa 100% khâu ký Ed25519 và phát hành GitHub Release trên CI (`.github/workflows/release.yml`, `tools/sign_release.py`):**
  - Mở rộng `tools/sign_release.py` tự động nhận diện, ký và xác minh đồng thời cả `VietSub-Studio-Portable-v{ver}.zip` (`.zip.sig`) lẫn `VietSub-Studio-Setup-v{ver}.exe` (`.exe.sig`) với hỗ trợ passphrase qua biến môi trường (`--passphrase-env`) hoặc `stdin` (`--passphrase-stdin`), giữ nguyên chế độ `getpass` khi chạy local và cấm truyền mật khẩu qua tham số CLI.
  - Thêm job `publish-release` (quyền tối thiểu `contents: write` cô lập riêng job xuất bản, chỉ chạy khi push tag `v*`) tự ký bằng `RELEASE_SIGNING_KEY` + `RELEASE_SIGNING_PASSPHRASE` trong `${{ runner.temp }}`, xác minh lại chữ ký + checksum (`--require-checksum`), xóa vĩnh viễn khóa tạm trong bước `if: always()`, trích xuất ghi chú từ `CHANGELOG.md` và tự tạo/cập nhật GitHub Release kèm trọn bộ 6 tệp đã ký.

### Changed

- **Cập nhật tài liệu phát hành & trang giới thiệu (`RELEASING.md`, `README.md`, `HUONG_DAN_SU_DUNG.txt`, `docs/openapi.json`, `landing-page/`):** Bổ sung song song 2 quy trình phát hành (CI tự động qua GitHub Secrets và ký offline dự phòng) và đồng bộ phiên bản dự án lên `4.1.1`.

## [4.1.0] - 2026-12-14

### Added

- **Tích hợp trọn bộ 100% Sakuga VFX v2 (`finktheartist/sakuga-vfx`, MIT License — đủ 31/31 controls, 38 chữ Katakana SFX & sprite 43-frame WebP):**
  - Vendor nguyên bản toàn bộ 31 tệp JS (`core.js` + 30 Web Components phủ đủ 31 control: 19 mới ở v2 + 12 classic) vào `static/v4/vendor/sakuga/` (không cắt xén smoke puffs, impact bursts, 3D Yutapon debris cubes, Kutsuna lightning, Itano contrails, splashes, slashes, 43-frame WebP sprite hay 38 Katakana SFX), đăng ký đầy đủ allowlist trong `vietsub/api/routes_system.py` và bổ sung `THIRD_PARTY_NOTICES.md`.
  - Cầu nối tương thích CSP nghiêm ngặt `style-src 'self'` không `'unsafe-inline'` (`sakuga-v2-preload.js`, `sakuga-v2-csp-patch.js`, `sakuga-v2-theme.css`) sử dụng Constructable `CSSStyleSheet` (`adoptedStyleSheets`) và `Range.createContextualFragment`, tách riêng lớp canvas `canvas.sakuga-v2-fx` hoàn toàn độc lập với `canvas.sakuga-fx` của v3.3.
  - Bảng màu **Dark Studio** (`--sk-*`), kiểm toán `overflow: visible` trên toàn bộ container cha chống cắt vòng nổ/Katakana, cùng công tắc tổng **Hiệu ứng Sakuga VFX v2** 43-frame trong Thiết lập (mặc định BẬT FULL, lưu `localStorage`, đồng bộ 2 chiều với công tắc v3 và tôn trọng `prefers-reduced-motion`).
  - Nâng cấp toàn diện giao diện **Studio v4.1** và các khu vực tĩnh v3.3 (bảo toàn 100% hiệu ứng cũ `VietSubVFX`/`motion.css`/`animated-icons.js` và đủ **115/115 legacy DOM IDs**): `<sakuga-agent-status>` nối live SSE `/api/v4/events`, `<sakuga-dropzone>` thả MP4/MKV/Voice Clone/Style Preset `.json`/Glossary `.csv`/Batch Queue, `<sakuga-select>` Katana Select, `<sakuga-toggle>` 43-frame, `<sakuga-dial>` Overdrive Tachometer (`1.0× → 2.0× MAX`), `<sakuga-sortable>` sắp xếp hàng đợi Batch, `<sakuga-hold-button>` nạp năng lượng Render Video v4 & Render tất cả Tab, `<sakuga-progress>`, `<sakuga-star-rating>` chấm sao QC (≥ 90 nổ 5 sao Z-slash + cross-nova), `<sakuga-segmented>`, `<sakuga-tabs>`, `<sakuga-dialog>`, `<sakuga-copy>`, `<sakuga-toast>`, `<sakuga-popover>`, `<sakuga-tooltip>`, `<sakuga-slider>`, `<sakuga-stepper>`, `<sakuga-input>`, `<sakuga-checkbox>`.
- **4 Module UI tương tác mới trong Studio v4.1 (`static/v4/ui/sakuga-v2-enhancer.js`, `sakuga-motion-lab.js`, `v4-studio-shell.js`, `qc-panel.js`):**
  - **Command Palette (`Ctrl+K` — `<sakuga-command>`):** Bảng lệnh Cut-In anime mở nhanh bằng `Ctrl+K` hoặc nút trên thanh tiêu đề gọi mọi tác vụ Studio v4.
  - **Wind-Smear Swipe Deck (`<sakuga-swipe-deck>` với Kutsuna Bolt & 3D Yutapon Cubes):** Quẹt trái/phải duyệt nhanh 5 Style Preset phụ đề (áp dụng tức thì) và duyệt nhanh từng lỗi Pre-Publish QC.
  - **AI Quick Command Bar (`<sakuga-composer>` Beam-Launch) & `Liquid Pull-to-Refresh` (`<sakuga-pull-refresh>`):** Nhập lệnh AI nhanh bắn tia kích hoạt `AI Agent Status` và kéo-nhả làm mới Hồ sơ Series / Model AI ONNX cục bộ.
  - **Tab Sakuga Motion Lab (Tab Inspector thứ 4 trong Studio v4.1):** Phủ trọn phần còn lại của 31/31 control (`<sakuga-notification-stack>`, `<sakuga-otp>`, `<sakuga-radio>`, `<sakuga-accordion>`, `<sakuga-card>`, `<sakuga-button>` primary & secondary...) kèm bảng thử trực tiếp **38 chữ Katakana SFX** và chuyển 3 chủ đề màu (`Dark Studio` / `Classic Paper` / `Manga Ink`).
- **Kiểm thử tự động Sakuga VFX v2 & Playwright Chromium E2E (`tests/v4/ui/sakuga-v2-audit.test.mjs`, `tests/v4/test_sakuga_vfx_playwright.py`):** Kiểm toán nguyên bản 31/31 tệp vendor, 38 Katakana SFX, 43-frame sprite, kiểm tra cú pháp JS, CSP 0 lỗi, console 0 lỗi, bảo toàn 115 legacy DOM IDs và kiểm toán `overflow` trên trình duyệt Chromium thật.

### Changed

- **Cập nhật Website giới thiệu `landing-page/` (`vietsubstudio.cv`) lên `v4.1.0`:** Cập nhật Hero, phiên bản `v4.1.0`, liên kết tải `releases/tag/v4.1.0` & `releases/latest`, bổ sung thẻ trưng bày đầy đủ hệ sinh thái Studio v4.0/v4.1 + Sakuga VFX v2 (31 controls, 4 module mới) và lịch sử phiên bản `v4.1.0`, `v4.0.1`, `v4.0.0`.
- **Đồng bộ phiên bản & đặc tả OpenAPI 3.1 (`app.py`, `packaging/installer/VietSubStudio.iss`, `docs/openapi.json`, `README.md`, `HUONG_DAN_SU_DUNG.txt`):** Nâng đồng bộ toàn dự án lên `4.1.0`.

## [4.0.1] - 2026-12-13

### Fixed

- **Tương thích FFmpeg 9.1 (và giữ tương thích ngược FFmpeg 6/7/8) trong toàn bộ pipeline Studio v4 (`vietsub/v4/ffmpeg_compat.py`, `mixer.py`, `vocal_separation.py`, `mask_engine.py`):**
  - Bổ sung bộ dò tương thích `filter_complex_file_flag()` cache theo `(binary, mtime_ns)`: tự động dùng `-/filter_complex` trên FFmpeg 7/8/9+ (khắc phục lỗi `Unrecognized option 'filter_complex_script'` do FFmpeg 9 đã gỡ bỏ tùy chọn này) và tự fallback sang `-filter_complex_script` trên FFmpeg ≤6.
  - Bổ sung `-aac_coder fast` cho nhánh đóng gói audio AAC trong `FfmpegVisualFilterBuilder` nhằm tránh lỗi treo vô hạn trên FFmpeg 9.1 khi mã hóa đoạn gần im lặng trước thoại (FFmpeg issue #25580).
- **Chuẩn hóa đường dẫn ngắn Windows 8.3 trong kiểm tra an toàn đường dẫn (`vietsub/v4/visual/paths.py`):** Chuyển `validate_safe_path()` sang `Path(...).resolve(strict=False)` sau khi `refuse_links()` đã chặn symlink/junction, loại bỏ lệch giữa tên ngắn 8.3 (`RUNNER~1`, `ADMINI~1`) và tên đầy đủ trên Windows.
- **Đồng bộ môi trường kiểm tra kiểu tĩnh (`requirements-dev.txt`, `pyproject.toml`):** Bổ sung `-r requirements.txt` vào `requirements-dev.txt` để cổng `pyright` strict có đầy đủ dependency runtime (`flask`) khi kiểm tra các module Flask Blueprint v4, đồng thời đăng ký `vietsub/v4/ffmpeg_compat.py` vào phạm vi kiểm tra strict.

## [4.0.0] - 2026-12-13

### Added

- **Nền móng Kiến trúc v4.0 & Frozen Contracts (`vietsub/v4/contracts/`, `vietsub/v4/interfaces/`, `static/v4/contracts.{d.ts,js}`, `docs/V4_ARCHITECTURE.md`):**
  - Chuẩn hóa nguồn dữ liệu đơn nhất `project.vss.json` (`ProjectV4`), hồ sơ chuỗi phim `series_profile.json` (`SeriesProfileV4`, tích hợp `continuity_memory` tối đa 10 tập gần nhất) và preset phụ đề chia sẻ `style_preset.json` (`StylePresetFileV4`) hoàn toàn bằng stdlib `dataclasses` (không thêm dependency bắt buộc vào `requirements.txt`).
  - Bổ sung bộ chuyển đổi tương thích ngược read-only `migrate_v3_to_v4()` và `migrate_v3_project_dir()`, cùng bộ REST API `/api/v4/*` (35+ endpoints), luồng SSE `/api/v4/events` và tài liệu OpenAPI 3.1 cập nhật lên 126 đường dẫn.
- **Động cơ Hình ảnh v4.0 (`vietsub/v4/visual/`):**
  - **Multi-Zone OCR & BBox Tracker (`ocr_tracker.py`):** Hỗ trợ nhiều vùng OCR theo độ ưu tiên, trích xuất `ocr_bboxes` từng cue và phân giải 3 chế độ che (`dynamic_ocr`, `time_gated`, `static`).
  - **Dynamic Adaptive Blur không chớp (`mask_engine.py`, `renderer.py`):** Sinh video mặt nạ alpha xám (hysteresis `350ms`, fade mềm `100ms`, feather `10px`), ghép bằng FFmpeg `maskedmerge` qua `-filter_complex_script` (vượt giới hạn dòng lệnh 32KB trên Windows) và tự chọn GPU (`h264_nvenc` → `h264_qsv` → `h264_amf` → `libx264`).
  - **Ngắt dòng Ngữ nghĩa Tiếng Việt, Tô sáng Từ khóa & CapCut ASS Engine (`line_breaker.py`, `keyword_highlighter.py`, `ass_engine.py`, `style_presets.py`):** Bảo vệ cụm danh từ/xưng hô tiếng Việt, tự tô sáng 1–2 từ khóa đắt giá/câu, hiệu ứng pop-in CapCut, vùng an toàn 16:9 & 9:16, chống đè đa nhân vật và 5 preset dựng sẵn có Import/Export JSON + kiểm tra font Windows.
- **Động cơ Âm thanh & Lồng tiếng Đa nhân vật v4.0 (`vietsub/v4/audio/`):**
  - **Speaker Diarization & Auto Voice Casting (`diarization.py`, `model_manager.py`):** Tự phân tách giọng nói nhiều nhân vật (hỗ trợ ONNX WeSpeaker/CAM++ và fallback DSP thuần stdlib theo cao độ F0), kế thừa vai diễn từ `SeriesProfileV4` và tự ghép giọng phù hợp.
  - **AI Vocal Separation & Hybrid Gating (`vocal_separation.py`):** Tách giọng/nhạc theo đoạn Overlap-Add (hỗ trợ ONNX UVR MDX-NET / Mel-Band RoFormer trên CUDA / DirectML / CPU + fallback FFmpeg/DSP), cache stem theo SHA-256 và giữ 100% âm thanh gốc ở khoảng lặng `> 500ms` với crossfade S-curve mượt.
  - **Multi-Voice TTS + Auto-Shorten + Mastering `-14 LUFS` (`tts_engine.py`, `mixer.py`, `waveform.py`):** Pluggable adapters (`edge_tts`, `local_voice_clone` F5-TTS/CosyVoice, `http_api`), mượn khoảng lặng `300ms` + rút gọn câu quá tốc độ theo lô LLM, xếp làn đa nhân vật (multi-lane), sidechain ducking, chuẩn hóa âm lượng EBU R128 2-pass `-14.0 LUFS` / `-1.0 dBTP`, proxy audition `< 0.5s` và trích xuất Mini Waveform peaks 2 track.
- **Không gian Giao diện Studio v4.0 (`static/v4/ui/`, `templates/index.html`, `app.py::DesktopApi`):**
  - Nút chuyển nhanh **✨ Studio v4.0** ngay trên thanh Project Tabs của Auto Edit (lazy-mount, bảo toàn 100% trải nghiệm Auto Edit v3 và 115 legacy DOM IDs) kèm 6 phân hệ tương tác: **Mini Waveform Timeline 60fps Canvas**, **Voice Cast Panel**, **Interactive Multi-Zone Overlay**, **Series Profile Manager + Glossary + Continuity Memory**, **Batch Render Queue** (template `{series}`, `{ep}`, `{title}`, `{date}`, `{preset}`) và **Pre-Publish QC Panel** (bấm lỗi nhảy thẳng tới mốc video).
  - Bổ sung hộp thoại native Windows trên `DesktopApi` (`choose_clone_ref_audio`, `choose_style_preset_file`, `save_style_preset_file`, `open_output_folder`).
- **Pre-Publish QC Guard, Continuity Memory, Batch Checkpoint & MCP Autopilot v4 (`vietsub/v4/qc_mcp/`, `vietsub/v4/pipeline_hooks.py`):**
  - **Pre-Publish QC Guard & Auto-Fixer (`qc_guard.py`, `qc_rules.py`, `auto_fixer.py`, `loudness.py`):** Chấm điểm 0–100 trên 6 nhóm luật (sót chữ Hán/dấu CJK, tốc độ TTS, chuẩn `-14 LUFS` / True Peak, CPS/tràn dòng, trùng glossary, lệch tiếng-hình) và tự sửa nhiều vòng.
  - **Continuity Memory & v3 Pipeline Hooks (`continuity.py`, `pipeline_hooks.py`):** Tự động gắn ngữ cảnh nhân vật/xưng hô/tóm tắt 10 tập gần nhất vào prompt dịch khi dự án liên kết `series_profile_id`, lưu `ocr_bboxes` vào `project.vss.json` và tự cập nhật trí nhớ sau khi hoàn tất tập.
  - **Batch Render Orchestrator & MCP Server v4 (`batch_orchestrator.py`, `tools_v4.py`, `docs/MCP_AUTOPILOT_WORKFLOW.md`):** Chạy hàng loạt 6 giai đoạn có checkpoint atomic khôi phục sau sự cố, đăng ký trọn bộ 24 tool `v4_*` (gồm 8 autopilot tool + 16 CRUD tool) và 4 tài nguyên `vietsub://v4/*` nâng tổng năng lực MCP Server cục bộ lên **46 công cụ / 9 tài nguyên**.

### Changed

- **Đồng bộ OpenAPI 3.1 (`vietsub/api/openapi.py`, `docs/openapi.json`):** Bổ sung nhóm tag `Studio v4` và cập nhật đặc tả lên **126 đường dẫn** ở phiên bản `4.0.0`.
- **Nâng cấp kiểm soát chất lượng tĩnh (`pyproject.toml`):** Đăng ký toàn bộ **52 module `vietsub/v4/**/*.py`** vào cổng kiểm tra `pyright` chế độ `strict` (0 lỗi, 0 cảnh báo).

## [3.3.0] - 2026-12-08

### Added

- **Thanh Tab nhiều Project kiểu trình duyệt trong Auto Edit (`templates/index.html`, `static/editor.js`, `static/workbench.js`, `static/style.css`):**
  - Bổ sung thanh `#editor-tabs-bar` phía trên Auto Edit hiển thị tên từng project đang mở, chấm trạng thái trực tiếp (`Đang chạy` / `Hoàn tất` / `Lỗi` / `Sẵn sàng`), dấu thay đổi chưa lưu, nút `×` đóng từng tab (có xác nhận an toàn nếu tab đang chạy hoặc còn thay đổi chưa lưu), nút `+` mở thêm project từ danh sách hoàn tất hoặc nhảy nhanh về VietSub, và nút **Đóng tab đã xong** giúp dọn nhanh các tab hoàn tất mà không ảnh hưởng tác vụ đang chạy ngầm.
  - Giữ trọn trạng thái riêng của từng tab khi chuyển đổi (video nguồn, mốc thời gian phát, SRT chưa lưu, cấu hình, tab Inspector đang mở và kết quả render) kèm polling nền tự cập nhật trạng thái cho các tab không active đang chạy.

### Changed

- **Hợp nhất điều khiển Cao độ & Tốc độ giọng đọc TTS về một nguồn duy nhất (Single Source of Truth):**
  - Loại bỏ ô trùng lặp `#editor-tts-pitch` khỏi tab **Âm thanh & TTS**; tách rõ 2 mục **Tốc độ video & Âm thanh nền** (tốc độ video + công tắc đồng bộ cao độ TTS theo tốc độ) và **Giọng đọc TTS** (thanh trượt + ô số **Tốc độ giọng đọc**, **Cao độ giọng đọc (-12 đến +12 bán âm)** duy nhất, 4 preset nhanh `Trầm (-2 st)` / `Chuẩn (0)` / `Thanh (+2 st)` / `Cao (+4 st)` và cụm nút **Nghe thử giọng** / **Nghe thử 3 giây** / **Tạo TTS từ phụ đề**).
  - Đồng bộ hai chiều `pitch_semitones` ↔ `tts_pitch` giữa frontend, `vietsub/editor/options.py` (tự hòa giải an toàn manifest/draft cũ lệch nhau, từ chối cặp xung đột mới) và `vietsub/editor/renderer.py` (chỉ áp dụng đổi cao độ đúng 1 lần trong đồ thị FFmpeg, không cộng dồn).
- **Tối ưu bố cục 3 cột Auto Edit cho quy trình làm nhiều video liên tiếp:**
  - Chuyển vùng trung tâm `.editor-preview-column` sang lưới CSS Grid thích ứng: hiển thị song song **Video nguồn** và **Kết quả Auto Edit** trên cùng hàng khi có kết quả (dễ đối chiếu trực tiếp, không phải cuộn dọc qua lại) với **Trình sửa phụ đề SRT** toàn chiều rộng ngay bên dưới; bật lưới 2 cột gọn cho cặp trường cấu hình trong Inspector từ `1180px` trở lên và bảo toàn 0 tràn ngang trên mọi kích thước màn hình (`vi`/`en`).

### Fixed

- **Khắc phục lỗi đảo tham số đo thời lượng video trong rà soát SRT (`vietsub/editor/api.py`, `tools/review_srt.py`):** Sửa lời gọi `renderer.probe_media(video_path, ffprobe)` giúp chức năng phát hiện đoạn thoại cuối bị thiếu (như `05:00–05:12`) hoạt động chính xác khi kiểm tra trên video thực tế.
- **Triệt tiêu đè phụ đề 1 frame ở nhóm cue song song (`vietsub/editor/subtitles.py`):** Nhóm các cue cùng `start_ms` trong `_resolve_cue_centiseconds` để mọi cue trong nhóm đều được kẹp `end_cs <= next_group_start_cs` sau bước làm tròn centisecond.
- **Chống cắt cụt âm cuối do làm tròn WSOLA (`vietsub/editor/tts_pipeline.py`):** Bổ sung đệm biên an toàn có giới hạn (tối đa `40ms`, không bao giờ vượt khoảng cách tới câu kế tiếp) cho các đoạn tăng tốc `atempo` không bị `atrim`.

## [3.2.0] - 2026-12-08

### Added

- **Bộ tùy chỉnh phụ đề kiểu CapCut & Font mặc định Anton (đầy đủ tiếng Việt NFC/NFD):**
  - Đóng gói cục bộ font **Anton** (`static/fonts/anton.ttf`, `static/fonts/anton-OFL.txt`, khai báo trong `static/fonts.css` và allowlist `vietsub/api/routes_system.py`, tự động cắt gọn `-49,5%` qua `tools/subset_fonts.py` mà vẫn giữ 100% ký tự & 8 dấu tổ hợp tiếng Việt) làm font mặc định mới cho phụ đề chính (preset `capcut`), đồng thời bảo toàn tương thích ngược với các dự án/manifest cũ.
  - Bổ sung bộ chuyển đổi kiểu chữ `case_mode` (`Gốc` / `TT` viết hoa toàn bộ / `tt` viết thường toàn bộ / `Tt` viết hoa đầu câu / `Tiêu đề`), chọn **Màu chữ** (`text_color` / alias `primary_color`), **Màu viền** riêng (`outline_color`), thanh kéo độ dày **Viền chữ** (`outline` / alias `outline_width`), **Kiểu viền / nền** (`border_style`: `auto`, `outline`, `box`), nút khôi phục nhanh **Kiểu mặc định** và nút **Áp dụng cho tất cả phụ đề chính**.
  - Đồng bộ schema/manifest, bộ render ASS/FFmpeg, live preview trực tiếp trên video và giao diện song ngữ `vi`/`en` trong Inspector phụ đề mà không làm tràn khung hay lệch sliding pill.
- **Chuẩn hóa SRT, lọc thán từ & AI rà soát ngữ cảnh (Dry-run / Preview):**
  - Thêm module lõi `vietsub/core/srt_review.py`, công cụ CLI `tools/review_srt.py`, API `POST /api/editor/projects/<job_id>/srt/review` (mặc định `save: false` — xem trước an toàn trước khi ghi đè) và 2 thao tác **Chuẩn hóa & rà SRT** / **AI rà xưng hô & thoại** ngay trong menu **Công cụ** của Trình sửa SRT.
  - Hỗ trợ đồng bộ viết hoa chữ cái đầu mỗi cue, rà sửa đại từ nhân xưng lệch giới tính/ngữ cảnh (`Anh` → `Cô`/`Chị`/`Em`), phát hiện câu quá dày/đứt ý/thán từ thuần túy và chẩn đoán/bổ sung đoạn thoại cuối bị thiếu (như đoạn `05:00–05:12`) bằng cấu hình API dịch sẵn có của ứng dụng.
- **Local MCP Bridge & công cụ MCP Auto Edit / Crop / SRT:**
  - Bổ sung `vietsub/services/mcp_bridge.py`, `vietsub/mcp/proxy.py` cùng các tool MCP cho Auto Edit, vùng che Crop và quản lý SRT trực tiếp qua cầu nối loopback cục bộ tích hợp sẵn trong ứng dụng.

### Changed

- **Làm mềm biên dải blur che phụ đề gốc (`vietsub/editor/filters.py`):** Chuyển chế độ che `boxblur` sang mặt nạ alpha cubic-smoothstep 1-frame (`alphamerge=eof_action=repeat:repeatlast=1`) trên các biên trong của vùng che, xóa đường ranh mờ ngang quá gắt trên nền sáng/mặt sàn trong khi vẫn che kín phụ đề gốc ở phần lõi và giữ phụ đề Việt nổi bật rõ nét.
- **Đồng bộ đặc tả OpenAPI 3.1 (`docs/openapi.json`):** Cập nhật lên 91 đường dẫn (bao gồm `/api/editor/projects/<job_id>/srt/review` và cầu nối MCP) cùng phiên bản `3.2.0`.

### Fixed

- **Giọng TTS tự nhiên & giữ formant khi chỉnh tốc độ/cao độ (`vietsub/editor/audio.py`, `tts.py`, `tts_pipeline.py`, `renderer.py`):** Đảm bảo pitch mặc định ở mức trung tính (`0`) cho thoại thường và không cộng dồn pitch dương khi thay đổi tốc độ (`atempo`) hoặc ghép audio; tự phát hiện và ưu tiên FFmpeg `rubberband` (`formant=preserved:pitchq=quality`) khi chỉnh cao độ khác `0` để tránh giọng méo/Chipmunk, bỏ qua pass pitch dư thừa khi hệ số bằng `1.0`.
- **Chống cắt cụt đuôi audio TTS & tự động bỏ qua tiếng cười/thán từ thuần túy (`vietsub/editor/alignment.py`, `tts.py`, `tts_pipeline.py`):** Loại bỏ cắt `atrim` cứng giữa câu khi lời đọc dài hơn cửa sổ cue; ưu tiên đọc trọn vẹn câu thoại bằng mượn khoảng lặng trước câu sau kết hợp tăng tốc `atempo` (tối đa `1.85×`) và giãn nhịp giới hạn (`max_shift_ms=350`), không bao giờ cắt cụt câu cuối cùng, và chỉ áp dụng fade-out siêu ngắn (`20ms`) khi thật sự cần tránh chồng âm trực tiếp với câu kế tiếp. Lọc bỏ các dòng chỉ có tiếng cười/thán từ thuần túy (`Haha`, `Hi hi`, `Hú`, `hahaha`, `Hừ`, `Oa`, `[cười]`...) trước khi đọc TTS để giữ âm thanh tự nhiên của bản gốc.
- **Triệt tiêu triệt để lỗi đè phụ đề 1 frame (`vietsub/editor/subtitles.py`):** Ép chặt bất đẳng thức `prev_end_cs <= next_start_cs` sau bước quy đổi/làm tròn centisecond cho mọi cặp cue kế tiếp (kể cả khi `end <= next_start` ở mức mili-giây hoặc rơi vào cùng khung `10ms`) trên cả 3 chế độ `static`, `karaoke_highlight` và `word_pop`, vẫn bảo toàn các cue song song trùng `start_ms`.

## [3.1.0] - 2026-12-08

### Added

- **Đại trùng tu giao diện desktop & bố cục phân cấp thị giác (UI/UX Overhaul v3.1):**
  - Mở rộng Activity Rail gọn lên `92px` (hỗ trợ mở rộng `200px` qua nút thu gọn/mở rộng) giúp nhãn `VietSub`, `Edit`, `Đăng` thoáng rõ, không chạm viền; bổ sung **sliding spring pill + Aura glow** đồng bộ trên toàn bộ 5 cụm tab (`#workspace-rail-pill`, `#source-tab-pill`, `#editor-inspector-pill`, `#uploader-inspector-pill`, `#settings-tab-pill`) kèm badge số lượng job đang chạy.
  - Tái cấu trúc cột `Nguồn` & bảng điều khiển theo lớp bề mặt rõ ràng (`base surface → elevated card → highlight border`), tối ưu responsive ở `1280×720`, `1440×900`, `1920×1080` và `2560×1440`; nâng cấp thanh điều khiển Preview (morphing nút Play/Pause, phản hồi xúc giác) và Dock `Nhật ký` đóng/mở mượt có gắn badge mức log (`INFO`/`WARN`/`ERROR`/`OK`).
  - Nâng cấp tab **Edit (Auto Edit)** với 4 tab Inspector lưới 2×2 đều chiều cao không cắt chữ ở `1280×720`, chiều rộng 100% đồng đều cho toàn bộ `<select>`/`<input>` trên màn hình rộng, và màn hình trống `Video nguồn` có icon động cùng nút CTA quay nhanh về `VietSub`.
  - Tối ưu toàn diện modal **Thiết lập (`680px`)**: thanh 3 tab dạng segmented sliding pill có icon động, khu vực **VFX Intensity** 3 thẻ trực quan (`Full Sakuga` / `Balanced` / `Minimal`) kèm nút **Thử hiệu ứng** và dải chip thử từng chiêu (`Slash`, `Bolt`, `Impact`, `Shatter`), rút gọn **Crop OCR mặc định** thành 4 badge chỉ số (`X`, `Y`, `W`, `H`) + nút đặt lại và khung `<details>` JSON đóng mặc định, đồng thời gom **Nguồn tải video & đăng nhập** (`Bilibili`, `Douyin`, `Kuaishou`, `Xiaohongshu`) thành lưới 2×2 có chấm trạng thái.
- **Hệ thống Sakuga VFX, Aura Clash, Rubber Hose & Animated SVG Icons (100% offline, CSP-safe):**
  - Port đầy đủ động cơ **Sakuga VFX** Canvas 2D (`static/sakuga-vfx.js`, `z-index: 9999`, tự dừng `requestAnimationFrame` khi idle cho 0% CPU, không dùng `setInterval`/`setTimeout`/CDN) gồm impact frames 2-frame B&W, tia sét phân nhánh Aura Clash, vệt chém cel-shaded, speedlines, shockwave đa lớp, burst 2 tông, manga lettering (`ドン!`, `カチン`, `ポン`, `シュッ`), splash/smoke và hex shatter.
  - Gắn hiệu ứng đúng ngữ cảnh hàng ngày (chuyển tab, bấm CTA chính, nạp preview, kéo-thả file, thêm/xoá job, lưu cấu hình, hoàn tất pipeline), lưu bền tùy chọn `vfx_intensity` (`full` / `balanced` / `minimal`) qua `/api/settings` và tôn trọng `prefers-reduced-motion`.
  - Dựng trọn bộ **43+ icon SVG động** theo cấu trúc đa thành phần PulsoIcon (`static/animated-icons.js` + `static/motion.css`), 0 thuộc tính `style="..."` nội tuyến, giữ nguyên toàn bộ 115 legacy DOM IDs và song ngữ `vi.js` / `en.js`.
- **Kiểm thử Playwright Transition Audit & Unit Tests mở rộng:** Bổ sung kiểm thử trình duyệt thật xác minh tooltip nổi không cắt mép, Sakuga Showcase trên modal, và kiểm toán chuyển trạng thái liên tục (thu gọn/mở rộng rail & dock, chuyển mọi tab/sub-tab, resize `1280×720 ↔ 1920×1080`) đảm bảo độ lệch mọi sliding pill `≤ 2px` và 0 lỗi console/CSP.

### Fixed

- **Sửa lỗi tooltip `?` bị cắt bởi `overflow` của panel:** Chuyển cơ chế hiển thị tooltip `.help-tip` trên toàn ứng dụng sang khung nổi `position: fixed` ở gốc viewport (`#floating-help-tip`), tự động lật lên/xuống và kẹp mép trong khung cửa sổ mà vẫn giữ nguyên `aria-describedby`.
- **Sửa triệt để lỗi lệch sliding pill khi bấm `Thu gọn` / mở rộng / resize:** Kết hợp đo tọa độ không bị biến dạng bởi CSS transform (`offsetLeft`/`offsetTop`/`offsetWidth`/`offsetHeight`) cùng `ResizeObserver` và sự kiện `transitionend` trên `.shell` để giữ mọi pill bám khít nút active trong suốt chuyển động co giãn.
- **Dọn cây tiến trình con ASR trên Windows venv khi hủy tác vụ (`vietsub/services/asr/base.py`):** Đảm bảo chấm dứt sạch toàn bộ cây tiến trình con (bao gồm launcher venv trỏ tới Python thật trên Windows) khi người dùng hủy ASR, tránh rò rỉ tiến trình nền hoặc treo `cancel`.
- **Ổn định kiểm thử tự động CI (`tools/system_qa.py`, `tests/test_tts_parallel.py`):** Chờ đúng `task.id` mới của `audio_preview` giữa các viewport trong `system_qa.py` và ổn định nhịp kiểm tra 5 worker đồng thời trên runner tải cao.

## [3.0.0] - 2026-12-08

### Added

- **Nhận dạng giọng nói cục bộ ASR (`faster-whisper`):** Tích hợp động cơ ASR cục bộ chạy `faster-whisper` (Whisper trên CTranslate2) trong Python runtime tùy chọn (`vietsub/services/asr/`, `vietsub/core/transcript.py`). Hỗ trợ chọn nguồn phụ đề `subtitle_source = "asr"` cho hàng đợi VietSub, chạy action `asr` độc lập trong Auto Edit (`POST /api/editor/jobs` xuất `<ten-video>.asr.<task-id>.srt`), lọc khoảng lặng VAD, chế độ chỉ dùng model trên máy, tự fallback sang CPU `int8` khi `device = "auto"` thiếu thư viện CUDA, cùng các endpoint `GET/POST /api/audio/settings` và `GET /api/asr/status`.
- **TTS chính thức ElevenLabs & Azure AI Speech + xử lý SRT dài theo lô:** Bổ sung `ElevenLabsProvider` (mặc định `eleven_flash_v2_5`, hỗ trợ `eleven_turbo_v2_5`, `eleven_multilingual_v2`, `eleven_v3`, nhập trực tiếp `voice_id` hoặc nạp giọng từ tài khoản, xuất WAV 24 kHz) và `AzureSpeechProvider` (Key + Region, dùng chung giọng neural `vi-VN-HoaiMyNeural` / `vi-VN-NamMinhNeural`, SSML an toàn, WAV 24 kHz mono PCM) trong `vietsub/services/tts/`, nối đầy đủ vào Ngăn Thiết lập và Auto Edit. Nâng cấp pipeline TTS sang xử lý theo lô 200 câu (`CHUNK_CUES = 200`) với sức chứa tới **20.000 câu / 12 giờ / 2.000.000 ký tự / 8 MiB**.
- **Provider Registry hợp nhất, dịch song song & OCR worker thường trú:** Thêm `vietsub/core/providers.py` và `vietsub/services/providers.py` thống nhất đăng ký backend OCR, ASR, Dịch thuật và TTS; thêm `vietsub/core/ratelimit.py` dịch song song nhiều đoạn SRT theo giới hạn từng nhà cung cấp (DeepSeek & OpenRouter 4 luồng, OpenRouter `:free` 2 luồng / 20 req/phút, API tùy chỉnh 2 luồng, máy chủ local 1 luồng) với backoff tự động trên HTTP 429/503; thêm luồng OCR thường trú (`vietsub/services/ocr/worker.py`, `ocr/ahead.py`) tự OCR trước video kế tiếp trong hàng đợi khi job hiện tại đang dịch.
- **Hàng đợi SQLite WAL, luồng sự kiện SSE, tiến độ/ETA, phân trang & lọc:** Thêm `JobStore` trên SQLite WAL (`vietsub/core/jobstore.py`) và `ResourceLocks` (`vietsub/core/resources.py`). Lưu bền hàng đợi VietSub, hàng đợi Publish Hub và lịch sử Auto Edit trong `jobs.sqlite3` (tự động nhập một lần `workflow_queue.json` và `upload_queue.json` rồi giữ bản sao lưu `*.migrated`). Bổ sung kênh Server-Sent Events `GET /api/events` (tự dự phòng polling và tự nối lại khi mất kết nối), thanh tiến độ thực kèm ETA, phân trang 50 job/trang (`GET /api/queue?offset=&limit=`), tìm kiếm không phân biệt dấu tiếng Việt và lọc theo trạng thái/nguồn (`vietsub/core/queue_filter.py`), cùng API lịch sử Auto Edit `GET /api/editor/history`.
- **Trình sửa SRT ảo hóa & Công cụ hậu kỳ phụ đề:** Ảo hóa danh sách câu trong trình sửa SRT (`static/editor.js`) chỉ render các dòng quanh viewport (đo trên 2.500 câu: mở file 528 ms → 85 ms, lọc tìm kiếm 351 ms → 6 ms, nút DOM 19.166 → 61). Thêm `vietsub/core/subtitle_ops.py` và menu **Công cụ** trong trình sửa SRT: kiểm tra câu khó đọc (CPS, độ dài dòng, chồng mốc), giãn câu đọc quá nhanh, dời toàn bộ mốc thời gian (± ms), tách/gộp câu (API), xuất WebVTT (`.vtt`) và SRT song ngữ (`.bilingual.srt`).
- **Đa ngôn ngữ giao diện i18n (`vi` / `en`):** Đưa toàn bộ chuỗi giao diện ra catalog `static/locales/vi.js` và `static/locales/en.js`, bổ sung bộ nạp `static/i18n.js` và tùy chọn `ui_language` (`vietsub/core/ui_language.py`) trong **Thiết lập → Chung** với chuyển đổi sạch không nhấp nháy ngôn ngữ cũ.
- **Xuất/nhập Từ điển, Gói chẩn đoán, Công tắc cập nhật, Kênh Beta & OpenAPI 3.1:** Thêm nút **Xuất ra file** và **Nhập từ file…** cho Từ điển (`POST /api/glossaries/export`, `POST /api/glossaries/import`, nhập toàn vẹn không ghi đè bộ hiện có); thêm nút **Xuất gói chẩn đoán** (`POST /api/diagnostics/export`, ZIP tối đa 5 gói đã che bí mật); thêm công tắc **Tự kiểm tra bản mới khi mở app** (`check_updates_on_start`), nút **Kiểm tra bản mới ngay** và tùy chọn **Kênh cập nhật Beta (pre-release)** (`update_include_prereleases`) kèm i18n đầy đủ; thêm đặc tả OpenAPI 3.1 tự sinh tại `GET /api/openapi.json` và `docs/openapi.json` (88 đường dẫn, 100 thao tác) kèm xác thực request body khai báo (`vietsub/api/schema.py`).
- **Đóng gói Windows Setup Installer, Winget & cắt gọn font lúc build:** Bổ sung bộ cài đặt Windows bằng Inno Setup 6 (`packaging/installer/VietSubStudio.iss`, `tools/build_installer.py`, `build_installer.bat`) hỗ trợ cài theo user (`/CURRENTUSER`) hoặc toàn máy (`/ALLUSERS`), bộ sinh manifest Winget 1.6.0 (`tools/generate_winget_manifest.py`, `packaging/winget/`), công cụ cắt gọn font lúc build (`tools/subset_fonts.py`, giảm dung lượng bộ font từ ~18,5 MB xuống ~6,2 MB mà vẫn giữ đủ tiếng Việt NFC/NFD, chữ Hán giản/phồn thể và Kana), cùng workflow `.github/workflows/release.yml` build song song Portable, Installer và Winget manifests.
- **Plugin SDK (API v1), MCP Server cục bộ & nâng cấp CLI `automate.py`:** Thêm Plugin SDK (`vietsub/core/plugins.py`, `vietsub/plugins/host.py`, `docs/PLUGIN_SDK.md`) nạp/gỡ provider bên thứ ba kèm manifest và kiểm soát quyền; thêm máy chủ MCP cục bộ (`vietsub/mcp/`, `vietsub/services/mcp_http.py`, `docs/MCP_SERVER.md`) hỗ trợ `stdio` và loopback HTTP; mở rộng `automate.py` cho hàng đợi SQLite v3, ASR/TTS, theo dõi tiến độ, quản lý plugin và MCP.
- **Tự dò & chọn thư mục VideOCR:** Tự động tìm `videocr-cli.exe` ở các vị trí cài đặt thông dụng và cho phép chọn thư mục thủ công trong **Thiết lập → Chung → Thư mục VideOCR** (`videocr_path`).
- **Bộ cổng kiểm thử, E2E & chất lượng tĩnh mới trong CI:** Thêm ngưỡng coverage tối thiểu 85% cho `vietsub/core` và `vietsub/services`, kiểm tra kiểu `pyright` chế độ strict cho các module mới, cổng độ phức tạp `tools/complexity_gate.py`, cổng lint baseline Ruff/Bandit (`tools/lint_baseline.py`), `pip-audit`, fixture hợp đồng HTTP/CDP ngoại tuyến (`tests/test_contracts.py`), kiểm thử Playwright DOM E2E cho Phase 3 (`tests/test_v3_e2e_dom_playwright.py`), job kiểm thử kho bí mật trên `ubuntu-latest`/`macos-latest`, job `ffmpeg-8` chạy song song FFmpeg 9, và bài kiểm smoke cửa sổ WebView2 (`tools/exe_window_smoke.py`).
- **Tài liệu & trang giới thiệu phát hành v3.0.0:** Nâng cấp `README.md` và `landing-page/` cho v3.0.0; bổ sung bộ hướng dẫn tại `docs/guides/asr-faster-whisper.md`, `docs/guides/official-tts-setup.md`, `docs/guides/troubleshooting-v3.md`, `docs/PLUGIN_SDK.md` và `docs/MCP_SERVER.md`.

### Changed

- **Tái cấu trúc kiến trúc phân tầng & rã khối `app.py`:** Tách hơn một nửa mã nguồn khỏi `app.py` (9.348 → ~4.760 dòng) sang `vietsub/core/` (`fsio`, `manifest`, `storage`, `redaction`, `srt_utils`, `context`, `cache`, `jobstore`, `providers`, `ratelimit`, `subtitle_ops`, `transcript`, `queue_filter`, `ui_language`, `plugins`, `mcp`), `vietsub/services/` (`asr`, `tts`, `ocr`, `translate`, `workflow`, `diagnostics`, `providers`, `mcp_http`), `vietsub/api/` (`routes_vietsub`, `routes_settings`, `routes_system`, `routes_audio`, `openapi`, `schema`), `vietsub/plugins/`, `vietsub/mcp/` và `vietsub/desktop/` (`platform_win`, `secrets`, `updater`). Truyền `AppContext` tường minh thay cho module `app`; tách toàn bộ 10 hàm hạng F của ứng dụng theo pha và chuyển `options.normalize` sang schema khai báo.
- **Hợp nhất ghi file nguyên tử & ngữ pháp SRT:** Gom 12 hàm ghi file atomic về một cài đặt duy nhất trong `vietsub/core/fsio.py`; hợp nhất các bộ đọc SRT của trình sửa SRT, TTS và bộ ghi phụ đề ASS về một ngữ pháp chung trong `vietsub/core/srt_utils.py`.
- **Tối ưu hiệu năng render video & hàng đợi:** Làm mờ nền reframe dọc 9:16 trên bản thu nhỏ 1/4 hoặc 1/2 (nhanh 2,1–2,8×, SSIM ≥ 0,992); gỡ cờ `-filter_complex_threads 1` ở bước render video (nhanh 1,4–1,9×, đầu ra khớp từng bit); cache dung lượng đĩa của job đã kết thúc trong 30 giây (`vietsub/core/cache.py`, giảm thời gian chụp 500 job từ ~487 ms xuống ~22 ms).
- **Hợp nhất đóng gói & tắt UPX:** Gộp về một file `VietSub Studio.spec` duy nhất (chọn `onefile` hoặc `onedir` qua `VIETSUB_BUILD_LAYOUT`) và tắt nén UPX (`USE_UPX = False`) để giảm cảnh báo nhầm của phần mềm diệt virus.
- **Chuẩn hóa giao diện & khả năng tiếp cận (WCAG AA):** Thống nhất thang cỡ chữ 12/13/14/16 px, làm rõ trạng thái disabled, gọn hóa hàng đợi trống và sidebar (PR #24); nâng tương phản WCAG AA trên mọi token màu (`--on-accent` tối 5,92:1, `--text-3` 4,59:1) và đặt nền tối cho cửa sổ native `pywebview` tránh chớp sáng khi mở; thay epoch, mã pha nội bộ và task ID 32 ký tự trong Publish Hub/Auto Edit bằng nhãn dễ đọc và nút **Sao chép mã**.
- **Dọn mã chết, cập nhật phụ thuộc & tài liệu đi kèm:** Gỡ bỏ toàn bộ mã sidecar Douzy và lớp tương thích v1.5.x không còn gọi (13 hàm, 308 dòng trong `app.py`; giữ phần chỉ đọc thư viện Douzy cũ); đánh dấu `usedforsecurity=False` cho MD5 giao thức CapCut; nâng `requests` → `2.34.2`, `playwright` → `1.65.3`, `yt-dlp` → `2026.11.23`, `pyinstaller` → `6.22.3`, `coverage` → `7.18.0`, `pyright` → `1.1.414`, và các GitHub Actions (`checkout`, `setup-python`, `setup-node`, `upload-artifact`) lên `v7`; khai báo `requires-python = ">=3.12"` trong `pyproject.toml`; viết lại `HUONG_DAN_SU_DUNG.txt` bằng tiếng Việt có dấu (UTF-8 kèm BOM), cập nhật `SECURITY.md` và bỏ liên kết chết trong `docs/AUTO_EDIT_GUIDE.md`.

### Fixed

- **Tương thích FFmpeg 9 (và giữ nguyên FFmpeg 8):** Thay `-filter_complex_script` (đã bị gỡ ở FFmpeg 9) trong bộ ghép TTS bằng `-filter_complex` inline và dùng `-aac_coder fast` cho render/xuất `.m4a` để tránh lỗi treo vô hạn trên FFmpeg 9.1 khi mã hóa track giọng nói (FFmpeg issue #25580).
- **Dò GPU NVENC & giữ chất lượng `-cq 23`:** Đổi khung dò `h264_nvenc` từ `128×128` lên `256×256` để không bị GPU NVIDIA đời mới từ chối và rơi nhầm về CPU; hiển thị rõ `GPU NVENC` hoặc `CPU x264` trên tiến độ Auto Edit; giữ `NVENC_CQ = 23` sau khi đo SSIM/PSNR/VMAF trên footage thật.
- **Cách ly shortcut Desktop khi đặt `VIETSUB_STUDIO_CONFIG_DIR`:** Bản EXE chạy thử/cô lập không còn tự tạo hoặc ghi đè shortcut `VietSub Studio.lnk` ngoài Desktop.
- **Khởi động trình duyệt tự động hóa khi cổng 9222 bị chiếm:** Chương trình khác đang dùng cổng DevTools cũ `9222` không còn cản VietSub Studio mở trình duyệt riêng trên cổng ngẫu nhiên.
- **Nhãn trạng thái cập nhật & độ ổn định lõi (bao gồm rà soát cổng phát hành PR #44–#48):** Không còn hiển thị sai là "mới nhất" khi không kiểm tra được bản mới (mất mạng hoặc tắt tự kiểm tra); sửa lỗi không nhả khóa nội bộ trong `JobStore` khi `BEGIN`/`COMMIT` SQLite lỗi; giữ khóa cache TTS plain cho mock adapter và đăng ký blueprint `audio` vào danh sách chủ sở hữu route; khắc phục lỗi chặn ASR/Azure, hoàn thiện bản dịch EN và đồng bộ settings/OpenAPI; tăng độ bền cho Windows I/O, vòng đời ứng dụng, SQLite WAL, SSE, SRT/TTS, đóng gói/updater và CLI `automate.py`; loại bỏ tính chập chờn nhạy đồng hồ thật trong `test_tts_progress` và `test_capcut_poll`.

### Security

- **Cấp token API desktop qua cầu nối native:** Ở chế độ cửa sổ desktop (`pywebview`), trang HTML không còn nhúng token API; `static/api-token.js` lấy token qua `window.pywebview.api.get_api_token()` nhằm ngăn tiến trình cục bộ đọc token từ HTML qua loopback (chế độ `--server` giữ nguyên hành vi cũ).
- **Mã hóa Windows DPAPI cho TTS chính thức & từ chối lưu `plain:` ngoài Windows:** API key ElevenLabs và Azure AI Speech được mã hóa bằng Windows DPAPI (`tts_api_keys_protected`), chỉ giải mã trong RAM cho đúng tác vụ sử dụng; client HTTPS từ chối mọi HTTP redirect để tránh rò rỉ key. Trên hệ điều hành không có DPAPI, ứng dụng từ chối lưu bí mật mới thay vì ghi văn bản thường (`plain:`), vẫn giữ khả năng đọc giá trị `plain:` cũ.
- **Gia cố Plugin SDK, MCP HTTP & bộ che bí mật (PR #46–#48):** Chuyển `PluginContext` sang chỉ-đọc, chặn thoát symlink/NTFS junction khi khám phá/nạp plugin, cô lập namespace theo băm SHA-256, dọn `sys.modules` và khóa `register_provider()` sau khi nạp/rollback; siết chặt phân tích `Host`/`Origin` trên MCP HTTP, hỗ trợ IPv6 `::1`, giới hạn phiên/TTL kèm kiểm tra `Mcp-Session-Id`, bắt buộc token MCP ≥ 16 ký tự và khóa NTFS ACL (`icacls`) cho `--token-file`; gia cố bộ lọc `vietsub/core/redaction.py` và kiểm tra URL/chặn path traversal trong trình cập nhật.
- **Thu hẹp bề mặt tấn công DevTools & CSP:** Trình duyệt tự động hóa dùng `--remote-debugging-port=0` (cổng loopback ngẫu nhiên đọc từ `DevToolsActivePort`) và gỡ `--remote-allow-origins=*`; bỏ `'unsafe-inline'` khỏi `style-src` của CSP sau khi chuyển toàn bộ thuộc tính `style` nội tuyến sang class CSS.
- **Vá lỗ hổng phụ thuộc:** Nâng `requests` lên `2.34.2` vá lỗ hổng `PYSEC-2026-2275` và chạy `pip-audit` định kỳ trong CI.

## [2.1.0] - 2026-11-25

### Bảo mật & Cập nhật 1-click

- Áp dụng xác thực chữ ký số **Ed25519 fail-closed** cho trình cập nhật (`vietsub/updater.py`): nhúng sẵn khóa công khai release chính thức (`47fad5684b02ccba`), kiểm tra nghiêm ngặt `key_id == sha256(public_key)[:16]`, yêu cầu đủ 3 tệp `.zip`, `.zip.sha256.txt` và `.zip.sig`, và bổ sung tự kiểm tra RFC 8032 (`--self-check-crypto`) khi đóng gói EXE. Kèm công cụ ký ngoại tuyến `tools/sign_release.py` (không lưu private key trong repo hay CI).
- Siết biên bảo vệ chế độ thực (`TESTING=False`): bắt buộc CSRF token `X-VietSub-Token`, kiểm tra `Host`/`Origin`/Fetch-Metadata và strict JSON trên toàn bộ API mới/cũ; khóa cửa sổ bàn giao giữa hàng đợi VietSub, Auto Edit và Publish Hub khi đang cài cập nhật.
- Mở rộng mã hóa Windows DPAPI cho API key, cookie và OAuth2 token YouTube; bổ sung bộ lọc log/lỗi tập trung `vietsub/redaction.py` để ẩn bí mật, token và đường dẫn cá nhân khỏi log đĩa, `/api/progress` và phản hồi lỗi.

### Publish Hub v2

- Mặc định bật chế độ **Bán tự động (`Assisted Upload`)**: điền sẵn video, tiêu đề, mô tả, hashtag và dừng tại bước rà soát cuối để người dùng tự xác nhận đăng, giảm rủi ro đăng nhầm hoặc bị nền tảng chặn tự động hóa.
- Bổ sung **Debug Mode + Playwright Trace** có ký HMAC để chẩn đoán lỗi giao diện nền tảng cục bộ; tách bộ selector ra `vietsub/uploader/selectors.json` hỗ trợ ghi đè nóng qua `selectors.override.json` mà không cần build lại ứng dụng.
- Thêm nút **Dọn đã xong** (`DELETE /api/uploader/queue/finished`) chỉ xóa các job đã hoàn tất/lỗi/hủy và luôn bảo toàn job đang chạy hoặc `uncertain`.
- Bổ sung tùy chọn **YouTube Data API v3** (OAuth2 PKCE + Resumable Upload bằng `requests` sẵn có, không thêm thư viện nặng làm phình kích thước EXE).

### Biên tập & Tự động hóa

- **Từ điển thuật ngữ & xưng hô (Glossary):** Quản lý nhiều bộ từ điển lưu nguyên tử tại `glossaries.json`, tự chèn vào prompt dịch và hỗ trợ áp dụng 1-click trực tiếp lên bản SRT hiện hành.
- **Trình sửa SRT trực tiếp & Live Preview:** Chỉnh sửa nội dung/timecode ngay trong Workspace Auto Edit đồng bộ 2 chiều với Video Player, hiển thị phụ đề/banner trực tiếp trên khung preview, tự sao lưu `.bak` để hoàn tác và hiển thị cảnh báo `srt_stale_assets` khi bản render/TTS cũ hơn SRT.
- **Phụ đề động ASS (`static`, `karaoke_highlight`, `word_pop`):** Hỗ trợ hiệu ứng làm nổi bật theo từ kiểu TikTok/CapCut ngay trong bộ render FFmpeg/libass.
- **Hồ sơ Kênh (Channel Presets), Chạy 1 mạch (Auto Pipeline) & AI gợi ý Hook:** Gom trọn bộ từ điển, cấu hình Auto Edit và danh sách tài khoản Publish Hub vào từng Hồ sơ kênh (tự động đồng bộ Glossary khi đổi kênh); bật chuỗi tự động `VietSub → Auto Edit → Publish Hub` ngay trên thẻ Hàng đợi; dùng AI gợi ý các câu Hook ngắn để áp 1-click lên Top Banner.

### Giao diện Neutral Studio Dark & Ổn định

- Thiết kế lại toàn bộ giao diện desktop sang thang màu **Neutral Studio Dark** (`#111214 → #16181c → #1d2026 → #262a32`) với một màu nhấn chủ đạo Studio Blue (`#4c8bf5`), viền siêu mảnh `1px` và thanh cuộn gọn.
- Giải quyết triệt để lỗi nghẽn/tràn bố cục ở `1280×720` trên cả 3 Workspace: Hàng đợi VietSub luôn hiển thị thoáng kể cả khi mở Crop OCR; Auto Edit hiển thị đồng thời Video + Trình sửa SRT với thứ tự lớp overlay chặt chẽ; Hàng đợi Publish Hub bỏ giới hạn chiều cao `32%` và hết tràn nút.
- Tổ chức lại Ngăn Thiết lập thành 3 tab độc lập (**Chung · Dịch & Từ điển · Hồ sơ kênh**), giữ nguyên 115 legacy DOM IDs, sửa lỗi mất biểu tượng nút thu gọn Console và tiết chế mật độ hiệu ứng Sakuga VFX.
- Gộp toàn bộ bản vá ổn định đồng thời (concurrency, queue lock, async race DOM/IME) và kiểm chứng mở rộng qua 218 bài test JS, 868 bài test Python/Playwright cùng 5 kịch bản QA đa độ phân giải.

## [2.0.2] - 2026-11-20

### TTS song song, cache và độ ổn định

- Tái sử dụng HTTP/TLS qua `requests.Session` và connection pool; tổng hợp mặc định 3 câu CapCut hoặc 5 câu Edge đồng thời, với giới hạn cấu hình an toàn. Giảm tải khi HTTP 429, polling thích ứng 0,15 → 0,25 → 0,4 → 0,8 giây, deadline CapCut tổng 20 giây/câu và kiểm tra hủy mỗi 50 ms khi chờ.
- Cache audio thô theo provider/giọng/text chuẩn hóa/tốc độ tổng hợp gốc, giữ resource ID của giọng tùy chỉnh. Đổi pitch/tốc độ cục bộ, nghe thử và xuất Draft cùng dự án tái sử dụng cache; audio hỏng được loại bỏ và fallback theo câu. Adapter tùy chỉnh chưa hỗ trợ đồng thời vẫn được gọi tuần tự.
- Chuẩn hóa và ghép FFmpeg bằng filter script theo lô mặc định 25 câu, giữ thứ tự/timestamp, progress số câu và output tốt trước đó khi hủy/lỗi. Form TTS lấy đúng lựa chọn chưa lưu; log nêu trạng thái HTTP/poll và lý do fallback.
- Benchmark offline 85 câu với độ trễ provider giả lập 150 ms/câu và FFmpeg thật: tuần tự 24,59 s, CapCut 3 worker 5,74 s (4,28×), Edge 5 worker 4,03 s (6,10×); tiến trình audio giảm 255 xuống 8. Đây không phải cam kết tốc độ dịch vụ live.

### Pitch riêng track giọng đọc

- UI mới áp dụng cao độ riêng TTS trước mix/ducking; original/BGM giữ tông tự nhiên khi đổi tốc độ video. Thêm nhãn rõ phạm vi, chip nhanh và mẫu nghe thử ba giây dùng câu đầu có nội dung/cache.
- CapCut Draft bake cao độ riêng TTS, giữ native speed và không bật tone-modify cho bản phối. Payload/manifest cũ thiếu alias `tts_change_pitch` giữ hành vi legacy; lưu/chạy từ UI mới chuyển sang phạm vi TTS. Giữ 115 DOM IDs và các hợp đồng API hiện có.

### Tài liệu, repository và phát hành

- Viết lại README tiếng Việt với ba workspace, yêu cầu/thao tác thực tế, portable/SHA256/updater, hướng dẫn source/build, FAQ và credits Sakuga VFX. Đồng bộ landing page và link tải sang v2.0.2.
- Dọn ba tài liệu lịch sử đã kiểm tra tham chiếu, bổ sung ignore cho QA artifacts; giữ cấu hình, profile, hàng đợi, dữ liệu người dùng và công cụ QA còn sử dụng. Bằng chứng nằm trong `docs/v2.0.2-cleanup-audit.md`.
- Bổ sung regression concurrency/throttle/cache/cancellation, HTTP pooling và đo tần số để kiểm chứng pitch không đổi BGM; CI chạy cả test frontend lẫn test Node ở root tests. Giữ hợp đồng portable ZIP + `.zip.sha256.txt`; không đóng gói runtime AI/model tùy chọn.
- CapCut/Edge là dịch vụ online không chính thức; QA bản này dùng provider mô phỏng, không xác nhận uptime live hoặc import thực tế vào CapCut desktop. Lịch Publish Hub vẫn cần app/máy/mạng hoạt động.

## [2.0.1] - 2026-11-19

### Creator Workbench integration

- Builds on the released v2.0.0 three-module Creator Workbench: VietSub with Bulk Delete and headless Chrome, Auto Edit with CapCut TTS/NVENC and CPU fallback, and the six-platform Publish Hub with independent profiles and local schedules.
- Refined the desktop into three panes with keyboard-accessible Inspector tabs, preserved workspace/project state and all 115 legacy DOM IDs. Finite Sakuga feedback respects reduced motion and stops when idle or hidden.

### Auto Edit — speed, audio and experimental CapCut Draft

- Added one-click speed/pitch presets, 0.5–2× global speed, independent ±12-semitone pitch and a toggle to change audio pitch with playback speed. Video, subtitles, original audio/BGM and TTS share the adjusted timeline; audio extraction and TTS exports apply the same effects.
- Added a bounded three-second audio preview, optional BGM ducking, file-identity-based metadata caches and cached encoder/catalog detection. Cancellation removes only the current task's temporary outputs and preserves earlier successful exports.
- Added experimental CapCut Draft ZIP export through the cancellable Auto Edit queue. The bundle includes prepared media, desktop draft JSON and relinking instructions; speed and the pitch-with-speed toggle remain editable, while semitone pitch, visual edits and the audio mix are baked into the video. Automated QA verifies JSON/ZIP contents, not import into CapCut desktop; cross-version compatibility is not guaranteed.

### Landing page — Soft Cinema

- Redesigned `landing-page/` with warm paper/ink tones, cinematic imagery, an interactive three-workspace showcase, refreshed feature/FAQ/download content and responsive layouts.
- Added reduced-motion handling and reusable browser, accessibility and animation-lifecycle QA scripts. Generated screenshots, JSON reports and local QA notes stay outside source control.
- Aligned the landing copy and download links with v2.0.1 and experimental CapCut Draft export, including optional-runtime and platform limitations.

### QA and release

- Added speed/audio/CapCut Draft and motion regressions, three-resolution local FFmpeg/browser acceptance and portable asset checks. Updated earlier QA scripts to navigate Inspector tabs, use the offline catalog fixture and verify controls inside scroll panes.
- Added landing lint/typecheck/build and speed/pitch/Draft acceptance to Windows CI; portable smoke checks include the new motion stylesheet. No live account uploads or live TTS are performed by these checks.
- Preserved the updater ZIP/checksum contract and excluded scratch files, profiles/cookies, user media, caches and QA outputs from commits and release packages.
- Published this integration as v2.0.1 so existing v2.0.0 installations can receive it through the updater. The previously published v2.0.0 tag and assets remain unchanged.

## [2.0.0] - 2026-11-19

### Creator Workbench — 3-in-1

- VietSub, Auto Edit and Multi-Platform Publish Hub now share the fixed-height Fluent-style workspace shell, local fonts, Sakuga effects and versioned project manifests. All 115 legacy DOM IDs and VietSub API contracts are preserved.
- Publish Hub manages independent account profiles for TikTok, YouTube, Facebook Page/Meta Business Suite, Douyin, Bilibili and Xiaohongshu. Explicit headed manual login/finish and headless session checks use separate persistent profiles, OS-backed profile locks and private storage snapshots; no credentials appear in project manifests or public APIs.
- Added edited-video handoff or managed MP4 import, metadata editing/saving and explicit AI proposals from Vietnamese SRT, account multi-selection, visibility capability checks, and local scheduled queues with explicit timezone offsets/Asia-Saigon UI. Local scheduling requires the app and machine to be running.
- Upload jobs are durable and failure-isolated per account. A checkpoint precedes the irreversible submit click; restart or missing confirmation after that point becomes `uncertain` and requires reconciliation before retry. Cancel never claims to retract an already-published video. Screenshots are local, scoped and signed; unsupported privacy modes never silently become public.
- Browser adapters use platform-specific upload/form/confirmation flows and fail closed on changed UI, login walls, CAPTCHA, legal defaults or missing identity. No production account uploads were performed for release QA. Supported modes differ by platform and are documented; Facebook targets Page/Business Suite, not arbitrary personal profiles.
- Optional heavy AI runtimes remain external/lazy; the default portable build excludes ONNX/Demucs/torch and retains independent FFmpeg/CapCut functionality.

### QA and release

- Added uploader profile/browser/adapter/queue/API and Publish Hub frontend regressions, three-resolution Playwright QA with real local persistence and mocked external upload effects, existing VietSub/Auto Edit regressions, and portable build/smoke coverage. Live platform success is not inferred from mock tests.
- Preserved the existing updater ZIP layout/checksum contract. Release artifacts do not include scratch files, profiles/cookies, user media, build caches or QA screenshots.

### Creator Workbench v2.0.0 — Phase 2 Auto Edit

- Added a separate `vietsub.editor` service/queue and real Auto Edit workspace: inherited source crop with pointer/keyboard/numeric adjustments; boxblur, edge-safe delogo and rounded translucent solid bars; SRT-to-ASS with bundled fonts/presets, crop-aware placement, outline/shadow/background; fixed banners, PNG watermark/opacity/corners and exact 9:16 blurred-background reframing.
- Added FFmpeg render/extract workers with live percent/FPS, cancellation, validated unique MP4/WAV/MP3 outputs, actual NVENC encode probing and CPU fallback. Source media/SRT are never overwritten, active editor inputs are protected from queue cleanup, and the last successful result is retained on failure. Terminal outputs and interrupted reservations recover from the manifest without silently restarting tasks.
- Added a standard-library CapCut common-task HTTP client with offline Vietnamese/multilanguage catalog, explicit preview and cue synthesis, bounded polling/downloads, safe artifact handling and pluggable optional Edge fallback. The common-task RSA compatibility mode is configurable; an anonymous `Xin chào.` live smoke completed generation, cue alignment, ducked BGM mix and real MP4 rendering on 2026-11-19. This is an unofficial internal service; future availability/voice entitlement is not guaranteed and no credentials are bundled or scraped.
- Added speed/pitch controls, integrity-checked per-cue cache, timestamp alignment, modest atempo fitting and explicit trim warnings for speech that cannot fit a cue. FFmpeg sidechain ducking retains background duration after the final cue.
- Added lazy external Python adapters and status/configuration guidance for Edge TTS and audio-separator/ONNX. No package/model auto-install or model download at startup; missing optional runtimes do not affect FFmpeg mask/ASS/mute/extract. Separation remains model-dependent and may alter BGM/SFX. Portable specs explicitly exclude heavy optional libraries.
- Added real FFmpeg, mock HTTP, optional-absent, API/security/cancellation/recovery tests and a three-resolution Playwright editor runner. CapCut Draft export remains an optional follow-up, not a simulated button; multi-platform publishing is integrated above.

### Workspace foundation (Phase 1)

- Added a 48px Fluent-style Activity Rail with instant VietSub / Auto Edit / Publish workspaces. VietSub controls stay mounted; preview, normalized crop, transport and queue state survive navigation. Logs/results/settings remain shared.
- Added the standard-library-only `vietsub.manifest` interchange, atomic `<video-stem>.project.json` sidecars and lazy adaptation of legacy exports. The old `project.json` and result/API fields remain intact. Manifests retain source video, actual OCR crop/resolution, SRT, edited/TTS asset slots, publication metadata and independent stage state.
- Added job-ID-scoped project snapshots and explicit handoff APIs, quick actions on results and successful history, and same-origin signed media URLs. Missing/cleaned videos, invalid subtitles, corrupt/newer sidecars and active jobs fail safely without pretending to render or publish.
- Hardened bulk cleanup so inaccessible selected jobs remain retryable without blocking independent jobs; shared assets of failed inventories are protected and dry-run counts only eligible jobs. Added a success-only selection shortcut without changing the existing finished/error/cancelled selection behavior.
- Hardened browser recovery to return to headless at a verified, successful outer operation boundary, retain headed windows on unresolved login/cancellation/failure, and fail closed when browser ownership cannot be verified. Manual sign-in has a bounded ten-minute grace period; status polls do not extend it. Desktop shutdown performs bounded ownership-checked cleanup without waiting indefinitely on an active browser lease.
- Added manifest/API/storage/browser/frontend regressions and a deterministic three-resolution Playwright runner using real local handoff, signed media and temporary-file cleanup. No new runtime dependency or AI model is bundled. Version bump, portable release, push and remote CI verification remain Phase 4 work.

## [1.8.0] - 2026-11-19

### Added

- Queue/history multi-selection with per-item checkboxes, finished/older-than-three-days shortcuts and a tabular MB/GB reclaim badge. `POST /api/queue/bulk-delete` supports `ids`, `delete_files` (default false), `keep_srt` (default true) and non-mutating `dry_run`. It inventories tracked video and temporary files, deduplicates shared paths/hard links, protects running/prefetch jobs and files referenced by other jobs, and retains failed deletions for retry. Record-only deletion leaves media untouched; published metadata and unrelated project files are preserved.
- Opt-in `auto_delete_source_video` in settings (default false): removes source/project video only after successful subtitle validation, preserves SRTs, records cleanup results and keeps cleaned projects readable as successful history after restart.
- Batch source import accepts multiple share URLs across lines or multiple local files dropped/selected together. Imports are queued sequentially through the existing APIs, retain per-item failure feedback, and preserve the single-video preview/crop flow.
- Opt-in `generate_publish_metadata` (default false) uses the configured AI provider or Notebook session to create `<video-name>.publish.json` next to the subtitles. The versioned UTF-8 pack contains `title`, `description`, Vietnamese `hashtags`, `language` and `schema_version`; malformed responses are rejected before atomic writes. This prepares metadata for a future publishing module; it does not post videos.

### Changed

- Automation defaults to Chromium `--headless=new` with `--disable-blink-features=AutomationControlled`, reuses the initial tab, and closes the app-owned browser after 60 idle seconds. Active browser work holds a lease so downloads/translations are not interrupted. CLI and desktop use the same lifecycle.
- A captcha detected while hidden restarts the same automation profile visibly for manual verification. Session cookies survive the transition and the next automated operation returns to headless mode. Normal automation never opens a visible blank tab.
- The Windows 11 Studio Workbench remains `100vh`, with the existing palette, Sakuga VFX and DOM/API contracts intact. New storage/publication settings are additive and old settings files need no migration.

### Tests

- Added Python regression tests for deletion previews, file retention/removal, shared files and hard links, persistence/unlink errors, auto-cleanup/reload, publish pack validation, browser tab reuse, idle shutdown and captcha fallback. Frontend tests cover batch parsing/import, multi-selection and asynchronous deletion previews alongside the existing contract, Workbench and VFX tests.

## [1.7.0] - 2026-11-18

### Changed

- The desktop UI is now a dark Fluent 2 studio workbench: a 44px pipeline header, source tabs and queue sidebar, a dominant video/crop viewport, and a resizable console with logs/results. The document stays within the window; source, queue, settings and logs scroll independently. Existing controls, queue behavior and API routes are retained.
- Settings open in a keyboard-accessible drawer with focus trapping and Escape dismissal. Sidebar/console sizes and collapsed state survive relaunch through local storage and a versioned preference in the existing settings file. Old configurations need no migration.
- Be Vietnam Pro, Noto Sans SC and JetBrains Mono are bundled with their OFL licenses and served locally under the existing restrictive CSP. The interface follows the landing palette: forest/charcoal surfaces, yellow actions/OCR, mint success and vermilion errors.

### Added

- A zero-dependency Sakuga canvas adapter supplies short spring, impact, slash and smoke feedback and deduplicated pipeline transitions. Completion celebrates only a job observed running with a Vietnamese result ready. The renderer stops when idle/hidden, caps effects, and respects both the persisted motion setting and the operating system's reduced-motion preference.
- Video transport with play/pause, seek, timecode and source-FPS frame stepping. Stepping is approximate for VFR sources and disabled when FPS is unknown. Crop remains normalized to the source image across pane resize, aspect ratios and display scaling; unsupported playback codecs still allow OCR when dimensions are known.
- Optional cached FFprobe metadata and live transfer metrics: actual connection count, speed and preview bitrate. Unknown values stay unknown; fallback from parallel to single download updates the count, and background prefetch cannot overwrite foreground telemetry.
- Regression coverage for preserved DOM/field contracts, layout persistence, media fitting, VFX lifecycle, settings validation, metadata caching and downloader telemetry. A deterministic Playwright runner checks 1280×720, 1440×900, 1920×1080 and fractional DPI with real Flask assets/settings/media, controlled queue fixtures and saved screenshots; it does not call external OCR/translation services.

## [1.6.2] - 2026-11-18

### Changed

- Video files are now downloaded over 6 parallel connections when the server supports byte ranges, like a download manager. Each URL is first probed with `Range: bytes=0-0`; when the answer is `206` with `Content-Range: bytes 0-0/<size>` and the file is larger than 2 MB, six connections (`ThreadPoolExecutor(max_workers=6)`) each fetch one byte range and write it at its place in a pre-sized `.part` file. The range requests go to the address the probe was redirected to, so all of them read the same copy of the file. Many Chinese CDNs cap the speed of each connection (about 0.4 MB/s was reported), so the connections add up: against a test server capped at 0.4 MB/s per connection, a 6 MB file took 2.6 s instead of 15.4 s.
- The bytes of all connections are added up for the percent and MB/s shown in the app, and **Cancel job** stops every connection at its next read. A connection that drops resumes its own range from the first missing byte. When the server ignores ranges, answers a range it was not asked for, or a range keeps failing, the file is downloaded again over one connection with resume, as before. The log now ends each download with its size, time, average speed and number of connections.
- Douyin renditions are chosen for OCR instead of for the highest bitrate. H.264 still comes before H.265/ByteVC1, but among H.264 renditions 720p-1080p at a moderate 1.5-3.5 Mbps come first, then lighter ones, then heavier ones (lightest first), then other sizes. Burned-in subtitles stay as readable for VideOCR while a minute of video is about 15-20 MB instead of 40-60 MB at 5-8 Mbps. The log names the chosen rendition, for example "H.264 1080p, 2.6 Mbps". When width and height are missing, the size is read from the rendition name (`normal_720_0`).

### Fixed

- Download progress and messages from a background prefetch no longer reach the visible job's progress bar and console. The download threads have no workflow context of their own, so the callbacks are now bound to the thread that started the download.

## [1.6.1] - 2026-11-18

### Changed

- Google Chrome is now the automation browser by default, with its own profile in the config folder (`chrome_debug_profile`, passed as `--user-data-dir`). It runs next to the Chrome or Edge you work in and never touches your profile. Chrome is found through the `App Paths` registry entry, `Program Files`, `Program Files (x86)`, `%LOCALAPPDATA%\Google\Chrome\Application` and then `PATH`. Settings can switch to Microsoft Edge (`edge_debug_profile`) or another Chromium `.exe` (`custom_browser_profile`).
- The browser only starts when it is needed: Gemini Notebook translation, a download that needs a page, or a login button in Settings. Opening the app with an API provider, the status pill, the health check and the login list never start it, and the pill shows "not open" as a normal state instead of an error.
- Douyin tries three methods in order. (1) The public share page `www.iesdouyin.com/share/video/<id>/` over HTTP with an iPhone User-Agent: the `_ROUTER_DATA` or `RENDER_DATA` data gives the play address (`playwm` becomes `play`, H.264 preferred) without opening a browser. (2) The video in the browser at `www.douyin.com/jingxuan?modal_id=<id>`: the `aweme/detail` JSON, the page's `RENDER_DATA` or the modal's `<video>`. (3) yt-dlp with cookies exported from the browser profile (`context.cookies()`), a pasted Cookie header or `cookies.txt`, always through a temporary Netscape file that is deleted afterwards. `--cookies-from-browser` is never used.
- The Edge profile of 1.6.0 (`%LOCALAPPDATA%\Microsoft\Edge\User Data Debug`) is no longer used. Sign in once more to the platforms, and to Google for Gemini Notebook, in the new browser profile.

### Fixed

- Opening the app while Edge was running could fail with "debug port 9222 does not respond", and two requests at once could open two tabs. The cold-start wait ran the PowerShell/WMI owner check (about 1 s, sometimes blocked) on every 0.25 s poll. It now polls `http://127.0.0.1:9222/json/version` every 0.3 s for at most 15 s of wall time, reads the Windows TCP table first (a refused connection to 127.0.0.1 takes about 2 s on Windows), never sends that request through a system or VPN proxy, and checks the port owner once through the Windows API (about 2 ms; PowerShell is only the fallback). A lock lets only one request start the browser, which opens on `about:blank`; Notebook and the login pages reuse that tab.
- A start error now says why: the browser is not installed, port 9222 is used by another program (named in the message, never closed), or the app's profile is open without the debug port. An older automation browser of this app on the port, including the 1.6.0 Edge profile, is closed first.
- A Douyin video that is only shown to signed-in users no longer leaves the preview on "reading the video page" until the timeout. When Douyin leaves the video (for example a redirect to `/jingxuan` or to another video's modal) or shows its login popup without the video data, the download stops at once and asks you to open Douyin in Chrome from Settings, sign in once and try again. yt-dlp is then skipped, because it would get the same guest cookies, unless a Douyin Cookie header or a `cookies.txt` is set.
- A feed video that plays behind the modal is never taken for the requested one, and a share link that the browser resolves to Douyin's "video unavailable" feed page is rejected instead of downloading another video.
- "Could not open Microsoft Edge to download the Douyin video" followed by yt-dlp's "Fresh cookies (not necessarily logged in) are needed": downloads now use the browser chosen in Settings, and yt-dlp gets fresh cookies exported from its profile.
- The "Choose video", "Load preview" and "Add to queue" buttons no longer squeeze into one row, where "Add to queue" wrapped over four lines. The first two share a row, the main button has its own full-width row, labels never wrap, and below 480 px the buttons stack.
- A Douyin share page without data is logged as information instead of an error, and `/api/edge/show` returns a JSON error instead of a server error when Playwright fails.

### Added

- Settings: "Automation browser" (Google Chrome, Microsoft Edge or a custom `.exe` with a file picker), the profile path, and the hidden-browser toggle for every translation provider. The login buttons, header pill, captcha notice, health check and login list name the selected browser.

### Landing page

- Version 1.6.1, the six supported platforms, local MP4/MKV files used in place, and Chrome with its own profile; Douzy is gone.
- `npm run lint` (ESLint 9 with `eslint-config-next`) and `npm run typecheck` (TypeScript 7). typescript-eslint cannot use TypeScript 7 yet, so `@typescript/typescript6` is installed under the `typescript` name and `next build` type-checks with it, as the TypeScript 7 release notes recommend.
- Next.js 16.3.0 -> 16.4.6, which fixes the advisories reported for 16.3.0. `npm audit` still lists high-severity advisories in ESLint's dependencies (development only, nothing in the built site).

### Known issues

- Douyin's share page currently has no video data for most videos (the page loads it with signed JavaScript requests), so the HTTP method falls through in under a second and the browser is used.
- Videos that Douyin only shows to signed-in users need a one-time login in the app's browser profile.

## [1.6.0] - 2026-11-17

This release also contains every fix listed under 1.5.4.

### Added

- Downloads no longer need Douzy. A Douyin video is captured in the dedicated Edge profile: the app opens the video page, reads the `aweme/detail` JSON that the page itself requests (the page's SSR data and its `<video>` element are fallbacks), and streams the watermark-free MP4 with the profile's cookies, User-Agent and `Referer`. H.264 renditions are preferred over H.265 so VideOCR, FFmpeg and the preview can decode them. yt-dlp with the same cookies is the second method.
- New sources: Kuaishou (captured in Edge, since yt-dlp has no Kuaishou extractor), Xiaohongshu (yt-dlp, with Edge as the fallback), Bilibili, TikTok and YouTube (yt-dlp 2026.10.26 with the bundled yt-dlp-ejs scripts; YouTube also needs Deno 2.3+ or Node 22+ in `PATH`). One link is always one video: profiles, playlists, collections and livestreams are rejected.
- Share text pasted from the Douyin, Kuaishou and Xiaohongshu phone apps is understood. `v.douyin.com`, `xhslink.com` and `v.kuaishou.com` links are resolved over HTTP, and every redirect must stay on the platform. Douyin feed links with `?modal_id=` become `https://www.douyin.com/video/<id>`.
- When Douyin shows a captcha, or a Kuaishou/Xiaohongshu page shows nothing to download, the Edge window comes to the front and the app asks the user to solve the captcha or sign in there; it waits up to 3 minutes. A background prefetch never waits and leaves the download to the job.
- Previews and queued jobs show live download progress (percent, MB and speed). Cancel stops a download within about a second.
- A new Settings section shows whether the Edge profile is signed in to Douyin, Bilibili, Xiaohongshu and Kuaishou and opens each platform in Edge for a one-time login. An optional Cookie header per platform is stored encrypted with DPAPI and replaces the profile cookies with the same name; a Netscape `cookies.txt` can be used for the yt-dlp sources (yt-dlp gets a temporary copy, so the file itself is never modified). YouTube never receives the profile cookies, because yt-dlp warns that account cookies can get a Google account flagged.

### Fixed

- In the desktop window, an MP4 or MKV file is picked with the native file dialog and used where it is: no upload, no copy in `%TEMP%`, no copy in the app cache. A project gets a hard link on the same drive and a copy otherwise. Browser mode (`--browser`, `--server`) still uploads MP4 files through `%TEMP%`.
- Cancelling an API translation request no longer waits for a stalled response: `HTTPResponse.close()` blocks while another thread is reading, so the response is now closed in the background.

### Changed

- Douzy is no longer used or checked. The health panel drops the Douzy items and adds Edge for Douyin/Kuaishou, yt-dlp, and the JavaScript runtime for YouTube. A video that is still in an old Douzy library is reused without downloading, and the old Douzy history list only appears when that library exists.
- Downloaded videos wait in `<output folder>\.vietsub-downloads` and move into their project after translation; unused downloads older than 6 hours are removed at startup. `VIETSUB_STUDIO_DOWNLOAD_DIR` moves that folder.
- The download code moved into the `vietsub/sources` package; `app.py` keeps the old function names. The CLI accepts the same links as the app.
- CI checks that yt-dlp and yt-dlp-ejs are bundled in the packaged EXE.

### Known issues

- Douyin and Kuaishou change their web pages often, which can break downloads until the app is updated. For Douyin, the error lists the reason of each method (Edge, then yt-dlp); Kuaishou only has the Edge method.
- Xiaohongshu gives guests the same cookies as signed-in users, so its login state shows as unknown.

## [1.5.4] - 2026-11-17

### Security

- API keys are now stored per provider and Base URL origin. Switching to another provider or host no longer sends the previous key there, and the translation client refuses HTTP redirects instead of forwarding the `Authorization` header. A key saved by 1.5.3 or earlier is bound to the provider it was saved for on the first settings save.
- FFmpeg and FFprobe are taken from `PATH` only, never from the current or application folder, and Explorer and `taskkill` are started by absolute path from the Windows directory. A planted `ffprobe.exe`, `ffmpeg.exe` or `explorer.exe` next to the portable EXE (for example in Downloads) is no longer executed.
- The local API token is compared as bytes, so a non-ASCII token header returns 403 instead of a server error. `/api/open-folder` rejects a non-string path with 400.
- Line breaks inside a durable log message are escaped, so text from a provider or tool cannot fake extra log entries.

### Fixed

- Release assets follow the format every updater since 1.3.0 expects again. The 1.5.3 release published `.zip.sha256` instead of `.zip.sha256.txt` and a ZIP without the `VietSub Studio/` folder, so 1.3.0 to 1.5.2 could not update automatically. `tools/make_release.py` now builds exactly `VietSub-Studio-Portable-v<version>.zip` (with `VietSub Studio/VietSub Studio.exe`, `SHA256.txt`, `LICENSE` and `HUONG_DAN_SU_DUNG.txt`) and `VietSub-Studio-Portable-v<version>.zip.sha256.txt`, and `tests/test_release_contract.py` checks both against the updater.
- The update helper starts the new EXE with `PYINSTALLER_RESET_ENVIRONMENT=1`, so it does not inherit the extraction folder of the old process.
- The CLI no longer rewrites the desktop queue. The 1.5.3 notes listed this fix, but `automate.py` could still replace `workflow_queue.json` with an empty list after moving a Douzy video into its project. Only the desktop and server entry points now load and save the queue.
- CLI output is written as UTF-8, so redirecting `automate.py` to a file or pipe on a non-UTF-8 code page no longer fails with `UnicodeEncodeError` after a successful run.
- Douzy downloads no longer fail after a fixed 5 minutes. A download times out only when the sidecar's job status stops changing for 5 minutes (time fields such as timestamps and ETA are ignored) or after 6 hours in total.
- A `videocr_gui_config.ini` written in the Windows ANSI code page, for example under a profile folder with accented or Chinese characters, no longer breaks OCR, Settings or preview creation. Lines without `=` are ignored.
- The VideOCR time limit grows with the scanned span: three times its length plus 10 minutes, at least 30 minutes, and 4 hours when the duration is unknown. Every run used to stop at 30 minutes, including a single run over a 45-minute video.
- VideOCR output lines no longer go to the durable log one by one; a failed run writes its last 20 lines, so earlier steps are not rotated out of the log. FFprobe no longer opens a console window in the packaged EXE.
- Cancelling a job or closing the app stops the whole process tree of VideOCR, FFmpeg and Douzy (`taskkill /T /F`), not only the direct child. A process that does not exit is logged instead of hiding the original error, and Ctrl+C in the CLI also stops VideOCR and FFmpeg.
- Closing the app while the queue runs stops the worker before it can claim another job. A cancel sent while the next job is starting is kept, and new previews are refused while the worker hands over to the next job, so two Douzy downloads never run together.
- API translation requests can be cancelled and have a 30-minute deadline per attempt on top of the 180-second read timeout, so a stalled gateway no longer blocks the queue.
- A streamed reply that ends without `finish_reason` or `data: [DONE]` is treated as truncated and retried. Only a 400, 415 or 422 response that mentions streaming switches the job to non-streaming JSON; any other 400 is reported once with the provider's message. `Retry-After` is honoured up to 120 seconds, and `IncompleteRead` and connection resets are retried.
- Every subtitle file with more than 400 blocks or 24,000 characters is now split for translation, whatever the video length; videos longer than 45 minutes are still also split at 30-minute boundaries. A dense SRT under 45 minutes used to go out as one oversized request.
- A translated chunk that the model renumbered from 1, or whose timecodes it rewrote, is rebuilt on the source indexes and timecodes. Glued blocks (a missing blank line) and missing blocks are rejected before the chunk is cached, so a retry no longer reuses a bad chunk.
- Prompts name the job's real OCR language instead of always saying the input is Chinese, and Vietnamese OCR output is proofread instead of translated. The translation cache fingerprint now includes the system prompt, the prompt template and the source language.
- A settings file saved with a UTF-8 BOM is read normally. A state file that is only locked for a moment (antivirus, backup, OneDrive) is retried and never quarantined, and saving settings no longer writes defaults over a config that could not be read. Only invalid JSON is moved aside, under a unique `.corrupt-*` name.
- When the queue file cannot be written, adding, removing, retrying or clearing jobs returns HTTP 503 with the reason as JSON and keeps the in-memory queue unchanged. Other API errors are also returned as JSON instead of an HTML page.
- A finished job whose project folder was moved or deleted is reported as missing project files instead of an untranslated subtitle, and its retry asks for confirmation before starting over. Retry decisions now use an `error_code` instead of matching message text.
- Edge status polling reuses the Edge process check for 10 minutes per debug session instead of starting PowerShell and WMI every 5 seconds. Automation still checks the process before each use.
- The interface no longer freezes when a request hangs. Reads time out after 15 seconds and actions after 60 seconds (preview, upload and update install have no limit), a banner appears while the local server is unreachable and disappears when it answers again, and a failed progress poll no longer discards a good queue update.
- The **Cancel job** button shows "cancelling" only for the job that was cancelled, so the next job can be cancelled. A second click on an action that is still running is ignored. A 409 while installing an update shows the reason instead of switching to the manual GitHub download, and the progress caption names the translation provider in use.
- Unit tests run in a temporary sandbox and no longer read or write the real `%APPDATA%`, Douzy or VideOCR files.

### Changed

- The default translation instructions are now neutral and suit any kind of video. The Delta Force game glossary that 1.5.3 sent with every request is available as the **Game Delta Force** preset in Settings. Instructions saved in an earlier version are kept unchanged.
- Added the `VIETSUB_STUDIO_CONFIG_DIR` environment variable to keep settings, queue, managed videos, logs and the instance lock in a chosen folder.
- CI uploads `VietSub-Studio-Portable-v<version>-release-assets` with exactly the two release files and `VietSub-Studio-build-info-<commit>` with `build-manifest.json` and `dependencies.txt`; the bare EXE is no longer uploaded. CI also checks `static/app.js` and runs the new frontend tests. `RELEASING.md` describes the release steps.

### Known issues

- Selecting a local MP4 still writes a temporary copy to `%TEMP%` before it is copied into the managed cache, so it needs twice the free space. The fix is planned for 1.6.x.

## [1.5.3] - 2026-08-04

### Security

- Added a per-launch API capability token, local Host/Origin/Fetch-Metadata validation, JSON-only state changes, defensive response headers, and an 8 GiB validated MP4 upload limit.
- Hardened executable discovery, Douzy asset identity matching, thumbnail validation, updater reservation/rollback, and update startup liveness checks.

### Fixed

- Long videos are now OCRed in 10-minute chunks and merged back into one timestamp-safe SRT. If VideOCR crashes on a mixed-resolution HEVC segment, VietSub Studio normalizes that segment to a fixed-size H.264 crop with FFmpeg and retries automatically.
- Videos up to 45 minutes keep the single-request translation flow; longer videos are translated in smaller timestamp-preserving Gemini chunks and merged back into one SRT.
- Added DeepSeek API, OpenRouter, and custom OpenAI-compatible translation providers with encrypted Windows API-key storage, connection testing, retries, and per-chunk resume files.
- Added a shared game/sci-fi translation glossary and character-pronoun rules to every Gemini/API translation request; SRT timestamps remain strict while terminology notes stay outside the saved subtitle file.
- API translation now requests SSE streaming when available, so local gateways such as 9router can deliver partial output without waiting for one large response; non-streaming gateways still fall back to JSON.
- Queue mutations now persist with copy-on-write semantics, the worker converts unexpected exceptions into terminal job errors, corrupt queue/config files are quarantined, the CLI no longer loads or overwrites the desktop queue, and a cross-process lock prevents multiple app/CLI instances from sharing providers and state.
- Fixed stale preview/auto-name/resolution races, Gemini timeout cleanup, detached sidecar startup cleanup, native shutdown process cleanup, SRT ordering validation, and queue admission beyond the persisted limit.

### Changed

- Edge is now a required health capability on the stable loopback CDP port `9222`, allowing the dedicated profile to reconnect across app restarts; native startup exceptions/timeouts fall back to browser mode, and the frontend gates each queued source on source-aware health readiness with improved status/accessibility semantics.
- Extracted inline CSS/JavaScript into packaged static modules, added queue revision polling and bounded provider output buffers, and enabled durable rotating logs.
- Windows CI now builds and smoke-tests the packaged portable executable and uploads the verified artifact; Dependabot tracks Python and Actions dependencies.

## [1.5.2] - 2026-07-27

### Fixed

- Restored the native desktop window as the default launcher. The pywebview bridge now keeps its WebView module and window references private, preventing recursive bridge inspection from deadlocking the WebView2 UI thread.
- The browser launcher remains available explicitly with `--browser` as a diagnostic fallback.

## [1.5.1] - 2026-07-27

### Fixed

- The portable app now opens the local interface in the default browser by default when Windows WebView2 hangs during native window startup. The embedded WebView2 mode remains available with `--desktop` for systems where it works.

## [1.5.0] - 2026-07-27

### Added

- OCR speed options in Settings: choose the fast mobile model or the accurate server model, and skip frames between OCR scans to shorten the longest step of each job.
- The next queued Douyin video now downloads in the background while the current job is in its OCR or translation step, so sequential queue runs no longer pay the download time between jobs. The prefetch stays invisible: it does not write to the running job's console, is not affected by cancelling the running job, and never runs two Douzy sidecars at once.

### Fixed

- Rapid consecutive settings changes no longer overwrite each other; saves are debounced in the interface and serialized on the server.
- Invalid saved OCR options now fall back safely, malformed API values return validation errors instead of server errors, and queue handoff waits for background prefetch to stop before another Douzy download starts.

### Changed

- Local MP4 uploads are hard-linked into the project folder instantly instead of being copied a second time, falling back to a normal copy when the destination is on another drive.
- Settings now warn when the output directory is synced by OneDrive, since cloud sync slows down exporting and re-reading large videos.
- The app window opens faster: browser automation libraries load on first use instead of at startup.
- Queue and progress polling now reuse the validation result cached when a job succeeds instead of re-reading and re-parsing every SRT file on each poll, and job serialization moved outside the queue lock so the worker is never blocked by UI polling.
- The Gemini translation step starts watching for the reply immediately and accepts it after ~3 seconds of stable content once generation stops, removing about 12 seconds of fixed waiting per job.
- The interface only rebuilds the queue list when its data actually changes, skips overlapping poll requests, and polls every second while jobs are active but every 4 seconds when idle.
- Short share links resolve as soon as the redirect lands instead of waiting a fixed 2.5 seconds, Edge debug startup is detected within 0.25 seconds, and Douzy download completion is detected within 1 second.

## [1.4.0] - 2026-07-22

### Added

- Added a native Windows folder picker for choosing a project output directory independent from Douzy.

### Changed

- Completed Douyin projects now move the original MP4 and related Douzy assets into the named project folder after translation validation, keeping video, raw SRT, Vietnamese SRT, thumbnail, and metadata together.
- Empty output settings now default to `Documents\VietSub Studio` instead of the Douzy download directory.

## [1.3.2] - 2026-07-22

### Added

- Included the Douyin thumbnail in each result folder when Douzy or its metadata provides one.

### Changed

- VideOCR now processes the original Douzy download directly instead of creating a second full-size MP4 copy.

## [1.3.1] - 2026-07-22

### Fixed

- Prevented hidden or generic Google account links from being mistaken for an expired Gemini session.
- Waited for the Notebook chat UI before deciding that visible Edge fallback is required.
- Required the video, raw SRT, and validated Vietnamese SRT to exist before a job can report success.
- Cleared stale success cards and result actions when a job starts, retries, fails, or is cancelled.
- Kept failed project folders accessible as incomplete work without labeling them as finished results.

## [1.3.0] - 2026-07-21

### Added

- One-click portable EXE updates that download the official ZIP, verify its SHA256 checksum and GitHub digest, replace the running executable, and reopen the app.
- Automatic GitHub Releases fallback when an in-place update is unavailable or fails.

## [1.2.1] - 2026-07-21

### Added

- Automatic `VietSub Studio` Desktop shortcut creation on the first packaged EXE launch.
- An in-app action to recreate the Desktop shortcut after it is deleted or the portable folder is moved.

## [1.2.0] - 2026-07-21

### Added

- Local MP4 selection with preview and editable per-video OCR crop regions.
- Persistent queue storage across app restarts.
- Retry actions that reuse prepared video or raw OCR subtitles when available.
- Background Edge mode with visible login/Notebook fallback and a manual reopen button.

### Changed

- Douzy is now optional for local MP4 workflows and remains required for Douyin sources.
- Expired managed local previews are cleaned up when no queued job references them.

## [1.1.0] - 2026-07-21

### Added

- Video preview with a draggable, resizable OCR crop overlay and reusable crop defaults.
- Multi-video queue backed by a single sequential worker and per-job result tracking.
- Automatic GitHub release checks with an in-app update banner and update button.

### Changed

- Prepared preview videos are reused by the worker instead of being downloaded twice.
- The main interface now centers preview, crop editing, queue state, settings, and diagnostics.

## [1.0.0] - 2026-07-21

### Added

- Windows desktop interface powered by Flask and pywebview.
- Douyin video and share-text validation.
- Douzy download integration with cache reuse.
- VideOCR subtitle extraction with optional crop conversion through FFprobe.
- Gemini Notebook translation through a dedicated Microsoft Edge debug profile.
- Synchronized project naming for video, raw subtitles, and Vietnamese subtitles.
- Project manifests, atomic file writes, progress restoration, cancellation, and dependency diagnostics.
- Portable one-file Windows build with a custom application icon.
- Responsive desktop/mobile web interface and automated unit tests.

### Security and privacy

- Removed private Notebook defaults from distributed builds.
- Stored packaged-app settings under `%APPDATA%\VietSub Studio`.
- Excluded local configuration, shortcuts, and build artifacts from Git history.

[Unreleased]: https://github.com/qvinh8726/VietSub-Studio/compare/v2.1.0...HEAD
[2.1.0]: https://github.com/qvinh8726/VietSub-Studio/compare/v2.0.2...v2.1.0
[2.0.2]: https://github.com/qvinh8726/VietSub-Studio/compare/v2.0.1...v2.0.2
[2.0.1]: https://github.com/qvinh8726/VietSub-Studio/compare/v2.0.0...v2.0.1
[2.0.0]: https://github.com/qvinh8726/VietSub-Studio/compare/v1.8.0...v2.0.0
[1.8.0]: https://github.com/qvinh8726/VietSub-Studio/compare/v1.7.0...v1.8.0
[1.7.0]: https://github.com/qvinh8726/VietSub-Studio/compare/v1.6.2...v1.7.0
[1.6.2]: https://github.com/qvinh8726/VietSub-Studio/compare/v1.6.1...v1.6.2
[1.6.1]: https://github.com/qvinh8726/VietSub-Studio/compare/v1.6.0...v1.6.1
[1.6.0]: https://github.com/qvinh8726/VietSub-Studio/compare/v1.5.3...v1.6.0
[1.5.3]: https://github.com/qvinh8726/VietSub-Studio/compare/v1.5.2...v1.5.3
[1.5.2]: https://github.com/qvinh8726/VietSub-Studio/compare/v1.5.1...v1.5.2
[1.5.1]: https://github.com/qvinh8726/VietSub-Studio/compare/v1.5.0...v1.5.1
[1.5.0]: https://github.com/qvinh8726/VietSub-Studio/compare/v1.4.0...v1.5.0
[1.4.0]: https://github.com/qvinh8726/VietSub-Studio/compare/v1.3.2...v1.4.0
[1.3.2]: https://github.com/qvinh8726/VietSub-Studio/compare/v1.3.1...v1.3.2
[1.3.1]: https://github.com/qvinh8726/VietSub-Studio/compare/v1.3.0...v1.3.1
[1.3.0]: https://github.com/qvinh8726/VietSub-Studio/compare/v1.2.1...v1.3.0
[1.2.1]: https://github.com/qvinh8726/VietSub-Studio/compare/v1.2.0...v1.2.1
[1.2.0]: https://github.com/qvinh8726/VietSub-Studio/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/qvinh8726/VietSub-Studio/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/qvinh8726/VietSub-Studio/releases/tag/v1.0.0
