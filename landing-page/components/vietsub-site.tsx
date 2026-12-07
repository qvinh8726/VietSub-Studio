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
    "Công cụ desktop Windows mã nguồn mở tự động hóa trọn quy trình làm phụ đề và lồng tiếng video: tải Douyin/MP4, OCR hoặc ASR cục bộ faster-whisper, dịch AI song song, trình sửa SRT ảo hóa, lồng tiếng ElevenLabs & Azure AI Speech bảo mật DPAPI và render FFmpeg NVENC.",
  offers: {
    "@type": "Offer",
    price: "0",
    priceCurrency: "USD",
  },
};

function DownloadNote() {
  return (
    <p className="download-note">
      Windows 10/11 x64 <span>·</span> Installer (.exe) <span>·</span> Portable
      (.zip) <span>·</span> winget <span>·</span> Mã nguồn mở MIT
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
                  ASR faster-whisper · ElevenLabs &amp; Azure TTS · Kiến trúc v3
                </span>
                <ArrowUpRight size={14} aria-hidden="true" />
              </a>
              <h1 id="hero-title">
                Phụ đề &amp; lồng tiếng video.
                <br />
                <span className="hero-emphasis">Tự động trọn quy trình.</span>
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
                Công cụ desktop Windows mã nguồn mở tự động hóa trọn quy trình
                làm phụ đề &amp; lồng tiếng video — từ Douyin/MP4, bóc băng OCR
                hoặc ASR cục bộ, dịch AI song song đến trình sửa SRT ảo hóa,
                lồng tiếng TTS chính thức và render FFmpeg.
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
                <span className="live-dot" /> MỘT STUDIO. TRỌN QUY TRÌNH V3.0.
              </span>
              <span className="studio-invite">
                Thử tương tác ASR, OCR, TTS &amp; Publish{" "}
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
              <p className="kicker">
                <span /> TỪ NGUỒN VIDEO ĐẾN BẢN DỰNG HOÀN CHỈNH
              </p>
              <h2 id="pipeline-title">
                Một quy trình liền mạch.
                <br />
                <span className="serif-note">Không còn bước rời rạc.</span>
              </h2>
              <p className="section-body">
                Nối gọn từ tải nguồn, bóc băng bằng OCR hoặc ASR cục bộ, dịch AI
                song song, biên tập SRT ảo hóa, lồng tiếng chính thức đến render
                FFmpeg và xuất bản.
              </p>
            </Reveal>
            <PipelineBeam />
            <Reveal className="workflow-caption">
              <ShieldCheck size={15} aria-hidden="true" />
              <p>
                Hàng đợi lưu bền trong SQLite WAL và đẩy tiến độ trực tiếp qua
                SSE. Bạn luôn làm chủ tệp trên máy và duyệt nội dung trước khi
                xuất bản.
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
                <p className="kicker">
                  <span /> NÂNG CẤP TOÀN DIỆN CHO v{VERSION}
                </p>
                <h2 id="features-title">
                  Mạnh ở kiến trúc lõi.
                  <br />
                  <span className="serif-note">Sẵn sàng để mở rộng.</span>
                </h2>
              </div>
              <p className="section-body">
                ASR cục bộ, TTS chính thức bảo mật DPAPI, trình sửa SRT ảo hóa,
                SQLite + SSE, giao diện song ngữ VI/EN cùng hệ sinh thái mở rộng
                MCP &amp; Plugin SDK.
              </p>
            </Reveal>
            <BentoGrid />
          </div>
        </section>

        <section className="platform-section" aria-labelledby="platform-title">
          <div className="wrap">
            <Reveal className="platform-head">
              <p className="kicker">NGUỒN VIDEO, CÔNG NGHỆ &amp; ĐIỂM ĐẾN</p>
              <h2 id="platform-title">
                Linh hoạt đầu vào.{" "}
                <span className="serif-note">Chủ động đầu ra.</span>
              </h2>
              <p>
                Hỗ trợ link nền tảng quen thuộc lẫn tệp MP4/MKV cục bộ, cùng hệ
                công nghệ v3.0 tối ưu cho Windows.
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
              <p className="kicker">
                <span /> TRƯỚC KHI CÀI ĐẶT
              </p>
              <h2 id="faq-title">
                Những câu hỏi <br />
                <span className="serif-note">thường gặp về v3.0.</span>
              </h2>
              <p className="section-body">
                Công cụ mã nguồn mở minh bạch bắt đầu từ mô tả đúng sự thật. Đây
                là cách VietSub Studio v{VERSION} vận hành trên máy Windows của
                bạn.
              </p>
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
                  ASR, OCR và render FFmpeg chạy cục bộ; API key mã hóa bằng
                  Windows DPAPI. Video chỉ tải lên kênh khi bạn xác nhận đăng.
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
