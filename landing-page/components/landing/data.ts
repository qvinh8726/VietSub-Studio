// One source of truth for every download surface.
export const VERSION = "4.1.2";
export const VERSION_SHORT = "4.1";
export const REPO_URL = "https://github.com/qvinh8726/VietSub-Studio";
export const BUILD_URL = `${REPO_URL}/actions`;
export const RELEASES_URL = `${REPO_URL}/releases`;
export const LATEST_RELEASE_URL = `${REPO_URL}/releases/latest`;
export const RELEASE_URL = `${REPO_URL}/releases/tag/v${VERSION}`;
export const CHECKSUM_URL = RELEASE_URL;
export const CHANGELOG_URL = `${REPO_URL}/blob/main/CHANGELOG.md`;
export const WINGET_COMMAND = "winget install qvinh8726.VietSubStudio";

export const HERO_PIPELINE_STEPS = [
  "OCR đa vùng / ASR",
  "Trí nhớ xuyên tập",
  "Dynamic Blur & ASS",
  "Lồng tiếng đa vai",
  "Waveform & QC",
  "Batch & MCP",
] as const;

export type DownloadOption = {
  id: "installer" | "portable";
  badge: string;
  title: string;
  format: string;
  description: string;
  cta: string;
  href: string;
  meta: string;
  recommended?: boolean;
};

export const DOWNLOAD_OPTIONS: DownloadOption[] = [
  {
    id: "installer",
    badge: "KHUYÊN DÙNG",
    title: "Windows Installer (.exe)",
    format: ".exe · onedir",
    description:
      "Trình cài đặt chuẩn cho Windows 10/11 (64-bit). Tự tạo lối tắt Start Menu, gỡ cài đặt gọn gàng qua Windows Settings, hỗ trợ tự cập nhật 1-click xác thực SHA256 & chữ ký Ed25519 (.sig) fail-closed hoặc winget và không dùng nén UPX.",
    cta: `Tải Installer v${VERSION}`,
    href: RELEASE_URL,
    meta: "Windows 10/11 x64 · GitHub Releases · Kèm SHA256 & Ed25519 (.sig)",
    recommended: true,
  },
  {
    id: "portable",
    badge: "KHÔNG CẦN CÀI ĐẶT",
    title: "Bản Portable (.zip)",
    format: ".zip · giải nén chạy ngay",
    description:
      "Giải nén là chạy ngay trên Windows 10/11 không cần quyền cài đặt. Hỗ trợ cập nhật 1-click xác thực chữ ký Ed25519 (.sig) fail-closed, tiện mang theo thư mục dự án hoặc dùng song song.",
    cta: `Tải Portable v${VERSION}`,
    href: RELEASE_URL,
    meta: "Windows 10/11 x64 · GitHub Releases · Kèm SHA256 & Ed25519 (.sig)",
  },
];

export type ReleaseSummary = {
  version: string;
  date: string;
  summary: string;
  latest?: boolean;
};

export const RECENT_RELEASES: ReleaseSummary[] = [
  {
    version: "v4.1.2",
    date: "12/2026",
    summary:
      "Hoàn thiện toàn diện bố cục Desktop Pro-App cho Studio v4 (header 1 hàng 48px, Preview + Mini Waveform Timeline hiển thị trọn vẹn, Overdrive Dial đồng bộ số liệu thật, dropdown drop-up không cắt đáy và giữ idle_raf = 0 cùng 100% Sakuga VFX v2).",
    latest: true,
  },
  {
    version: "v4.1.1",
    date: "12/2026",
    summary:
      "Hỗ trợ tự cập nhật 1-click ngay trong app cho bản cài đặt Windows Setup (.exe) với xác thực SHA-256 + chữ ký Ed25519 fail-closed, tự động hóa 100% ký & phát hành GitHub Release trên CI.",
  },
  {
    version: "v4.1.0",
    date: "12/2026",
    summary:
      "Tích hợp trọn bộ Sakuga VFX v2 (31/31 Anime-Reactive UI Controls, 38 chữ Katakana SFX, sprite 43-frame), ra mắt Command Palette Ctrl+K, Wind-Smear Swipe Deck, AI Quick Command Bar & Sakuga Motion Lab kèm công tắc bật/tắt tức thì.",
  },
  {
    version: "v4.0.1",
    date: "12/2026",
    summary:
      "Tương thích hoàn toàn FFmpeg 9.1/8/7 (-/filter_complex & -aac_coder fast) và chuẩn hóa đường dẫn ngắn Windows 8.3.",
  },
  {
    version: "v4.0.0",
    date: "12/2026",
    summary:
      "Ra mắt Studio v4.0: Dynamic Adaptive Blur, phụ đề CapCut Pro, lồng tiếng đa nhân vật + tách vocal ONNX (-14 LUFS), Mini Waveform Timeline, Series Continuity Memory, Batch Render & 46 công cụ MCP.",
  },
];

export type MarqueeItem = { han?: string; label: string; note?: string };

/** Source integrations and publishing channels are intentionally described separately on the page. */
export const PLATFORM_ITEMS: MarqueeItem[] = [
  { han: "抖音", label: "Douyin" },
  { han: "哔哩哔哩", label: "Bilibili" },
  { han: "小红书", label: "Xiaohongshu" },
  { han: "快手", label: "Kuaishou", note: "source" },
  { label: "MP4 / MKV", note: "local" },
  { label: "TikTok" },
  { label: "YouTube Shorts" },
  { label: "Facebook Reels", note: "Page" },
];

export const TECH_ITEMS: MarqueeItem[] = [
  { label: "Sakuga VFX v2 (31 Controls)" },
  { label: "38 Katakana SFX" },
  { label: "Command Palette Ctrl+K" },
  { label: "Dynamic Adaptive Blur" },
  { label: "CapCut Pro ASS Engine" },
  { label: "Multi-Zone OCR" },
  { label: "Speaker Diarization" },
  { label: "UVR MDX-Net / RoFormer" },
  { label: "Hybrid Gating" },
  { label: "Mastering -14 LUFS" },
  { label: "Mini Waveform 60fps" },
  { label: "Series Continuity Memory" },
  { label: "Batch Render Checkpoint" },
  { label: "Pre-Publish QC Guard" },
  { label: "46 MCP Autopilot Tools" },
  { label: "faster-whisper ASR" },
  { label: "ElevenLabs / Azure / Edge TTS" },
  { label: "FFmpeg 7 / 8 / 9+" },
  { label: "NVENC / QSV / AMF" },
  { label: "SQLite WAL + SSE" },
  { label: "Windows DPAPI & Ed25519" },
];

export const PIPELINE_STEPS = [
  {
    title: "Quét đa vùng hoặc bóc thoại. Nhớ xuyên tập.",
    label: "VIETSUB · MULTI-ZONE OCR, ASR & CONTINUITY",
    body: "Dán link Douyin, Bilibili, Xiaohongshu, Kuaishou, TikTok, YouTube hoặc mở MP4/MKV. Bóc băng bằng ASR cục bộ faster-whisper hoặc Multi-Zone OCR tracking khung chữ từng câu, rồi dịch AI song song có Hồ sơ Series & Trí nhớ xuyên tập (10 tập gần nhất) giữ chuẩn nhân vật và xưng\u00a0hô.",
    note: "Multi-Zone OCR · faster-whisper ASR · Series Profile · Continuity Memory",
    icon: "scan",
  },
  {
    title: "Xóa sub sạch. Lồng tiếng đa vai chuẩn -14 LUFS.",
    label: "STUDIO V4 · BLUR ĐỘNG, WAVEFORM & ĐA NHÂN VẬT",
    body: "Dynamic Adaptive Blur (maskedmerge) tự bật/tắt theo khung chữ không lộ vệt mờ, phụ đề CapCut Pro tự ngắt dòng & tô màu từ khóa. Phân cụm giọng nói (Diarization), tách vocal ONNX kèm Hybrid Gating giữ trọn tiếng động/nhạc nền và chỉnh trực tiếp trên Mini Waveform Timeline nghe thử < 0,5\u00a0giây.",
    note: "Dynamic Blur · CapCut Pro ASS · Voice Cast · UVR/RoFormer · -14 LUFS",
    icon: "edit",
  },
  {
    title: "Kiểm duyệt tự động. Xuất hàng loạt cả series.",
    label: "QC GUARD · BATCH RENDER & 46 CÔNG CỤ MCP",
    body: "Pre-Publish QC Guard tự chấm điểm 0–100 (sót chữ Hán, tua tốc độ, sai glossary, lệch -14 LUFS) và AI tự sửa nhiều vòng. Batch Render toàn bộ tab có checkpoint khôi phục 6 pha, mở rộng 46 công cụ MCP cho AI Agent tự chạy cả thư mục video và xuất bản an toàn qua Publish\u00a0Hub.",
    note: "Pre-Publish QC · Batch Checkpoint · 46 MCP Tools · Publish Hub",
    icon: "publish",
  },
] as const;

export const FAQS = [
  {
    q: `Có gì mới trong VietSub Studio v${VERSION} (Sakuga VFX v2) và hệ sinh thái Studio v4?`,
    a: `Bản v${VERSION} tích hợp trọn vẹn 100% bộ Sakuga VFX v2 (31/31 Web Components: 19 control v2 mới + 12 classic, 38 chữ Katakana SFX và công tắc 43-frame vẽ tay) theo giao diện Dark Studio không cắt hiệu ứng, bổ sung 4 module mới: Command Palette (Ctrl+K), Wind-Smear Swipe Deck duyệt nhanh Style Preset & lỗi QC, AI Quick Command Bar (Beam-Launch Composer + Pull-to-Refresh) và Sakuga Motion Lab — kèm công tắc tổng bật/tắt tức thì (tôn trọng prefers-reduced-motion, giữ nguyên 100% hiệu ứng cũ & 115 legacy DOM IDs). Kế thừa trọn bộ Studio v4.0/v4.0.1 gồm: Dynamic Adaptive Blur (maskedmerge) & phụ đề CapCut Pro; Lồng tiếng đa nhân vật (Diarization + Voice Cast), tách vocal ONNX (UVR MDX-Net / RoFormer) kèm Hybrid Gating chuẩn -14 LUFS; Mini Waveform Timeline 60fps nghe thử < 0,5 giây; Hồ sơ Series, Trí nhớ xuyên tập (10 tập) & Batch Render toàn bộ tab; Pre-Publish QC Guard, 46 công cụ MCP Autopilot và tương thích FFmpeg 7/8/9+.`,
  },
  {
    q: "Tôi nên chọn bản cài đặt nào cho Windows 10/11 và cần cài thêm gói gì?",
    a: `VietSub Studio v${VERSION} phát hành trên GitHub Releases với ba cách cài đặt cho Windows 10/11 (64-bit): Windows Installer (.exe), bản Portable (.zip) giải nén chạy ngay kèm chữ ký Ed25519 (.sig) cập nhật 1-click, và lệnh cài nhanh qua winget (tất cả đều tắt nén UPX). Cần có FFmpeg/FFprobe (hỗ trợ đầy đủ FFmpeg 7, 8 và 9+) trong PATH. Nhân ứng dụng gọn nhẹ chạy được ngay bằng FFmpeg + DSP thuần Python; nếu muốn tăng tốc GPU cho tách vocal ONNX / nhận diện người nói hoặc dùng Edge TTS, có thể cài thêm tùy chọn onnxruntime-gpu (CUDA), onnxruntime-directml (AMD/Intel/NVIDIA trên Windows), edge-tts và faster-whisper.`,
  },
  {
    q: "Dynamic Adaptive Blur và phụ đề chuẩn CapCut Pro hoạt động ra sao?",
    a: "Multi-Zone OCR theo dõi khung chữ (ocr_bboxes) cho từng câu trên nhiều vùng cùng lúc. Bộ mặt nạ alpha động Dynamic Adaptive Blur (FFmpeg maskedmerge) tự bật/tắt mượt mà với hysteresis 350ms, fade 100ms và feather 10px — chỉ làm mờ khi có chữ gốc nên không lộ vệt mờ ở cảnh trống và không chớp giật. Bộ phụ đề CapCut Pro ASS tự ngắt dòng theo ngữ nghĩa tiếng Việt (bảo vệ cụm danh từ và xưng hô), tô sáng 1–2 từ khóa đắt giá mỗi câu, hỗ trợ hiệu ứng pop-in, chống đè đa nhân vật và lưới Safe Zone 9:16 / 16:9.",
  },
  {
    q: "Lồng tiếng đa nhân vật, tách giọng gốc AI và chuẩn -14 LUFS có cần card NVIDIA?",
    a: "Không bắt buộc có GPU NVIDIA. Studio v4 tự phân cụm giọng nói (ONNX WeSpeaker/CAM++ hoặc fallback DSP theo cao độ F0), lưu bảng phân vai Voice Cast theo từng bộ phim và tách giọng gốc bằng ONNX UVR MDX-Net / Mel-Band RoFormer kết hợp Hybrid Gating giữ 100% tiếng súng, nhạc nền, tiếng cười ở khoảng lặng > 500ms. Hệ thống tự rút gọn câu dài tránh tua giọng, hỗ trợ nói chồng đa làn, chuẩn hóa âm lượng EBU R128 -14 LUFS và tự chọn GPU (NVENC / QSV / AMF) hoặc CPU libx264; gói tăng tốc ONNX hỗ trợ cả onnxruntime-gpu (NVIDIA) lẫn onnxruntime-directml (AMD/Intel/NVIDIA).",
  },
  {
    q: "Hồ sơ Series, Trí nhớ xuyên tập và Batch Render giúp gì khi làm phim dài tập?",
    a: "Thay vì chỉnh tay lại từ đầu mỗi tập, Hồ sơ Series (series_profile.json) lưu trọn bộ vùng crop, Dynamic Blur, style phụ đề, từ điển Glossary và bảng phân vai Voice Cast. Trí nhớ xuyên tập (Continuity Memory) tự động lưu tuyến nhân vật, quan hệ xưng hô A → B và tóm tắt 10 tập gần nhất để đưa vào prompt dịch cho các tập kế tiếp. Batch Render cho phép xuất hàng loạt toàn bộ tab đang mở theo mẫu tên {series}_{ep} với checkpoint atomic 6 giai đoạn tự khôi phục nếu bị gián đoạn.",
  },
  {
    q: "Pre-Publish QC Guard, 46 công cụ MCP Autopilot và bảo mật dữ liệu hoạt động ra sao?",
    a: "Trước khi xuất bản, Pre-Publish QC Guard chấm điểm 0–100 trên 6 nhóm luật (sót chữ Hán/CJK, tốc độ TTS quá nhanh, sai thuật ngữ glossary, CPS/tràn dòng, lệch tiếng-hình và lệch chuẩn -14 LUFS), cho phép bấm lỗi nhảy thẳng mốc video hoặc để AI Auto-Fix tự sửa nhiều vòng. MCP Server cục bộ (stdio / HTTP loopback có token bảo vệ) mở rộng lên 46 công cụ và 9 tài nguyên giúp AI Agent tự xử lý trọn bộ cả thư mục video. Video chạy cục bộ trên máy bạn; API key (ElevenLabs, Azure AI Speech, LLM) mã hóa bằng Windows DPAPI và video chỉ đăng qua Publish Hub (Assisted Upload hoặc YouTube Data API v3) khi bạn xác nhận.",
  },
];
