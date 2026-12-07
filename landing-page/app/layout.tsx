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

const TITLE = `VietSub Studio v${VERSION} — Tự động hóa phụ đề & lồng tiếng video trên Windows`;
const DESCRIPTION = `VietSub Studio v${VERSION}: Công cụ desktop Windows mã nguồn mở tự động hóa trọn quy trình làm phụ đề & lồng tiếng video — Douyin/MP4, ASR cục bộ faster-whisper hoặc VideOCR, dịch AI song song, trình sửa SRT ảo hóa, lồng tiếng ElevenLabs & Azure AI Speech bảo mật DPAPI, render FFmpeg NVENC, MCP Server, Plugin SDK và CLI automate.py.`;

export const metadata: Metadata = {
  ...(siteUrl ? { metadataBase: new URL(siteUrl) } : {}),
  title: TITLE,
  description: DESCRIPTION,
  applicationName: "VietSub Studio",
  keywords: [
    "VietSub Studio",
    `VietSub Studio v${VERSION}`,
    "làm phụ đề tự động",
    "lồng tiếng video AI",
    "faster-whisper ASR",
    "VideOCR",
    "ElevenLabs TTS",
    "Azure AI Speech",
    "trình sửa SRT ảo hóa",
    "FFmpeg NVENC",
    "MCP Server",
    "Plugin SDK",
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
      "Công cụ desktop Windows mã nguồn mở tự động hóa trọn quy trình phụ đề & lồng tiếng video: ASR faster-whisper, ElevenLabs & Azure TTS, SRT ảo hóa, SQLite + SSE, MCP Server & CLI.",
    type: "website",
    locale: "vi_VN",
    siteName: "VietSub Studio",
  },
  twitter: {
    card: "summary_large_image",
    title: TITLE,
    description:
      "Douyin/MP4 → OCR hoặc ASR faster-whisper → Dịch AI song song → Sửa SRT ảo hóa → Lồng tiếng ElevenLabs/Azure → Render FFmpeg NVENC.",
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
