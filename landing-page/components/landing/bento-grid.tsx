"use client";

import {
  AudioLines,
  Blocks,
  Bot,
  Check,
  Cpu,
  Database,
  FileCheck2,
  Layers3,
  LockKeyhole,
  Play,
  Radio,
  ScanText,
  ShieldCheck,
  Sparkles,
  Subtitles,
  Terminal,
  Users,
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

const TIMELINE_WAVE = [
  14, 28, 22, 34, 24, 30, 12, 32, 26, 18, 35, 22, 29, 17, 25,
];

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
      <Card className="bento-sakuga">
        <div className="bento-topline">
          <span className="bento-icon coral-icon">
            <Sparkles size={20} aria-hidden="true" />
          </span>
          <span className="feature-badge coral-badge">
            MỚI Ở v{VERSION} · SAKUGA VFX V2 ANIME-REACTIVE UI
          </span>
        </div>
        <h3>
          Trọn bộ 31 controls Sakuga VFX v2.
          <br />
          Phản hồi kiểu hoạt hình vẽ tay, bật/tắt tức thì.
        </h3>
        <p>
          Tích hợp nguyên bản <strong>100% Sakuga VFX v2</strong> (19 control v2
          mới + 12 classic, <strong>38 chữ Katakana SFX</strong> và công tắc{" "}
          <strong>43-frame WebP vẽ tay</strong>) phủ khắp Studio v4.1 và các nút
          tĩnh v3.3. Bổ sung 4 module tương tác:{" "}
          <strong>Command Palette (Ctrl+K)</strong>,{" "}
          <strong>Wind-Smear Swipe Deck</strong> duyệt nhanh Style Preset &amp;
          lỗi QC, <strong>AI Quick Command Bar</strong> (Beam-Launch +
          Pull-to-Refresh) và <strong>Sakuga Motion Lab</strong> — kèm công tắc
          bật/tắt tức thì và tôn trọng <code>prefers-reduced-motion</code>.
        </p>
        <div className="sakuga-v2-grid" aria-hidden="true">
          <div className="sakuga-v2-chip">
            <strong>Command Palette · Ctrl+K</strong>
            <span>Cut-In anime gọi nhanh mọi lệnh Studio</span>
          </div>
          <div className="sakuga-v2-chip">
            <strong>Crater Dropzone &amp; Katana Select</strong>
            <span>Thả MP4/JSON/CSV &amp; menu chọn chém gió</span>
          </div>
          <div className="sakuga-v2-chip">
            <strong>43-Frame Toggle &amp; Overdrive Dial</strong>
            <span>Công tắc vẽ tay 43 khung · Tua máy 2.0× MAX</span>
          </div>
          <div className="sakuga-v2-chip">
            <strong>Wind-Smear Swipe Deck</strong>
            <span>Quẹt duyệt Preset &amp; QC · Kutsuna Bolt + Yutapon 3D</span>
          </div>
          <div className="sakuga-v2-chip">
            <strong>Beam-Launch Composer</strong>
            <span>Nhập lệnh AI bắn tia · Pull-to-Refresh Series</span>
          </div>
          <div className="sakuga-v2-chip">
            <strong>AI Agent Status · Live SSE</strong>
            <span>idle → thinking → tool → streaming → done</span>
          </div>
        </div>
        <span className="bento-footnote">
          <span className="live-dot" /> Bảo toàn 100% hiệu ứng cũ v3.3 &amp; 115
          legacy DOM IDs · 0 lỗi CSP · Công tắc tổng lưu cục bộ.
        </span>
      </Card>

      <Card className="bento-asr">
        <div className="bento-topline">
          <span className="bento-icon sun-icon">
            <Subtitles size={20} aria-hidden="true" />
          </span>
          <span className="feature-badge">
            STUDIO V4 · DYNAMIC BLUR &amp; CAPCUT PRO
          </span>
        </div>
        <h3>
          Dynamic Adaptive Blur &amp;
          <br />
          Phụ đề chuẩn CapCut Pro.
        </h3>
        <p>
          Che đa vùng với <strong>Multi-Zone OCR</strong> và mặt nạ{" "}
          <code>maskedmerge</code> tự bật/tắt mượt theo khung chữ (hysteresis{" "}
          <code>350ms</code>, fade <code>100ms</code>, feather{" "}
          <code>10px</code>) không lộ vệt mờ ở cảnh trống. Ngắt dòng theo{" "}
          <strong>ngữ nghĩa tiếng Việt</strong>, tự tô màu nhấn từ khóa, hiệu
          ứng <strong>pop-in</strong> và lưới{" "}
          <strong>Safe Zone 9:16 / 16:9</strong>.
        </p>
        <div className="asr-dual-art" aria-hidden="true">
          <div className="asr-track-box">
            <div className="asr-track-head">
              <span>
                <ScanText size={12} /> Dynamic Blur · maskedmerge
              </span>
              <span className="asr-pill-sun">KHÔNG LỘ VỆT MỜ</span>
            </div>
            <div className="range-streams">
              {Array.from({ length: 3 }, (_, i) => (
                <span key={i}>
                  <i
                    style={{
                      animationDelay: `${i * -0.7}s`,
                      width: `${56 + i * 16}%`,
                    }}
                  />
                  <b>Z{i + 1}</b>
                </span>
              ))}
            </div>
          </div>
          <div className="asr-track-box">
            <div className="asr-track-head">
              <span>
                <Sparkles size={12} /> CapCut Pro ASS
              </span>
              <span className="asr-pill-mint">SAFE ZONE 9:16 · 16:9</span>
            </div>
            <div className="v4-sub-preview">
              <p>
                Giữ nguyên <strong>khí chất</strong>
                <br />
                trong từng <em>khung hình</em>
              </p>
              <span>Pop-in · Ngắt dòng ngữ nghĩa · 5 Preset JSON</span>
            </div>
          </div>
        </div>
        <span className="bento-footnote">
          <span className="live-dot" /> Tự chọn GPU (NVENC / QSV / AMF) hoặc CPU
          x264 · Tương thích FFmpeg 7/8/9+.
        </span>
      </Card>

      <Card className="bento-tts">
        <div className="bento-topline">
          <span className="bento-icon mint-icon">
            <Users size={20} aria-hidden="true" />
          </span>
          <span className="feature-badge mint-badge">
            ĐA NHÂN VẬT &amp; TÁCH VOCAL AI
          </span>
        </div>
        <h3>
          Lồng tiếng đa nhân vật &amp;
          <br />
          Tách giọng gốc chuẩn -14 LUFS.
        </h3>
        <p>
          Phân cụm giọng nói (<strong>Diarization</strong>) kèm bảng phân vai{" "}
          <strong>Voice Cast</strong> lưu theo phim. Tách vocal ONNX (
          <strong>UVR MDX-Net / RoFormer</strong>) với{" "}
          <strong>Hybrid Gating</strong> giữ trọn tiếng súng, nhạc nền, tiếng
          cười; tự rút gọn câu dài tránh tua giọng, hỗ trợ nói chồng đa làn và
          chuẩn âm lượng <strong>-14 LUFS</strong>.
        </p>
        <div className="tts-stack-art" aria-hidden="true">
          <div className="tts-row">
            <strong>Diarization &amp; Voice Cast</strong>
            <span>ONNX WeSpeaker / CAM++ · F0</span>
          </div>
          <div className="tts-row">
            <strong>UVR MDX-Net / RoFormer</strong>
            <span>Hybrid Gating · Giữ trọn SFX</span>
          </div>
          <div className="tts-capacity-bar">
            <span>
              <Check size={12} /> Auto-Shorten · Nói chồng · EBU R128 -14 LUFS
            </span>
          </div>
        </div>
        <span className="bento-footnote">
          <LockKeyhole size={12} aria-hidden="true" /> ElevenLabs, Azure AI
          Speech (DPAPI), edge-tts &amp; nhân bản giọng cục bộ.
        </span>
      </Card>

      <Card className="bento-engine">
        <div className="bento-topline">
          <span className="bento-icon coral-icon">
            <AudioLines size={20} aria-hidden="true" />
          </span>
          <span className="feature-badge coral-badge">
            MINI WAVEFORM TIMELINE
          </span>
        </div>
        <h3>
          Timeline sóng âm 60fps.
          <br />
          Nghe thử riêng từng câu dưới 0,5 giây.
        </h3>
        <p>
          Kéo thả chỉnh trực tiếp khối phụ đề trên sóng âm 2 track (snap{" "}
          <code>50ms</code>) song song Trình sửa SRT ảo hóa. Cảnh báo tốc độ đọc
          (<strong>CPS</strong>) theo màu trực quan, AI rút gọn 1-click và{" "}
          <strong>nghe thử tức thì &lt; 0,5s</strong> ngay trước khi render.
        </p>
        <div className="srt-nvenc-art" aria-hidden="true">
          <div className="srt-virtual-preview">
            <div className="srt-virtual-head">
              <span>WAVEFORM TIMELINE · 60FPS</span>
              <span className="srt-cps-ok">14.2 CPS · OK</span>
            </div>
            <div className="asr-mini-wave">
              {TIMELINE_WAVE.map((height, index) => (
                <i key={index} style={{ height: `${height}px` }} />
              ))}
            </div>
            <p className="v4-timeline-meta">
              <span className="v4-cps-warn">24.8 CPS · Rút gọn AI</span>
              <span>Kéo mép snap 50ms · 20.000 câu</span>
            </p>
          </div>
          <div className="nvenc-mini-chip">
            <Play size={20} strokeWidth={1.6} />
            <strong>&lt; 0.5s</strong>
            <span>Nghe thử từng câu</span>
          </div>
        </div>
        <span className="bento-footnote">
          <span className="live-dot" /> Bật 1-click ✨ Studio v4.1 ngay trên
          thanh Project Tabs của Auto Edit (hoặc nhấn <code>Ctrl+K</code>).
        </span>
      </Card>

      <Card className="bento-srt">
        <div className="bento-topline">
          <span className="bento-icon sun-icon">
            <Database size={20} aria-hidden="true" />
          </span>
          <span className="feature-badge">SERIES MEMORY &amp; BATCH RENDER</span>
        </div>
        <h3>
          Hồ sơ Series, Trí nhớ xuyên tập
          <br />
          &amp; Batch Render toàn bộ tab.
        </h3>
        <p>
          Lưu trọn bộ <strong>crop, blur, style, glossary và giọng đọc</strong>{" "}
          vào <code>series_profile.json</code>.{" "}
          <strong>Continuity Memory</strong> tự ghi nhớ nhân vật, bảng xưng hô{" "}
          <code>A → B</code> qua 10 tập gần nhất và{" "}
          <strong>Batch Render</strong> toàn bộ tab đang mở kèm checkpoint khôi
          phục 6 pha.
        </p>
        <div className="v3-metrics-grid" aria-hidden="true">
          <div className="v3-metric">
            <Layers3 size={14} />
            <div>
              <strong>Series Profile</strong>
              <span>Trọn bộ crop, blur, style &amp; voice</span>
            </div>
          </div>
          <div className="v3-metric">
            <Zap size={14} />
            <div>
              <strong>Trí nhớ 10 tập</strong>
              <span>Đồng bộ nhân vật &amp; xưng hô</span>
            </div>
          </div>
          <div className="v3-metric">
            <Cpu size={14} />
            <div>
              <strong>Batch Render</strong>
              <span>Xuất loạt mọi tab · Checkpoint</span>
            </div>
          </div>
          <div className="v3-metric">
            <Radio size={14} />
            <div>
              <strong>SQLite WAL + SSE</strong>
              <span>Tiến độ &amp; ETA thời gian thực</span>
            </div>
          </div>
        </div>
        <span className="bento-footnote">
          Đặt tên xuất tự động theo mẫu{" "}
          <code>{"{series}_{ep}_{preset}"}</code> · Giao diện song ngữ VI / EN.
        </span>
      </Card>

      <Card className="bento-ext">
        <div className="bento-topline">
          <span className="bento-icon mint-icon">
            <ShieldCheck size={20} aria-hidden="true" />
          </span>
          <span className="feature-badge mint-badge">
            PRE-PUBLISH QC &amp; 46 CÔNG CỤ MCP
          </span>
        </div>
        <h3>
          Pre-Publish QC chấm điểm 0–100.
          <br />
          46 công cụ MCP tự chạy cả thư mục.
        </h3>
        <p>
          <strong>Pre-Publish QC Guard</strong> rà soát 6 nhóm luật trước khi
          đăng — phát hiện <strong>sót chữ Hán</strong>,{" "}
          <strong>tua tốc độ TTS</strong>, <strong>sai thuật ngữ</strong>,{" "}
          <strong>tràn dòng/CPS</strong> và <strong>lệch -14 LUFS</strong> — kèm{" "}
          <strong>AI Auto-Fix</strong> tự sửa nhiều vòng. Mở rộng{" "}
          <strong>MCP Server lên 46 công cụ &amp; 9 tài nguyên</strong> để AI
          Agent chạy tự động cả thư mục video.
        </p>
        <div className="ext-modules-grid" aria-hidden="true">
          <div className="ext-module">
            <ShieldCheck size={15} />
            <div>
              <strong>Pre-Publish QC Guard</strong>
              <span>6 nhóm luật · Chấm điểm 0–100</span>
            </div>
          </div>
          <div className="ext-module">
            <Sparkles size={15} />
            <div>
              <strong>AI Auto-Fix</strong>
              <span>Tự sửa nhiều vòng · Nhảy mốc lỗi</span>
            </div>
          </div>
          <div className="ext-module">
            <Bot size={15} />
            <div>
              <strong>46 công cụ MCP</strong>
              <span>24 tool v4_* + 22 v3 · 9 tài nguyên</span>
            </div>
          </div>
          <div className="ext-module">
            <Terminal size={15} />
            <div>
              <strong>Plugin SDK &amp; CLI</strong>
              <span>automate.py · 126 OpenAPI routes</span>
            </div>
          </div>
        </div>
        <span className="bento-footnote">
          <Blocks size={13} aria-hidden="true" /> MCP Server cục bộ (stdio /
          loopback HTTP) bảo vệ bằng token phiên từ cầu nối native.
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
          nguồn hàng loạt, tệp <code>.vi.srt</code> và{" "}
          <code>project.vss.json</code> luôn được giữ lại mặc định.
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
          cho Windows 10/11 (x64) với nhân chỉ 6 gói gọn nhẹ; trọn bộ 31 controls
          Sakuga VFX v2 (MIT) kèm công tắc bật/tắt tức thì; bản Portable cập nhật
          1-click ký số Ed25519 (.sig) fail-closed, tắt nén UPX, tương thích đầy
          đủ FFmpeg 7/8/9+, tăng tốc GPU ONNX tùy chọn và hỗ trợ xuất MP4, SRT,
          WebVTT, SRT song ngữ cùng gói CapCut Draft thử nghiệm.
        </p>
        <Sparkles size={17} aria-hidden="true" />
      </div>
    </div>
  );
}
