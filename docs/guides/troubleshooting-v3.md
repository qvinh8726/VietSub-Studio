# Khắc phục sự cố VietSub Studio v3.0.0

> Áp dụng cho **VietSub Studio v3.0.0+**. Xem thêm [README](../../README.md) · [Hướng dẫn ASR (`faster-whisper`)](asr-faster-whisper.md) · [Thiết lập TTS chính thức](official-tts-setup.md).

Tài liệu này tổng hợp các lỗi phổ biến nhất khi nâng cấp và vận hành **VietSub Studio v3.0.0**, kèm lệnh chẩn đoán và cách xử lý nhanh.

---

## Mục lục nhanh

1. [Cách ly dữ liệu bằng `VIETSUB_STUDIO_CONFIG_DIR` & xuất Gói chẩn đoán](#config-isolation)
2. [Chuyển đổi hàng đợi cũ sang SQLite (`jobs.sqlite3`) & lỗi khóa dữ liệu](#sqlite-queue)
3. [Lỗi FFmpeg 8/9, `PATH` và GPU NVENC](#ffmpeg-nvenc)
4. [Lỗi CUDA & Nhận dạng giọng nói ASR (`faster-whisper`)](#cuda-asr)
5. [Lỗi mạng, rate-limit dịch thuật & TTS chính thức](#network-ratelimit)

---

<a id="config-isolation"></a>
## 1. Cách ly dữ liệu bằng `VIETSUB_STUDIO_CONFIG_DIR` & xuất Gói chẩn đoán

### Khi nào nên cách ly thư mục cấu hình?

- Muốn **chạy thử bản mới song song bản đang dùng** mà không làm xáo trộn hàng đợi, thiết lập, profile trình duyệt hay shortcut Desktop.
- Muốn tách môi trường giữa nhiều kênh/dự án hoặc thử tái hiện lỗi trên cấu hình sạch.
- Muốn chuyển dữ liệu cấu hình ra khỏi thư mục đang được đồng bộ đám mây (OneDrive / Google Drive).

### Cách đặt biến môi trường trong PowerShell

Mặc định, bản EXE lưu cấu hình tại `%APPDATA%\VietSub Studio`, còn chạy từ mã nguồn lưu ngay tại thư mục repo. Đặt `VIETSUB_STUDIO_CONFIG_DIR` (và tùy chọn `VIETSUB_STUDIO_DOWNLOAD_DIR`) trước khi khởi động:

```powershell
$env:VIETSUB_STUDIO_CONFIG_DIR   = "D:\VietSub-Sandbox\config"
$env:VIETSUB_STUDIO_DOWNLOAD_DIR = "D:\VietSub-Sandbox\downloads"

# Khởi chạy bản Portable EXE
& ".\VietSub Studio\VietSub Studio.exe"

# Hoặc khởi chạy từ mã nguồn
# python app.py
```

**Những gì được cách ly hoàn toàn trong `VIETSUB_STUDIO_CONFIG_DIR`:**

- `app_config.json`, `glossaries.json`, `channel_presets.json`
- Cơ sở dữ liệu hàng đợi & lịch sử `jobs.sqlite3`
- Nhật ký `vietsub-studio.log`, khóa chống mở trùng instance
- Profile trình duyệt tự động hóa (`chrome_debug_profile`, `edge_debug_profile`, `custom_browser_profile`) và thư mục `uploader/` của Publish Hub
- Thư mục `diagnostics/` và `exports/`
- **Bảo vệ shortcut Desktop (mới ở v3.0.0):** Khi có `VIETSUB_STUDIO_CONFIG_DIR`, bản EXE **không tự tạo hay ghi đè shortcut `VietSub Studio.lnk` ngoài Desktop** của bản cài chính.

> **Lưu ý về DPAPI khi sao chép cấu hình:** Các bí mật lưu dạng `dpapi:` trong `app_config.json` chỉ giải mã được trên **cùng máy và cùng tài khoản Windows**. Nếu chuyển sang máy khác, bạn cần nhập lại API key dịch thuật/TTS trong Thiết lập.

### Xuất Gói chẩn đoán trước khi báo lỗi

Thay vì gửi tay `app_config.json` hay log gốc (dễ lộ khóa bí mật/cookie/đường dẫn cá nhân), hãy dùng công cụ tích hợp sẵn:

1. Mở **Thiết lập → Chung → Hỗ trợ khi gặp lỗi → Xuất gói chẩn đoán** (`POST /api/diagnostics/export`).
2. Ứng dụng tạo file `vietsub-diagnostics-<ngày-giờ>.zip` trong `<CONFIG_DIR>\diagnostics\` (giữ tối đa 5 gói gần nhất), gồm `summary.json`, 1 MiB cuối của `log.txt`, `editor-history.json` và `README.txt`.
3. Toàn bộ API key, cookie, chuỗi `dpapi:`, URL nhạy cảm và đường dẫn thư mục người dùng đều đã được che tự động. Trước khi đăng Issue công khai, bạn vẫn nên rà nhanh tên video/link nguồn trong `log.txt` nếu đó là dự án riêng tư.

---

<a id="sqlite-queue"></a>
## 2. Chuyển đổi hàng đợi cũ sang SQLite (`jobs.sqlite3`) & lỗi khóa dữ liệu

### Cơ chế chuyển đổi tự động v2.1.x → v3.0.0

- Lần đầu khởi động v3.0.0, ứng dụng tự động nhập một lần toàn bộ job từ `workflow_queue.json` (VietSub) và `upload_queue.json` (Publish Hub) vào **`jobs.sqlite3`** (chế độ SQLite WAL) trong một transaction kèm mã băm SHA-256 chống nhập lặp.
- Sau khi nhập thành công, hai file JSON cũ được giữ lại làm bản sao lưu với đuôi `.migrated`:
  - `workflow_queue.json.migrated`
  - `upload_queue.json.migrated`
- Lịch sử tác vụ Auto Edit cũng được lưu bền trong `jobs.sqlite3` (tối đa 500 tác vụ đã kết thúc). Nếu ứng dụng bị tắt đột ngột khi đang render, lần mở lại sẽ ghi nhận tác vụ đó là **bị gián đoạn (`interrupted`)** thay vì âm thầm chạy lại.

### Các lỗi thường gặp & Cách khắc phục

| Hiện tượng / Thông báo lỗi | Nguyên nhân | Cách xử lý nhanh |
|---|---|---|
| `Chưa mở được kho hàng đợi jobs.sqlite3` hoặc `database is locked` | Có tiến trình `VietSub Studio.exe` / `python.exe` cũ vẫn chạy ngầm giữ khóa, hoặc OneDrive/phần mềm sao lưu đang khóa file `-wal`/`-shm` | 1. Mở Task Manager, đóng hết tiến trình `VietSub Studio.exe` cũ.<br>2. Nếu đang chạy từ mã nguồn trong thư mục OneDrive, chuyển `VIETSUB_STUDIO_CONFIG_DIR` sang ổ cục bộ ngoài vùng đồng bộ.<br>3. Mở lại ứng dụng. |
| `Chưa đọc được file hàng đợi cũ ... sẽ được chuyển vào jobs.sqlite3 ở lần mở app sau` | File `workflow_queue.json` / `upload_queue.json` đang bị trình khác khóa đọc hoặc thiếu quyền | Đóng phần mềm đang mở file JSON rồi khởi động lại app; ứng dụng giữ nguyên file gốc và sẽ nhập lại ở lần mở sau. |
| Hạ cấp tạm về v2.1.0 rồi nâng lại lên v3.0.0 | v2.1.0 ghi tiếp vào `workflow_queue.json` | v3.0.0 tự so sánh mã băm SHA-256 và gộp thông minh các job mới mà **không kéo lùi trạng thái** các job đã hoàn tất trong `jobs.sqlite3`. |
| Giao diện không tự cập nhật tiến độ trực tiếp (SSE `/api/events`) | Proxy cục bộ hoặc chế độ ngủ ngắt kết nối luồng sự kiện | Giao diện tự quay về chế độ polling dự phòng và tự nối lại SSE. Nếu hiện banner mất kết nối kéo dài, kiểm tra tiến trình backend hoặc mở thử bằng `python app.py --browser` để xem log. |

---

<a id="ffmpeg-nvenc"></a>
## 3. Lỗi FFmpeg 8/9, `PATH` và GPU NVENC

### Không tìm thấy FFmpeg / FFprobe dù đã đặt cạnh file EXE

- **Nguyên nhân:** Vì lý do bảo mật chống chiếm quyền thực thi (binary planting), VietSub Studio **chỉ nhận `ffmpeg` và `ffprobe` trong `PATH` hệ thống**, không bao giờ chạy `ffmpeg.exe` đặt trong thư mục Downloads hay cạnh `VietSub Studio.exe`.
- **Cách xử lý:**
  1. Kiểm tra trong PowerShell:
     ```powershell
     where.exe ffmpeg
     ffmpeg -hide_banner -version
     ffprobe -hide_banner -version
     ```
  2. Nếu chưa có, cài qua Winget (hoặc tải bản full build của Gyan/BtbN và thêm thư mục `bin` vào System `PATH`):
     ```powershell
     winget install Gyan.FFmpeg
     ```
  3. **Đóng hoàn toàn và mở lại** VietSub Studio để nhận biến `PATH` mới.

### Lỗi `Option not found` với `-filter_complex_script` hoặc treo render TTS trên FFmpeg 9

- **Nguyên nhân:** FFmpeg 9 đã loại bỏ tùy chọn `-filter_complex_script`, đồng thời bộ mã hóa AAC mặc định của FFmpeg 9.1 có thể bị treo trên đoạn gần như im lặng ngay trước tiếng nói (FFmpeg issue #25580).
- **Cách xử lý:** **v3.0.0 đã khắc phục triệt để cả hai lỗi** bằng cách chuyển ghép TTS sang `-filter_complex` inline và mã hóa AAC với `-aac_coder fast` (CI kiểm thử tự động trên cả **FFmpeg 8.1.2** và **FFmpeg 9.x**). Nếu bạn vẫn gặp lỗi này, hãy kiểm tra lại shortcut hoặc thư mục giải nén xem có đang mở nhầm bản **v2.1.0 cũ** hay không.

### Có GPU NVIDIA nhưng Auto Edit vẫn báo `CPU x264` thay vì `GPU NVENC`

- **Cách kiểm tra nhanh:**
  ```powershell
  ffmpeg -hide_banner -encoders | Select-String "h264_nvenc"
  ```
- **Nguyên nhân & xử lý:**
  1. **Bản FFmpeg không biên dịch kèm NVENC:** Cài bản FFmpeg chuẩn hỗ trợ NVENC (như `Gyan.FFmpeg`).
  2. **Driver NVIDIA quá cũ:** Cập nhật NVIDIA Game Ready hoặc Studio Driver mới hơn (FFmpeg mới yêu cầu phiên bản NVENC API tối thiểu từ driver).
  3. **Khung hình đầu ra nhỏ hơn `256×256` px:** Chế độ **Tự động** chỉ chọn `h264_nvenc` khi cả hai chiều đầu ra ≥ 256 px (cỡ dò encoder của v3.0.0); video nhỏ hơn sẽ đi thẳng `libx264` để tránh lỗi phần cứng.
  4. **File xuất NVENC lớn hơn `libx264`:** v3.0.0 giữ `NVENC_CQ = 23` để đảm bảo chất lượng SSIM/PSNR/VMAF không thấp hơn `libx264 -crf 20` trên footage thật (đổi lại kích thước file có thể lớn hơn 1,2–3,4×). Nếu ưu tiên dung lượng nhỏ nhất, chọn **Bộ mã hoá → `CPU · libx264`** trong tab Export của Auto Edit.

### Lỗi tách audio khi chạy ASR: `"Video không có track âm thanh để nhận dạng giọng nói"`

- Video nguồn không có stream âm thanh (video câm). Kiểm tra bằng `ffprobe -show_streams "<file>"`; với video không có lời thoại/âm thanh, hãy chuyển **Nguồn phụ đề** về `OCR (VideOCR)`.

---

<a id="cuda-asr"></a>
## 4. Lỗi CUDA & Nhận dạng giọng nói ASR (`faster-whisper`)

| Lỗi gặp phải | Nguyên nhân | Cách khắc phục |
|---|---|---|
| `Bản EXE cần một Python runtime ngoài có faster-whisper` hoặc `Runtime chưa có faster-whisper` | Chưa chọn `python.exe` ngoài trong Runtime Auto Edit, hoặc cài `faster-whisper` vào nhầm Python khác | Chọn đúng đường dẫn tuyệt đối `python.exe` ở **Auto Edit → Runtime**, sau đó chạy chính xác `& "<duong-dan-python.exe>" -m pip install faster-whisper` và bấm **Kiểm tra runtime ASR** trong Thiết lập. |
| Cảnh báo `GPU không dùng được cho faster-whisper; đã nhận dạng lại bằng CPU` hoặc lỗi `cublas64_12.dll` / `cudnn_ops64_9.dll` / `nvrtc` | Thiếu thư viện runtime CUDA 12 / cuDNN 9 hoặc driver NVIDIA cũ | 1. Cài gói runtime DLL vào đúng Python đang chọn:<br>`& "<python.exe>" -m pip install nvidia-cublas-cu12 nvidia-cudnn-cu12`<br>2. Cập nhật driver NVIDIA.<br>3. Nếu không cần GPU, đổi **Thiết bị chạy** sang `cpu` và **Kiểu tính toán** sang `int8`. |
| `Out of memory` / `faster-whisper dừng bất thường` khi dùng `cuda` | Model quá lớn so với VRAM (ví dụ `large-v3` trên card 4–6 GB VRAM) hoặc chạy đồng thời với render NVENC | Hạ model xuống `small`, `medium` hoặc `large-v3-turbo`; đổi `asr_compute_type` sang `int8_float16`; tránh render NVENC song song khi đang chạy ASR nặng. |
| `Model ... chưa có trên máy và không tải được (LocalEntryNotFoundError)` hoặc `HfHubHTTPError` / `ConnectionError` | Đang bật **Chỉ dùng model đã có trên máy** (`asr_local_files_only = true`) khi chưa có cache, hoặc mạng bị chặn kết nối tới Hugging Face | Tắt `asr_local_files_only` ở lần tải đầu tiên (kiểm tra mạng/VPN); hoặc tải thủ công thư mục model CTranslate2 về ổ đĩa, trỏ `asr_model` tới đường dẫn thư mục đó rồi bật lại chế độ ngoại tuyến. |
| `Không nhận dạng được lời thoại nào trong video` | Video chỉ có nhạc nền, lời thoại quá nhỏ bị VAD lọc mất, hoặc sai ngôn ngữ | Tắt tạm **Lọc khoảng lặng (VAD)** (`asr_vad_filter = false`) và chọn rõ mã ngôn ngữ (`zh`, `vi`, `en`, `ja`, `ko`) thay vì để tự nhận. |

---

<a id="network-ratelimit"></a>
## 5. Lỗi mạng, rate-limit dịch thuật & TTS chính thức

### Rate-limit dịch song song qua API (`HTTP 429` / `HTTP 503`)

Từ v3.0.0, dịch SRT dài qua API chạy **song song có giới hạn tốc độ theo nhà cung cấp**:
- **DeepSeek / OpenRouter (model trả phí):** tối đa **4** request cùng lúc.
- **OpenRouter model `:free`:** tự động giới hạn **2** request cùng lúc và tối đa **20 request/phút**.
- **API OpenAI-compatible tùy chỉnh:** **2** request cùng lúc (**1** request nếu là máy chủ cục bộ `localhost` / `127.0.0.1` / `::1` như Ollama, LM Studio).

**Điều gì xảy ra khi gặp 429/503?**
- Toàn bộ các đoạn của job tự động chờ hết thời gian giãn nhịp (theo header `Retry-After` máy chủ trả về, tối đa 120 giây; hoặc theo bậc **2 → 4 → 8 giây**, tối đa 3 lần thử) và **giảm một nửa** số luồng song song cho phần còn lại của job.
- Nếu vẫn thất bại sau các lần thử lại, toàn bộ đoạn đã dịch xong **được giữ an toàn trong thư mục `<ten-file>.vi.srt.parts/`**. Bạn chỉ cần đợi vài phút rồi bấm **Thử lại** — ứng dụng dùng lại các đoạn đã xong và chỉ gửi tiếp các đoạn thiếu, không tốn tiền dịch lại từ đầu.
- Nếu hay chạm giới hạn trên OpenRouter `:free` với video dài, hãy chuyển sang model trả phí hoặc DeepSeek API.

### Lỗi xác thực / chuyển hướng HTTP (`HTTP 401`, `403`, lỗi redirect)

- **API key lưu tách biệt theo cặp `(provider, Base URL origin)`:** Khi đổi từ DeepSeek sang OpenRouter hoặc đổi sang host API khác, key cũ sẽ không được gửi sang host mới. Hãy nhập lại key cho đúng nhà cung cấp rồi bấm **Kiểm tra kết nối**.
- **Từ chối HTTP redirect:** Cả client dịch API lẫn client TTS chính thức đều **chặn redirect (`3xx`)** để không rò rỉ header xác thực. Nếu Base URL bị nhập sai dạng (ví dụ dùng `http://` thay vì `https://`, hoặc thừa/thiếu đường dẫn khiến máy chủ trả 301/308), hãy điền đúng URL HTTPS đích.

### Lỗi kiểm tra cấu trúc SRT sau khi dịch (thiếu block, lệch timecode, sót chữ gốc)

- VietSub Studio luôn đối chiếu số thứ tự, mốc thời gian và kiểm tra tỷ lệ chữ ngôn ngữ gốc còn sót trước khi chấp nhận bản dịch.
- Khi mô hình dịch nhỏ thường làm gãy định dạng SRT, hãy đổi sang model ổn định hơn (như `deepseek-v4-pro` hoặc `deepseek/deepseek-chat`), rút gọn hướng dẫn dịch tùy chỉnh nếu quá phức tạp và rà lại các quy tắc mâu thuẫn trong **Từ điển (Glossary)**.

### Lỗi Gemini Notebook & Trình duyệt tự động hóa

- Từ v3.0.0, trình duyệt tự động hóa mở trên **cổng DevTools loopback ngẫu nhiên** (đọc qua `DevToolsActivePort` trong profile riêng), nên **không còn bị chặn** nếu Chrome/Edge hay công cụ khác đang chiếm cổng `9222`.
- Nếu Gemini Notebook báo chưa đăng nhập, gặp CAPTCHA hoặc không tải được phiên: mở trình duyệt của ứng dụng từ **Thiết lập**, đăng nhập lại Google thủ công và kiểm tra URL phải có đúng dạng `https://gemini.google.com/notebook/<id>`.

### Bảng tra nhanh mã lỗi TTS chính thức (ElevenLabs & Azure AI Speech)

| Mã HTTP | Ý nghĩa | Cách xử lý |
|---|---|---|
| **401 / 403** | Sai API key, key thiếu quyền Text-to-Speech/Voices, hoặc chọn sai **Region** Azure không khớp với tài nguyên của Key | Kiểm tra lại Key và đúng Region (chữ thường liền nhau như `southeastasia`) rồi lưu lại trong **Thiết lập → Nhà cung cấp TTS chính thức**. |
| **402** | Hết hạn mức / credit trên tài khoản (thường gặp ở ElevenLabs) | Kiểm tra số dư ký tự/credit trên trang tài khoản; cân nhắc dùng model `eleven_flash_v2_5` để tiết kiệm credit. |
| **404** | Không tìm thấy `voice_id` (ElevenLabs) hoặc tên giọng/endpoint không tồn tại | Bấm **Nạp giọng** lại để chọn đúng ID còn hoạt động; với Azure kiểm tra định dạng tên giọng chuẩn như `vi-VN-HoaiMyNeural`. |
| **429** | Vượt giới hạn số luồng đồng thời hoặc tốc độ gói cước | Pipeline tự giảm luồng tạm thời; để tránh lặp lại, giảm **Số luồng song song** xuống `1–2` trong Thiết lập (nhất là gói Azure Free `F0` hoặc gói ElevenLabs cơ bản). |
| **5xx / Mạng** | Dịch vụ lỗi tạm thời hoặc mạng/proxy/tường lửa chặn `api.elevenlabs.io` / `*.tts.speech.microsoft.com` | Ứng dụng tự thử lại 3 lần trong 60 giây; nếu vẫn lỗi, kiểm tra VPN/proxy và thử lại bằng nút **Nghe thử giọng**. |
