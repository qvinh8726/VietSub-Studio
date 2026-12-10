// One source of truth for every download surface.
export const VERSION = "3.3.0";
export const VERSION_SHORT = "3.3";
export const REPO_URL = "https://github.com/qvinh8726/VietSub-Studio";
export const BUILD_URL = `${REPO_URL}/actions`;
export const RELEASES_URL = `${REPO_URL}/releases`;
export const RELEASE_URL = `${REPO_URL}/releases/tag/v${VERSION}`;
export const CHECKSUM_URL = RELEASE_URL;
export const CHANGELOG_URL = `${REPO_URL}/blob/main/CHANGELOG.md`;
export const WINGET_COMMAND = "winget install qvinh8726.VietSubStudio";

export const HERO_PIPELINE_STEPS = [
  "Douyin / MP4",
  "OCR hoặc ASR",
  "Dịch AI",
  "Sửa SRT ảo hóa",
  "Lồng tiếng TTS",
  "Render FFmpeg",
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
      "Trình cài đặt chuẩn cho Windows 10/11 (64-bit). Tự tạo lối tắt Start Menu, gỡ cài đặt gọn gàng qua Windows Settings, cập nhật qua bộ cài mới hoặc winget và không dùng nén UPX.",
    cta: `Tải Installer v${VERSION}`,
    href: RELEASE_URL,
    meta: "Windows 10/11 x64 · GitHub Releases · Kèm checksum SHA256",
    recommended: true,
  },
  {
    id: "portable",
    badge: "KHÔNG CẦN CÀI ĐẶT",
    title: "Bản Portable (.zip)",
    format: ".zip · giải nén chạy ngay",
    description:
      "Giải nén là chạy ngay trên Windows 10/11 không cần quyền cài đặt. Hỗ trợ cập nhật 1-click xác thực chữ ký Ed25519 (.sig), tiện mang theo thư mục dự án hoặc dùng song song.",
    cta: `Tải Portable v${VERSION}`,
    href: RELEASE_URL,
    meta: "Windows 10/11 x64 · GitHub Releases · Kèm SHA256 & Ed25519 (.sig)",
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
  { label: "faster-whisper ASR" },
  { label: "ElevenLabs TTS" },
  { label: "Azure AI Speech" },
  { label: "Windows DPAPI" },
  { label: "SQLite WAL + SSE" },
  { label: "Virtual SRT Editor" },
  { label: "OCR Prefetch Worker" },
  { label: "Parallel AI Translate" },
  { label: "Provider Registry" },
  { label: "MCP Server" },
  { label: "Plugin SDK" },
  { label: "CLI automate.py" },
  { label: "NVIDIA NVENC" },
  { label: "VI / EN Bilingual UI" },
  { label: "Ed25519 Signed" },
];

export const PIPELINE_STEPS = [
  {
    title: "Bóc băng giọng nói hoặc quét chữ.",
    label: "VIETSUB · OCR & ASR",
    body: "Dán link Douyin, Bilibili, Xiaohongshu, Kuaishou, TikTok, YouTube hoặc mở file MP4/MKV. Bóc băng trực tiếp bằng ASR cục bộ faster-whisper hoặc VideOCR worker thường trú, rồi dịch AI song song có giới hạn tốc độ kèm Từ điển\u00a0Glossary.",
    note: "faster-whisper ASR · OCR Worker · Dịch song song · Glossary JSON",
    icon: "scan",
  },
  {
    title: "Sửa SRT mượt. Lồng tiếng chuẩn.",
    label: "AUTO EDIT · VIRTUAL SRT & TTS",
    body: "Biên tập file lớn mượt mà trên Trình sửa SRT ảo hóa (kiểm tra CPS, giãn câu, dời mốc, xuất WebVTT/song ngữ), gắn phụ đề động ASS, lồng tiếng ElevenLabs hoặc Azure AI Speech tới 20.000 câu / 12 giờ và render FFmpeg\u00a0NVENC.",
    note: "Virtual SRT · ElevenLabs / Azure DPAPI · FFmpeg NVENC / CPU",
    icon: "edit",
  },
  {
    title: "Xuất bản an toàn. Mở rộng cho AI.",
    label: "PUBLISH HUB & HỆ SINH THÁI V3",
    body: "Hàng đợi SQLite bền vững cùng tiến độ thời gian thực qua SSE. Đăng đa nền tảng với Assisted Upload và YouTube Data API v3; tự động hóa và mở rộng qua Provider Registry, MCP Server, Plugin SDK và CLI\u00a0automate.py.",
    note: "SQLite WAL · SSE · Provider Registry · MCP · Plugin SDK · CLI",
    icon: "publish",
  },
] as const;

export const FAQS = [
  {
    q: "Tôi nên chọn bản cài đặt nào cho Windows 10/11?",
    a: "VietSub Studio v3.3.0 phát hành trên GitHub Releases với ba cách cài đặt cho Windows 10/11 (64-bit): Windows Installer (.exe) tiện lợi với lối tắt Start Menu, bản Portable (.zip) giải nén chạy ngay không cần cài, và lệnh cài nhanh qua winget. Cả bản cài đặt lẫn Portable đều tắt nén UPX để hạn chế báo nhầm diệt virus; bản Windows Installer (.exe) đi kèm tệp kiểm tra SHA256 (cập nhật qua bộ cài mới hoặc winget), còn bản Portable (.zip) đi kèm SHA256 cùng chữ ký số Ed25519 (.sig) và hỗ trợ cập nhật 1-click trong ứng dụng.",
  },
  {
    q: "ASR cục bộ (faster-whisper) khác và bổ trợ VideOCR thế nào?",
    a: "Khi video không có phụ đề cứng (hardsub), chữ nền phức tạp hoặc bạn muốn bóc băng trực tiếp từ lời thoại, ASR cục bộ dùng faster-whisper xử lý âm thanh ngay trên máy và tích hợp xuyên suốt cả luồng VietSub lẫn Auto Edit. Khi cần quét chữ trên khung hình, VideOCR có thể tự dò đường dẫn cài đặt cùng OCR worker thường trú chạy trước video kế tiếp trong hàng đợi khi GPU rảnh.",
  },
  {
    q: "ElevenLabs, Azure AI Speech và mã hóa API key bằng DPAPI hoạt động ra sao?",
    a: "v3.0.0 bổ sung hai nhà cung cấp TTS chính thức là ElevenLabs (eleven_flash_v2_5, eleven_multilingual_v2) và Azure AI Speech bên cạnh CapCut TTS (dịch vụ không chính thức). Hệ thống hỗ trợ xử lý file SRT dài tới 20.000 câu hoặc 12 giờ. Toàn bộ API key, cookie và OAuth2 token được lưu mã hóa bằng Windows DPAPI trên máy bạn, đồng thời bị che tự động khỏi file nhật ký và gói chẩn đoán.",
  },
  {
    q: "Kiến trúc v3.0 (SQLite, SSE, Trình sửa SRT ảo hóa, giao diện VI/EN) cải thiện gì?",
    a: "Hàng đợi chuyển sang SQLite (chế độ WAL) giúp lưu bền trạng thái và tự ghi nhận job gián đoạn sau khi tắt mở lại app. Tiến độ thật và ETA được đẩy thời gian thực qua SSE thay vì polling liên tục. Dịch AI qua API chạy song song có giới hạn tốc độ và tự lùi theo Retry-After. Trình sửa SRT ảo hóa giúp cuộn mượt file hàng chục nghìn câu, hỗ trợ kiểm tra tốc độ đọc (CPS), giãn câu, dời mốc, xuất WebVTT/SRT song ngữ, và toàn bộ giao diện ứng dụng hỗ trợ song ngữ Việt / Anh.",
  },
  {
    q: "Provider Registry, MCP Server, Plugin SDK và CLI automate.py dùng để làm gì?",
    a: "Kiến trúc Provider Registry của v3.0.0 chuẩn hóa cách đăng ký nguồn tải, OCR, ASR, dịch AI, TTS và xuất bản. Nhà phát triển và người dùng nâng cao có thể viết phần mở rộng qua Plugin SDK, tích hợp quy trình vào script bằng CLI automate.py (cùng tài liệu OpenAPI 3.1 cục bộ), hoặc kết nối AI agent qua MCP Server cục bộ để điều phối tác vụ có kiểm soát token.",
  },
  {
    q: "Tôi có cần card NVIDIA? Dữ liệu cá nhân và Publish Hub được bảo vệ thế nào?",
    a: "Không bắt buộc có GPU NVIDIA: app tự kiểm tra khả năng h264_nvenc thực tế và tự động chuyển sang CPU libx264 khi cần. Video được xử lý cục bộ trên máy bạn; chỉ văn bản cần dịch hoặc lồng tiếng mới gửi tới nhà cung cấp AI/TTS bạn chọn, và video chỉ tải lên kênh khi bạn xác nhận trong Publish Hub (chế độ Assisted Upload mặc định an toàn hoặc YouTube Data API v3 qua OAuth2 PKCE). Khi dọn video nguồn hàng loạt, tệp .vi.srt luôn được giữ lại mặc định.",
  },
];
