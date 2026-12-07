"use client";

import {
  AudioLines,
  Blocks,
  Bot,
  Check,
  Cpu,
  Database,
  FileCheck2,
  Languages,
  Layers3,
  LockKeyhole,
  Mic,
  Plug,
  Radio,
  ScanText,
  Sparkles,
  Subtitles,
  Terminal,
  Zap,
} from "lucide-react";
import { motion } from "motion/react";
import { useEffect, useRef } from "react";
import type { ReactNode } from "react";
import { VERSION } from "./data";
import { usePrefersReducedMotion } from "./use-reduced-motion";

function Card({
  className,
  children,
}: {
  className?: string;
  children: ReactNode;
}) {
  const reduced = usePrefersReducedMotion();
  return (
    <motion.article
      className={`bento-card ${className ?? ""}`}
      whileHover={reduced ? undefined : { y: -5, rotateX: 0.5, rotateY: -0.5 }}
      transition={{ type: "spring", stiffness: 170, damping: 23 }}
    >
      <div className="bento-inner">{children}</div>
    </motion.article>
  );
}

const ASR_WAVE = [16, 28, 20, 34, 24, 30, 14, 32, 26, 18, 35, 22, 29, 17, 25];

export function BentoGrid() {
  const ref = useRef<HTMLDivElement>(null);
  const reduced = usePrefersReducedMotion();
  useEffect(() => {
    const el = ref.current;
    if (
      !el ||
      reduced ||
      !matchMedia("(hover: hover) and (pointer: fine)").matches
    )
      return;
    let frame = 0;
    let x = 0;
    let y = 0;
    function paint() {
      frame = 0;
      for (const card of el!.querySelectorAll<HTMLElement>(".bento-card")) {
        const r = card.getBoundingClientRect();
        card.style.setProperty("--mx", `${x - r.left}px`);
        card.style.setProperty("--my", `${y - r.top}px`);
      }
    }
    const move = (e: PointerEvent) => {
      x = e.clientX;
      y = e.clientY;
      if (!frame) frame = requestAnimationFrame(paint);
    };
    const enter = () => el.classList.add("is-lit");
    const leave = () => el.classList.remove("is-lit");
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerenter", enter);
    el.addEventListener("pointerleave", leave);
    return () => {
      cancelAnimationFrame(frame);
      el.removeEventListener("pointermove", move);
      el.removeEventListener("pointerenter", enter);
      el.removeEventListener("pointerleave", leave);
    };
  }, [reduced]);

  return (
    <div className="bento" ref={ref}>
      <Card className="bento-asr">
        <div className="bento-topline">
          <span className="bento-icon sun-icon">
            <Mic size={20} aria-hidden="true" />
          </span>
          <span className="feature-badge">MỚI · ASR CỤC BỘ + OCR</span>
        </div>
        <h3>
          Bóc băng bằng faster-whisper.
          <br />
          Thay thế hoặc bổ trợ OCR.
        </h3>
        <p>
          Trích xuất lời thoại trực tiếp bằng <code>faster-whisper</code> chạy
          cục bộ trên máy cho cả <strong>VietSub</strong> lẫn{" "}
          <strong>Auto Edit</strong> khi video không có phụ đề cứng. Song song
          đó, <strong>OCR worker thường trú</strong> tự đọc trước video tiếp
          theo trong hàng đợi khi GPU rảnh, kết hợp tải đa luồng HTTP Range.
        </p>
        <div className="asr-dual-art" aria-hidden="true">
          <div className="asr-track-box">
            <div className="asr-track-head">
              <span>
                <Mic size={12} /> ASR · faster-whisper
              </span>
              <span className="asr-pill-mint">VIETSUB + AUTO EDIT</span>
            </div>
            <div className="asr-mini-wave">
              {ASR_WAVE.map((height, index) => (
                <i key={index} style={{ height: `${height}px` }} />
              ))}
            </div>
          </div>
          <div className="asr-track-box">
            <div className="asr-track-head">
              <span>
                <ScanText size={12} /> OCR WORKER THƯỜNG TRÚ
              </span>
              <span className="asr-pill-sun">PREFETCH GPU</span>
            </div>
            <div className="range-streams">
              {Array.from({ length: 3 }, (_, i) => (
                <span key={i}>
                  <i
                    style={{
                      animationDelay: `${i * -0.7}s`,
                      width: `${52 + i * 16}%`,
                    }}
                  />
                  <b>0{i + 1}</b>
                </span>
              ))}
            </div>
          </div>
        </div>
        <span className="bento-footnote">
          <span className="live-dot" /> Tự dò đường dẫn VideOCR · Xử lý âm thanh
          &amp; khung hình ngay trên máy.
        </span>
      </Card>

      <Card className="bento-tts">
        <div className="bento-topline">
          <span className="bento-icon mint-icon">
            <AudioLines size={20} aria-hidden="true" />
          </span>
          <span className="feature-badge mint-badge">TTS CHÍNH THỨC</span>
        </div>
        <h3>
          ElevenLabs &amp; Azure Speech.
          <br />
          Bảo mật khóa bằng DPAPI.
        </h3>
        <p>
          Hỗ trợ TTS chính thức <strong>ElevenLabs</strong> (
          <code>eleven_flash_v2_5</code> / <code>eleven_multilingual_v2</code>)
          và <strong>Azure AI Speech</strong> bên cạnh CapCut TTS. Mọi API key,
          cookie và token đều mã hóa bằng <strong>Windows DPAPI</strong>; xử lý
          bền bỉ file SRT dài tới <strong>20.000 câu / 12 giờ</strong>.
        </p>
        <div className="tts-stack-art" aria-hidden="true">
          <div className="tts-row">
            <strong>ElevenLabs</strong>
            <span>eleven_flash_v2_5 · multilingual_v2</span>
          </div>
          <div className="tts-row">
            <strong>Azure AI Speech</strong>
            <span>
              <LockKeyhole size={11} /> Mã hóa Windows DPAPI
            </span>
          </div>
          <div className="tts-capacity-bar">
            <span>
              <Check size={12} /> Chia lô bền bỉ tới 20.000 câu · 12 giờ
            </span>
          </div>
        </div>
        <span className="bento-footnote">
          Bí mật luôn bị che khỏi file log và gói chẩn đoán xuất ra.
        </span>
      </Card>

      <Card className="bento-engine">
        <div className="bento-topline">
          <span className="bento-icon sun-icon">
            <Database size={20} aria-hidden="true" />
          </span>
          <span className="feature-badge">HIỆU NĂNG &amp; KIẾN TRÚC V3</span>
        </div>
        <h3>
          Hàng đợi SQLite bền vững.
          <br />
          Tiến độ thời gian thực qua SSE.
        </h3>
        <p>
          Toàn bộ hàng đợi lưu trên <strong>SQLite (WAL)</strong>, tự phục hồi
          trạng thái sau khi khởi động lại. Cập nhật tiến độ &amp; ETA thời gian
          thực qua <strong>SSE</strong>, <strong>dịch AI song song</strong> có
          giới hạn tốc độ &amp; retry theo <code>Retry-After</code> (DeepSeek,
          OpenRouter, Gemini, Custom API), cùng giao diện ứng dụng{" "}
          <strong>song ngữ Việt / Anh</strong>.
        </p>
        <div className="v3-metrics-grid" aria-hidden="true">
          <div className="v3-metric">
            <Database size={14} />
            <div>
              <strong>SQLite WAL</strong>
              <span>Bền vững, phân trang</span>
            </div>
          </div>
          <div className="v3-metric">
            <Radio size={14} />
            <div>
              <strong>SSE Live + ETA</strong>
              <span>Không polling thừa</span>
            </div>
          </div>
          <div className="v3-metric">
            <Zap size={14} />
            <div>
              <strong>Dịch song song</strong>
              <span>Rate-limit &amp; retry</span>
            </div>
          </div>
          <div className="v3-metric">
            <Languages size={14} />
            <div>
              <strong>Song ngữ VI / EN</strong>
              <span>Đổi ngôn ngữ giao diện</span>
            </div>
          </div>
        </div>
        <span className="bento-footnote">
          Cổng DevTools ngẫu nhiên · CSP chặt · Xuất gói chẩn đoán 1-click.
        </span>
      </Card>

      <Card className="bento-srt">
        <div className="bento-topline">
          <span className="bento-icon coral-icon">
            <Subtitles size={20} aria-hidden="true" />
          </span>
          <span className="feature-badge coral-badge">SRT ẢO HÓA + NVENC</span>
        </div>
        <h3>
          Trình sửa SRT ảo hóa mượt mà.
          <br />
          Render FFmpeg tốc độ cao.
        </h3>
        <p>
          Danh sách phụ đề ảo hóa xử lý mượt file hàng chục nghìn dòng, tích hợp
          kiểm tra tốc độ đọc (CPS), giãn câu, dời mốc, xuất WebVTT &amp; SRT
          song ngữ, Từ điển Glossary và phụ đề động ASS. Render{" "}
          <strong>NVIDIA NVENC</strong> (<code>h264_nvenc</code>, tự kiểm tra
          &amp; fallback CPU <code>libx264</code>) với làm mờ nền reframe dọc
          tối ưu.
        </p>
        <div className="srt-nvenc-art" aria-hidden="true">
          <div className="srt-virtual-preview">
            <div className="srt-virtual-head">
              <span>VIRTUALIZED SRT</span>
              <span className="srt-cps-ok">14.2 CPS · OK</span>
            </div>
            <div className="srt-virtual-row">
              <b>12,480</b>
              <span>01:42:18,400 → 01:42:21,200</span>
            </div>
            <p>Cuộn mượt tới 20.000 câu · Hoàn tác .bak tự động</p>
          </div>
          <div className="nvenc-mini-chip">
            <Cpu size={22} strokeWidth={1.4} />
            <strong>NVENC</strong>
            <span>CPU x264 fallback</span>
          </div>
        </div>
        <span className="bento-footnote">
          <span className="live-dot" /> Xuất WebVTT, SRT song ngữ &amp; Glossary
          JSON.
        </span>
      </Card>

      <Card className="bento-ext">
        <div className="bento-topline">
          <span className="bento-icon mint-icon">
            <Blocks size={20} aria-hidden="true" />
          </span>
          <span className="feature-badge mint-badge">
            KHẢ NĂNG MỞ RỘNG · V3.0
          </span>
        </div>
        <h3>
          Provider Registry, MCP Server,
          <br />
          Plugin SDK &amp; CLI automate.py.
        </h3>
        <p>
          Kiến trúc <strong>Provider Registry</strong> thống nhất cho nguồn tải,
          OCR, ASR, dịch AI, TTS và xuất bản. Kết nối AI agent qua{" "}
          <strong>MCP Server</strong> cục bộ, viết phần mở rộng theo chuẩn với{" "}
          <strong>Plugin SDK</strong>, và chạy tự động hóa hàng loạt qua{" "}
          <strong>CLI </strong>
          <code>automate.py</code> cùng tài liệu OpenAPI 3.1.
        </p>
        <div className="ext-modules-grid" aria-hidden="true">
          <div className="ext-module">
            <Blocks size={15} />
            <div>
              <strong>Provider Registry</strong>
              <span>Chuẩn hóa 6 nhóm nhà cung cấp</span>
            </div>
          </div>
          <div className="ext-module">
            <Bot size={15} />
            <div>
              <strong>MCP Server</strong>
              <span>Điều phối cục bộ cho AI agent</span>
            </div>
          </div>
          <div className="ext-module">
            <Plug size={15} />
            <div>
              <strong>Plugin SDK</strong>
              <span>Mở rộng quy trình &amp; provider</span>
            </div>
          </div>
          <div className="ext-module">
            <Terminal size={15} />
            <div>
              <strong>CLI automate.py</strong>
              <span>Tự động hóa script &amp; OpenAPI 3.1</span>
            </div>
          </div>
        </div>
        <span className="bento-footnote">
          API cục bộ bảo vệ bằng token phiên từ cầu nối native desktop.
        </span>
      </Card>

      <Card className="bento-publish">
        <div className="bento-topline">
          <span className="bento-icon mint-icon">
            <Layers3 size={20} aria-hidden="true" />
          </span>
          <span className="feature-badge mint-badge">PUBLISH HUB</span>
        </div>
        <h3>
          Hồ sơ độc lập từng kênh.
          <br />
          Dọn ổ đĩa vẫn giữ phụ đề.
        </h3>
        <p>
          Đăng đa nền tảng với chế độ{" "}
          <strong>Bán tự động (Assisted Upload)</strong> mặc định an toàn, Debug
          Trace ký HMAC, <code>selectors.json</code> ghi đè nóng và{" "}
          <strong>YouTube Data API v3</strong> (OAuth2 PKCE). Khi dọn video
          nguồn hàng loạt, tệp <code>.vi.srt</code> luôn được giữ lại mặc định.
        </p>
        <div className="profile-art" aria-hidden="true">
          {[
            { text: "TK", name: "TikTok", color: "sun" },
            { text: "YT", name: "YouTube Shorts · API v3", color: "coral" },
            { text: "FB", name: "Facebook Page", color: "mint" },
          ].map((p) => (
            <div className={`profile-mini ${p.color}`} key={p.text}>
              <span>{p.text}</span>
              <div>
                <strong>{p.name}</strong>
                <small>
                  <LockKeyhole size={10} /> Profile độc lập
                </small>
              </div>
              <Check size={13} />
            </div>
          ))}
          <div className="storage-inline-guard">
            <span>
              <FileCheck2 size={13} /> story.vi.srt
            </span>
            <span className="storage-keep">
              <Check size={11} /> Luôn giữ mặc định
            </span>
          </div>
        </div>
      </Card>

      <div className="bento-honesty">
        <ScanText size={17} aria-hidden="true" />
        <p>
          <strong>Đúng những gì có trong v{VERSION}.</strong> Mã nguồn mở MIT
          cho Windows 10/11 (x64), bản Portable hỗ trợ cập nhật 1-click ký số
          Ed25519 (.sig) fail-closed, tắt nén UPX hạn chế báo nhầm diệt virus,
          hỗ trợ xuất MP4, SRT, WebVTT, SRT song ngữ và gói CapCut Draft thử
          nghiệm.
        </p>
        <Sparkles size={17} aria-hidden="true" />
      </div>
    </div>
  );
}
