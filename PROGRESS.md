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
| 3 | Dò NVENC 256×256, hiện encoder trên UI, cân `-cq` | Chưa làm |
| 4 | Tích hợp PR #24, xử lý PR #23 | Chưa làm |
| 5 | Tương phản WCAG AA, nền cửa sổ native | Chưa làm |
| 6 | Dữ liệu thô trên UI Publish Hub và Auto Edit | Chưa làm |
| 7 | Tự dò và chọn đường dẫn VideOCR | Chưa làm |
| 8 | CDP: bỏ `--remote-allow-origins=*`, cổng ngẫu nhiên | Chưa làm |
| 9 | Bỏ inline style, gỡ `'unsafe-inline'` khỏi CSP | Chưa làm |
| 10 | Xoá mã chết Douzy, `usedforsecurity=False` cho MD5 | Chưa làm |
| 11 | `requests>=2.33.0`, Dependabot, pip-audit, bandit, ruff baseline, `pyproject.toml` | Chưa làm |
| 12 | Sửa test chập chờn `test_tts_progress` | Chưa làm |
| 13 | `SECURITY.md`, link chết, `HUONG_DAN_SU_DUNG.txt` có dấu | Chưa làm |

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
