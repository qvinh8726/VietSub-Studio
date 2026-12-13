import {
  ArrowDown,
  ArrowRight,
  ArrowUpRight,
  Check,
  ChevronDown,
  Clapperboard,
  Download,
  GitBranch,
  Heart,
  ShieldCheck,
} from "lucide-react";
import { Fragment } from "react";
import { Atmosphere } from "./landing/atmosphere";
import { BentoGrid } from "./landing/bento-grid";
import {
  CHANGELOG_URL,
  FAQS,
  HERO_PIPELINE_STEPS,
  PLATFORM_ITEMS,
  RECENT_RELEASES,
  RELEASE_URL,
  REPO_URL,
  TECH_ITEMS,
  VERSION,
} from "./landing/data";
import { DownloadHub } from "./landing/download-hub";
import { Marquee } from "./landing/marquee";
import { MotionRoot } from "./landing/motion-root";
import { PipelineBeam } from "./landing/pipeline-beam";
import { Reveal } from "./landing/reveal";
import { SakugaCta, SakugaScript } from "./landing/sakuga";
import { SiteHeader } from "./landing/site-header";
import { StudioShowcase } from "./landing/studio-showcase";

const SOFTWARE_JSON_LD = {
  "@context": "https://schema.org",
  "@type": "SoftwareApplication",
  name: "VietSub Studio",
  softwareVersion: VERSION,
  operatingSystem: "Windows 10, Windows 11 (x64)",
  applicationCategory: "MultimediaApplication",
  license: "https://opensource.org/licenses/MIT",
  url: REPO_URL,
  downloadUrl: RELEASE_URL,
  description:
    "Công cụ desktop Windows mã nguồn mở nâng tầm lên Studio v4.1: giao diện phản ứng hoạt hình Sakuga VFX v2 (31/31 controls, Command Palette Ctrl+K, Wind-Smear Swipe Deck, Beam-Launch Composer & Motion Lab), lồng tiếng đa nhân vật chuẩn -14 LUFS với tách giọng gốc ONNX (UVR MDX-Net / RoFormer) và Hybrid Gating, xóa sub Dynamic Adaptive Blur không lộ vệt mờ, phụ đề CapCut Pro, Mini Waveform Timeline 60fps, Hồ sơ Series & Trí nhớ xuyên tập, Batch Render, Pre-Publish QC Guard, 46 công cụ MCP và tương thích FFmpeg 7/8/9+.",
  offers: {
    "@type": "Offer",
    price: "0",
    priceCurrency: "USD",
  },
};

function DownloadNote() {
  return (
    <p className="download-note">
      Windows 10/11 x64 <span aria-hidden="true">·</span> Installer (.exe){" "}
      <span aria-hidden="true">·</span> Portable (.zip){" "}
      <span aria-hidden="true">·</span> winget{" "}
      <span aria-hidden="true">·</span> Mã nguồn mở MIT
    </p>
  );
}

export default function VietSubSite() {
  return (
    <MotionRoot>
      <SakugaScript />
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(SOFTWARE_JSON_LD) }}
      />
      <a href="#main" className="skip-link">
        Tới nội dung chính
      </a>
      <SiteHeader />
      <main id="main">
        <section className="hero" id="top" aria-labelledby="hero-title">
          <Atmosphere />
          <div className="wrap hero-copy">
            <Reveal className="hero-lead">
              <a
                className="release-pill"
                href={CHANGELOG_URL}
                target="_blank"
                rel="noreferrer"
              >
                <span className="release-tag">MỚI · v{VERSION}</span>
                <span>
                  Sakuga VFX v2 (31 Controls) · Studio v4 · Lồng tiếng đa vai ·
                  46 công cụ MCP
                </span>
                <ArrowUpRight size={14} aria-hidden="true" />
              </a>
              <h1 id="hero-title">
                Lồng tiếng đa nhân vật.
                <br />
                <span className="hero-emphasis">
                  Xóa sub sạch, dựng phim tự động.
                </span>
              </h1>
              <p className="hero-workflow" aria-label="Quy trình xử lý tự động">
                {HERO_PIPELINE_STEPS.map((step, index) => (
                  <Fragment key={step}>
                    <span>{step}</span>
                    {index < HERO_PIPELINE_STEPS.length - 1 && (
                      <ArrowRight size={12} aria-hidden="true" />
                    )}
                  </Fragment>
                ))}
              </p>
              <p className="hero-sub">
                Công cụ desktop Windows mã nguồn mở nâng tầm lên{" "}
                <strong>Studio v4.1</strong> với giao diện phản ứng hoạt hình{" "}
                <strong>Sakuga VFX v2</strong> (31 controls), lồng tiếng đa nhân
                vật chuẩn phòng thu, xóa sub thông minh không lộ vệt mờ, dựng
                timeline sóng âm trực quan và tự động hóa hàng loạt tập với
                Pre-Publish QC &amp; 46 công cụ&nbsp;MCP.
              </p>
              <div className="hero-actions">
                <SakugaCta
                  href={RELEASE_URL}
                  ariaLabel={`Tải miễn phí v${VERSION} — VietSub Studio trên GitHub Releases (mở tab mới)`}
                >
                  <Download size={18} aria-hidden="true" /> Tải miễn phí v
                  {VERSION} <ArrowUpRight size={17} aria-hidden="true" />
                </SakugaCta>
                <a href="#download" className="btn-ghost btn-lg">
                  Installer, Portable &amp; winget{" "}
                  <ArrowDown size={16} aria-hidden="true" />
                </a>
              </div>
              <DownloadNote />
            </Reveal>
          </div>
          <div className="wrap hero-studio" id="demo">
            <div className="showcase-label-row">
              <span className="eyebrow">
                <span className="live-dot" /> MỘT STUDIO. TRỌN QUY TRÌNH V4.1 +
                SAKUGA VFX V2.
              </span>
              <span className="studio-invite">
                Thử tương tác OCR, ASR, TTS &amp; Publish{" "}
                <ArrowDown size={13} aria-hidden="true" />
              </span>
            </div>
            <StudioShowcase />
          </div>
          <div className="wrap hero-footnote">
            <span>Tập trung vào nội dung và giọng kể.</span>
            <span>
              Để VietSub Studio v{VERSION} tự động hóa phần còn lại.{" "}
              <span className="tiny-star" aria-hidden="true">
                ✦
              </span>
            </span>
          </div>
        </section>

        <section
          className="section workflow-section"
          id="pipeline"
          aria-labelledby="pipeline-title"
        >
          <div className="wrap">
            <Reveal className="section-head centered">
              <h2 id="pipeline-title">
                Một quy trình liền mạch.
                <br />
                <span className="serif-note">
                  Từ từng clip lẻ đến trọn bộ series.
                </span>
              </h2>
              <p className="section-body">
                Nối gọn từ tải nguồn, Multi-Zone OCR hoặc ASR cục bộ, dịch AI
                nhớ xuyên tập, xóa sub Dynamic Blur &amp; lồng tiếng đa nhân vật
                chuẩn <code>-14 LUFS</code>, kiểm duyệt QC đến Batch Render và
                xuất&nbsp;bản.
              </p>
            </Reveal>
            <PipelineBeam />
            <Reveal className="workflow-caption">
              <ShieldCheck size={15} aria-hidden="true" />
              <p>
                Hàng đợi lưu bền trong SQLite WAL, đẩy tiến độ trực tiếp qua SSE
                và tương thích đầy đủ FFmpeg 7/8/9+. Bạn luôn làm chủ tệp trên
                máy và duyệt nội dung trước khi xuất bản.
              </p>
            </Reveal>
          </div>
        </section>

        <section
          className="section features-section"
          id="features"
          aria-labelledby="features-title"
        >
          <div className="wrap">
            <Reveal className="section-head split-head">
              <div>
                <h2 id="features-title">
                  Studio v4.1 &amp; Sakuga VFX v2.
                  <br />
                  <span className="serif-note">
                    Chuẩn phòng thu. Phản hồi sống động từng thao&nbsp;tác.
                  </span>
                </h2>
              </div>
              <p className="section-body">
                Trọn bộ 31 controls Sakuga VFX v2, Dynamic Adaptive Blur, phụ đề
                CapCut Pro, lồng tiếng đa vai tách vocal ONNX chuẩn -14 LUFS,
                Mini Waveform Timeline, Series Memory &amp; Batch Render,
                Pre-Publish QC cùng 46 công cụ&nbsp;MCP.
              </p>
            </Reveal>
            <BentoGrid />
          </div>
        </section>

        <section className="platform-section" aria-labelledby="platform-title">
          <div className="wrap">
            <Reveal className="platform-head">
              <h2 id="platform-title">
                Linh hoạt đầu vào.{" "}
                <span className="serif-note">Chủ động đầu ra.</span>
              </h2>
              <p>
                Hỗ trợ link nền tảng quen thuộc lẫn tệp MP4/MKV cục bộ, cùng hệ
                công nghệ v4.1 tối ưu cho&nbsp;Windows.
              </p>
            </Reveal>
          </div>
          <Marquee platforms={PLATFORM_ITEMS} tech={TECH_ITEMS} />
          <p className="platform-note wrap">
            Nguồn tải và kênh xuất bản có phạm vi khác nhau. Khả năng đăng,
            quyền riêng tư và xác minh phụ thuộc từng nền tảng; Facebook dùng
            Page / Meta Business Suite.
          </p>
        </section>

        <section
          className="section faq-section"
          id="faq"
          aria-labelledby="faq-title"
        >
          <div className="wrap faq-layout">
            <Reveal className="faq-intro">
              <h2 id="faq-title">
                Những câu hỏi <br />
                <span className="serif-note">thường gặp về v4.1.</span>
              </h2>
              <p className="section-body">
                Công cụ mã nguồn mở minh bạch bắt đầu từ mô tả đúng sự thật. Đây
                là cách VietSub Studio v{VERSION} vận hành trên máy Windows
                của&nbsp;bạn.
              </p>
              <div className="release-highlights" aria-label="Bản cập nhật gần đây">
                <div className="release-highlights-head">
                  <h3>Bản cập nhật gần đây</h3>
                  <a
                    href={CHANGELOG_URL}
                    target="_blank"
                    rel="noreferrer"
                    className="release-highlights-link"
                  >
                    CHANGELOG.md <ArrowUpRight size={13} aria-hidden="true" />
                  </a>
                </div>
                <ol className="release-highlights-list">
                  {RECENT_RELEASES.map((release) => (
                    <li key={release.version}>
                      <div className="release-item-meta">
                        <span
                          className={`release-ver-chip ${release.latest ? "is-latest" : ""}`}
                        >
                          {release.version}
                        </span>
                        <span className="release-date">{release.date}</span>
                      </div>
                      <p>{release.summary}</p>
                    </li>
                  ))}
                </ol>
              </div>
              <a
                href={`${REPO_URL}#readme`}
                target="_blank"
                rel="noreferrer"
                className="text-link"
              >
                Đọc tài liệu trên GitHub{" "}
                <ArrowUpRight size={15} aria-hidden="true" />
              </a>
              <div className="requirements-note">
                <ShieldCheck size={19} aria-hidden="true" />
                <p>
                  <strong>Video &amp; khóa bí mật ở lại trên máy bạn.</strong>
                  <br />
                  ASR, OCR, tách vocal ONNX và render FFmpeg chạy cục bộ; API
                  key mã hóa bằng Windows DPAPI. Video chỉ tải lên kênh khi bạn
                  xác nhận đăng.
                </p>
              </div>
            </Reveal>
            <div className="faq-list">
              {FAQS.map((f) => (
                <details key={f.q} className="faq-item">
                  <summary>
                    <span>{f.q}</span>
                    <ChevronDown size={17} aria-hidden="true" />
                  </summary>
                  <p>{f.a}</p>
                </details>
              ))}
            </div>
          </div>
        </section>

        <section className="final" id="download" aria-labelledby="final-title">
          <div className="wrap">
            <DownloadHub />
          </div>
        </section>
      </main>
      <footer className="footer">
        <div className="wrap">
          <div className="footer-main">
            <div>
              <a href="#top" className="brand">
                <span className="brand-symbol">
                  <Clapperboard
                    size={21}
                    strokeWidth={1.7}
                    aria-hidden="true"
                  />
                </span>
                <span>
                  VietSub<span className="brand-light"> Studio</span>
                </span>
              </a>
              <p>
                Công cụ desktop Windows mã nguồn mở cho phụ đề &amp; lồng tiếng
                video.
              </p>
            </div>
            <nav aria-label="Liên kết cuối trang">
              <a href="#download">
                Tải xuống v{VERSION}{" "}
                <ArrowRight size={14} aria-hidden="true" />
              </a>
              <a href={REPO_URL} target="_blank" rel="noreferrer">
                <GitBranch size={14} aria-hidden="true" /> Mã nguồn GitHub
              </a>
              <a href={CHANGELOG_URL} target="_blank" rel="noreferrer">
                Changelog <ArrowUpRight size={13} aria-hidden="true" />
              </a>
            </nav>
          </div>
          <div className="footer-bottom">
            <span>
              VietSub Studio © {new Date().getFullYear()} · MIT License
            </span>
            <span>
              Được làm với sự chăm chút <Heart size={12} aria-hidden="true" />{" "}
              Sakuga VFX · MIT
            </span>
            <a href={RELEASE_URL} target="_blank" rel="noreferrer">
              <Check size={12} aria-hidden="true" /> v{VERSION}
            </a>
          </div>
        </div>
      </footer>
    </MotionRoot>
  );
}
