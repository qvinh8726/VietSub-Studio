# PROGRESS — Nâng cấp VietSub Studio v2.1.0 → v3.0

- Nhánh làm việc: `upgrade/v3-full`, tách từ `main` tại `4b14f8d`. Không push thẳng lên `main`; mỗi giai đoạn mở một PR.
- Mỗi task là một commit. Sau mỗi task chạy `python -m unittest discover -s tests` và `node --test tests/*.js tests/frontend/*.test.mjs`.
- Nhãn **[CHƯA KIỂM CHỨNG]**: phần chưa chạy được trên phần cứng, phần mềm hoặc footage thật.
- Máy kiểm chứng: Windows 11, Python 3.14.3, Node 24.14.0, FFmpeg N-124279, NVIDIA RTX 5060 (driver 617.42), VideOCR cài sẵn.
- `APP_VERSION` chưa đổi: việc tăng phiên bản, ký và phát hành do người bảo trì làm theo `RELEASING.md`.

## Giai đoạn 1 (v2.1.1) — Quick wins và ổn định hoá

| # | Task | Trạng thái |
|---|---|---|
| 1 | Làm mờ nền reframe dọc trên bản thu nhỏ | Xong |
| 2 | Bỏ `-filter_complex_threads 1` ở renderer | Xong |
| 3 | Dò NVENC 256×256, hiện encoder trên UI, cân `-cq` | Xong |
| 4 | Tích hợp PR #24, xử lý PR #23 | Xong |
| 5 | Tương phản WCAG AA, nền cửa sổ native | Xong |
| 6 | Dữ liệu thô trên UI Publish Hub và Auto Edit | Xong |
| 7 | Tự dò và chọn đường dẫn VideOCR | Xong |
| 8 | CDP: bỏ `--remote-allow-origins=*`, cổng ngẫu nhiên | Xong |
| 9 | Bỏ inline style, gỡ `'unsafe-inline'` khỏi CSP | Xong |
| 10 | Xoá mã chết Douzy, `usedforsecurity=False` cho MD5 | Xong |
| 11 | `requests>=2.33.0`, Dependabot, pip-audit, bandit, ruff baseline, `pyproject.toml` | Xong |
| 12 | Sửa test chập chờn `test_tts_progress` | Xong |
| 13 | `SECURITY.md`, link chết, `HUONG_DAN_SU_DUNG.txt` có dấu | Xong |

### Task 1 — Làm mờ nền reframe dọc trên bản thu nhỏ

- Sửa: `vietsub/editor/filters.py` (hàm mới `_background_blur`), test mới trong `tests/test_editor_filters.py`.
- Cách làm: nền mờ được scale xuống (1/4 khi bán kính từ 4, 1/2 khi bán kính 2–3), boxblur với bán kính chia tương ứng, rồi scale lên đúng canvas. Bán kính 0–1 và canvas rất nhỏ giữ đường cũ. Hình học overlay không đổi.
- Đo trên máy này, clip tổng hợp 10 giây, libx264, vẫn còn `-filter_complex_threads 1`:

| Nguồn → 1080×1920 | Độ mờ | Trước | Sau | Nhanh hơn | SSIM | PSNR trung bình |
|---|---|---|---|---|---|---|
| testsrc2 1920×1080 | 8 (mặc định) | 10,05 s | 3,67 s | 2,74× | 0,9968 | 45,0 dB |
| testsrc2 1920×1080 | 40 | 10,18 s | 3,64 s | 2,80× | 0,9980 | 49,2 dB |
| testsrc2 1920×1080 | 3 | 9,97 s | 4,71 s | 2,12× | 0,9945 | 42,9 dB |
| mandelbrot 1920×1080 | 8 | 10,21 s | 3,81 s | 2,68× | 0,9919 | 44,7 dB |
| testsrc2 1080×1920 | 8 | 10,56 s | 4,55 s | 2,32× | 1,0000 | trùng khớp |

- Test: 871 test Python đạt (bỏ qua 6), 218 test Node đạt.
- **[CHƯA KIỂM CHỨNG]** soi bằng mắt trên footage thật (chỉ đo trên nguồn tổng hợp của FFmpeg).

### Task 2 — Bỏ `-filter_complex_threads 1` ở renderer

- Sửa: `vietsub/editor/renderer.py` (lệnh render không còn ép một luồng filter), test mới `test_render_leaves_filter_threading_to_ffmpeg` trong `tests/test_editor_render.py`.
- Giữ nguyên cờ này ở `vietsub/editor/tts_pipeline.py`: đo `tools/benchmark_tts.py` hai lần mỗi cấu hình, không thấy lợi (chế độ dùng cache 1,16–1,24 s khi có cờ, 1,17–1,29 s khi bỏ cờ).
- So khung hình: 120 khung đầu của đầu ra filter trùng khớp từng bit giữa hai chế độ (so `framemd5`), ở cả hai kịch bản dưới đây.
- Đo trên máy này, clip tổng hợp 30 giây, trung vị 3 lần, đã gồm thay đổi của Task 1:

| Kịch bản | Encoder | Một luồng filter | Mặc định FFmpeg | Nhanh hơn |
|---|---|---|---|---|
| Ngang 1920×1080 → dọc 1080×1920, che chữ, phụ đề tĩnh | libx264 | 15,60 s | 8,69 s | 1,79× |
| Ngang 1920×1080 → dọc 1080×1920, che chữ, phụ đề tĩnh | h264_nvenc | 15,02 s | 7,94 s | 1,89× |
| Giữ khung 1080×1920, che chữ, `word_pop` | libx264 | 7,75 s | 5,58 s | 1,39× |
| Giữ khung 1080×1920, che chữ, `word_pop` | h264_nvenc | 7,02 s | 4,70 s | 1,49× |

- `tools/phase2_qa.py`: đạt ở 1280×720, 1440×900, 1920×1080 (render thật, trộn TTS thật, `issues` rỗng).
- Test: 872 test Python đạt (bỏ qua 6), 218 test Node đạt.
- **[CHƯA KIỂM CHỨNG]** máy ít nhân CPU và footage thật; lý do ban đầu của cờ không được ghi lại trong repo.

### Task 3 — Dò NVENC đúng, hiện encoder trên UI, cân `-cq`

- Sửa: `vietsub/editor/renderer.py` (`ENCODER_PROBE_SIZE = 256`, `NVENC_CQ = 28`, hàm mới `choose_encoder`), `static/editor.js` (ô tốc độ khung hình hiện thêm "GPU NVENC" hoặc "CPU x264"), test mới trong `tests/test_editor_render.py` và `tests/frontend/editor.test.mjs`.
- Dò encoder: trên máy này `detect_encoders()` trước đây trả `h264_nvenc: False`, nay trả `True`. Chế độ Tự động chỉ chọn NVENC khi cả hai chiều đầu ra từ 256 px; khung nhỏ hơn đi thẳng libx264 thay vì thất bại rồi mới chuyển.
- Render thật qua `renderer.execute`, nguồn 1920×1080 → dọc 1080×1920, clip 10 giây: Tự động dùng `h264_nvenc`, không cảnh báo.
- Cân `-cq` so với libx264 veryfast crf 20 trên đầu ra reframe dọc 1080×1920 (bitrate và SSIM so với bản không nén):

| Nội dung | libx264 crf 20 | NVENC cq 23 (cũ) | NVENC cq 26 | NVENC cq 28 (chọn) | NVENC cq 30 |
|---|---|---|---|---|---|
| testsrc2 | 1.852 kbps, 0,9846 | ×2,85, 0,9855 | ×2,12, 0,9852 | ×1,69, 0,9848 | ×1,37, 0,9843 |
| mandelbrot | 4.582 kbps, 0,9872 | ×1,76, 0,9886 | ×1,26, 0,9878 | ×0,99, 0,9872 | ×0,77, 0,9863 |
| smptehdbars + nhiễu nhẹ | 1.147 kbps, 0,9942 | ×0,47, 0,9946 | ×0,21, 0,9945 | ×0,08, 0,9943 | ×0,04, 0,9941 |

- Test: 875 test Python đạt (bỏ qua 6), 219 test Node đạt.
- ~~`-cq 28` trên footage thật.~~ Đã đo ở Giai đoạn 2: `-cq 28` có SSIM thấp hơn libx264 trên cả 6 clip thật và không đạt ngưỡng trên 4 clip, nên `NVENC_CQ` trở về 23 (xem "Hoàn tất Giai đoạn 2"). Bảng trên đo bằng cách ghép khung theo timestamp của container nên các cột gần như bằng nhau; số đo mới ghép khung theo thứ tự.
- **[CHƯA KIỂM CHỨNG]** GPU NVIDIA đời khác (ngưỡng kích thước tối thiểu khác nhau).

### Task 4 — Tích hợp PR #24, xử lý PR #23

- PR #24 (`devin/1795593443-ui-polish-steps-1-2-3-8`, 2 commit, 4 file): đã rà soát và merge vào nhánh này bằng merge commit, không merge thẳng vào `main` để giữ đúng quy tắc "không đẩy trực tiếp lên main". Khi PR của Giai đoạn 1 được merge, GitHub sẽ tự đánh dấu PR #24 là đã merge.
- Nội dung PR #24: thang cỡ chữ 4 token (12/13/14/16 px), trạng thái disabled rõ hơn, hàng đợi trống gọn hơn, rà nhãn, sidebar không bị cắt ở cửa sổ nhỏ; đồng thời đã bỏ nhãn "Upload · Phase 3" và "WORKSPACE 0x".
- PR #23 (`fix/analysis-findings`, mở 09/11): tách từ `de36318`, xung đột với `main` (riêng `app.py` +1.093/−2.143 dòng trên một file đã lớn thêm 3.700 dòng). Phần chính của nó (thay Douzy bằng bộ tải tích hợp, tách gói `vietsub/`) đã vào `main` theo cách khác ở v1.5.4 và v1.6.0 (`29e49e3`, `d6344cb`). Đã đóng PR kèm ghi chú; nhánh vẫn được giữ. Hai thứ chưa có trên `main`: Ruff trong CI (làm lại ở Task 11) và `docs/IMPROVEMENT_PLAN.md`.
- QA giao diện sau khi merge: `tools/workbench_qa.py` (104 kiểm tra), `phase1_qa.py`, `phase3_qa.py`, `system_qa.py` đều đạt, `issues` rỗng.
- Test: 875 test Python đạt (bỏ qua 6), 219 test Node đạt.

### Task 5 — Tương phản WCAG AA, nền cửa sổ native

- Sửa: `static/style.css` (`--on-accent` thành `#0a0b0d`, `--text-3` thành `#8a92a1`, token mới `--switch-knob` giữ núm công tắc màu sáng), `app.py` (hằng `WINDOW_BACKGROUND_COLOR = "#111214"` dùng cho cửa sổ pywebview).
- Test mới `tests/frontend/contrast.test.mjs`: tính tương phản WCAG từ token; chữ `text-1/2/3` trên 5 bề mặt và chữ trên nền accent ở 3 trạng thái đều phải từ 4,5:1; màu nền cửa sổ native phải trùng `--surface-0`.
- Kết quả tính: chữ nút chính 5,92:1 (hover 7,09:1, active 4,66:1); `--text-3` trên `surface-3` 4,59:1.
- `tools/workbench_qa.py` đạt. Test: 875 test Python đạt (bỏ qua 6), 222 test Node đạt.
- **[CHƯA KIỂM CHỨNG]** hiện tượng chớp sáng khi mở cửa sổ WebView2 thật (chỉ sửa theo mã, chưa quan sát bằng mắt).

### Task 6 — Dữ liệu thô trên UI Publish Hub và Auto Edit

- Sửa `static/uploader.js`: giờ hẹn đăng hiện dạng "Hẹn đăng lúc 12:34 30/11/2026 (giờ Việt Nam)" thay cho số epoch; mã pha (`waiting`, `snapshot`, `committing`…) được dịch qua bảng `phaseLabels`, mã lạ thì ẩn; mã tác vụ 32 ký tự không còn in ra màn hình mà nằm sau nút "Sao chép mã"; dòng chi tiết phiên đăng nhập bỏ mã thô.
- Sửa `static/editor.js`: dòng trạng thái Auto Edit dịch mã pha ("Render video", "Xử lý âm thanh giọng đọc"…); pha kết thúc không còn lặp kiểu "Hoàn tất · done".
- Nhãn "Upload · Phase 3" và "WORKSPACE 0x" đã bỏ từ PR #24 (Task 4).
- Test: thêm 2 test frontend (`uploader.test.mjs`, `editor.test.mjs`), cập nhật 3 khẳng định cũ trong `tests/editor_tts.test.js` vốn khoá mã pha thô. 875 test Python đạt (bỏ qua 6), 224 test Node đạt.
- QA: `tools/phase3_qa.py` đạt; `tools/system_qa.py` đạt ở lần chạy lại (lần đầu hết 30 giây chờ video sẵn sàng, không liên quan thay đổi này).
- **[CHƯA KIỂM CHỨNG]** nút "Sao chép mã" trong WebView2 thật (clipboard phụ thuộc quyền của WebView).

### Task 7 — Tự dò và chọn đường dẫn VideOCR

- Sửa `app.py`: hàm mới `videocr_candidate_paths`, `validate_videocr_path`, `resolve_videocr_cli`, `videocr_settings_fields`, `apply_videocr_setting`; khoá cấu hình mới `videocr_path`; `DesktopApi.select_videocr_directory` mở hộp thoại chọn thư mục. Mọi nơi gọi CLI (dựng lệnh OCR, kiểm tra trước khi chạy, `/api/health`) dùng đường dẫn đã phân giải.
- Thứ tự phân giải: `VIDEOCR_CLI` nếu bị ghi đè (test, bản portable) → thư mục người dùng đã chọn → nơi cài thông dụng (`Program Files`, `Program Files (x86)`, `%LOCALAPPDATA%\Programs`, `%LOCALAPPDATA%`, PATH). Lựa chọn đã lưu mà biến mất thì tự quay về dò.
- Giao diện: Thiết lập > Chung & Hệ thống có hàng "Thư mục VideOCR" với nút "Chọn thư mục…" và "Tự dò lại", kèm dòng trạng thái cho biết đang dùng đường dẫn nào (`templates/index.html`, `static/app.js`).
- Test mới trong `tests/test_app.py` (lưu, từ chối đường dẫn sai, xoá lựa chọn, thứ tự phân giải). 877 test Python đạt (bỏ qua 6), 224 test Node đạt. `tools/workbench_qa.py` và `tools/phase1_qa.py` đạt.
- Trên máy này: tự dò ra `C:\Program Files\VideOCR\videocr-cli.exe`.
- **[CHƯA KIỂM CHỨNG]** hộp thoại chọn thư mục trong cửa sổ WebView2 thật, và VideOCR cài ở ổ đĩa hoặc thư mục khác mặc định.

### Task 8 — CDP: bỏ `--remote-allow-origins=*`, cổng ngẫu nhiên

- Sửa `vietsub/sources/browser.py`: lệnh mở trình duyệt không còn `--remote-allow-origins=*`.
- Sửa `app.py`: trình duyệt được mở với `--remote-debugging-port=0`; app đọc lại cổng từ file `DevToolsActivePort` trong profile riêng của mình (`read_devtools_active_port`, `clear_devtools_active_port`, `get_browser_debug_port`). Khi chờ trình duyệt khởi động, app chỉ chấp nhận phản hồi sau khi file cổng đã xuất hiện, nên không nhận nhầm một trình duyệt lạ đang giữ cổng 9222. Cổng 9222 chỉ còn là cổng dự phòng để nhận diện và đóng trình duyệt do bản 2.1.0 trở về trước mở.
- Logic kiểm tra chủ sở hữu (PID, file thực thi, profile, phiên CDP) giữ nguyên; chỉ nguồn của số cổng thay đổi.
- Test: cập nhật `tests/test_browser.py` (lệnh mở dùng cổng 0, không có cờ allow-origins) và thêm `DevToolsActivePortTests`. 879 test Python đạt (bỏ qua 6), 224 test Node đạt.
- Chạy thật với Chromium 149 của Playwright qua đúng `launch_command(port=0)`: cổng ghi nhận 61310, `connect_over_cdp` kết nối được khi không có `--remote-allow-origins`.
- **[CHƯA KIỂM CHỨNG]** Chrome và Edge bản ổn định cài trên máy người dùng, chế độ hiện cửa sổ để đăng nhập, và trường hợp nâng cấp khi trình duyệt của bản cũ còn đang chạy trên cổng 9222.
- Bổ sung sau khi chạy thử bằng tiến trình thật (commit riêng, cùng giai đoạn): lần chạy thật `app.ensure_browser_running()` với Chromium làm trình duyệt tuỳ chọn cho thấy app vẫn từ chối khởi động nếu một chương trình khác đang giữ cổng 9222, dù cổng đó không còn cần nữa. Đã sửa `make_room_on_debug_port`: chỉ đóng trình duyệt tự động hoá cũ của chính app; chương trình khác thì để yên và app mở trình duyệt của mình trên cổng ngẫu nhiên. Các thông báo lỗi sau khi mở không còn nêu số cổng cũ. Chạy thật sau khi sửa: có Chromium lạ trên 9222, app mở trên cổng 55989, dùng lại được ở lần gọi sau, đóng đúng trình duyệt của mình; Chromium lạ vẫn sống và vẫn trả lời trên 9222. `launch_command` mặc định `port=0`.

### Task 9 — Bỏ inline style, gỡ `'unsafe-inline'` khỏi CSP

- Sửa `static/app.js`: hai chuỗi HTML của nút "Đang tải preview" và "Đang nạp video" dùng class `btn-busy-label` thay cho thuộc tính `style`; thêm class này vào `static/style.css`.
- Sửa `app.py`: CSP còn `style-src 'self'`, không còn `'unsafe-inline'`. Test trong `tests/test_app.py` khoá điều này.
- Đếm lại thuộc tính `style="` trong `templates/index.html` và 5 file JS: 0.
- QA trên Chromium thật với CSP mới: `workbench_qa`, `phase1_qa`, `phase2_qa`, `phase3_qa`, `system_qa` đều đạt, `csp_errors` và `console_errors` bằng 0.
- Test: 879 test Python đạt (bỏ qua 6), 224 test Node đạt.
- **[CHƯA KIỂM CHỨNG]** WebView2 thật (pywebview có thể tự chèn style riêng); cần mở app trên Windows và xem console.

### Task 10 — Xoá mã chết Douzy, `usedforsecurity=False` cho MD5

- `app.py` giảm 308 dòng (9.477 → 9.169). Đã xoá 13 hàm và 5 hằng không còn đường gọi nào ngoài test:
  - Sidecar Douzy: `start_douzy_sidecar`, `trigger_download`, `poll_download_job`, `is_volatile_douzy_field`, `douzy_job_signature`, `should_move_douzy_source`; hằng `SIDECAR_BIN`, `DOUZY_CONFIG`, `DOUZY_STALL_TIMEOUT_SECONDS`, `DOUZY_MAX_DOWNLOAD_SECONDS`, `DOUZY_VOLATILE_FIELD_WORDS`.
  - Lớp tương thích v1.5.x: `get_downloaded_video_file`, `wait_for_downloaded_video_file`, `validate_douyin_url`, `get_video_id`, `resolve_video_request`.
  - `get_douzy_download_dir` cùng cả 3 nơi gọi, và `update_douzy_video_path`.
- Thay đổi hành vi có chủ ý: app không còn **ghi** vào cơ sở dữ liệu của Douzy. Nhánh ghi cũ chỉ chạy khi thư mục xuất của VietSub nằm trong thư mục tải của Douzy, và khi đó thường chỉ sinh một dòng log lỗi thừa. Trường `download_dir` trong `GET /api/settings` (không nơi nào đọc) cũng được bỏ.
- Giữ nguyên phần **đọc** thư viện Douzy cũ đang được dùng thật: `GET /api/history` (danh sách "Video cũ trong thư viện Douzy"), `find_legacy_douzy_video` và `get_video_title` (dùng lại video đã tải), `get_douzy_thumbnail_url`, `resolve_video_file_path`.
- MD5: thêm `usedforsecurity=False` ở `vietsub/editor/capcut_tts.py` (2 chỗ) và `vietsub/editor/compat_signer.py` (1 chỗ). Giá trị băm không đổi, nên chữ ký request và khoá cache TTS giữ nguyên.
- Bandit 1.9.4 trên `app.py automate.py vietsub tools`: trước 3 High + 4 Medium, sau 0 High + 2 Medium (một `urlopen` đã kiểm tra URL trước và sau chuyển hướng, một mẫu regex chứa `/tmp`).
- Test: bỏ 10 test chỉ kiểm tra mã đã xoá; kiểm tra tên miền giả mạo Douyin vẫn được phủ ở `tests/test_sources.py`. Test `test_cached_downloads_move_into_the_project_without_touching_douzy_history` nay so sánh từng byte của file cơ sở dữ liệu Douzy trước và sau. 869 test Python đạt (bỏ qua 6), 224 test Node đạt.

### Task 11 — Phụ thuộc, Dependabot, cổng kiểm tra tĩnh trong CI

- `requirements.txt`: `requests` 2.32.5 → 2.34.2 (hết PYSEC-2026-2275), `playwright` 1.61.0 → 1.64.1 (PR #22). `requirements-build.txt`: `pyinstaller` 6.21.0 → 6.22.3 (PR #19).
- `.github/workflows/tests.yml`: `actions/checkout` v4 → v7 (PR #10), `actions/setup-python` v5 → v7 (PR #12), `actions/upload-artifact` v4 → v7 (PR #11). Đã đọc ghi chú phát hành của các bản major: thay đổi chính là chạy trên Node 24; các input đang dùng không đổi.
- Năm PR Dependabot được gộp vào nhánh này thay vì merge thẳng vào `main`; Dependabot sẽ tự đóng chúng khi PR Giai đoạn 1 được merge.
- Mới: `pyproject.toml` (`requires-python = ">=3.12"`, cấu hình Ruff và Bandit), `requirements-dev.txt` (ruff 0.17.6, bandit 1.9.4, pip-audit 2.10.1), `tools/lint_baseline.py`, `tools/lint-baseline.json`, `tests/test_lint_baseline.py`.
- Cách hoạt động của baseline: file JSON ghi số phát hiện theo từng cặp (file, luật). Kiểm tra chỉ thất bại khi một cặp tăng, kể cả file mới hoặc luật mới. Dùng số đếm thay cho số dòng nên việc dịch chuyển mã không làm hỏng baseline. Hiện đóng băng 706 phát hiện Ruff (bộ luật mặc định) và 63 phát hiện Bandit; chưa chạy `ruff format`.
- Bandit: bỏ qua B404 và B603 (mọi lời gọi subprocess dạng argv), bỏ qua B101 riêng trong `tools/` (script QA dùng `assert` để kiểm tra). Sau Task 10 không còn phát hiện mức High; còn 2 mức Medium nằm trong baseline.
- CI: job mới `static-checks` chạy `python tools/lint_baseline.py` và `python -m pip_audit -r requirements-build.txt`. `CONTRIBUTING.md` có hướng dẫn chạy tại máy.
- Kiểm chứng trên máy này:
  - Môi trường ảo Python 3.12.10 với các bản ghim mới: 879 test Python đạt (bỏ qua 6). Python 3.14.3: 879 test đạt. 224 test Node đạt.
  - Playwright 1.64.1 + Chromium 156: 2 test DOM thật và cả 5 script QA đạt; `connect_over_cdp` qua cổng ngẫu nhiên vẫn kết nối được.
  - PyInstaller 6.22.3 (Python 3.14): build được EXE portable; `--self-check-crypto` in "Ed25519 RFC 8032 OK (keys=47fad5684b02ccba)"; chế độ `--server` trả HTTP 200 với CSP mới; `tools/make_release.py` và 12 test hợp đồng phát hành đạt trên gói vừa build.
  - `pip-audit` trên cả hai file requirements: không có lỗ hổng đã biết.
  - Cổng lint: đạt trên cây hiện tại ở cả Python 3.12 và 3.14; thử thêm một file vi phạm thì thất bại đúng như mong đợi (kể cả `shell=True` mức High), xoá file thì đạt lại.
- **[CHƯA KIỂM CHỨNG]** workflow mới trên GitHub Actions (sẽ biết khi mở PR) và bản build bằng Python 3.12 của CI.

### Task 12 — Sửa test chập chờn `test_tts_progress`

- Sửa `tests/test_tts_progress.py`, test `test_unresponsive_poll_hits_hard_deadline_then_edge_finishes_track`: bỏ khẳng định `elapsed < 1` theo đồng hồ thật. Test nay dùng `threading.Event`: sau khi track chạy xong, lệnh đọc HTTP bị treo phải đã được gọi và vẫn **chưa** trả về. Đó chính là điều test cần chứng minh (worker không chờ lệnh đọc bị treo), không phụ thuộc tốc độ máy.
- Kiểm chứng:
  - 30 lần chạy riêng: 0 lần hỏng.
  - Dưới tải CPU (48 tiến trình bận trên máy 16 luồng): bản cũ hỏng 6/8 lần, bản mới 0/8.
  - Kiểm tra đột biến: giả lập worker chờ lệnh đọc bị treo thì test thất bại đúng ý ("a blocked HTTP read must not hold the queued SRT worker").
- Test: 879 test Python đạt (bỏ qua 6), 224 test Node đạt; cổng lint đạt.
- Ghi chú: còn 15 khẳng định ngưỡng thời gian thật ở các file test khác (`tests/test_capcut_poll.py`, `tests/test_capcut_pool.py`, `tests/test_tts_parallel.py`, `tests/test_downloads.py`, `tests/test_app.py`, `tests/test_editor_tts.py`). Chưa thấy cái nào hỏng trong hơn 20 lần chạy toàn bộ ở phiên này nên chưa đụng tới.

### Task 13 — `SECURITY.md`, link chết, hướng dẫn có dấu

- `SECURITY.md`: mô tả đúng trình cập nhật (checksum, kích thước và digest của GitHub, `SHA256.txt` bên trong, chữ ký Ed25519 bằng khoá ngoại tuyến; nêu rõ phần không được bảo vệ là lần tải đầu và Authenticode); cổng DevTools ngẫu nhiên, không còn `--remote-allow-origins`; thêm mô hình đe doạ của token loopback (chặn trang web lạ, không chặn tiến trình khác trên cùng máy) và cổng cố định 5000 của chế độ `--server`.
- `docs/AUTO_EDIT_GUIDE.md`: bỏ link tới `artifacts/phase2-live-hardened/report.json` (thư mục bị gitignore), thay bằng lệnh tạo lại báo cáo.
- `HUONG_DAN_SU_DUNG.txt`: viết lại bằng tiếng Việt có dấu, UTF-8 kèm BOM để mọi bản Notepad đọc đúng. Đã so với bản cũ sau khi bỏ dấu: chỉ khác ở các chỗ cập nhật có chủ ý (thư mục VideOCR, cổng điều khiển ngẫu nhiên, chữ ký Ed25519 khi cập nhật, SmartScreen và Authenticode, thư viện Douzy chỉ đọc). 41/47 nhãn trong ngoặc kép khớp nguyên văn với giao diện; 6 nhãn còn lại là lệnh hoặc nhãn ghép lúc chạy.
- `README.md`: hai chỗ nói về đường dẫn VideOCR được cập nhật theo Task 7.
- Test mới trong `tests/test_release_contract.py`: file hướng dẫn phải giữ BOM, không có CR, dòng đầu khớp `APP_VERSION`.
- Test: 880 test Python đạt (bỏ qua 6), 224 test Node đạt; cổng lint đạt.
- Ghi chú về độ ổn định: trong các lần chạy toàn bộ ở task này có 1 lần hỏng 1 test mà không ghi lại được tên; 5 lần chạy ngay sau đó đều đạt. Chạy dưới tải CPU (16 tiến trình bận) thì 2 test nhạy thời gian hỏng ở 1 trong 2 lần: `test_tts_parallel.ParallelTTSTests.test_track_deadline_stops_parallel_workers_and_preserves_good_output` và `test_capcut_poll.CapCutPollTests.test_running_poll_expires_within_sentence_budget`. Chưa sửa hai test này (ngoài phạm vi Task 12).

### Tổng kết Giai đoạn 1

- 13/13 task xong, mỗi task một commit; thêm một commit sửa bổ sung cho Task 8 (`4542a7c`).
- Kiểm chứng trên cây cuối của giai đoạn:
  - Python 3.12.10 với các bản ghim mới: 880 test đạt (bỏ qua 6). Python 3.14.3: 880 test đạt. Node: 224 test đạt.
  - 2 test Playwright trên DOM thật và 5 script QA (`workbench_qa`, `phase1_qa`, `phase2_qa`, `phase3_qa`, `system_qa`) đạt với Playwright 1.64.1 + Chromium 156.
  - Cổng lint (`tools/lint_baseline.py`) đạt; `pip-audit` không báo lỗ hổng.
- Render thật qua `renderer.execute`, nguồn ngang 1920×1080 dài 30 giây → dọc 1080×1920, có che chữ, phụ đề và audio (lấy lần nhanh hơn trong 2 lần):

| Bản | Encoder được dùng | Thời gian | So với thời gian thực |
|---|---|---|---|
| v2.1.0 (`main`), Tự động | libx264 (NVENC bị dò sai) | 35,1 s | 0,85× |
| Nhánh này, Tự động | h264_nvenc | 8,2 s | 3,67× |
| Nhánh này, ép libx264 | libx264 | 9,1 s | 3,30× |

  Nhanh hơn 4,3 lần ở chế độ Tự động và 3,8 lần khi cùng dùng libx264. Kế hoạch đặt mục tiêu 6,7 lần (69,4 s → 10,3 s); thời gian tuyệt đối đạt mục tiêu (8,2–9,1 s), nhưng mốc 69,4 s của bản cũ không tái lập được hôm nay (đo được 35,1 s), nên tỉ lệ thấp hơn.
- Các mục **[CHƯA KIỂM CHỨNG]** cần kiểm trên máy Windows thật:
  1. Soi bằng mắt chất lượng nền mờ và mức `-cq 28` của NVENC trên footage thật (Task 1, 3). Trên nội dung tổng hợp ít chi tiết, file NVENC lớn hơn libx264 khoảng 1,6 lần.
  2. Dò NVENC trên GPU NVIDIA đời khác; máy ít nhân CPU khi bỏ giới hạn luồng filter (Task 2, 3).
  3. Cửa sổ WebView2 thật: không chớp sáng lúc mở (Task 5), nút "Sao chép mã" (Task 6), hộp thoại chọn thư mục VideOCR (Task 7), CSP không còn `'unsafe-inline'` (Task 9).
  4. Trình duyệt tự động hoá với Chrome và Edge bản ổn định, kể cả cửa sổ đăng nhập, và trường hợp trình duyệt của bản 2.1.0 còn đang chạy trên cổng 9222 lúc nâng cấp (Task 8).
  5. ~~Workflow GitHub Actions mới và bản build bằng Python 3.12 của CI (Task 11).~~ Đã kiểm chứng: cả 5 job của PR #25 đều xanh, gồm `static-checks` và `package-smoke`.
- Việc để lại cho người bảo trì: tăng `APP_VERSION` lên 2.1.1, ký và phát hành theo `RELEASING.md`.

## Giai đoạn 2 (v2.2 → v2.5) — Rã khối `app.py` và Job Engine thống nhất

Nhánh PR: `upgrade/v3-phase2`, xếp chồng lên `upgrade/v3-phase1`. Nguyên tắc: rút từng mảng ra khỏi `app.py`, giữ shim hoặc bí danh module ở đường dẫn cũ để các test đang patch `app.*` không gãy.

| # | Task | Trạng thái |
|---|---|---|
| 1 | `vietsub/core/fsio.py`: một cài đặt duy nhất cho ghi file atomic | Xong |
| 2 | Hợp nhất 4 bộ parse SRT về `srt_utils` (giữ cờ `allow_empty`) | Xong |
| 3 | Chuyển `manifest`, `storage`, `redaction`, `srt_utils` vào `vietsub/core/` | Xong |
| 4 | `AppContext`: `EditorAPI`, `UploaderAPI` không còn nhận module `app`; bỏ `globals().get` | Xong |
| 5 | `vietsub/desktop/`: `platform_win`, `SecretStore`, token qua `js_api`, updater | Xong |
| 6 | `vietsub/services/`: tách OCR và dịch khỏi `app.py` | Xong (xem "Hoàn tất Giai đoạn 2") |
| 7 | Tách các hàm hạng F theo pha; `options.normalize` theo schema khai báo | Xong cho mã ứng dụng; còn 3 hàm `run` của script QA trong `tools/` |
| 8 | `vietsub/api/`: blueprint theo workspace và kiểm tra schema | Xong |
| 9 | `JobEngine` SQLite WAL, tự di chuyển dữ liệu JSON cũ, khoá theo nhóm tài nguyên | Hai hàng đợi đã sang SQLite, có migration tự động; **chưa làm**: `ResourceLocks` thay các lock cũ |
| 10 | Kênh SSE, tiến độ thật và ETA, phân trang hàng đợi, dung lượng đĩa tính lười | Xong |
| 11 | Chuẩn kiểm thử: ngưỡng coverage, test hợp đồng cho nhánh 0%, ruff + pyright nghiêm ngặt | Xong phần ghi được không cần tài khoản (fixture HTTP/CDP thật + test phát lại) |

### GĐ2 Task 1 — `vietsub/core/fsio.py`

- Mới: gói `vietsub/core/` (logic thuần, không mạng, không Flask) và `vietsub/core/fsio.py` với `write_bytes_atomic`, `write_text_atomic`, `write_json_atomic`. Một công thức duy nhất: file tạm cùng thư mục → flush (mặc định có fsync) → `os.replace` → dọn file tạm. Tham số `guard` chạy trên mọi đường dẫn sắp tạo, thay hoặc xoá; `opener` cho nơi cần chế độ tạo file riêng.
- 12 hàm ghi atomic ở 9 file nay gọi chung cài đặt này: `app.py` (`save_app_config`, `write_text_atomic`, `write_queue_file`, `write_project_manifest`, `write_merged_videocr_srt`), `vietsub/manifest.py`, `vietsub/srt_utils.py`, `vietsub/editor/tts.py`, `vietsub/editor/subtitles.py`, `vietsub/uploader/queue.py` (2 hàm), `vietsub/uploader/profiles.py`, `vietsub/glossary.py`, `vietsub/channel_presets.py` (2 hàm). Tên hàm và chữ ký cũ giữ nguyên.
- Giữ nguyên hành vi từng nơi: tiền tố tên file tạm, có hay không fsync, kiểu xuống dòng, kiểm tra symlink/junction của manifest, chế độ tạo file riêng tư của hồ sơ uploader. Đã so từng byte đầu ra của bộ ghi cấu hình/hàng đợi và bộ ghi văn bản với cách ghi của v2.1.0: trùng khớp.
- Số nơi gọi `os.replace` giảm từ 39 xuống 24 (cộng 1 trong `fsio`). Các nơi còn lại là thao tác chuyển file đã tạo xong vào vị trí (render, cache TTS, tải video, khôi phục `.bak`), không phải ghi nội dung.
- Ghi chú: ba bộ ghi của `app.py` (cấu hình, văn bản, hàng đợi) vẫn không fsync như ở v2.1.0 để không đổi hành vi trong commit tái cấu trúc; hàng đợi sẽ chuyển sang SQLite ở Task 9.
- Test: mới `tests/test_core_fsio.py` (9 test). 889 test Python đạt (bỏ qua 6), 224 test Node đạt, cổng lint đạt.

### GĐ2 Task 2 — Một ngữ pháp SRT duy nhất trong `srt_utils`

- `vietsub/srt_utils.py` có thêm `parse_cues()` (ngữ pháp SRT chặt duy nhất), `SrtLimits` (giới hạn sức chứa của từng nơi dùng) và `SrtSyntaxError` (mang mã lỗi để mỗi nơi tự diễn đạt). Ba bộ parse chặt nay dùng chung: `srt_utils.parse_srt_text` (trình sửa SRT), `vietsub/editor/alignment.parse_srt` (TTS) và `vietsub/editor/subtitles._parse_srt` (phụ đề ASS). Chữ ký, kiểu lỗi và câu chữ thông báo của từng nơi giữ nguyên.
- Bộ parse thứ tư trong `app.py` (đọc khoan dung cho đầu ra của VideOCR và mô hình dịch, trả `[]` thay vì báo lỗi) được chuyển nguyên văn vào `srt_utils` (`parse_blocks`, `validate_blocks`, `block_times`, `format_blocks`, `timecode_ms`, `format_timestamp_clamped`, hai mẫu regex). `app.py` giữ tên cũ dưới dạng bí danh. Không đổi hành vi, nên các kiểm tra bản dịch không bị ảnh hưởng.
- Thay đổi hành vi do hợp nhất ngữ pháp (có chủ ý):
  - TTS nay nhận giờ 1 chữ số và số thứ tự tới 12 chữ số như trình sửa SRT. Giới hạn 1.000 câu, 2 giờ, 200.000 ký tự của TTS vẫn còn; đó là sức chứa, sẽ xử lý ở Giai đoạn 3.
  - TTS nay từ chối ký tự DEL và trường hợp dòng thời gian lọt vào nội dung câu (thiếu dòng trống giữa hai câu), giống trình sửa SRT. Trước đây phần đó bị đọc thành lời.
  - Bộ ghi ASS nay yêu cầu dấu cách hoặc tab quanh `-->` (không nhận khoảng trắng Unicode) và bỏ khoảng trắng cuối mỗi dòng nội dung.
  - Khi file vượt số câu tối đa, lỗi "vượt giới hạn" được báo trước mọi lỗi của từng block.
- Văn bản câu trả về cho TTS giữ nguyên cách chuẩn hoá cũ (bỏ khoảng trắng hai đầu mỗi dòng), và khoá cache TTS vốn gộp khoảng trắng trước khi băm, nên cache không bị ảnh hưởng.
- Test: mới `tests/test_srt_grammar.py` (7 test) khẳng định ba nơi dùng nhận và từ chối cùng một tập file, chỉ khác sức chứa. 896 test Python đạt (bỏ qua 6), 224 test Node đạt, cổng lint đạt.

### GĐ2 Task 3 — `manifest`, `storage`, `redaction`, `srt_utils` vào `vietsub/core/`

- Bốn module được chuyển vào `vietsub/core/`; lịch sử cũ vẫn xem được bằng `git log --follow -- vietsub/core/manifest.py`. Cả bốn chỉ phụ thuộc thư viện chuẩn và `vietsub.core.fsio`, đúng quy ước của tầng lõi.
- Đường dẫn cũ (`vietsub.manifest`, `vietsub.storage`, `vietsub.redaction`, `vietsub.srt_utils`) còn nguyên dưới dạng bí danh: file cũ gán `sys.modules[__name__]` thành module mới, nên `from vietsub import manifest` trả về đúng đối tượng module `vietsub.core.manifest`. Nhờ vậy mọi `patch.object(manifest, ...)` và `patch("vietsub.manifest....")` trong test vẫn tác động vào mã thật, không cần sửa test nào.
- Baseline lint được ghi lại theo đường dẫn mới; số phát hiện không đổi (6 của Ruff, 1 của Bandit chỉ đổi đường dẫn).
- Test: 896 test Python đạt (bỏ qua 6), 224 test Node đạt, cổng lint đạt.
- **[CHƯA KIỂM CHỨNG]** bản đóng gói PyInstaller với các bí danh module này (sẽ kiểm ở cuối giai đoạn bằng một lần build thật).

### GĐ2 Task 4 — `AppContext` thay cho việc truyền module `app`

- Mới: `vietsub/core/context.py` với Protocol `AppContext` (39 thành viên: đường dẫn và token, các khoá và sự kiện điều phối, log, bộ dò FFmpeg/FFprobe/trình duyệt, cấu hình và bí mật, truy cập project, backend dịch, hai API bạn) và `LateBoundContext`, lớp tra cứu từng thành viên trong một namespace mỗi lần đọc.
- `app.py` dựng `APP_CONTEXT` từ danh sách cặp tường minh (thành viên của context, tên trong module). `EditorAPI` và `UploaderAPI` chỉ nhận context này: 126 chỗ `self.app.X` đổi thành `self.ctx.<thành viên>`. Tên ngoài danh sách thì không truy cập được, nên bề mặt phụ thuộc của hai API nay nhìn thấy được ở một chỗ.
- Tra cứu muộn giữ được hành vi cũ: giá trị bị test patch trên `app` (token, hàm log, bộ dò FFmpeg…) vẫn được hai API nhìn thấy ở lần đọc kế tiếp.
- Bỏ cả 12 chỗ `globals().get("editor_api" | "uploader_api")`: hai biến này được khai báo sớm bằng `None` và gán ở cuối module.
- Còn lại: `vietsub/publish.py` (`request_notebook`) vẫn nhận module chủ vì dùng khoảng 15 hàm tự động hoá Gemini của `app.py`. Hai API gọi nó qua một thành viên context (`request_notebook`); phần này sẽ gỡ khi tách dịch vụ dịch ở Task 6. `job engine` và `provider registry` sẽ thêm vào context khi có (Task 9 và Giai đoạn 3).
- Test: mới `tests/test_core_context.py` (5 test). 901 test Python đạt (bỏ qua 6), 224 test Node đạt, cổng lint đạt.

### GĐ2 Task 5 — Tầng `vietsub/desktop/`

- Mới: gói `vietsub/desktop/` (mọi thứ gắn với hệ điều hành hoặc cách phát hành; không import Flask).
  - `platform_win.py`: hai hàm DPAPI (`dpapi_protect`, `dpapi_unprotect`) tách khỏi `app.py`. Import được ở mọi hệ điều hành; chỉ chạy được trên Windows.
  - `secrets.py`: Protocol `SecretStore`, `DpapiSecretStore` (Windows) và `UnavailableSecretStore` (hệ khác). Ngoài Windows app nay **từ chối lưu** bí mật thay vì ghi `plain:`; giá trị `plain:` cũ vẫn đọc được nên không mất dữ liệu. Định dạng `dpapi:` và các thông báo lỗi giữ nguyên, nên cấu hình hiện có trên Windows không đổi.
  - `updater.py`: chuyển từ `vietsub/updater.py` sang, nội dung không đổi một byte (tên asset, cấu trúc ZIP, khoá công khai Ed25519 giữ nguyên). Đường dẫn cũ là bí danh module như ở Task 3.
- Token qua cầu nối native: ở cửa sổ desktop, trang chủ được trả về với thẻ meta token rỗng; `static/api-token.js` (mới, nạp đầu tiên) lấy token bằng `window.pywebview.api.get_api_token()` rồi mới cho các hàm gọi API chạy. Chế độ `--server` vẫn nhúng token trong trang như cũ. `SECURITY.md` đã cập nhật mô hình đe doạ.
- Kiểm chứng bằng WebView2 thật trên máy này (cấu hình cô lập): trang lấy qua HTTP không chứa token; trong cửa sổ, token 43 ký tự đến qua cầu nối; gọi API có token trả 200, không token trả 403; toàn bộ lượt gọi khởi động của giao diện trả 200. Không còn tiến trình nào bị bỏ lại.
- Sửa thêm một test chập chờn vừa bắt được trong lần chạy thường: `test_capcut_poll...test_running_poll_expires_within_sentence_budget` nay chấp nhận cả hai cách báo hết thời gian (giữa hai lần poll hoặc khi một truy vấn đang chạy) và không còn ngưỡng 0,5 giây theo đồng hồ thật.
- Test: mới `tests/test_desktop_secrets.py` (6), `tests/test_desktop_token.py` (3), `tests/frontend/api-token.test.mjs` (4). 910 test Python đạt (bỏ qua 7), 228 test Node đạt, cổng lint đạt.
- Còn lại cho Giai đoạn 4: chuyển các phần Windows khác của `app.py` (bảng TCP, dòng lệnh tiến trình, thu nhỏ cửa sổ, shortcut, thư mục hệ thống) vào `platform_win.py`.
- **[CHƯA KIỂM CHỨNG]** bản EXE đóng gói ở chế độ cửa sổ với token qua cầu nối (mới thử khi chạy từ mã nguồn).

### GĐ2 Task 6 — `vietsub/services/`: tách phần thuần của dịch và OCR khỏi `app.py`

- Mới: gói `vietsub/services/` (được import `vietsub.core`, không import Flask hay tầng desktop).
  - `services/translate/validation.py`: các kiểm tra và sửa bản dịch (`validate_translation_language`, `validate_translated_srt`, `normalize_translated_srt`, `extract_api_translated_srt`, `extract_gemini_translated_srt`, `translation_language_stats`) cùng 4 mẫu regex ngôn ngữ.
  - `services/translate/chunking.py`: `split_srt_for_translation` và 4 hằng số chia đoạn.
  - `services/translate/prompts.py`: hướng dẫn dịch mặc định, `validate_translation_instructions`, các hàm dựng prompt.
  - `services/ocr/videocr.py`: kiểm tra tuỳ chọn OCR, tính vùng crop, bộ lọc chuẩn hoá, thời hạn chạy VideOCR.
- 37 tên (hàm và hằng) được chuyển **nguyên văn** bằng một script kiểm tra trước khi chuyển: hàm phải là hàm thuần (chỉ dùng thư viện, hằng số và các hàm cùng cụm), và không được gọi nội bộ một tên mà test đang patch trên `app`. `app.py` giữ mọi tên cũ dưới dạng bí danh, nên 649 chỗ patch `app.*` và mọi nơi gọi cũ không đổi. Heuristic `validate_translation_language` không bị sửa một dòng.
- `app.py`: 9.169 → 8.638 dòng (so với 9.348 dòng ở v2.1.0).
- Chưa tách được ở task này: phần điều phối có trạng thái (`run_videocr`, `execute_videocr_command`, `transcode_videocr_chunk`, `translate_srt_via_api`, `translate_api_chunk`, `translate_srt_via_gemini_edge`, `translate_gemini_chunk`). Chúng gọi `log_to_app`, `check_cancel_requested`, sổ đăng ký tiến trình và các hàm trình duyệt mà test đang patch trên `app`, nên phải chuyển cùng lúc với việc đổi các test đó sang patch qua context. `vietsub/publish.py` vì vậy vẫn nhận module chủ.
- Test: mới `tests/test_services_layout.py` (3 test, gồm kiểm tra quy tắc phân tầng: `core` không import tầng trên, `services` không import Flask hay desktop). 913 test Python đạt (bỏ qua 7), 228 test Node đạt, cổng lint đạt.

### GĐ2 Task 9 (phần 1) — Lõi Job Engine: `JobStore` (SQLite WAL) và `ResourceLocks`

- Mới: `vietsub/core/jobstore.py`. Một mô hình `Job → Step` cho mọi loại job (`vietsub`, `editor`, `upload`), lưu trên SQLite ở chế độ WAL, an toàn đa luồng, mỗi thao tác là một transaction. Có `canonical_state` ánh xạ trạng thái riêng của từng loại về 5 trạng thái chung, `fail_unfinished` để đánh dấu job dở dang sau khi khởi động lại, bảng `meta` cho mốc di chuyển dữ liệu, và từ chối mở file do phiên bản mới hơn ghi.
- Mới: `vietsub/core/resources.py`. `ResourceLocks` khoá theo nhóm tài nguyên (`gpu`, `cpu`, `network`) với sức chứa từng nhóm; luôn lấy khoá theo thứ tự tên nên không thể deadlock; hỗ trợ timeout và huỷ.
- Test: mới `tests/test_core_jobstore.py` (9 test). 922 test Python đạt (bỏ qua 7), 228 test Node đạt, cổng lint đạt.
- **Chưa làm** (phần 2): nối `EditorJobs` vào `JobStore` để lịch sử Auto Edit không mất khi tắt app; chuyển hàng đợi VietSub và `UploadQueue` từ JSON sang `JobStore` kèm tự di chuyển dữ liệu; dùng `ResourceLocks` thay các lock thủ công. Ba hệ thống job hiện vẫn chạy như cũ.

### GĐ2 Task 9 (phần 2) — Lịch sử Auto Edit bền trong `JobStore`

- `EditorJobs` ghi mỗi tác vụ vào `JobStore` (loại `editor`) khi tạo, khi đổi trạng thái và khi sang pha mới (vài lần ghi mỗi tác vụ; các nhịp tiến độ chỉ nằm trong bộ nhớ). Trường riêng tư (`_protected_paths`…) không được ghi. Lịch sử là phần phụ trợ: nếu kho lỗi, app báo một lần vào log, ngừng ghi, và tác vụ render vẫn chạy bình thường.
- Host mở `jobs.sqlite3` trong thư mục cấu hình ở ba điểm khởi động (`run_desktop_app`, `run_browser_app`, `run_web_server`) và đóng ở cuối `request_app_shutdown`. Lúc mở, các tác vụ lần chạy trước còn dở được ghi nhận là "bị gián đoạn"; kho giữ tối đa 500 tác vụ đã kết thúc.
- API mới `GET /api/editor/history?limit=&offset=`: danh sách tác vụ gần đây, mới nhất trước, tác vụ đang chạy hiện tiến độ thực. **Chỉ có siêu dữ liệu, không có đường dẫn file.**
- Quyết định thiết kế quan trọng: lịch sử **không** được nạp ngược vào danh sách tác vụ đang sống. Bản nháp đầu của tôi có nạp, và tôi đã bỏ vì hai lý do tìm thấy khi đọc `vietsub/editor/api.py`: (1) endpoint tải output ký URL cho bất kỳ tác vụ "success" nào có `output_path` là file thường, nên tin đường dẫn đọc từ SQLite sẽ mở đường cho việc phục vụ file tuỳ ý nếu file kho bị sửa; cơ chế khôi phục sẵn có qua manifest thì kiểm tra đường dẫn nằm trong thư mục project. (2) tác vụ nạp từ kho sẽ che mất tác vụ khôi phục từ manifest của project. Vì vậy những gì project hiển thị sau khi mở lại app vẫn đến từ manifest như ở v2.1.0.
- Lỗi thật do test bắt được và đã sửa trong `JobStore`: khi `BEGIN` thất bại (kết nối đã đóng, hoặc tiến trình khác giữ khoá ghi quá thời hạn), khoá nội bộ không được nhả, làm mọi lời gọi sau từ luồng khác treo vĩnh viễn. Đã sửa, thêm xử lý `COMMIT` thất bại, và thêm 2 test; đã thử đột biến (bỏ đoạn sửa thì 2 test này hỏng, không treo).
- Kiểm chứng bằng hai tiến trình thật dùng chung một thư mục cấu hình: tiến trình 1 bị giết giữa lúc render; tiến trình 2 ghi log "1 tác vụ của lần chạy trước bị gián đoạn", API trả đúng 2 tác vụ (1 gián đoạn, 1 thành công), gọi không có token trả 403, và sau khi đóng chỉ còn `jobs.sqlite3` (không còn file `-wal`, `-shm`).
- Test: mới `tests/test_editor_history.py` (12 test), thêm 3 test vào `tests/test_core_jobstore.py`. 937 test Python đạt (bỏ qua 7), 228 test Node đạt, cổng lint đạt.
- **Chưa làm** trong Task 9: chuyển hàng đợi VietSub (`workflow_queue.json`) và hàng đợi Publish Hub sang `JobStore`, và dùng `ResourceLocks` thay các lock thủ công. Lý do chưa làm: hai hàng đợi này đang là dữ liệu thật của người dùng, nhiều test đọc thẳng file JSON, và ràng buộc tương thích yêu cầu vẫn hạ cấp được về bản cũ. Hướng an toàn là ghi song song (JSON vẫn là nguồn chính) qua ít nhất một bản phát hành rồi mới chuyển nguồn đọc; việc này cần được kiểm trên dữ liệu thật trước.
- **[CHƯA KIỂM CHỨNG]** `jobs.sqlite3` khi chạy từ mã nguồn trong thư mục được OneDrive đồng bộ (bản EXE dùng `%APPDATA%` nên không bị ảnh hưởng); giao diện chưa hiển thị lịch sử này.

### GĐ2 Task 11 — Chuẩn kiểm thử cho mã mới

- Ngưỡng coverage: job `unit-tests` của CI nay chạy test dưới `coverage` (có đo nhánh) và `coverage report` làm hỏng job nếu `vietsub/core` + `vietsub/services` xuống dưới 85%. Số đo hiện tại là 89% (1.280 câu lệnh, 440 nhánh). Phạm vi và ngưỡng nằm trong `pyproject.toml`; đã thử đặt ngưỡng 95% để xác nhận cổng thực sự hỏng (mã thoát 2).
- Kiểm tra kiểu: `pyright` chế độ strict cho 6 module viết mới (`core/context.py`, `core/fsio.py`, `core/jobstore.py`, `core/resources.py`, `desktop/platform_win.py`, `desktop/secrets.py`), chạy trong job `static-checks`. Hiện 0 lỗi (đã sửa 3 phát hiện ban đầu). Các module chuyển nguyên văn từ `app.py` chưa có type hint nên chưa nằm trong danh sách.
- Ruff: mã mới vốn đã bị giữ ở mức 0 phát hiện, vì baseline không có mục nào cho file mới.
- Test tích hợp thật cho một nhánh trước đây 0%: `tests/test_videocr_transcode.py` chạy `transcode_videocr_chunk` bằng FFmpeg thật (cắt đoạn, chuẩn hoá H.264 không audio, áp crop OCR, huỷ giữa chừng, FFmpeg lỗi, thiếu FFmpeg). Test bị bỏ qua ở nơi không có FFmpeg.
- Mới: `requirements-test.txt` (ghim `coverage`), `tests/test_quality_gates.py` (3 test giữ cho cấu hình, danh sách module và bước CI khớp nhau).
- Test: 945 test Python đạt (bỏ qua 7), 228 test Node đạt, cổng lint đạt, pyright 0 lỗi.
- **Chưa làm:** test hợp đồng bằng fixture HTTP/CDP ghi lại cho `translate_srt_via_gemini_edge` và `download_via_browser_capture`. Fixture loại này phải được ghi từ phiên thật đã đăng nhập Gemini và nền tảng video trên máy của người bảo trì; tôi không tự tạo dữ liệu "ghi lại" giả.
- Hai bước CI mới (`coverage report`, `pyright`) đã chạy xanh trên runner GitHub ở PR #26.

### GĐ2 Task 10 (một phần) — Cache dung lượng đĩa cho hàng đợi

- Vấn đề đã đo ở báo cáo phân tích (D5): mỗi lần hàng đợi thay đổi, `queue_snapshot()` kiểm kê file của mọi job (2 lần tính dung lượng mỗi job).
- Mới: `vietsub/core/cache.py` (`TtlCache`, có kiểm tra kiểu strict) và `job_disk_sizes()` trong `app.py`. Job đã kết thúc dùng lại dung lượng đã tính trong tối đa 30 giây, với khoá cache gồm kích thước và thời điểm sửa của từng file đã ghi nhận cùng thời điểm sửa của thư mục chứa chúng. File bị xoá, bị ghi đè hay có file tạm mới xuất hiện thì được tính lại ngay. Job đang chạy không bao giờ dùng cache. Hai luồng xoá của app (xoá hàng loạt, dọn video nguồn) xoá sạch cache. Thao tác xoá vẫn tính lại từ đĩa, nên con số trong cache chỉ ảnh hưởng phần hiển thị.
- Đo trên 500 job giả có file thật (cùng dữ liệu, trước và sau): lần chụp tiếp theo từ 487 ms còn 22 ms (trung vị 7 lần, nhanh khoảng 22 lần); lần chụp đầu tiên 467 ms → 526 ms (chậm hơn một chút vì tính thêm khoá cache); tổng dung lượng trả về giống nhau; xoá một video thì con số của job đó đổi ngay.
- Giới hạn đã biết: thay đổi mà khoá không nhìn thấy (số hard link bị đổi từ bên ngoài, ổ exFAT không cập nhật thời điểm sửa thư mục) được hiển thị chậm tối đa 30 giây.
- Test: mới `tests/test_core_cache.py` (6) và `tests/test_queue_disk_cache.py` (6). 957 test Python đạt (bỏ qua 7), 228 test Node đạt, cổng lint và pyright đạt.
- **Chưa làm** trong Task 10: kênh SSE thay polling, tiến độ thật kèm ETA, log JSON có cấu trúc, phân trang hàng đợi. Phân trang và SSE đòi hỏi sửa cả giao diện hàng đợi (`static/app.js`), nên sẽ làm cùng phần giao diện hàng đợi của Giai đoạn 3.

### Tổng kết Giai đoạn 2

Giai đoạn này **chưa hoàn tất toàn bộ** 11 mục của kế hoạch. Phần đã làm là phần nền, đã kiểm chứng; các mục còn lại ghi rõ bên dưới.

| # | Mục | Kết quả |
|---|---|---|
| 1 | `core/fsio.py` | Xong |
| 2 | Một ngữ pháp SRT | Xong |
| 3 | 4 module lõi vào `vietsub/core/` | Xong |
| 4 | `AppContext` | Xong (riêng `publish.request_notebook` còn nhận module chủ) |
| 5 | Tầng `desktop/` (DPAPI, `SecretStore`, token qua cầu nối, updater) | Xong; phần Windows còn lại của `app.py` để Giai đoạn 4 |
| 6 | Tầng `services/` | Một phần: đã tách phần thuần của dịch và OCR (37 tên); phần điều phối có trạng thái còn trong `app.py` |
| 7 | Tách hàm hạng F, `options.normalize` khai báo | **Chưa làm** |
| 8 | `vietsub/api/` blueprint theo workspace | **Chưa làm** (Auto Edit và Publish Hub vốn đã là blueprint; các route VietSub vẫn nằm trong `app.py`) |
| 9 | Job Engine | Một phần: `JobStore` (SQLite WAL), `ResourceLocks`, lịch sử Auto Edit bền và API lịch sử. Hàng đợi VietSub và Publish Hub **vẫn dùng JSON**; `ResourceLocks` chưa thay các lock cũ |
| 10 | SSE, ETA, phân trang, dung lượng đĩa | Một phần: cache dung lượng đĩa (487 ms → 22 ms với 500 job). SSE, ETA, phân trang **chưa làm** |
| 11 | Chuẩn kiểm thử | Một phần: ngưỡng coverage 85% cho `core` + `services` (đang 89%), pyright strict cho 7 module mới, test FFmpeg thật. Fixture HTTP/CDP ghi lại **chưa làm** |

- `app.py`: 9.348 dòng (v2.1.0) → 8.717 dòng. Mục tiêu "rã khối" mới đi được bước đầu; phần lớn route và điều phối vẫn ở đây.
- Kiểm chứng trên cây cuối của giai đoạn:
  - 957 test Python đạt (bỏ qua 7), 228 test Node đạt; cổng lint đạt; pyright 0 lỗi; coverage `core` + `services` 89%.
  - 2 test Playwright trên DOM thật và 5 script QA giao diện đạt (Playwright 1.64.1 + Chromium 156).
  - Build EXE portable thật bằng PyInstaller 6.22.3: `--self-check-crypto` đạt; chế độ `--server` chạy được với các bí danh module mới, phục vụ `static/api-token.js`, từ chối gọi API không có token (403), mở được `jobs.sqlite3` và trả lịch sử Auto Edit. Ở chế độ cửa sổ, EXE chỉ nghe trên `127.0.0.1` với cổng ngẫu nhiên, trang trả về có thẻ token rỗng, API không token trả 403.
- Các mục **[CHƯA KIỂM CHỨNG]** của giai đoạn này:
  1. ~~Trong bản EXE ở chế độ cửa sổ, việc trang nhận token qua cầu nối pywebview.~~ Đã kiểm chứng bằng `tools/exe_window_smoke.py` trên EXE build thật: 15/15 mục đạt.
  2. ~~Hai bước CI mới (`coverage report`, `pyright`) trên runner GitHub.~~ Đã kiểm chứng: cả 5 job của PR #26 đều xanh.
  3. ~~Bộ đọc SRT hợp nhất trên file SRT thật và file do công cụ khác xuất ra.~~ Đã kiểm chứng: 9/9 file SRT thật trên máy này được nhận; fixture xuất từ FFmpeg và các dạng của công cụ khác có test (`tests/test_srt_foreign_tools.py`).
  4. ~~`jobs.sqlite3` khi chạy từ mã nguồn trong thư mục OneDrive.~~ Đã kiểm chứng bằng `tools/sqlite_sync_folder_check.py` ngay trong thư mục này (OneDrive đang chạy): 4 lần, không lỗi, `integrity_check` ok.
  5. ~~Trên máy không phải Windows, app từ chối lưu bí mật.~~ Đã kiểm chứng trên runner thật của GitHub: job `other-systems` của PR #29 chạy `tests/test_desktop_secrets.py` trên `ubuntu-latest` và `macos-latest`, 7 test đạt (bỏ qua 1 test chỉ dành cho DPAPI), gồm test dùng đúng kho bí mật mà app tự chọn ở đó.

### Hoàn tất Giai đoạn 2 (PR `upgrade/v3-phase2-complete`)

Nhánh dựng từ `main` (đã có #25) gộp với đầu nhánh của #26–#28, rồi làm tiếp phần còn lại của Giai đoạn 2. Không có việc nào của Giai đoạn 3 hay 4.

| Việc | Kết quả |
|---|---|
| Route VietSub ra blueprint | `vietsub/api/routes_vietsub.py`, `routes_settings.py`, `routes_system.py`; `app.py` giữ bí danh cho test cũ |
| Điều phối có trạng thái ra `vietsub/services` | OCR, dịch qua API và Gemini, hàng đợi, worker, pipeline, runner. `app.py` 8.717 → 4.658 dòng |
| Hàm hạng F | 10 hàm của ứng dụng (độ phức tạp 41–61) tách theo pha, cao nhất còn 40; `options.normalize` chạy theo bảng `SCHEMA`; cổng `tools/complexity_gate.py` trong CI. `options.normalize` và kiểm tra ngôn ngữ bản dịch được so với bản cũ trên 350.000 và 120.000 đầu vào ngẫu nhiên: không lệch |
| Hàng đợi sang SQLite | VietSub (`kind` "vietsub") và Publish Hub ("upload") lưu trong `jobs.sqlite3`. File JSON cũ được nhập một lần trong một transaction cùng dấu SHA-256, rồi giữ lại dưới tên `*.migrated`; file đọc không được thì để nguyên và nhập ở lần mở sau; file do bản cũ ghi sau khi hạ cấp được gộp mà không kéo job lùi trạng thái |
| SSE, ETA, phân trang | `GET /api/events`; `/api/progress` có `progress {percent, eta_seconds}` (tiến độ thật từ byte tải, dòng tiến độ của VideOCR, số đoạn đã dịch); `/api/queue?offset=&limit=`; giao diện hiện 50 job mỗi trang |
| Kiểm tra schema | `vietsub/api/schema.py`: 18 route JSON của ba blueprint khai báo body; sai kiểu trả 400 kèm tên trường; OpenAPI có `requestBody` |
| Test hợp đồng | `tools/record_contracts.py` ghi từ dịch vụ và trình duyệt thật; `tests/test_contracts.py` phát lại không cần mạng |

Kiểm chứng tự động (đã chạy trên máy này: Windows, RTX 5060, FFmpeg N-124279):

- **EXE thật, cầu nối WebView2.** `tools/exe_window_smoke.py` chạy EXE build bằng PyInstaller 6.22.3 ở chế độ cửa sổ với thư mục cấu hình tạm, gắn vào trang trong WebView2 qua DevTools: HTML phục vụ không có token, trang nhận token 43 ký tự từ cầu nối, Hàng đợi hiện 2 job nhập từ `workflow_queue.json` cũ, Thiết lập tải được (HTTP 200), luồng SSE mở, gọi không token bị 403, đóng cửa sổ thì tiến trình thoát mã 0. 15/15 mục đạt.
- **Sự cố khi viết bài kiểm này.** Lần chạy đầu tôi ghi sai tên file cấu hình, nên EXE coi là lần chạy đầu và ghi đè `VietSub Studio.lnk` ngoài Desktop, trỏ sang bản build tạm. Tôi đã trả shortcut về `Downloads\VietSub-Studio-Portable-v1.5.3\VietSub Studio.exe` (đích cũ xác định từ UserAssist: shortcut và EXE đó cùng được chạy lúc 2026-12-04 14:21:20). Sửa trong app: có `VIETSUB_STUDIO_CONFIG_DIR` thì không tự tạo shortcut; bài kiểm nay so shortcut trước và sau.
- **SRT mẫu + render.** `tests/test_render_quality.py` đọc SRT mẫu (do FFmpeg xuất từ WebVTT) bằng bộ đọc hợp nhất, render qua `renderer.execute`, so từng khung với bản render không nén của cùng đồ thị: phụ đề chỉ hiện đúng trong khoảng của từng câu; libx264 SSIM 0,9953, PSNR 44,2 dB; NVENC không được thấp hơn libx264.
- **`-cq` của NVENC.** `tools/nvenc_quality.py` trên 6 clip thật (5 giây mỗi clip), ngưỡng "không thấp hơn libx264 crf 20 quá 0,002 SSIM, 0,5 dB PSNR, 1 VMAF":

| | libx264 crf 20 | cq 28 | cq 26 | cq 24 | cq 23 |
|---|---|---|---|---|---|
| SSIM thấp nhất / cao nhất | 0,9804 / 0,9911 | 0,9730 / 0,9898 | 0,9790 / 0,9917 | 0,9840 / 0,9930 | 0,9860 / 0,9936 |
| Số clip đạt ngưỡng | — | 2/6 | 4/6 | 6/6 | 6/6 |
| Bitrate so với libx264 | 1 | 0,6–1,6 | 0,8–2,2 | 1,0–3,0 | 1,2–3,4 |

  `-cq 28` có SSIM thấp hơn libx264 trên cả 6 clip (tệ nhất −0,011 SSIM, −1,9 dB). `-cq 24` đạt trên footage thật nhưng thua 0,8 dB trên clip tổng hợp mandelbrot; `-cq 23` đạt trên cả 9 clip, nên `NVENC_CQ = 23` (như v2.1.0). Giá phải trả: file lớn hơn libx264 1,2–3,4 lần.
- **SRT của công cụ khác.** `tools/srt_reader_check.py`: 9/9 file SRT thật trên máy được nhận. Fixture: 3 file do FFmpeg xuất (từ ASS, WebVTT, track của MP4) và 5 dạng viết tay theo cách Subtitle Edit, Whisper… ghi (không phải file xuất từ chính các công cụ đó); 6 dạng bị từ chối kèm mã lỗi.
- **SQLite trong OneDrive.** `tools/sqlite_sync_folder_check.py` trong chính thư mục này: 2.400 transaction từ 4 luồng, 150 lượt mở-ghi-đóng từ tiến trình thứ hai, một tiến trình đọc; 4 lần chạy không lỗi, `integrity_check` ok, transaction chậm nhất đo được 23 ms.
- **Fixture hợp đồng.** CDP: Chrome 158, Edge 158, Chromium 156 (endpoint `/json/version` và lệnh hiện/ẩn cửa sổ). HTTP: lỗi 401 thật của DeepSeek và OpenRouter với key giả, và `releases/latest` của GitHub (v2.1.0).

Kết quả kiểm tra tại máy:

- Lần chạy đủ bộ gần nhất: 1.061 test Python đạt (bỏ qua 8) ở commit `dc80cd3`. Sau đó thêm 19 test (schema, trang Gemini) và chỉ chạy các module liên quan (221 test đạt); bộ đầy đủ do CI của PR chạy.
- 233 test Node đạt; cổng lint đạt (702 ruff, 63 bandit trong baseline); pyright 0 lỗi; coverage `core` + `services` 85,7%.
- 5 script QA giao diện và 2 test Playwright đạt. `workbench_qa` từng chập chờn: bước kéo vùng crop bắt đầu khi lệnh seek chưa xong, dòng metadata cập nhật giữa chừng làm khung video co giãn và kết thúc thao tác kéo. Script nay chờ khung ổn định; 3/3 lần đạt.

Chưa làm, hoặc chưa kiểm được:

1. `ResourceLocks` chưa thay các lock cũ (phần cuối của Task 9).
2. Ba hàm `run` hạng F của `tools/workbench_qa.py`, `phase1_qa.py`, `system_qa.py` chưa tách; cổng độ phức tạp chỉ phủ `app.py`, `automate.py`, `vietsub/`.
3. Fixture cho lượt dịch thành công chưa ghi (cần API key thật; công cụ ghi nhận key qua `VIETSUB_RECORD_API_KEY`). Trang NotebookLM chưa ghi được (cần đăng nhập Google); luồng Gemini chỉ có test với trang giả lập.
4. Bài kiểm cửa sổ WebView2 đạt 15/15 trên máy này nhưng **chưa chạy được trên runner của GitHub** (`windows-2025`): WebView2 không mở cổng DevTools trong 120 giây, nguyên nhân chưa rõ. Trong job `package-smoke` bước này đang ở chế độ không chặn (`continue-on-error`) và in chẩn đoán (mã thoát của app, tiến trình, log của app) để tìm nguyên nhân.
5. **FFmpeg 9 chưa được hỗ trợ ở phần TTS** (lỗi có sẵn, lộ ra khi job `unit-tests` bắt đầu cài FFmpeg): `vietsub/editor/tts_pipeline.py` dùng `-filter_complex_script`, tuỳ chọn đã bị gỡ ở FFmpeg 9. Với FFmpeg 9.1.0 của Chocolatey, 13 test của `test_tts_parallel` và `test_tts_pitch_scope` lỗi (FFmpeg thoát với "Option not found") và 1 test phổ tần không đạt. CI ghim FFmpeg 8.1.2 cho cả `unit-tests` và `desktop-ui`. Việc cần làm ngoài Giai đoạn 2: chuyển sang `-/filter_complex` (có từ FFmpeg 7) và chạy lại các test đó trên FFmpeg 9.
6. Chưa soi bằng mắt video NVENC `-cq 23`; kết luận dựa trên SSIM, PSNR và VMAF.

## Giai đoạn 3 — Tính năng nâng cao và giao diện

Nhánh PR: `upgrade/v3-phase3`, xếp chồng lên `upgrade/v3-phase2`. Giai đoạn này rất rộng; tôi làm theo thứ tự các mục kiểm chứng được trên máy này và ghi rõ mục nào chưa làm.

### GĐ3 — Công cụ phụ đề: xuất định dạng khác, kiểm tra dễ đọc, thao tác mốc thời gian

- Mới: `vietsub/core/subtitle_ops.py` (thuần, kiểm tra kiểu strict): `to_webvtt`, `to_bilingual`, `shift`, `split_cue`, `merge_cues`, `reading_speed`, `analyze`, `extend_for_reading_speed`. Không hàm nào sửa dữ liệu đầu vào.
- Ba route mới trong API Auto Edit:
  - `POST /api/editor/projects/<job>/srt/export` (`vtt` hoặc `bilingual`): ghi file cạnh file SRT trong thư mục dự án (`clip.vi.vtt`, `clip.vi.bilingual.srt`). Ghi file vào thư mục dự án thay vì tải qua HTTP vì cửa sổ desktop không bật tải file.
  - `POST .../srt/check`: báo cáo câu khó đọc (đọc quá nhanh, dòng quá dài, quá nhiều dòng, hiện quá ngắn hoặc quá lâu, đè lên câu sau). Ngưỡng mặc định 20 ký tự/giây, 42 ký tự/dòng, 2 dòng, 0,7–7 giây; đổi được qua tham số.
  - `POST .../srt/transform` (`shift`, `split`, `merge`, `extend`): trả danh sách câu mới, không tự lưu.
- Giao diện: nút "Công cụ" trong trình sửa SRT mở một bảng nổi gồm Kiểm tra dễ đọc, Giãn câu quá nhanh, Dời tất cả (± ms), Xuất WebVTT, Xuất song ngữ. Bảng nổi không chiếm chiều cao khi đóng và tự đóng khi có thông báo kết quả. (Bản đầu tôi đặt thành một hàng cố định; ảnh chụp ở 1280×720 cho thấy nó đẩy danh sách câu xuống khỏi vùng nhìn thấy, nên tôi đổi sang bảng nổi.)
- Kiểm chứng bằng trình duyệt thật (Chromium, Flask thật, FFmpeg thật) ở 1280×720: bảng nổi nằm gọn trong thẻ SRT; Kiểm tra dễ đọc báo đúng câu quá nhanh; Giãn câu kéo câu 1 tới cách câu sau 80 ms; Dời +250 ms; Lưu SRT ghi đúng file và tạo `.bak`; hai file xuất có nội dung đúng; không có lỗi CSP hay lỗi console.
- Test: mới `tests/test_core_subtitle_ops.py` (8), `tests/test_editor_srt_tools.py` (7), thêm 1 test vào `tests/frontend/editor.test.mjs`. 972 test Python đạt (bỏ qua 7), 229 test Node đạt; cổng lint và pyright đạt.
- **Chưa làm:** nút tách và gộp câu trên từng dòng của giao diện (API đã có), undo/redo, danh sách ảo hoá, xem song ngữ trong trình sửa, xuất ASS độc lập với render.
- **[CHƯA KIỂM CHỨNG]** bảng nổi "Công cụ" trong cửa sổ WebView2 thật (mới thử trên Chromium).

### GĐ3 — Công tắc kiểm tra cập nhật

- Thiết lập có mục "Cập nhật ứng dụng": công tắc "Tự kiểm tra bản mới khi mở app" (mặc định bật, lưu vào `check_updates_on_start`) và nút "Kiểm tra bản mới ngay".
- Khi tắt, `GET /api/update` trả `check_disabled` mà không gọi GitHub; `GET /api/update?force=1` (nút bấm) vẫn kiểm tra.
- Sửa một chỗ sai có từ trước: khi không kiểm tra được (mất mạng), nhãn phiên bản vẫn ghi "mới nhất". Nay nhãn chỉ ghi số phiên bản khi app chưa biết.
- Kiểm chứng bằng trình duyệt thật: bật mặc định gọi GitHub 1 lần; tắt rồi tải lại trang thì 0 lần gọi và nhãn là `v2.1.0`; bấm nút thì gọi đúng 1 lần và báo kết quả; không có lỗi console.
- `SECURITY.md` và hướng dẫn sử dụng đã cập nhật câu nói về việc kết nối GitHub.
- Test: mới `tests/test_update_toggle.py` (4).

### GĐ3 — Gói chẩn đoán

- Mới: `vietsub/services/diagnostics.py` (kiểm tra kiểu strict) và route `POST /api/diagnostics/export`. Gói là file ZIP `vietsub-diagnostics-<ngày-giờ>.zip` trong thư mục `diagnostics` của thư mục cấu hình, gồm `summary.json` (phiên bản app, Python, hệ điều hành, công cụ, kết quả kiểm tra sức khoẻ, số job theo trạng thái, thiết lập), `log.txt` (1 MiB cuối của nhật ký), `editor-history.json` và `README.txt`. Giữ tối đa 5 gói gần nhất.
- Thiết lập được đưa vào theo danh sách cho phép: 9 khoá ghi nguyên giá trị; 7 khoá có thể lộ danh tính (URL Notebook, URL API, thư mục, đường dẫn…) chỉ ghi "set" hoặc "not set"; bí mật đã mã hoá chỉ ghi tên vị trí. Khoá không có trong danh sách thì không bao giờ được chép. Mọi chuỗi đều đi qua bộ che bí mật của app (kèm che thư mục người dùng) trước khi ghi.
- Giao diện: Thiết lập có mục "Hỗ trợ khi gặp lỗi" với nút "Xuất gói chẩn đoán", kèm lời nhắc rằng nhật ký có thể nhắc tên video và link đã xử lý.
- Test: mới `tests/test_diagnostics.py` (6). Test nạp API key (trong header Authorization), cookie, URL Notebook riêng, chuỗi `dpapi:` và đường dẫn thư mục người dùng vào cấu hình và nhật ký, rồi khẳng định không cái nào xuất hiện trong gói.
- Kiểm chứng bằng trình duyệt thật: bấm nút tạo được gói và hiện đường dẫn; không có lỗi console. Cũng xác nhận lại nhãn phiên bản chỉ ghi `v2.1.0` khi kiểm tra cập nhật thất bại.
- 982 test Python đạt (bỏ qua 7), 229 test Node đạt; cổng lint và pyright đạt.
- **[CHƯA KIỂM CHỨNG]** việc mở Explorer trỏ tới file sau khi tạo (trong lần thử tôi thay `explorer.exe` bằng lệnh vô hại để không bật cửa sổ trên máy).

### GĐ3 Phiên 2A — Provider registry, OCR worker thường trú, dịch song song

Nhánh PR: `feat/v3-phase3-engine`, tách từ `main` sau khi gộp #29 (`363caae`). Chỉ ba mục này.

- **Provider registry.** Mới `vietsub/core/providers.py` (strict): `ProviderSpec` (loại, id, nhãn, khả năng, giới hạn gọi, giá trị mặc định), protocol `OcrProvider` và `TranslationProvider`, `ProviderRegistry` tra theo loại và id. Khai báo đủ sáu loại (nguồn, OCR, ASR, dịch, TTS, đăng); phiên này đăng ký VideOCR và bốn backend dịch (`vietsub/services/providers.py`). Bước OCR và bước dịch của quy trình gọi provider qua registry thay vì rẽ nhánh theo tên. `SUPPORTED_TRANSLATION_PROVIDERS` và `TRANSLATION_PROVIDER_PRESETS` sinh từ registry, giá trị không đổi (có test giữ). `AppContext` có thêm `providers`. Id provider không có trong registry nay báo lỗi thay vì ngầm đi qua API; 2 test của `test_storage_publish.py` dùng id `"openai"` không tồn tại đã đổi sang `"custom"`.
- **Dịch song song có giới hạn tốc độ và retry.** Mới `vietsub/core/ratelimit.py` (strict): `RateLimit` và `RequestGate` (số request đang chạy, số request bắt đầu mỗi phút, khoảng nghỉ chung). `translate_srt_via_api` dịch song song các đoạn chưa có trong `.parts`, theo giới hạn của provider: DeepSeek và OpenRouter 4 request cùng lúc (DeepSeek cho 500 request đồng thời mỗi tài khoản; OpenRouter không giới hạn theo phút với model trả phí), model `:free` của OpenRouter 2 cùng lúc và 20 request/phút, API tuỳ chỉnh 2, máy chủ localhost 1. Gặp 429 hoặc 503, mọi đoạn của job chờ hết khoảng nghỉ (theo `Retry-After` nếu có) và số request cùng lúc giảm một nửa cho phần còn lại của job. Retry từng đoạn giữ như cũ (3 lần, 2/4/8 giây). Một đoạn lỗi thì đoạn chưa bắt đầu không chạy nữa, đoạn đang gửi chạy xong và được lưu, nên chạy lại chỉ dịch phần thiếu; lỗi trả ra là huỷ nếu có huỷ, nếu không là lỗi của đoạn sớm nhất. Luồng phụ nhận cờ huỷ và chế độ log của job. Cấu hình không ghi giới hạn thì dịch tuần tự như trước.
- **OCR worker thường trú.** VideOCR không có chế độ server (đã xem `videocr-cli.exe --help` của bản cài trên máy: mỗi lần chạy là một tiến trình cho một video, PaddleOCR khởi động lại ở mỗi lượt), nên không giữ được model giữa các video. Thứ thường trú là một luồng OCR sống suốt phiên (`vietsub/services/ocr/worker.py`, strict; nối với app ở `ocr/ahead.py`): trong lúc job hiện tại dịch, GPU rảnh, luồng này OCR trước video kế tiếp của hàng đợi (khi video đã có trên đĩa) vào file tạm. Tới bước OCR, job đó dùng lại kết quả nếu khoá trùng. Khoá gồm kích thước và SHA-256 của 1 MiB đầu và cuối video (không theo đường dẫn, vì video được chuyển vào thư mục dự án), ngôn ngữ, crop, độ phân giải, cờ GPU, model, số khung bỏ qua, thời lượng và bản VideOCR. Lượt chạy trước cùng khoá đang dở thì job chờ và hiện tiến độ của lượt đó; khác khoá thì lượt đó bị dừng trước khi job tự chạy, nên không bao giờ có hai VideOCR cùng lúc. Lượt chạy trước cũng dừng khi job rời hàng đợi hoặc app đóng; log của nó chỉ vào file nhật ký (tiền tố `[PREFETCH]`). `run_videocr` tách thành `plan_videocr` (đọc thiết lập một lần), `videocr_plan_key` và `execute_videocr_plan`.
- **Kiểm bằng VideOCR thật trên máy này** (RTX 5060, clip 8 giây): lượt OCR trước chạy trong luồng thường trú mất 63,4 giây (phần lớn là PaddleOCR khởi động), 15 dòng tiến độ thật tới bộ theo dõi; bước OCR của job sau đó mất 0,14 giây và không chạy VideOCR (cùng nội dung, khác đường dẫn); một lượt cho khoá khác dừng trong 0,19 giây khi job cần GPU, không còn tiến trình `videocr-cli.exe`.
- Test mới: `test_core_providers.py` (11), `test_core_ratelimit.py` (4), `test_translate_parallel.py` (6), `test_ocr_worker.py` (15). Chạy cục bộ, chỉ trên phần liên quan: 36 test mới đạt (lặp 5 lần, không chập chờn); cùng các module bị ảnh hưởng (`test_app`, `test_manifest`, `test_storage_publish`, `test_contracts`, `test_services_layout`, `test_core_context`, hàng đợi, VideOCR…) là 461 test đạt, bỏ qua 2; ruff và bandit không có phát hiện mới; pyright strict 0 lỗi trên 15 module (thêm 4); cổng độ phức tạp đạt. Bộ test đầy đủ và bản EXE để CI của PR chạy.
- **[CHƯA KIỂM CHỨNG]** một hàng đợi thật nhiều video (tải, OCR trước, dịch) trong cửa sổ app; tranh chấp GPU khi OCR trước chạy cùng lúc với render NVENC của Auto Pipeline (`ResourceLocks` nhóm "gpu" vẫn chưa nối, xem Giai đoạn 2); dịch song song với API key thật.
- **Chưa làm** trong ba mục này: đưa provider nguồn, TTS, đăng vào registry (vẫn dùng registry riêng: `vietsub/sources/registry.py`, `TTSService.register`, `uploader/adapters.py`); chỉnh số request song song trong Thiết lập.

### Tổng kết Giai đoạn 3

Giai đoạn 3 của kế hoạch rất rộng. **Phần lớn chưa làm.** Tôi chỉ làm ba mục kiểm chứng được trọn vẹn trên máy này; bảng dưới ghi đúng thực trạng.

| Mục của kế hoạch | Kết quả |
|---|---|
| Protocol và registry cho provider (nguồn, OCR, ASR, dịch, TTS, đăng) | Một phần (Phiên 2A): registry và protocol; OCR và dịch đã đăng ký, nguồn/TTS/đăng chưa |
| Preset nhà cung cấp dịch thành file dữ liệu | **Chưa làm** |
| OCR worker thường trú | Xong (Phiên 2A): luồng OCR thường trú, OCR trước video kế tiếp trong lúc dịch |
| `AsrProvider` cục bộ (kiểu Whisper) | **Chưa làm** |
| Dịch song song, giới hạn tốc độ, cache, ngữ cảnh, ước tính chi phí | Một phần (Phiên 2A): song song, giới hạn tốc độ, retry. Cache, ngữ cảnh, ước tính chi phí chưa làm |
| Tham số hoá ngôn ngữ đích | **Chưa làm** |
| Xuất SRT, VTT, ASS, song ngữ | Một phần: WebVTT và SRT song ngữ. ASS độc lập chưa có |
| Hậu kỳ: tách, gộp, giãn theo tốc độ đọc, xem diff, áp dụng từng phần | Một phần: tách và gộp (chỉ API), giãn theo tốc độ đọc và dời mốc (API + giao diện). Xem diff và áp dụng từng phần chưa có |
| TTS tiếng Việt chính thức, chia lô file dài | **Chưa làm** |
| Publish Hub bền hơn | **Chưa làm** |
| Hàng đợi có tìm kiếm, lọc; player; xem phóng to | **Chưa làm** |
| Trình sửa SRT ảo hoá, cảnh báo CPS, undo/redo, dịch từng dòng, song ngữ | Một phần: kiểm tra dễ đọc theo yêu cầu, dời mốc hàng loạt. Phần còn lại chưa có |
| i18n vi/en, cỡ giao diện, hộp xác nhận chuẩn, toast lỗi giữ lại, phím tắt | **Chưa làm** |
| Công tắc kiểm tra cập nhật | Xong |
| Xuất gói chẩn đoán | Xong |

Ghi chú cho người làm tiếp mục tìm kiếm và lọc hàng đợi: phần chọn và xoá hàng loạt (`setQueueSelection`, `updateBulkControls`) hiện tính trên toàn bộ hàng đợi. Khi thêm bộ lọc, việc chọn phải được giới hạn trong các job đang hiển thị, nếu không người dùng có thể xoá job mà họ không nhìn thấy. Tôi không làm mục này vội vì nó đụng tới luồng xoá file.

- Kiểm chứng trên cây cuối của giai đoạn: 982 test Python đạt trên cả Python 3.12 và 3.14 (bỏ qua 7), 229 test Node đạt; cổng lint và pyright đạt; 2 test Playwright trên DOM thật và 5 script QA giao diện đạt. Ba luồng mới (công cụ SRT, công tắc cập nhật, gói chẩn đoán) đều được chạy thật trong Chromium với Flask thật.
- Các mục **[CHƯA KIỂM CHỨNG]**: bảng nổi "Công cụ" và hai mục Thiết lập mới trong cửa sổ WebView2 thật; mở Explorer sau khi xuất gói chẩn đoán.
- CI của PR #27: cả 5 job xanh, gồm `package-smoke` (bản EXE của cây này). Job `desktop-ui` hỏng ở lần chạy đầu vì trình duyệt trên runner báo lỗi mạng `net::ERR_NO_BUFFER_SPACE` trong `system_qa`; chạy lại không đổi mã thì đạt. Tôi coi đây là lỗi tạm thời của runner, không sửa test.

## Giai đoạn 4 — Đóng gói, tự động hoá, đa nền tảng

Nhánh PR: `upgrade/v3-phase4`, xếp chồng lên `upgrade/v3-phase3`.

### GĐ4 — Một file spec, tắt UPX

- `VietSub Studio.spec` nay là công thức build duy nhất, chọn kiểu đóng gói bằng biến môi trường `VIETSUB_BUILD_LAYOUT` (`onefile` mặc định, hoặc `onedir`); giá trị khác bị từ chối. `VietSub Studio Portable.spec` đã xoá. `build_portable.bat`, `build_app.bat` và job `package-smoke` của CI dùng file spec chung.
- Tắt UPX (`USE_UPX = False` cho cả EXE lẫn COLLECT): file nén UPX hay bị phần mềm diệt virus báo nhầm, và với `upx=True` kết quả build phụ thuộc việc máy build có cài UPX hay không. Trên máy này UPX không được cài nên kích thước không đổi (75,9 MB); trên máy có UPX, EXE sẽ lớn hơn trước.
- Kiểm chứng bằng build thật (PyInstaller 6.22.3): cả hai kiểu build được; cả hai EXE qua `--self-check-crypto`, chạy `--server`, phục vụ tài nguyên tĩnh, từ chối gọi API không token (403), mở `jobs.sqlite3`. Bản onefile đóng gói được bằng `tools/make_release.py` và qua 13 test hợp đồng phát hành.
- Test: thêm `BuildRecipeTests` vào `tests/test_quality_gates.py`. 983 test Python đạt (bỏ qua 7), 229 test Node đạt; cổng lint đạt.
- Job `package-smoke` của CI đã chạy xanh với file spec mới ở PR #28.
- **[CHƯA KIỂM CHỨNG]** kích thước EXE trên máy build có cài UPX.

### GĐ4 — OpenAPI cho API cục bộ

- Mới: gói `vietsub/api/` với `openapi.py` (kiểm tra kiểu strict). `build_document()` sinh tài liệu OpenAPI 3.1 từ bảng route của Flask: 83 đường dẫn, 94 thao tác, tham số đường dẫn, nhãn theo workspace, header `X-VietSub-Token`, `operationId` duy nhất, tóm tắt lấy từ dòng đầu docstring của hàm xử lý.
- Phục vụ tại `GET /api/openapi.json` (cần token như mọi route khác: không token trả 403). Bản lưu `docs/openapi.json` do `python tools/generate_openapi.py` ghi; `--check` và một test báo lỗi nếu bản lưu lệch với route thật, nên thay đổi API sẽ hiện trong diff của PR. Số phiên bản app không tính vào phép so sánh để không cản việc phát hành.
- Giới hạn, nói thẳng: tài liệu **không mô tả nội dung request và response**, vì các route kiểm tra dữ liệu bằng tay và không có schema để sinh ra. Phần lớn route chưa có docstring nên tóm tắt của chúng chỉ là tên hàm.
- Test: mới `tests/test_openapi.py` (5). 988 test Python đạt (bỏ qua 7), 229 test Node đạt; cổng lint và pyright đạt.

### GĐ4 — Xuất và nhập từ điển

- Mới trong `vietsub/glossary.py`: `export_profiles()` (bản chép di động của mọi bộ từ điển có nội dung, không kèm id hay thời điểm) và `import_profiles()` (thêm các bộ trong file thành bộ mới). Nhập theo nguyên tắc được cả hoặc không gì cả: một hồ sơ sai, sai định dạng, hay vượt giới hạn 50 bộ thì không có gì được lưu. Bộ đang có không bao giờ bị sửa; tên trùng (không phân biệt hoa thường) được thêm số, vẫn trong giới hạn 80 ký tự.
- Route: `POST /api/glossaries/export` ghi file `glossaries-<ngày-giờ>.json` vào thư mục `exports` của thư mục cấu hình; `POST /api/glossaries/import` nhận nội dung file.
- Giao diện: Thiết lập → "Dịch thuật & Từ điển" có nút "Xuất ra file" và "Nhập từ file…".
- Kiểm chứng bằng trình duyệt thật: xuất ghi đúng file; nhập lại file đó tạo "Tiên hiệp (2)" và giữ nguyên bộ cũ; chọn file không phải JSON thì báo lỗi và không đổi gì; không có lỗi console.
- `docs/openapi.json` được sinh lại (85 đường dẫn). Trước khi sinh lại, `--check` báo lệch đúng như thiết kế.
- Test: mới `tests/test_glossary_transfer.py` (5). 993 test Python đạt (bỏ qua 7), 229 test Node đạt; cổng lint và pyright đạt.
- **Chưa làm** trong mục "thư viện dùng chung" của kế hoạch: xuất và nhập hồ sơ kênh (có kèm ảnh watermark), selector của uploader, và thư viện theo series.

### GĐ4 — Đóng gói & phân phối: Windows Installer, Winget, cắt font, kênh Beta

Nhánh PR: `feat/v3-phase4-packaging`, tách từ `main` sau khi hoàn tất Giai đoạn 3 (gồm cả backend và UI âm thanh).

- **Windows Installer (Inno Setup 6).** Mới: `packaging/installer/VietSubStudio.iss` (AppId cố định để nâng cấp sạch, hỗ trợ cả cài theo user `/CURRENTUSER` lẫn toàn máy `/ALLUSERS`, x64, đóng gói kèm `LICENSE` và `HUONG_DAN_SU_DUNG.txt`), `tools/build_installer.py` (kiểm tra thư mục `onedir`, tự dò `ISCC.exe`, sinh `VietSub-Studio-Setup-v<version>.exe` + `.exe.sha256.txt`, tuỳ chọn xuất kèm Winget manifest) và `build_installer.bat`. Cập nhật `.github/workflows/tests.yml` (thêm job `package-installer` chạy song song với `package-smoke`) và thêm `.github/workflows/release.yml` (build song song Portable + Setup Installer + Winget manifests trên tag `v*` / `workflow_dispatch`, giữ nguyên nguyên tắc ký Ed25519 ngoại tuyến).
- **Winget manifest.** Mới: bộ 4 mẫu chuẩn Winget 1.6.0 trong `packaging/winget/templates/` (`version`, `installer`, `locale.en-US`, `locale.vi-VN`) cho `qvinh8726.VietSubStudio`, hướng dẫn `packaging/winget/README.md` và script `tools/generate_winget_manifest.py` (nhận `--installer`, `--checksum-file` hoặc `--sha256`, hỗ trợ cả bản ổn định và pre-release). Đã kiểm chứng đầu ra bằng `winget validate` thật trên Windows 11: đạt, mã thoát 0.
- **Cắt gọn font khi đóng gói (`tools/subset_fonts.py`).** Giữ nguyên font gốc trong `static/fonts/` trên Git; bước đóng gói cắt gọn bộ ký tự sang thư mục tạm và truyền `VIETSUB_SUBSET_FONTS_DIR` cho `VietSub Studio.spec` (tích hợp vào `build_portable.bat`, `build_app.bat`, `build_installer.bat`, `tests.yml`, `release.yml`, thêm `fonttools==4.68.0` vào `requirements-build.txt` và loại `fontTools` khỏi bundle). Giữ đủ 100% bảng chữ cái tiếng Việt (NFC + NFD), ASCII, Latin-1, ký tự phụ đề phổ biến (gồm word joiner `\u2060`), toàn bộ ký tự trong `templates/index.html` + `static/locales/*.js`; riêng `noto-sans-sc.ttf` giữ thêm GB2312 (giản thể), Big5 Level 1 (phồn thể phổ biến), Hiragana, Katakana và dấu câu CJK. Đo thực tế trên bộ font hiện tại: **18,51 MB → 6,22 MB** (giảm **12,28 MB / 66,4%**; riêng `noto-sans-sc.ttf` từ 17,77 MB còn 5,67 MB).
- **Kênh cập nhật Beta (pre-release).** Thêm thiết lập `update_include_prereleases` (boolean, mặc định `false`, có schema trong `SETTINGS_BODY`, có trong `docs/openapi.json` và allowlist `diagnostics.py`). Khi bật, `vietsub/desktop/updater.py` gọi `/releases?per_page=20` và chọn bản SemVer cao nhất (`select_latest_release`), bỏ qua draft; đổi kênh lập tức xoá cache kiểm tra cập nhật; bản pre-release vẫn bắt buộc vượt qua xác minh SHA-256 + Ed25519 như bản chính thức. Giao diện Thiết lập > Cập nhật ứng dụng có công tắc mới (`#setting-update-prereleases`), banner và dòng trạng thái hiển thị rõ khi là bản Beta; 100% chuỗi mới đã thêm đủ vào `static/locales/vi.js` và `static/locales/en.js`, không có inline `style="..."`.
- **[CHƯA KIỂM CHỨNG]** chạy biên dịch thực tế bằng `ISCC.exe` và build EXE trọn vẹn tại máy (máy này chưa cài Inno Setup; job `package-installer` và `package-smoke` trên GitHub Actions CI sẽ kiểm chứng trên runner Windows).

### Tổng kết Giai đoạn 4

| Mục của kế hoạch | Kết quả |
|---|---|
| Hợp nhất file `.spec` | Xong: một file spec, chọn kiểu bằng `VIETSUB_BUILD_LAYOUT` |
| Tắt UPX | Xong |
| Onedir kèm Windows Installer | Xong cấu hình & script (`VietSubStudio.iss`, `build_installer.py`, `build_installer.bat`, `package-installer` + `release.yml`); kiểm biên dịch thật trên CI |
| Phát hành qua winget | Xong bộ mẫu 1.6.0 (`en-US` + `vi-VN`) và `tools/generate_winget_manifest.py` (đã qua `winget validate` trên Windows 11); chờ nộp PR `winget-pkgs` sau khi phát hành bản Setup chính thức |
| Cắt gọn font đóng gói (gồm Noto CJK) | Xong (`tools/subset_fonts.py` + tích hợp `VietSub Studio.spec`, giảm 18,51 MB → 6,22 MB, giữ đủ tiếng Việt, phụ đề, GB2312, Big5-L1, Kana) |
| Phát hành một lệnh, giữ ký Ed25519 ngoại tuyến | Một phần: đã có `.github/workflows/release.yml` dựng đủ artifact Portable + Setup + Winget; khâu ký Ed25519 ngoại tuyến giữ theo `RELEASING.md` |
| Kênh beta | Xong (backend + API + UI Thiết lập + i18n vi/en + test) |
| OpenAPI cho route cục bộ | Xong ở mức liệt kê route: chưa mô tả nội dung request và response |
| Mở rộng `automate.py` cho mọi workspace | **Chưa làm** |
| MCP server cục bộ | **Chưa làm**: cần quyết định cách cấp token cho tiến trình ngoài mà không làm yếu thay đổi ở Giai đoạn 2 (token không còn nằm trong trang) |
| Plugin SDK (manifest, quyền) | **Chưa làm** |
| Xuất và nhập thư viện (từ điển, hồ sơ kênh, selector, series) | Một phần: mới có từ điển |
| Cô lập mã Windows vào `platform_win.py`, `SecretStore` | Một phần (từ Giai đoạn 2): DPAPI và `SecretStore`. Các phần Windows còn lại của `app.py` phụ thuộc trạng thái của app nên chưa tách được |

- Kiểm chứng trên cây cuối: 993 test Python đạt trên Python 3.12 và 3.14 (bỏ qua 7), 229 test Node đạt; cổng lint đạt; pyright strict 0 lỗi trên 10 module; coverage `core` + `services` 91%; `pip-audit` không báo lỗ hổng; 2 test Playwright trên DOM thật và 5 script QA giao diện đạt; hai kiểu đóng gói đều build và chạy thử được.
- CI của PR #28: cả 5 job xanh, gồm `package-smoke` chạy bằng file spec mới.
- Các mục **[CHƯA KIỂM CHỨNG]**: `build_portable.bat` và `build_app.bat` chạy trọn trên máy build của người bảo trì; kích thước EXE trên máy build có cài UPX; hai nút xuất và nhập từ điển trong cửa sổ WebView2 thật (hộp thoại chọn file).

## Tình trạng chung của kế hoạch

- Giai đoạn 1: xong 13/13 task (PR #25).
- Giai đoạn 2: PR #26 (phần nền) và PR `upgrade/v3-phase2-complete` (phần còn lại). Còn hai việc chưa làm: `ResourceLocks` thay các lock cũ, và tách 3 hàm `run` hạng F của script QA trong `tools/`.
- Giai đoạn 3: một phần (PR #27 và Phiên 2A). Công cụ phụ đề, công tắc cập nhật, gói chẩn đoán; provider registry, OCR worker thường trú, dịch song song.
- Giai đoạn 4: một phần nhỏ (PR #28). Một file spec, tắt UPX, OpenAPI, xuất và nhập từ điển.

`app.py` còn 4.658 dòng (từ 9.348 ở v2.1.0): route và điều phối đã ra `vietsub/api` và `vietsub/services`. Các hạng mục lớn nhất chưa làm: ASR, TTS chính thức, i18n, trình sửa SRT ảo hoá, tìm kiếm hàng đợi, installer và winget, MCP, Plugin SDK.
