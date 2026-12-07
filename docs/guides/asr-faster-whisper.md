# Hướng dẫn Nhận dạng Giọng nói cục bộ (ASR) với `faster-whisper`

> Áp dụng cho **VietSub Studio v3.0.0+**. Xem thêm [README](../../README.md) · [Thiết lập TTS chính thức](official-tts-setup.md) · [Khắc phục sự cố v3.0.0](troubleshooting-v3.md).

Từ phiên bản **v3.0.0**, VietSub Studio tích hợp bộ nhận dạng giọng nói cục bộ **ASR (`faster-whisper` trên CTranslate2)** để tạo phụ đề SRT trực tiếp từ track âm thanh của video — đặc biệt hữu ích với video **không có phụ đề cứng (hardsub)** hoặc chữ trên hình quá mờ/che khuất.

---

## 1. Cách hoạt động trong VietSub Studio

ASR chạy theo cơ chế tiến trình con tách biệt để giữ bộ cài Portable gọn nhẹ và không nạp model trực tiếp trong nhân Flask:

1. **Tách âm thanh bằng FFmpeg:** Ứng dụng dùng `ffmpeg` trong `PATH` giải mã track âm thanh đầu tiên (`0:a:0`) sang định dạng chuẩn Whisper **WAV 16 kHz, mono, PCM 16-bit (`pcm_s16le`)** trong thư mục tạm hệ thống (`vietsub-asr-audio-*`, tách khỏi thư mục dự án để tránh OneDrive đồng bộ file tạm lớn).
2. **Nhận dạng trong Python runtime tùy chọn:** Một tiến trình con chạy `faster-whisper` nạp model (tự tải lần đầu từ Hugging Face hoặc đọc thư mục model có sẵn trên máy) và ghi từng đoạn nhận dạng theo định dạng JSON-lines để thanh tiến độ hiển thị `%` thực tế.
3. **Chuẩn hóa & ghi SRT nguyên tử:** Các đoạn thoại được lọc ký tự điều khiển, chuẩn hóa Unicode NFC, tự động ngắt câu dài theo dấu câu (tối đa **84 ký tự** với chữ Latin/Việt, **32 ký tự** với chữ CJK), bảo đảm thời lượng hiển thị tối thiểu **400 ms**, không chồng mốc thời gian và ghi nguyên tử ra file `.srt`.

---

## 2. Yêu cầu chuẩn bị

- **FFmpeg** đã có trong `PATH` (kiểm tra bằng `ffmpeg -version`).
- **Python 3.12+ (x64)** làm runtime ngoài (`editor_runtime_python`).
  - **Bản Portable / Installer EXE:** Bắt buộc chỉ định đường dẫn tuyệt đối tới `python.exe` bên ngoài (EXE đóng gói không thể chạy vai trò Python interpreter).
  - **Chạy từ mã nguồn (`.venv`):** Có thể cài trực tiếp vào chính `.venv` đang chạy (khi để trống `editor_runtime_python`, ứng dụng dùng `sys.executable`).
- **Kết nối mạng ở lần tải model đầu tiên** (hoặc tải sẵn thư mục model CTranslate2 nếu muốn chạy hoàn toàn ngoại tuyến).

---

## 3. Bước 1 — Cài đặt runtime `faster-whisper`

### Khuyến nghị: Tạo một môi trường Python riêng cho runtime AI

Mở **PowerShell** và tạo thư mục venv cố định (ví dụ `C:\VietSub-Runtime`):

```powershell
py -3.12 -m venv C:\VietSub-Runtime
& "C:\VietSub-Runtime\Scripts\python.exe" -m pip install --upgrade pip
```

*(Nếu bạn cài Python trực tiếp tại `C:\Python312\python.exe`, thay đường dẫn tương ứng trong các lệnh dưới đây.)*

### Trường hợp A — Chạy bằng CPU (máy không có GPU NVIDIA)

```powershell
& "C:\VietSub-Runtime\Scripts\python.exe" -m pip install faster-whisper
```

### Trường hợp B — Tăng tốc bằng GPU NVIDIA (CUDA)

Cần GPU NVIDIA hỗ trợ CUDA và **driver NVIDIA mới nhất**. Trên Windows, `faster-whisper` (CTranslate2) cần thư viện runtime **CUDA 12 (`cublas`)** và **cuDNN 9**. Cách cài gọn nhất mà không cần tải trọn bộ CUDA Toolkit:

```powershell
& "C:\VietSub-Runtime\Scripts\python.exe" -m pip install faster-whisper nvidia-cublas-cu12 nvidia-cudnn-cu12
```

Kiểm tra nhanh trong PowerShell xem runtime đã nhận `faster-whisper` chưa:

```powershell
& "C:\VietSub-Runtime\Scripts\python.exe" -c "import faster_whisper, ctranslate2; print('faster-whisper OK, CUDA devices:', ctranslate2.get_cuda_device_count())"
```

> **Mẹo về cơ chế tự dự phòng GPU:** Khi để `asr_device = "auto"`, nếu máy có GPU nhưng thiếu DLL CUDA (`cublas`/`cudnn`/`nvrtc`), worker sẽ **tự động phát hiện lỗi GPU và chuyển sang chạy lại bằng CPU (`int8`)** kèm cảnh báo trong nhật ký thay vì làm hỏng job.

### Gắn Python runtime vào VietSub Studio

1. Vào workspace **Auto Edit** → mục **Runtime** (hoặc **Thiết lập → Runtime Auto Edit**).
2. Nhập đường dẫn tuyệt đối tới `python.exe` vừa cài, ví dụ:
   ```text
   C:\VietSub-Runtime\Scripts\python.exe
   ```
3. Mở **Thiết lập → Chung → Nguồn phụ đề & Nhận dạng giọng nói (ASR)** và bấm **Kiểm tra runtime ASR**.
   - Nếu hợp lệ, trạng thái hiển thị đã có `faster-whisper` trong runtime.
   - Nút **Sao chép** bên cạnh ô `python -m pip install faster-whisper` chỉ sao chép lệnh vào clipboard, không tự chạy `pip`.

---

## 4. Bước 2 — Bật `subtitle_source = "asr"` trong Thiết lập (cho hàng đợi VietSub)

Khi bật tùy chọn này, mọi job mới chạy trong workspace **VietSub** sẽ dùng ASR bóc băng trực tiếp ra `<TenDuAn>.raw.srt` thay cho bước OCR của VideOCR (không cần vẽ khung crop OCR), sau đó tiếp tục bước dịch thuật như bình thường.

### Thao tác trên giao diện

1. Mở **Thiết lập** → tab **Chung** → mục **Nguồn phụ đề & Nhận dạng giọng nói (ASR)**.
2. Tại **Nguồn phụ đề cho job VietSub**, chọn **ASR (faster-whisper — nhận dạng giọng nói)** (tương ứng `subtitle_source = "asr"`).
3. Cấu hình các tham số chính:

| Mục trên giao diện | Khóa cấu hình / API | Mặc định | Giá trị hợp lệ & Giải thích |
|---|---|---|---|
| **Nguồn phụ đề cho job VietSub** | `subtitle_source` | `ocr` | `ocr` (VideOCR đọc chữ trên khung hình) hoặc `asr` (`faster-whisper` bóc băng từ giọng nói) |
| **Model Whisper** | `asr_model` | `small` | Tên model (`tiny`, `base`, `small`, `medium`, `large-v3`, `large-v3-turbo`, `distil-large-v3`), repo Hugging Face (`Systran/faster-whisper-small`) hoặc đường dẫn tuyệt đối tới thư mục model trên máy |
| **Ngôn ngữ nhận dạng** | `asr_language` | `""` (Tự nhận) | Để trống để lấy theo ngôn ngữ nguồn của job VietSub (`ch` → `zh`, `en`, `ja`, `ko`, `vi`) hoặc tự nhận; có thể ép cứng mã ISO 2–3 ký tự (`zh`, `vi`, `en`, `ja`, `ko`) |
| **Thiết bị chạy** | `asr_device` | `auto` | `auto` (ưu tiên CUDA, tự fallback CPU `int8`), `cpu`, hoặc `cuda` (bắt buộc GPU) |
| **Kiểu tính toán** | `asr_compute_type` | `auto` | `auto`, `default`, `int8`, `int8_float16`, `int8_float32`, `float16`, `float32` |
| **Lọc khoảng lặng (VAD)** | `asr_vad_filter` | `true` | Bật Silero VAD để hạn chế nhận dạng nhầm nhạc nền hoặc đoạn im lặng |
| **Chỉ dùng model đã có trên máy** | `asr_local_files_only` | `false` | Bật để chặn tải model từ internet khi chạy ngoại tuyến |
| *(Nâng cao qua API/config)* | `asr_beam_size` | `5` | Số nguyên `1–10`; giá trị lớn hơn kỹ hơn nhưng chậm hơn |
| *(Nâng cao qua API/config)* | `asr_model_dir` | `""` | Đường dẫn tuyệt đối tới thư mục lưu cache model Whisper (nếu không muốn dùng cache mặc định của Hugging Face) |

4. Lưu thiết lập và chạy hàng đợi VietSub như thông thường.

### Ví dụ cấu hình thực tế qua API cục bộ (`POST /api/audio/settings`)

Nếu bạn vận hành qua chế độ `--server` hoặc viết script tự động hóa (thay `<TOKEN>` bằng `X-VietSub-Token` của phiên đang chạy):

```powershell
$headers = @{
    "X-VietSub-Token" = "<TOKEN>"
    "Content-Type"    = "application/json"
}

# 1. Kiểm tra runtime ASR
Invoke-RestMethod -Uri "http://127.0.0.1:5000/api/asr/status" -Headers $headers

# 2. Bật subtitle_source = "asr" kèm cấu hình GPU + thư mục model riêng
$body = @{
    subtitle_source      = "asr"
    asr_model            = "large-v3-turbo"
    asr_language         = "zh"
    asr_device           = "auto"
    asr_compute_type     = "float16"
    asr_beam_size        = 5
    asr_vad_filter       = $true
    asr_model_dir        = "D:\Models\faster-whisper"
    asr_local_files_only = $false
} | ConvertTo-Json

Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:5000/api/audio/settings" -Headers $headers -Body $body
```

> **Lưu ý kiểm tra hợp lệ:** `POST /api/audio/settings` kiểm tra toàn bộ trường trước khi ghi vào `app_config.json`; nếu chỉ một trường sai định dạng (ví dụ `asr_model_dir` không phải đường dẫn tuyệt đối hoặc `asr_beam_size` ngoài `1–10`), API trả `400` và không ghi thay đổi nào.

---

## 5. Bước 3 — Chạy action `asr` độc lập trong Auto Edit

Khi bạn muốn giữ `subtitle_source = "ocr"` cho hàng đợi chung, nhưng cần bóc băng giọng nói riêng cho một dự án đang mở trong **Auto Edit**:

### Thao tác trên giao diện

1. Chuyển dự án sang workspace **Auto Edit** (video nguồn phải có track âm thanh).
2. Ở bảng Inspector bên phải, chọn tab **Âm thanh** → mở nhóm **Âm thanh & giọng đọc**.
3. Bấm nút **Bóc băng giọng nói (ASR → SRT)**.
4. Theo dõi tiến độ ở thanh dưới cùng (tách âm thanh → nạp model Whisper → nhận dạng từng đoạn `%` → hoàn tất). Bạn có thể bấm **Huỷ tác vụ** bất kỳ lúc nào; file SRT dở dang sẽ không được xuất ra.
5. Khi hoàn tất, ứng dụng ghi file phụ đề mới ngay trong thư mục dự án theo mẫu:
   ```text
   <ten-video>.asr.<10-ky-tu-task-id>.srt
   ```
   - File `.raw.srt` và `.vi.srt` hiện có của dự án **không bị ghi đè**.
   - Thanh kết quả hiển thị đường dẫn file, số câu nhận dạng được, mã ngôn ngữ phát hiện và liên kết mở/tải SRT.

### Ví dụ gọi action `asr` qua API cục bộ (`POST /api/editor/jobs`)

```powershell
$body = @{
    job_id = "<project_job_id>"
    action = "asr"
} | ConvertTo-Json

Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:5000/api/editor/jobs" -Headers $headers -Body $body
```

API trả mã `202 Accepted` kèm `id` của tác vụ để theo dõi tiến độ tại `GET /api/editor/jobs/<task_id>`. Khi tác vụ hoàn tất, hãy lấy **nguyên giá trị `output_url`** trả về trong JSON của `GET /api/editor/jobs/<task_id>` (đã bao gồm tham số ký HMAC `?signature=...`, dạng `/api/editor/jobs/<task_id>/output?signature=<hmac>`) để tải tệp SRT kết quả — endpoint `/api/editor/jobs/<task_id>/output` sẽ từ chối truy cập nếu thiếu hoặc sai `?signature=`.

---

## 6. Mẹo chọn model Whisper theo cấu hình máy

Bảng tham chiếu cho các model được liệt kê sẵn trong VietSub Studio:

| Model | Dung lượng xấp xỉ | Cấu hình đề xuất | `asr_device` / `asr_compute_type` gợi ý | Ghi chú sử dụng |
|---|---:|---|---|---|
| `tiny` | ~75 MB | Máy văn phòng chỉ có CPU (4–8 GB RAM) | `cpu` / `int8` | Cực nhanh, chỉ nên dùng thử luồng hoặc tiếng Anh phát âm rõ; dễ sai dấu với tiếng Việt/Trung |
| `base` | ~145 MB | Laptop CPU 4 nhân (8 GB RAM) | `cpu` / `int8` | Nhanh, chất lượng tạm ổn cho tiếng Anh; tiếng Trung/Nhật/Hàn vẫn còn lỗi từ đồng âm |
| `small` *(mặc định)* | ~480 MB | CPU tầm trung (8–16 GB RAM) hoặc GPU 4 GB VRAM | CPU: `int8` · GPU: `int8_float16` | **Điểm cân bằng tốt nhất** để bắt đầu cho cả CPU và GPU phổ thông |
| `medium` | ~1,5 GB | CPU nhiều nhân (16 GB RAM) hoặc GPU 6 GB VRAM | GPU: `float16` hoặc `int8_float16` | Độ chính xác cao hơn rõ rệt ở tiếng Trung/Nhật/Hàn/Việt |
| `large-v3-turbo` | ~1,6 GB | GPU NVIDIA 6–8 GB VRAM | `cuda` hoặc `auto` / `float16` | **Khuyên dùng khi có GPU:** nhanh hơn nhiều so với `large-v3` mà giữ sát độ chính xác đa ngôn ngữ |
| `large-v3` | ~3,1 GB | GPU NVIDIA 8–10 GB+ VRAM (hoặc 6 GB với `int8_float16`) | `cuda` hoặc `auto` / `float16` (hoặc `int8_float16`) | Chính xác nhất cho hội thoại nhanh, nhiều giọng vùng miền hoặc nền âm thanh phức tạp |
| `distil-large-v3` | ~1,5 GB | GPU 6 GB VRAM hoặc CPU mạnh | `auto` / `float16` hoặc `int8` | Tối ưu riêng cho **tiếng Anh**; không khuyến nghị cho video tiếng Trung hoặc tiếng Việt |

### Mẹo thực tế để tăng chất lượng & tốc độ

- **Chỉ định rõ ngôn ngữ nguồn khi biết trước:** Nếu video có đoạn nhạc intro dài hoặc pha nhiều tiếng Anh ở đầu, chọn cố định `asr_language` (`zh`, `en`, `ja`, `ko`, `vi`) thay vì để tự nhận để tránh nhận nhầm ngôn ngữ.
- **Tắt VAD khi lời thoại rất nhỏ:** Mặc định `asr_vad_filter = true` giúp loại nhạc nền; nếu video có giọng nói thì thầm/nhỏ bị bỏ sót câu, hãy thử tắt tùy chọn này.
- **Chạy hoàn toàn ngoại tuyến:** Sau lần đầu tải model về `asr_model_dir` (hoặc tải sẵn thư mục CTranslate2 vào ổ đĩa và nhập đường dẫn thư mục vào `asr_model`), bật **Chỉ dùng model đã có trên máy** (`asr_local_files_only = true`) để không phụ thuộc Hugging Face.
- **Tránh tranh chấp VRAM:** Khi dùng `large-v3` trên GPU 6–8 GB VRAM, tránh bật render NVENC song song hoặc hạ `asr_compute_type` xuống `int8_float16`.

Gặp sự cố về CUDA, thiếu DLL hoặc tải model? Xem mục [Lỗi CUDA / ASR trong hướng dẫn khắc phục sự cố](troubleshooting-v3.md#cuda-asr).
