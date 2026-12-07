# Hướng dẫn Thiết lập TTS chính thức (ElevenLabs & Azure AI Speech)

> Áp dụng cho **VietSub Studio v3.0.0+**. Xem thêm [README](../../README.md) · [Hướng dẫn Auto Edit & TTS](../AUTO_EDIT_GUIDE.md) · [Khắc phục sự cố v3.0.0](troubleshooting-v3.md).

Từ phiên bản **v3.0.0**, bên cạnh **CapCut** và **Edge TTS** (hai dịch vụ không chính thức), Auto Edit hỗ trợ trực tiếp hai nhà cung cấp TTS chính thức qua API HTTPS chuẩn: **ElevenLabs** và **Azure AI Speech**.

---

## 1. So sánh 4 nhà cung cấp TTS trong v3.0.0

| Nhà cung cấp (`id`) | Loại dịch vụ | Cần Python ngoài? | Định dạng audio trả về | Luồng song song mặc định (tối đa) | Ghi chú |
|---|---|---|---|---:|---|
| **CapCut** (`capcut_internal`) | Nội bộ, không chính thức | Không | MP3/audio qua CDN | 3 (tối đa 6) | Không cần API key; có thể bật fallback sang Edge |
| **Edge TTS** (`edge_tts`) | Online, không chính thức | Có (`edge-tts`) | MP3 | 5 (tối đa 8) | Cần cấu hình `editor_runtime_python` |
| **ElevenLabs** (`elevenlabs`) | **API chính thức** | **Không** | **WAV 24 kHz** (`wav_24000`) | **2 (tối đa 10)** | Giọng tự nhiên đa ngôn ngữ; cần API key + `voice_id` |
| **Azure AI Speech** (`azure_speech`) | **API chính thức** | **Không** | **WAV 24 kHz mono PCM** (`riff-24khz-16bit-mono-pcm`) | **4 (tối đa 10)** | Dùng chung bộ giọng neural `vi-VN` với Edge TTS; cần Key + Region |

> **Tại sao không cần decode 2 lần?** Cả ElevenLabs và Azure AI Speech đều trả trực tiếp audio **WAV 24 kHz** — trùng tần số mẫu của hệ thống cache giọng đọc trong Auto Edit, giúp bước chuẩn hóa tốc độ/cao độ và ghép timeline FFmpeg nhanh và sạch hơn.

---

## 2. Cấu hình ElevenLabs

### Bước 1 — Lấy API key và `voice_id`

1. Đăng nhập tài khoản tại trang quản trị của ElevenLabs và vào **Developers → API Keys** để tạo API key mới.
   - Đảm bảo key có quyền gọi **Text to Speech** (và quyền đọc **Voices** nếu muốn bấm **Nạp giọng** trong ứng dụng).
2. Chọn giọng đọc mong muốn trên ElevenLabs Voice Library / My Voices và sao chép `voice_id` (chuỗi chữ và số dài 8–64 ký tự, ví dụ `JBFqnCBsd6RMkjVDRZzb`). Bạn cũng có thể nạp trực tiếp danh sách giọng từ trong VietSub Studio sau khi lưu key.

### Bước 2 — Nhập cấu hình trong Thiết lập

1. Mở **Thiết lập** → tab **Chung** → mục **Nhà cung cấp TTS chính thức**.
2. Ở **Nhà cung cấp TTS cần cấu hình**, chọn **ElevenLabs**.
3. Tại dòng **API key**, bấm **Nhập API key**, dán key (16–256 ký tự ASCII, không chứa khoảng trắng) rồi bấm **Lưu key**.
   - Trạng thái chuyển sang **Đã cấu hình**; key gốc không bao giờ hiển thị lại. Khi muốn thay hoặc xóa, dùng nút nhập lại hoặc **Xoá key**.
4. Chọn **Model ElevenLabs** (`editor_tts_elevenlabs_model`):

| Mã model | Đặc điểm & Khuyến nghị |
|---|---|
| `eleven_flash_v2_5` *(mặc định)* | Độ trễ cực thấp, đọc tốt tiếng Việt và **tiết kiệm credit nhất** — khuyên dùng cho đa số video lồng tiếng |
| `eleven_turbo_v2_5` | Độ trễ thấp, cân bằng giữa tốc độ xử lý và ngữ điệu |
| `eleven_multilingual_v2` | Biểu cảm tự nhiên cao hơn cho nội dung review/kể chuyện dài; lưu ý ứng dụng **không gửi `language_code`** với họ model `eleven_multilingual*` vì model tự suy luận ngôn ngữ từ văn bản |
| `eleven_v3` | Thế hệ model mới nhất; ngoài 4 lựa chọn gợi ý, bạn có thể nhập trực tiếp bất kỳ mã model hợp lệ khác (chữ thường, số, gạch dưới) |

5. Cấu hình **Voice ID mặc định** (`editor_tts_elevenlabs_voice_id`):
   - Dán trực tiếp `voice_id`, **hoặc** bấm **Nạp giọng** (ứng dụng gọi `GET /v2/voices`, tải tối đa 10 trang và tự đưa các giọng đã xác minh cho ngôn ngữ đang chọn lên đầu danh sách) rồi chọn giọng.
6. Chọn **Ngôn ngữ đọc** (`editor_tts_elevenlabs_language`, mặc định `vi`; hỗ trợ mã ISO 639-1 hai chữ cái như `vi`, `en`, `zh`, `ja`, `ko`, hoặc để trống để tự động).
7. Chọn **Số luồng song song** (`editor_tts_elevenlabs_workers`, từ `1` đến `10`, mặc định `2`). Hãy đặt không vượt quá giới hạn request đồng thời của gói cước ElevenLabs bạn đang dùng để tránh bị HTTP 429.

> **Lưu ý về cache giọng đọc ElevenLabs:** Khóa cache audio thô của ElevenLabs bao gồm cả `voice_id | model | language | wav_24000`. Khi bạn đổi từ `eleven_flash_v2_5` sang `eleven_multilingual_v2` hoặc đổi ngôn ngữ đọc, ứng dụng luôn tổng hợp mới và không bao giờ dùng nhầm bản đọc của model cũ.

---

## 3. Cấu hình Azure AI Speech

### Bước 1 — Tạo tài nguyên Speech trên Azure Portal

1. Đăng nhập **Azure Portal**, tạo tài nguyên **Speech** (Azure AI services / Speech).
2. Vào mục **Keys and Endpoint**, sao chép hai thông tin:
   - **Key 1** (hoặc **Key 2**)
   - **Location / Region** dạng chữ thường liền nhau, ví dụ `southeastasia` (Singapore — gần Việt Nam, độ trễ thấp), `eastasia`, `eastus`, `westus2`, `westeurope`, `japaneast`.

### Bước 2 — Nhập cấu hình trong Thiết lập

1. Mở **Thiết lập** → tab **Chung** → mục **Nhà cung cấp TTS chính thức**.
2. Chọn **Azure AI Speech**.
3. Nhập và lưu **API key** (Key 1).
4. Điền **Region Azure AI Speech** (`editor_tts_azure_region`), ví dụ `southeastasia`.
5. Chọn **Giọng đọc Azure mặc định** (`editor_tts_azure_voice`):
   - Có sẵn hai giọng neural tiếng Việt quen thuộc:
     - `vi-VN-HoaiMyNeural` — **Hoài My (nữ)**
     - `vi-VN-NamMinhNeural` — **Nam Minh (nam)**
   - Bấm **Nạp giọng** (gọi `https://<region>.tts.speech.microsoft.com/cognitiveservices/voices/list`) để tải đầy đủ danh sách giọng neural từ tài nguyên Azure của bạn.
   - **Chuyển đổi mượt từ Edge TTS:** Azure AI Speech dùng chung đúng tên giọng neural với Edge TTS, nên các dự án cũ dùng Edge có thể đổi sang Azure mà không phải chọn lại giọng.
6. Chỉnh **Số luồng song song** (`editor_tts_azure_workers`, `1–10`, mặc định `4`). Nếu dùng gói Free (`F0`) bị giới hạn tốc độ (HTTP 429), hãy hạ xuống `1` hoặc `2` luồng.

> **An toàn SSML:** Mọi câu phụ đề trước khi gửi lên Azure đều được escape ký tự đặc biệt XML (`<`, `>`, `&`) bên trong thẻ `<speak>` / `<voice>` chuẩn SSML 1.0, tránh lỗi cú pháp khi phụ đề có ký hiệu toán học hoặc ngoặc nhọn.

---

## 4. Dùng TTS chính thức trong Auto Edit & Ví dụ API cục bộ

### Thao tác trong workspace Auto Edit

1. Mở dự án trong **Auto Edit** → tab **Âm thanh** → nhóm **Âm thanh & giọng đọc**.
2. Tại **Nhà cung cấp giọng**, chọn **ElevenLabs** hoặc **Azure AI Speech**.
   - Nếu đã đặt giọng mặc định trong Thiết lập, ứng dụng tự điền sẵn; với ElevenLabs, bạn còn có thể nhập trực tiếp `voice_id` ở ô **Voice ID ElevenLabs** hoặc bấm **Nạp danh sách giọng**.
3. Bấm **Nghe thử giọng** (tối đa 250 ký tự) để kiểm tra kết nối, phát âm và âm sắc trước khi tổng hợp toàn bộ SRT.
4. Bấm **Tạo TTS từ phụ đề** để xuất riêng track giọng đọc `.wav`, hoặc tick **Dùng TTS đọc phụ đề khi render** rồi bấm **Render video** (có thể bật **Tự hạ nhạc nền khi có lời đọc** / ducking).

### Ví dụ cấu hình bằng API cục bộ (`POST /api/audio/settings`)

```powershell
$headers = @{
    "X-VietSub-Token" = "<TOKEN>"
    "Content-Type"    = "application/json"
}

# Cấu hình đồng thời ElevenLabs và Azure AI Speech (hoặc chỉ gửi trường cần đổi)
$body = @{
    elevenlabs_api_key   = "sk_xxxxxxxxxxxxxxxxxxxxxxxx"
    elevenlabs_model     = "eleven_flash_v2_5"
    elevenlabs_language  = "vi"
    elevenlabs_voice_id  = "JBFqnCBsd6RMkjVDRZzb"
    elevenlabs_workers   = 2
    azure_speech_api_key = "0123456789abcdef0123456789abcdef"
    azure_speech_region  = "southeastasia"
    azure_speech_voice   = "vi-VN-HoaiMyNeural"
    azure_speech_workers = 4
} | ConvertTo-Json

Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:5000/api/audio/settings" -Headers $headers -Body $body
```

- Để **xóa một API key** đã lưu qua API, gửi giá trị `null` cho `elevenlabs_api_key` hoặc `azure_speech_api_key`.
- `GET /api/audio/settings` chỉ trả `api_key_set: true/false`, không bao giờ trả lại key gốc.

---

## 5. Cơ chế mã hóa API key bằng Windows DPAPI & Bảo mật đường truyền

VietSub Studio bảo vệ khóa dịch vụ trả phí của bạn ở cả 3 tầng (lưu đĩa, bộ nhớ và đường truyền mạng):

1. **Mã hóa tại chỗ bằng Windows DPAPI (`vietsub/desktop/secrets.py`):**
   - Trên Windows, khóa được mã hóa bằng Windows Data Protection API (`CryptProtectData`) gắn chặt với **tài khoản Windows hiện tại trên chính máy này**, rồi lưu trong `app_config.json` dưới mục `tts_api_keys_protected` với tiền tố `dpapi:<base64>`.
   - Nếu file `app_config.json` bị sao chép sang máy khác hoặc mở bằng tài khoản Windows khác, chuỗi `dpapi:` **không thể giải mã được**.
   - Trên hệ điều hành không có Windows DPAPI (`UnavailableSecretStore`), ứng dụng **từ chối lưu** bí mật mới thay vì hạ xuống dạng văn bản thường (`plain:`).
2. **Giải mã tối thiểu trong bộ nhớ (`vietsub/editor/providers.py`):**
   - Khi khởi chạy tác vụ TTS hoặc nạp giọng, ứng dụng chỉ giải mã **duy nhất API key của nhà cung cấp đang được gọi** vào bản sao cấu hình trong RAM (`_tts_credentials`). Key không bao giờ bị ghi vào manifest dự án, lịch sử `jobs.sqlite3` hay gửi ngược ra trình duyệt/UI.
3. **Đường truyền HTTPS chặn redirect & lọc log (`vietsub/services/tts/http.py`):**
   - Chỉ gọi qua `https://` và **từ chối mọi HTTP redirect** (`3xx`) để header xác thực (`xi-api-key` / `Ocp-Apim-Subscription-Key`) không bao giờ bị chuyển hướng sang máy chủ lạ.
   - Tự động thử lại tối đa **3 lần** (trong ngân sách 60 giây/câu, tôn trọng `Retry-After` tối đa 10 giây và hủy được ngay khi bấm Huỷ) cho lỗi mạng tạm thời, HTTP `429` và `5xx`.
   - Khi có lỗi, ứng dụng chỉ ghi **mã HTTP và mã lỗi ngắn của dịch vụ** (ví dụ `HTTP 401`, `HTTP 402`, `HTTP 429`), tuyệt đối không ghi API key hay văn bản phụ đề vào log hoặc gói chẩn đoán.

---

## 6. Xử lý file SRT dài theo lô (Chunked & Batched Pipeline)

Ở v2.x, pipeline TTS nạp hết mọi câu vào bộ nhớ trước khi ghép và giới hạn ở 1.000 câu / 2 giờ / 200.000 ký tự. Từ **v3.0.0** (`vietsub/editor/tts_pipeline.py`), toàn bộ pipeline được nâng cấp để chạy ổn định với cả phim tài liệu, livestream hoặc bài giảng rất dài:

### Sức chứa mới của pipeline TTS v3.0.0

| Giới hạn | Trước đây (v2.x) | Từ v3.0.0 |
|---|---:|---:|
| Số câu tối đa (cues) | 1.000 câu | **20.000 câu** |
| Thời lượng timeline tối đa | 2 giờ | **12 giờ** |
| Tổng số ký tự văn bản | 200.000 ký tự | **2.000.000 ký tự** (tối đa 2.000 ký tự/câu) |
| Kích thước file SRT đầu vào | 4 MiB | **8 MiB** |

### Quy trình xử lý theo 2 tầng

```mermaid
flowchart LR
    SRT["File SRT dài\n(tối đa 20.000 câu / 12 giờ)"] --> CHUNK["Chia lô lớn\n200 câu / lô (CHUNK_CUES)"]
    CHUNK --> FETCH["Gọi TTS song song\nAdaptiveThrottle tự giảm luồng khi 429"]
    FETCH --> BATCH["Nhóm batch FFmpeg\n25 câu / batch (1–30)"]
    BATCH --> ALIGN["Chuẩn hóa tốc độ/cao độ + căn timestamp\n(-filter_complex inline, tương thích FFmpeg 8 & 9)"]
    ALIGN --> APPEND["Nối thẳng vào file WAV đích tạm\n& cắt tỉa cache raw-v1 sau mỗi batch"]
```

1. **Tầng lô lớn (`CHUNK_CUES = 200` câu):**
   - Mỗi lần chỉ tải/tổng hợp song song 200 câu rồi ghép xong mới chuyển sang 200 câu tiếp theo.
   - Mỗi lô có **ngân sách thời gian riêng** (`track_timeout`, mặc định 30 phút), tránh bị timeout oan khi lồng tiếng video nhiều giờ.
   - Bộ điều tiết `AdaptiveThrottle`: khi nhận HTTP `429`, tự động giảm một nửa số luồng đang gửi mới và giãn nhịp; khi có 3 câu liên tiếp thành công sẽ tăng dần trở lại mức cấu hình.
2. **Tầng batch FFmpeg (`editor_tts_batch_size`, mặc định `25` câu, cấu hình `1–30` trong `app_config.json`):**
   - Từng batch tối đa 25–30 câu được chuẩn hóa tốc độ/cao độ (`canonical_batch`) và căn timestamp + chèn khoảng lặng (`align_batch`) bằng `-filter_complex` inline (không còn dùng `-filter_complex_script`, chạy mượt trên cả **FFmpeg 8 và FFmpeg 9**).
   - Nếu một batch gặp file audio lỗi, `recover_batch` tự động chia đôi (bisect) để cô lập đúng câu bị lỗi thay vì đánh hỏng cả batch.
   - Câu đọc dài hơn khoảng trống trước câu kế tiếp sẽ được tăng tốc cục bộ tối đa **1,35×** (`atempo`) rồi mới cắt gọn kèm cảnh báo cụ thể theo số thứ tự câu.
3. **Quản lý dung lượng cache thông minh:**
   - Audio thô lưu tại `<Thư mục dự án>\.vietsub-tts-cache\raw-v1` (tự cắt tỉa theo giới hạn **2.048 mục / 512 MiB / 30 ngày** ngay sau từng batch, luôn bảo vệ các câu sắp ghép trong lô hiện tại).
   - Khi bạn đổi **tốc độ** hoặc **cao độ (`±12` bán âm)** sau khi đã tổng hợp, ứng dụng **tái sử dụng nguyên audio thô trong cache** và chỉ chạy lại FFmpeg cục bộ — **không tốn thêm credit ElevenLabs/Azure**.

Gặp mã lỗi HTTP `401`/`402`/`404`/`429` hoặc sự cố FFmpeg 9? Xem thêm tại [Hướng dẫn khắc phục sự cố v3.0.0](troubleshooting-v3.md).
