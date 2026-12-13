# VietSub Studio v4.0 — MCP Autopilot Overnight Workflow (10-Episode Batch)

Hướng dẫn chuỗi lệnh **MCP JSON-RPC 2.0** (`v4_*`) chuẩn để một AI Agent ngoài (Claude Desktop, Cursor, Antigravity, hoặc CLI orchestrator) tự động xử lý trọn gói thư mục **10 tập phim** qua đêm với khả năng **tự sửa lỗi QC (Self-Healing)**, **duy trì trí nhớ nhân vật/xưng hô xuyên tập (Continuity Memory)** và **phục hồi đúng stage đang dở nếu mất điện/crash**.

---

## 1. Tổng Quan Chuỗi Autopilot

```text
Step 1: initialize + tools/list
   ↓
Step 2: v4_manage_series_profile (create / get glossary, voice cast, zones, style)
   ↓
Step 3: v4_batch_render (folder_path + series_profile_id + output_dir -> trả job_id ngay lập tức)
   ├── Tập 1..10 tuần tự qua 6 stage checkpoint atomic:
   │   ingest -> audio -> visual -> mux -> qc (+ auto_fix_qc) -> continuity
   └── Nếu crash ở Tập K stage S -> Checkpoint lưu nguyên các tập/stage đã xong
   ↓
Step 4: Vòng lặp poll v4_get_job_status(job_id) (hoặc nghe SSE GET /api/v4/events)
   ├── Nếu status == "failed" -> Gọi lại v4_batch_render(resume_job_id=job_id)
   └── Nếu cần dừng khẩn cấp -> Gọi v4_cancel_job(job_id)
   ↓
Step 5: Hậu kiểm & tinh chỉnh chuyên sâu (tùy chọn)
   ├── v4_qc_inspect(all_tabs=true)
   ├── v4_review_srt(project_id, mode="report_only" | "apply_fixes")
   ├── v4_cast_voices(project_id, overrides={...})
   └── v4_auto_fix_qc(project_id, max_rounds=2)
```

> **Bảo mật Transport:** Khi gọi qua HTTP (`http://127.0.0.1:8765/mcp`), luôn đính kèm header `Authorization: Bearer <MCP_TOKEN>` (hoặc `X-VietSub-MCP-Token`) và `Content-Type: application/json`. Khi gọi qua `stdio`, gửi mỗi JSON-RPC object trên một dòng (NDJSON).

---

## 2. Bước 1 — Khởi Tạo Phiên MCP & Kiểm Tra Tools

```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "method": "initialize",
  "params": {
    "protocolVersion": "2025-03-26",
    "capabilities": {},
    "clientInfo": { "name": "overnight-autopilot", "version": "1.0.0" }
  }
}
```

Kiểm tra danh sách tài nguyên đang có (`vietsub://v4/projects`, `vietsub://v4/series-profiles`, `vietsub://v4/style-presets`, `vietsub://v4/batch-jobs`):

```json
{
  "jsonrpc": "2.0",
  "id": 2,
  "method": "resources/list",
  "params": {}
}
```

---

## 3. Bước 2 — Tạo hoặc Nạp `SeriesProfileV4` Chuẩn Cho Bộ Phim

Trước khi cày 10 tập, tạo (hoặc cập nhật) hồ sơ bộ phim để khóa cứng **Glossary**, **Voice Cast**, **OCR/Blur Zones**, **Style Preset**, và **Output Filename Template** (`{series}_Tap{ep}_{title}.mp4`):

```json
{
  "jsonrpc": "2.0",
  "id": 3,
  "method": "tools/call",
  "params": {
    "name": "v4_manage_series_profile",
    "arguments": {
      "action": "create",
      "profile": {
        "profile_id": "series_doupo_s1",
        "series_name": "Đấu Phá Thương Khung",
        "version": "4.0",
        "output_name_template": "{series}_Tap{ep}_{title}.mp4",
        "ocr_zones": [
          { "id": "ocr_main", "x": 0.08, "y": 0.78, "w": 0.84, "h": 0.16, "lang": "ch", "enabled": true, "priority": 1 }
        ],
        "blur_zones": [
          { "id": "blur_main", "x": 0.06, "y": 0.77, "w": 0.88, "h": 0.18, "mode": "dynamic", "mask_type": "gaussian", "blur_sigma": 14.0 }
        ],
        "glossary": [
          { "source": "萧炎", "target": "Tiêu Viêm", "note": "Nam chính", "category": "character" },
          { "source": "药老", "target": "Dược Lão", "note": "Sư phụ", "category": "character" },
          { "source": "斗气", "target": "Đấu Khí", "note": "Hệ thống tu luyện", "category": "term" }
        ],
        "voice_cast": {
          "SPK_01": { "voice_id": "vi-VN-NamMinhNeural", "provider": "edge_tts", "pitch": 0.0, "rate": 1.05, "volume_db": 0.0 },
          "SPK_02": { "voice_id": "vi-VN-NamMinhNeural", "provider": "edge_tts", "pitch": -2.0, "rate": 0.95, "volume_db": 0.5 }
        },
        "audio_config": {
          "vocal_isolation_enabled": true,
          "hybrid_gating_enabled": true,
          "ducking_db": -12.0,
          "target_lufs": -14.0,
          "max_tts_speed": 1.35,
          "audio_mode": "instrumental",
          "tts_enabled": true,
          "diarization_enabled": true
        },
        "style_note": "Văn phong tiên hiệp cổ trang gọn gàng, giàu khí thế, không dùng từ hiện đại."
      }
    }
  }
}
```

Lấy block prompt continuity sẵn sàng cho Tập N+1 bất kỳ lúc nào:

```json
{
  "jsonrpc": "2.0",
  "id": 4,
  "method": "tools/call",
  "params": {
    "name": "v4_manage_series_profile",
    "arguments": {
      "action": "get",
      "profile_id": "series_doupo_s1",
      "include_context": true,
      "max_tokens": 1500
    }
  }
}
```

---

## 4. Bước 3 — Khởi Chạy Batch Render 10 Tập (Non-Blocking + Checkpoint)

Đặt toàn bộ 10 video (`Ep01.mp4` ... `Ep10.mp4`) vào một thư mục duy nhất (tự sắp xếp theo thứ tự tự nhiên `1, 2, ..., 10`). Gọi `v4_batch_render` — tool **không chặn (non-blocking)**, trả về `job_id` ngay lập tức:

```json
{
  "jsonrpc": "2.0",
  "id": 5,
  "method": "tools/call",
  "params": {
    "name": "v4_batch_render",
    "arguments": {
      "folder_path": "D:/RawVideos/DouPo_S1",
      "series_profile_id": "series_doupo_s1",
      "output_dir": "D:/Exports/DouPo_S1",
      "auto_fix_qc": true,
      "max_qc_rounds": 2,
      "update_continuity": true
    }
  }
}
```

Phản hồi trả về ngay `job_id` (ví dụ `"batch_a1b2c3d4e5f6"`):
- Mỗi tập lần lượt chạy qua 6 stage và ghi atomic checkpoint sau từng stage:
  1. `ingest`: Nạp video + kế thừa zones/style/audio/voice_cast từ `series_profile_id` + OCR.
  2. `audio`: Diarization + Vocal Isolation + Multi-Voice TTS + Hybrid Mix (`-14.0 LUFS`).
  3. `visual`: Semantic line breaking (`<= 2` dòng) + Dynamic mask filtergraph.
  4. `mux`: Render file xuất Windows-safe `{series}_Tap{ep}_{title}.mp4` (tự tránh trùng tên `_2`, `_3`).
  5. `qc`: Chạy `QcGuardEngine` (6 nhóm luật); nếu `passed=false` hoặc còn lỗi `auto_fixable`, tự chạy `QcAutoFixer` tối đa `max_qc_rounds`.
  6. `continuity`: Tự trích xuất nhân vật mới, ma trận xưng hô và tóm tắt <= 5 câu (giữ rolling 10 tập gần nhất) lưu vào `series_profile.json` trước khi sang Tập tiếp theo.

---

## 5. Bước 4 — Theo Dõi Tiến Độ, Phục Hồi Khi Crash & Hủy Job

### 5.1 Kiểm tra tiến độ định kỳ (`v4_get_job_status`)

```json
{
  "jsonrpc": "2.0",
  "id": 6,
  "method": "tools/call",
  "params": {
    "name": "v4_get_job_status",
    "arguments": { "job_id": "batch_a1b2c3d4e5f6" }
  }
}
```

Trường quan trọng cần đọc:
- `status`: `"queued" | "running" | "completed" | "failed" | "cancelled"`
- `progress_pct`: `0.0..100.0`
- `completed_items` / `total_items`
- `items[i]`: `{ project_id, episode_number, status, current_stage, completed_stages, output_path, qc_score, qc_passed, error }`

### 5.2 Phục hồi tự động sau crash / mất điện (`resume_job_id`)

Nếu máy tắt đột ngột hoặc API lỗi giữa Tập 4/10 (ví dụ sau khi xong `ingest`, `audio` và dừng tại `visual`), chỉ cần gọi lại `v4_batch_render` với `resume_job_id`:

```json
{
  "jsonrpc": "2.0",
  "id": 7,
  "method": "tools/call",
  "params": {
    "name": "v4_batch_render",
    "arguments": { "resume_job_id": "batch_a1b2c3d4e5f6" }
  }
}
```

- Tập 1, 2, 3 (`status == "completed"`) được **bỏ qua hoàn toàn**.
- Tập 4 bỏ qua `ingest`, `audio` và chạy tiếp đúng từ `visual -> mux -> qc -> continuity`.
- Tập 5..10 chạy nối tiếp cho đến khi đạt `10/10`.

### 5.3 Hủy job khi cần (`v4_cancel_job`)

```json
{
  "jsonrpc": "2.0",
  "id": 8,
  "method": "tools/call",
  "params": {
    "name": "v4_cancel_job",
    "arguments": { "job_id": "batch_a1b2c3d4e5f6" }
  }
}
```

---

## 6. Bước 5 — Rà Soát Chi Tiết & Tinh Chỉnh Từng Tập (Tùy Chọn)

### 6.1 Quét QC đồng loạt toàn bộ các tab sau batch

```json
{
  "jsonrpc": "2.0",
  "id": 9,
  "method": "tools/call",
  "params": {
    "name": "v4_qc_inspect",
    "arguments": { "all_tabs": true }
  }
}
```

### 6.2 Soát phụ đề SRT (xem thử trước rồi mới áp dụng)

```json
{
  "jsonrpc": "2.0",
  "id": 10,
  "method": "tools/call",
  "params": {
    "name": "v4_review_srt",
    "arguments": {
      "project_id": "series_doupo_s1_ep05_DouPo_Ep05",
      "mode": "report_only",
      "normalize_cjk_punctuation": true,
      "apply_glossary": true
    }
  }
}
```

Nếu các đề xuất hợp lệ, đổi `"mode": "apply_fixes"` để ghi atomic vào `project.vss.json`.

### 6.3 Phân vai giọng nói đa nhân vật + override thủ công

```json
{
  "jsonrpc": "2.0",
  "id": 11,
  "method": "tools/call",
  "params": {
    "name": "v4_cast_voices",
    "arguments": {
      "project_id": "series_doupo_s1_ep05_DouPo_Ep05",
      "series_profile_id": "series_doupo_s1",
      "run_diarization": true,
      "overrides": {
        "SPK_03": {
          "voice_id": "vi-VN-HoaiMyNeural",
          "provider": "edge_tts",
          "pitch": 1.0,
          "rate": 1.02,
          "volume_db": 0.0
        }
      }
    }
  }
}
```

### 6.4 Tự sửa lỗi QC riêng lẻ cho tập chưa đạt >= 80 điểm

```json
{
  "jsonrpc": "2.0",
  "id": 12,
  "method": "tools/call",
  "params": {
    "name": "v4_auto_fix_qc",
    "arguments": {
      "project_id": "series_doupo_s1_ep05_DouPo_Ep05",
      "max_rounds": 2
    }
  }
}
```

---

## 7. Tiêu Chuẩn Đạt Pre-Publish QC Guard

| Nhóm Luật | Mã Lỗi (`code`) | Mức Độ | Trừ Điểm | Tự Sửa (`auto_fixable`) |
|---|---|---|---|---|
| CJK & Dấu Câu | `HANZI_LEAK` / `CJK_PUNCTUATION` | `error` / `warning` | `-15` / `-3` | Có |
| Tốc Độ TTS | `TTS_SPEED_CRITICAL` (`>1.65x`) / `TTS_SPEED_HIGH` (`1.45..1.65x`) | `error` / `warning` | `-15` / `-3` | Có |
| Âm Lượng & Đỉnh | `LOUDNESS_OUT_OF_RANGE` (`[-15, -13]` LUFS) / `TRUE_PEAK_CLIPPING` (`>-0.8 dBTP`) | `error` / `error` | `-15` / `-15` | Có |
| Nhịp Đọc & Timing | `TIMING_OVERLAP_SAME_SPEAKER` / `CPS_TOO_HIGH` (`>22`) / `LINE_OVERFLOW` (`>2` dòng) / `CUE_TOO_SHORT` (`<400ms`) | `error` / `warning` | `-15` / `-3` | Có |
| Glossary | `GLOSSARY_MISMATCH` | `warning` | `-3` | Có |
| Asset & Sync | `MISSING_TTS_AUDIO` / `AUDIO_SUB_DRIFT` (`>500ms`) | `error` / `error` | `-15` / `-15` | Có / Không |

> **Điều kiện PASS:** `error_count == 0` **VÀ** `score >= 80.0` (điểm khởi đầu `100.0`, sàn `0.0`).
