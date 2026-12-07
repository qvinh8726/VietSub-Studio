// One source of truth for every download surface, including the legacy relay entry.
export const VERSION = "3.0.0";
export const VERSION_SHORT = "3.0";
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

export type SubtitleLine = {
  start: number;
  end: number;
  zh: string;
  vi: string;
};

export type SandboxPlatform = {
  id: "douyin" | "bilibili" | "xiaohongshu" | "kuaishou";
  label: string;
  han: string;
  shareUrl: string;
  /** Width / height of the video. */
  ratio: number;
  /** Where the burned-in subtitle sits, as fractions of the video height. */
  band: { top: number; height: number };
  scene: string;
  glow: string;
  watermark: string;
  /** Text elsewhere in the frame that OCR picks up when it scans the whole frame. */
  noise: string;
  icon: "headphones" | "cpu" | "coffee" | "pot";
  lines: SubtitleLine[];
};

export const SANDBOX_LOOP_SECONDS = 10.2;

export const SANDBOX_PLATFORMS: SandboxPlatform[] = [
  {
    id: "douyin",
    label: "Douyin",
    han: "抖音",
    shareUrl:
      "4.89 复制打开抖音，看看【VietSub演示】https://v.douyin.com/demo-vs/",
    ratio: 9 / 16,
    band: { top: 0.79, height: 0.09 },
    scene: "linear-gradient(165deg, #1d2b52 0%, #3b1f45 52%, #0d1322 100%)",
    glow: "radial-gradient(60% 40% at 30% 30%, rgba(255, 64, 129, 0.35), transparent 70%), radial-gradient(50% 35% at 75% 60%, rgba(37, 244, 238, 0.22), transparent 70%)",
    watermark: "抖音号：VietSub演示",
    noise: "抖音号：VietSub演示",
    icon: "headphones",
    lines: [
      {
        start: 1.2,
        end: 3.8,
        zh: "大家好，今天带你们看看这款新耳机。",
        vi: "Chào mọi người, hôm nay mình cho các bạn xem chiếc tai nghe mới này.",
      },
      {
        start: 4.1,
        end: 6.6,
        zh: "音质真的很清楚，低音也很足。",
        vi: "Âm thanh thật sự rất rõ, âm trầm cũng rất đầy.",
      },
      {
        start: 7.0,
        end: 9.6,
        zh: "喜欢的话记得点赞关注哦！",
        vi: "Nếu thích thì nhớ thả tim và theo dõi nhé!",
      },
    ],
  },
  {
    id: "bilibili",
    label: "Bilibili",
    han: "哔哩哔哩",
    shareUrl: "【新显卡4K实测】https://b23.tv/demo-vs",
    ratio: 16 / 9,
    band: { top: 0.8, height: 0.12 },
    scene: "linear-gradient(160deg, #0b2a3c 0%, #164a63 55%, #071a26 100%)",
    glow: "radial-gradient(55% 45% at 70% 35%, rgba(0, 174, 236, 0.32), transparent 70%), radial-gradient(40% 35% at 20% 70%, rgba(251, 114, 153, 0.22), transparent 70%)",
    watermark: "BV1VietSub2026",
    noise: "弹幕：太强了！",
    icon: "cpu",
    lines: [
      {
        start: 1.2,
        end: 3.8,
        zh: "这一期我们来测试新显卡的性能。",
        vi: "Số này chúng ta sẽ thử hiệu năng của card đồ hoạ mới.",
      },
      {
        start: 4.1,
        end: 6.6,
        zh: "在4K画质下帧数依然很稳定。",
        vi: "Ở chất lượng 4K, khung hình vẫn rất ổn định.",
      },
      {
        start: 7.0,
        end: 9.6,
        zh: "别忘了一键三连支持一下！",
        vi: "Đừng quên like, tặng xu và lưu video để ủng hộ nhé!",
      },
    ],
  },
  {
    id: "xiaohongshu",
    label: "Xiaohongshu",
    han: "小红书",
    shareUrl: "小巷里的宝藏咖啡店 http://xhslink.com/demo-vs",
    ratio: 9 / 16,
    band: { top: 0.76, height: 0.09 },
    scene: "linear-gradient(165deg, #4a2b1d 0%, #6b3a24 45%, #24150f 100%)",
    glow: "radial-gradient(55% 40% at 35% 35%, rgba(255, 196, 120, 0.32), transparent 70%), radial-gradient(45% 35% at 70% 70%, rgba(255, 36, 66, 0.18), transparent 70%)",
    watermark: "小红书号：2026demo",
    noise: "小红书号：2026demo",
    icon: "coffee",
    lines: [
      {
        start: 1.2,
        end: 3.8,
        zh: "这家咖啡店藏在小巷子里。",
        vi: "Quán cà phê này nằm khuất trong một con hẻm nhỏ.",
      },
      {
        start: 4.1,
        end: 6.6,
        zh: "拿铁的奶泡特别绵密。",
        vi: "Lớp bọt sữa của ly latte cực kỳ mịn.",
      },
      {
        start: 7.0,
        end: 9.6,
        zh: "周末来打卡一定不会失望。",
        vi: "Cuối tuần ghé check-in chắc chắn sẽ không thất vọng.",
      },
    ],
  },
  {
    id: "kuaishou",
    label: "Kuaishou",
    han: "快手",
    shareUrl: "家常红烧肉做法 https://v.kuaishou.com/demo-vs",
    ratio: 9 / 16,
    band: { top: 0.8, height: 0.09 },
    scene: "linear-gradient(165deg, #3f2a0f 0%, #5e3a12 50%, #1f150a 100%)",
    glow: "radial-gradient(55% 40% at 40% 35%, rgba(255, 128, 32, 0.35), transparent 70%), radial-gradient(40% 30% at 70% 65%, rgba(255, 214, 102, 0.2), transparent 70%)",
    watermark: "快手号：demo2026",
    noise: "快手号：demo2026",
    icon: "pot",
    lines: [
      {
        start: 1.2,
        end: 3.8,
        zh: "今天教大家做一道家常红烧肉。",
        vi: "Hôm nay mình dạy mọi người làm món thịt kho tàu kiểu gia đình.",
      },
      {
        start: 4.1,
        end: 6.6,
        zh: "先把五花肉切成小块焯水。",
        vi: "Trước tiên thái thịt ba chỉ thành miếng nhỏ rồi chần qua nước sôi.",
      },
      {
        start: 7.0,
        end: 9.6,
        zh: "小火慢炖四十分钟就好了。",
        vi: "Hầm lửa nhỏ bốn mươi phút là xong.",
      },
    ],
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
    body: "Dán link Douyin, Bilibili, Xiaohongshu, Kuaishou, TikTok, YouTube hoặc mở file MP4/MKV. Bóc băng trực tiếp bằng ASR cục bộ faster-whisper hoặc VideOCR worker thường trú, rồi dịch AI song song có giới hạn tốc độ kèm Từ điển Glossary.",
    note: "faster-whisper ASR · OCR Worker · Dịch song song · Glossary JSON",
    icon: "scan",
  },
  {
    title: "Sửa SRT mượt. Lồng tiếng chuẩn.",
    label: "AUTO EDIT · VIRTUAL SRT & TTS",
    body: "Biên tập file lớn mượt mà trên Trình sửa SRT ảo hóa (kiểm tra CPS, giãn câu, dời mốc, xuất WebVTT/song ngữ), gắn phụ đề động ASS, lồng tiếng ElevenLabs hoặc Azure AI Speech tới 20.000 câu / 12 giờ và render FFmpeg NVENC.",
    note: "Virtual SRT · ElevenLabs / Azure DPAPI · FFmpeg NVENC / CPU",
    icon: "edit",
  },
  {
    title: "Xuất bản an toàn. Mở rộng cho AI.",
    label: "PUBLISH HUB & HỆ SINH THÁI V3",
    body: "Hàng đợi SQLite bền vững cùng tiến độ thời gian thực qua SSE. Đăng đa nền tảng với Assisted Upload và YouTube Data API v3; tự động hóa và mở rộng qua Provider Registry, MCP Server, Plugin SDK và CLI automate.py.",
    note: "SQLite WAL · SSE · Provider Registry · MCP · Plugin SDK · CLI",
    icon: "publish",
  },
] as const;

export const FAQS = [
  {
    q: "Tôi nên chọn bản cài đặt nào cho Windows 10/11?",
    a: "VietSub Studio v3.0.0 phát hành trên GitHub Releases với ba cách cài đặt cho Windows 10/11 (64-bit): Windows Installer (.exe) tiện lợi với lối tắt Start Menu, bản Portable (.zip) giải nén chạy ngay không cần cài, và lệnh cài nhanh qua winget. Cả bản cài đặt lẫn Portable đều tắt nén UPX để hạn chế báo nhầm diệt virus; bản Windows Installer (.exe) đi kèm tệp kiểm tra SHA256 (cập nhật qua bộ cài mới hoặc winget), còn bản Portable (.zip) đi kèm SHA256 cùng chữ ký số Ed25519 (.sig) và hỗ trợ cập nhật 1-click trong ứng dụng.",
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
