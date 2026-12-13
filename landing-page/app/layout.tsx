import type { Metadata, Viewport } from "next";
import { Be_Vietnam_Pro, JetBrains_Mono, Noto_Sans_SC } from "next/font/google";
import { REPO_URL, VERSION } from "../components/landing/data";
import "./globals.css";

// Headings and body: designed for Vietnamese diacritics.
const sansFont = Be_Vietnam_Pro({
  subsets: ["latin", "vietnamese"],
  weight: ["400", "500", "600", "700", "800"],
  variable: "--font-sans",
  display: "swap",
});

// Chinese text in the sandbox and marquee. Not preloaded: the browser fetches only the slices the page uses.
const cjkFont = Noto_Sans_SC({
  subsets: ["latin"],
  variable: "--font-cjk",
  display: "swap",
  preload: false,
});

// SRT blocks, timecodes, and winget command.
const monoFont = JetBrains_Mono({
  subsets: ["latin", "vietnamese"],
  variable: "--font-mono",
  display: "swap",
});

const siteUrl = process.env.NEXT_PUBLIC_SITE_URL
  ? process.env.NEXT_PUBLIC_SITE_URL
  : process.env.VERCEL_PROJECT_PRODUCTION_URL
    ? `https://${process.env.VERCEL_PROJECT_PRODUCTION_URL}`
    : process.env.VERCEL_URL
      ? `https://${process.env.VERCEL_URL}`
      : undefined;

const TITLE = `VietSub Studio v${VERSION} — Studio v4, Sakuga VFX v2 & lồng tiếng đa nhân vật`;
const DESCRIPTION = `VietSub Studio v${VERSION}: Công cụ desktop Windows mã nguồn mở nâng tầm lên Studio v4.1 với Sakuga VFX v2 (31 UI controls hoạt hình, Command Palette Ctrl+K, Swipe Deck, Motion Lab), lồng tiếng đa nhân vật & tách vocal AI chuẩn -14 LUFS, xóa sub Dynamic Adaptive Blur không lộ vệt mờ, phụ đề CapCut Pro, Mini Waveform Timeline 60fps, Hồ sơ Series & Trí nhớ xuyên tập, Batch Render, Pre-Publish QC Guard, 46 công cụ MCP và hỗ trợ FFmpeg 7/8/9+.`;

export const metadata: Metadata = {
  ...(siteUrl ? { metadataBase: new URL(siteUrl) } : {}),
  title: TITLE,
  description: DESCRIPTION,
  applicationName: "VietSub Studio",
  keywords: [
    "VietSub Studio",
    `VietSub Studio v${VERSION}`,
    "Studio v4.1",
    "Sakuga VFX v2",
    "Anime-Reactive UI",
    "lồng tiếng đa nhân vật",
    "tách giọng gốc AI",
    "Dynamic Adaptive Blur",
    "phụ đề CapCut Pro",
    "Mini Waveform Timeline",
    "Series Continuity Memory",
    "Batch Render",
    "Pre-Publish QC",
    "MCP Autopilot",
    "faster-whisper ASR",
    "FFmpeg 9",
    "Windows mã nguồn mở",
  ],
  authors: [{ name: "qvinh8726", url: REPO_URL }],
  creator: "qvinh8726",
  robots: {
    index: true,
    follow: true,
  },
  openGraph: {
    title: TITLE,
    description:
      "Studio v4.1 trên Windows: Sakuga VFX v2 (31 controls hoạt hình, Ctrl+K Command Palette), lồng tiếng đa nhân vật chuẩn -14 LUFS, tách vocal ONNX giữ nhạc nền, Dynamic Adaptive Blur không lộ vệt mờ, Mini Waveform Timeline, Batch Render & 46 công cụ MCP.",
    type: "website",
    locale: "vi_VN",
    siteName: "VietSub Studio",
  },
  twitter: {
    card: "summary_large_image",
    title: TITLE,
    description:
      "Multi-Zone OCR / ASR → Trí nhớ xuyên tập → Dynamic Blur & CapCut Pro ASS → Lồng tiếng đa vai -14 LUFS → Mini Waveform & QC → Batch Render & 46 công cụ MCP.",
  },
};

export const viewport: Viewport = {
  themeColor: "#07110e",
  colorScheme: "dark",
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="vi">
      <body
        className={`${sansFont.variable} ${cjkFont.variable} ${monoFont.variable}`}
      >
        {children}
      </body>
    </html>
  );
}
