"use client";

import {
  ArrowUpRight,
  Check,
  Clapperboard,
  Copy,
  Download,
  FolderArchive,
  PackageCheck,
  ShieldCheck,
  Sparkles,
  Terminal,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import {
  CHANGELOG_URL,
  CHECKSUM_URL,
  DOWNLOAD_OPTIONS,
  LATEST_RELEASE_URL,
  RELEASES_URL,
  VERSION,
  WINGET_COMMAND,
} from "./data";
import { Reveal } from "./reveal";
import { SakugaCta } from "./sakuga";

async function copyText(text: string): Promise<boolean> {
  if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // Fallback below for restricted contexts.
    }
  }
  try {
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(area);
    window.getSelection()?.removeAllRanges();
    return ok;
  } catch {
    return false;
  }
}

export function DownloadHub() {
  const [copied, setCopied] = useState(false);
  const [statusMessage, setStatusMessage] = useState("");
  const timerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) window.clearTimeout(timerRef.current);
    };
  }, []);

  const handleCopy = async () => {
    const ok = await copyText(WINGET_COMMAND);
    if (ok) {
      setCopied(true);
      setStatusMessage("Đã sao chép lệnh cài đặt winget vào khay nhớ tạm.");
      if (timerRef.current !== null) window.clearTimeout(timerRef.current);
      timerRef.current = window.setTimeout(() => {
        setCopied(false);
      }, 2400);
    } else {
      setStatusMessage(
        "Không thể truy cập khay nhớ tạm tự động. Hãy chọn và sao chép thủ công dòng lệnh winget.",
      );
    }
  };

  return (
    <Reveal className="final-card download-hub">
      <div className="final-orbit orbit-one" aria-hidden="true" />
      <div className="final-orbit orbit-two" aria-hidden="true" />
      <div className="final-symbol" aria-hidden="true">
        <Clapperboard size={28} strokeWidth={1.4} />
        <Sparkles size={17} />
      </div>
      <h2 id="final-title">
        Tải VietSub Studio v{VERSION}.
        <br />
        <span>Sẵn sàng cho Windows 10/11.</span>
      </h2>
      <p className="section-body">
        Chọn bản cài đặt Windows Installer (.exe), bản Portable (.zip) giải nén
        chạy ngay, hoặc cài nhanh bằng một dòng lệnh qua <code>winget</code>.
      </p>

      <div className="download-grid">
        {DOWNLOAD_OPTIONS.map((option) => (
          <article
            key={option.id}
            className={`download-option ${option.recommended ? "download-option-primary" : ""}`}
          >
            <div className="download-option-head">
              <span className="download-option-icon" aria-hidden="true">
                {option.id === "installer" ? (
                  <PackageCheck size={19} />
                ) : (
                  <FolderArchive size={19} />
                )}
              </span>
              <span
                className={`feature-badge ${option.recommended ? "" : "mint-badge"}`}
              >
                {option.badge}
              </span>
            </div>
            <h3>{option.title}</h3>
            <p className="download-option-format">{option.format}</p>
            <p className="download-option-desc">{option.description}</p>
            <div className="download-option-action">
              {option.recommended ? (
                <SakugaCta
                  href={option.href}
                  className="download-card-btn"
                  ariaLabel={`${option.cta} — ${option.title} trên GitHub Releases (mở tab mới)`}
                >
                  <Download size={16} aria-hidden="true" />
                  {option.cta}
                  <ArrowUpRight size={15} aria-hidden="true" />
                </SakugaCta>
              ) : (
                <a
                  href={option.href}
                  target="_blank"
                  rel="noreferrer"
                  className="btn-ghost btn-lg download-card-btn"
                  aria-label={`${option.cta} — ${option.title} trên GitHub Releases (mở tab mới)`}
                >
                  <Download size={16} aria-hidden="true" />
                  {option.cta}
                  <ArrowUpRight size={15} aria-hidden="true" />
                </a>
              )}
            </div>
            <p className="download-option-meta">{option.meta}</p>
          </article>
        ))}
      </div>

      <div className="winget-card" aria-labelledby="winget-title">
        <div className="winget-header">
          <div className="winget-title-group">
            <span className="winget-icon" aria-hidden="true">
              <Terminal size={16} />
            </span>
            <div>
              <h3 id="winget-title">Cài nhanh qua winget</h3>
              <p>Chạy trong PowerShell hoặc Windows Terminal trên Windows 10/11</p>
            </div>
          </div>
          <span className="winget-pill">CLI · WINDOWS PACKAGE MANAGER</span>
        </div>
        <div className="winget-command-row">
          <pre
            className="winget-code"
            tabIndex={0}
            aria-label="Lệnh cài đặt winget"
          >
            <code>
              <span className="winget-prompt" aria-hidden="true">
                PS&gt;
              </span>{" "}
              {WINGET_COMMAND}
            </code>
          </pre>
          <button
            type="button"
            className={`winget-copy-btn ${copied ? "is-copied" : ""}`}
            onClick={handleCopy}
            aria-label={
              copied
                ? "Đã sao chép lệnh cài đặt winget"
                : "Sao chép lệnh cài đặt winget"
            }
          >
            {copied ? (
              <>
                <Check size={15} aria-hidden="true" />
                <span>Đã sao chép</span>
              </>
            ) : (
              <>
                <Copy size={15} aria-hidden="true" />
                <span>Sao chép lệnh</span>
              </>
            )}
          </button>
        </div>
        <p className="sr-only" role="status" aria-live="polite">
          {statusMessage}
        </p>
      </div>

      <div className="download-verify-bar">
        <span className="download-verify-badge">
          <ShieldCheck size={15} aria-hidden="true" />
          Mã nguồn mở MIT · SHA256 cho mọi gói · Ed25519 (.sig) cho Portable ·
          Không nén UPX
        </span>
        <div className="download-verify-links">
          <a href={CHECKSUM_URL} target="_blank" rel="noreferrer">
            Kiểm tra SHA256 &amp; Ed25519{" "}
            <ArrowUpRight size={12} aria-hidden="true" />
          </a>
          <a href={LATEST_RELEASE_URL} target="_blank" rel="noreferrer">
            Bản phát hành mới nhất (Latest){" "}
            <ArrowUpRight size={12} aria-hidden="true" />
          </a>
          <a href={RELEASES_URL} target="_blank" rel="noreferrer">
            Tất cả bản phát hành GitHub{" "}
            <ArrowUpRight size={12} aria-hidden="true" />
          </a>
          <a href={CHANGELOG_URL} target="_blank" rel="noreferrer">
            Changelog v{VERSION}{" "}
            <ArrowUpRight size={12} aria-hidden="true" />
          </a>
        </div>
      </div>

      <div className="install-notes" aria-label="Ghi chú FFmpeg và gói tăng tốc GPU tùy chọn">
        <p className="final-install">
          <strong>Yêu cầu &amp; FFmpeg:</strong> Windows 10/11 (64-bit) cùng{" "}
          <strong>FFmpeg / FFprobe 7, 8 hoặc 9+</strong> trong <code>PATH</code>{" "}
          (tự thích ứng <code>-/filter_complex</code> và{" "}
          <code>-aac_coder fast</code>). Nhân ứng dụng chỉ 6 gói gọn nhẹ, chạy
          mượt ngay bằng FFmpeg + DSP thuần Python.
        </p>
        <p className="final-install">
          <strong>Gói tăng tốc GPU &amp; giọng đọc tùy chọn:</strong> Cài thêm
          vào Python khi bật tách vocal ONNX (UVR / RoFormer), Diarization
          neural hoặc Edge TTS — <code>onnxruntime-gpu</code> (NVIDIA CUDA) hoặc{" "}
          <code>onnxruntime-directml</code> (AMD / Intel / NVIDIA DirectML),{" "}
          <code>edge-tts</code> và <code>faster-whisper</code>.
        </p>
      </div>
    </Reveal>
  );
}
