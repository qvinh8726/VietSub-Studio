/* VietSub Studio v4.1.0 — Sakuga VFX v2 CSP Shadow-DOM Adapter, Canvas Isolator & Dark Studio Host.
 * Loaded immediately after unmodified `static/v4/vendor/sakuga/core.js` and before the 30 component scripts.
 *
 * Responsibilities:
 * 1. Upgrades `window.SakugaFX.Base.prototype.connectedCallback` to inject component CSS via
 *    Constructable Stylesheets (`adoptedStyleSheets`) and render shadow markup via
 *    `Range.createContextualFragment` — achieving 100% original visuals with ZERO CSP violations
 *    under strict `style-src 'self'` and ZERO edits to vendor files.
 * 2. Isolates Sakuga VFX v2's overlay canvas as `canvas.sakuga-v2-fx` so v3.3's `window.VietSubVFX`
 *    (`canvas.sakuga-fx`) remains 100% untouched and collision-free.
 * 3. Applies the Dark Studio palette + exposes `window.SakugaV2Host` (master switch, theme switcher,
 *    38 Katakana SFX catalog, and full 31-component metadata registry).
 */
(() => {
    'use strict';

    const root = typeof window !== 'undefined' ? window : globalThis;
    const preload = root.SakugaV2Preload;
    if (preload && typeof preload.finishCoreBoot === 'function') {
        preload.finishCoreBoot();
    }

    const fx = root.SakugaFX;
    const doc = root.document;

    const BASE_CSS = `:host{display:inline-block;position:relative;isolation:isolate;vertical-align:middle;color:var(--sk-ink);font:500 15px/1.4 "Be Vietnam Pro",-apple-system,BlinkMacSystemFont,"Inter","Segoe UI",system-ui,sans-serif;-webkit-tap-highlight-color:transparent}
:host([hidden]){display:none}*{box-sizing:border-box}button,input{font:inherit;color:inherit;-webkit-tap-highlight-color:transparent}
:focus-visible{outline:2.5px solid var(--sk-acc);outline-offset:3px}.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
canvas.back{position:absolute;left:-200px;top:-200px;width:calc(100% + 400px);height:calc(100% + 400px);pointer-events:none;z-index:-1}`;

    // Complete catalog of all 38 traced Katakana SFX words bundled in Sakuga VFX v2 core.js
    const KATAKANA_SFX = Object.freeze([
        {key: 'don', jp: 'ドン!', vi: 'Chấn động xác nhận'},
        {key: 'gogo', jp: 'ゴゴゴゴ', vi: 'Rung chuyển tích tụ'},
        {key: 'kachi', jp: 'カチッ', vi: 'Tách bấm sắc nét'},
        {key: 'pon', jp: 'ポン', vi: 'Bật nảy gọn'},
        {key: 'shu', jp: 'シュッ', vi: 'Lướt nhanh'},
        {key: 'zuza', jp: 'ズザッ', vi: 'Trượt phanh bụi'},
        {key: 'dogon', jp: 'ドゴォン!!', vi: 'Hố va chạm Dropzone'},
        {key: 'bashi', jp: 'バシッ!', vi: 'Cut-in Command Palette'},
        {key: 'supa', jp: 'スパッ!', vi: 'Chém chọn dòng'},
        {key: 'bachi', jp: 'バチッ!', vi: 'Tia sét gọi công cụ AI'},
        {key: 'shubaba', jp: 'シュババ', vi: 'Tốc độ streaming / tên lửa'},
        {key: 'kira', jp: 'キラッ!', vi: 'Lấp lánh hoàn tất'},
        {key: 'shupa', jp: 'シュパッ!', vi: 'Rút kiếm mở Select'},
        {key: 'patapata', jp: 'パタパタ', vi: 'Xòe danh sách smear'},
        {key: 'pachin', jp: 'パチン!', vi: 'Đóng khít vòng khói'},
        {key: 'basha', jp: 'バシャッ!', vi: 'Bắn nước Pull-to-Refresh'},
        {key: 'hyun', jp: 'ヒュン!', vi: 'Vút thẻ Swipe / thả Dialog'},
        {key: 'kacha', jp: 'カチャッ!', vi: 'Nhảy số Stepper'},
        {key: 'kasha', jp: 'カシャッ!', vi: 'Chớp ảnh Copy Pill'},
        {key: 'basa', jp: 'バサッ!', vi: 'Tung áo choàng Accordion'},
        {key: 'shun', jp: 'シュンッ!', vi: 'Thuấn Bộ Segmented Bar'},
        {key: 'kyu', jp: 'キュッ!', vi: 'Phanh gắt bụi xoáy'},
        {key: 'katakata', jp: 'カタカタ', vi: 'Gõ phím AI Composer'},
        {key: 'doon', jp: 'ドーン!!', vi: 'Phóng chùm tia gửi AI'},
        {key: 'ka', jp: 'カッ!', vi: 'Đóng dấu OTP combo'},
        {key: 'zudon', jp: 'ズドン!', vi: 'Rơi đất mở Dialog'},
        {key: 'gigigi', jp: 'ギギギ...', vi: 'Gồng năng lượng Hold Button'},
        {key: 'zubaan', jp: 'ズバァン!!', vi: 'Vỡ nổ xác nhận nặng'},
        {key: 'shakin', jp: 'シャキン!', vi: 'Chém chữ Z Star Rating'},
        {key: 'kiraan', jp: 'キラァン!!', vi: 'Siêu tân tinh 5 sao QC'},
        {key: 'hyururu', jp: 'ヒュルル!', vi: 'Đường khói xoắn Itano'},
        {key: 'bon', jp: 'ボンッ!!', vi: 'Nổ giữa không trung Clear All'},
        {key: 'shururu', jp: 'シュルル!', vi: 'Mở cuộn giấy Ninja Popover'},
        {key: 'fuwa', jp: 'フワッ', vi: 'Nhấc bổng 3D Sortable'},
        {key: 'gachan', jp: 'ガチャン!!', vi: 'Khóa khớp Mecha Sortable'},
        {key: 'byun', jp: 'ビュン!', vi: 'Vút kim đồng hồ Dial'},
        {key: 'buon', jp: 'ブォン!!', vi: 'Gầm tua máy Redline'},
        {key: 'dododo', jp: 'ドドド!!', vi: 'Bùng nổ Overdrive MAX'},
    ]);

    // Complete 31-control inventory (19 v2 + 12 classic across 30 custom-element files)
    const COMPONENT_REGISTRY = Object.freeze([
        // 19 New in v2
        {id: 'dropzone', tag: 'sakuga-dropzone', file: 'dropzone.js', group: 'v2', name: 'Crater Dropzone'},
        {id: 'command', tag: 'sakuga-command', file: 'command.js', group: 'v2', name: 'Command Palette (Ctrl+K)'},
        {id: 'agent-status', tag: 'sakuga-agent-status', file: 'agent-status.js', group: 'v2', name: 'AI Agent Status Pill'},
        {id: 'select', tag: 'sakuga-select', file: 'select.js', group: 'v2', name: 'Katana Select'},
        {id: 'pull-refresh', tag: 'sakuga-pull-refresh', file: 'pull-refresh.js', group: 'v2', name: 'Liquid Pull-to-Refresh'},
        {id: 'swipe-deck', tag: 'sakuga-swipe-deck', file: 'swipe-deck.js', group: 'v2', name: 'Wind-Smear Swipe Deck'},
        {id: 'stepper', tag: 'sakuga-stepper', file: 'stepper.js', group: 'v2', name: 'Afterimage Stepper'},
        {id: 'copy', tag: 'sakuga-copy', file: 'copy.js', group: 'v2', name: 'Impact Copy Pill'},
        {id: 'accordion', tag: 'sakuga-accordion', file: 'accordion.js', group: 'v2', name: 'Cape-Whip Accordion'},
        {id: 'segmented', tag: 'sakuga-segmented', file: 'segmented.js', group: 'v2', name: 'Flash-Step Segmented Bar'},
        {id: 'composer', tag: 'sakuga-composer', file: 'composer.js', group: 'v2', name: 'Beam-Launch AI Composer'},
        {id: 'otp', tag: 'sakuga-otp', file: 'otp.js', group: 'v2', name: 'Combo OTP Lock'},
        {id: 'dialog', tag: 'sakuga-dialog', file: 'dialog.js', group: 'v2', name: 'Ground-Slam Modal Dialog'},
        {id: 'hold-button', tag: 'sakuga-hold-button', file: 'hold-button.js', group: 'v2', name: 'Power-Charge Hold Button'},
        {id: 'star-rating', tag: 'sakuga-star-rating', file: 'star-rating.js', group: 'v2', name: 'Combo-Slash Star Rating'},
        {id: 'notify-stack', tag: 'sakuga-notify-stack', file: 'notify-stack.js', group: 'v2', name: 'Itano Notification Stack'},
        {id: 'popover', tag: 'sakuga-popover', file: 'popover.js', group: 'v2', name: 'Ninja-Scroll Popover'},
        {id: 'sortable', tag: 'sakuga-sortable', file: 'sortable.js', group: 'v2', name: 'Mecha-Lock Sortable List'},
        {id: 'dial', tag: 'sakuga-dial', file: 'dial.js', group: 'v2', name: 'Overdrive Tachometer Dial'},
        // 12 Classic (11 files: button primary + button secondary + 10 classic controls)
        {id: 'button', tag: 'sakuga-button', file: 'button.js', group: 'classic', name: 'Impact Button (Primary)'},
        {id: 'button-secondary', tag: 'sakuga-button', variant: 'secondary', file: 'button.js', group: 'classic', name: 'Quiet Button (Secondary)'},
        {id: 'toggle', tag: 'sakuga-toggle', file: 'toggle.js', group: 'classic', name: '43-Frame Painted Toggle'},
        {id: 'slider', tag: 'sakuga-slider', file: 'slider.js', group: 'classic', name: 'Spring Teardrop Slider'},
        {id: 'checkbox', tag: 'sakuga-checkbox', file: 'checkbox.js', group: 'classic', name: 'Slashing Checkbox'},
        {id: 'radio', tag: 'sakuga-radio', file: 'radio.js', group: 'classic', name: 'Spring-Dot Radio'},
        {id: 'input', tag: 'sakuga-input', file: 'input.js', group: 'classic', name: 'Caret-Dust Input'},
        {id: 'tabs', tag: 'sakuga-tabs', file: 'tabs.js', group: 'classic', name: 'Stretching Tabs'},
        {id: 'progress', tag: 'sakuga-progress', file: 'progress.js', group: 'classic', name: 'Storm-Cloud Progress'},
        {id: 'rating', tag: 'sakuga-rating', file: 'rating.js', group: 'classic', name: 'Cascading Classic Rating'},
        {id: 'toast', tag: 'sakuga-toast', file: 'toast.js', group: 'classic', name: 'Smear-In Toast'},
        {id: 'tooltip', tag: 'sakuga-tooltip', file: 'tooltip.js', group: 'classic', name: 'Speech-Bubble Tooltip'},
    ]);

    const sheetCache = new WeakMap();
    const proSheetCache = new Map();
    const labFixSheetCache = new Map();
    const hostListeners = new Set();
    const openSelects = new Set();
    const openPopovers = new Set();
    let globalDismissBound = false;
    let v2CanvasEl = null;
    let currentTheme = 'Dark Studio';

    // Desktop Pro-App compact Shadow DOM overrides (applied outside .sk-lab-root so Sakuga Lab keeps full showcase)
    const PRO_COMPONENT_CSS = Object.freeze({
        'sakuga-button': `
            :host { display: inline-flex; align-items: center; vertical-align: middle; }
            .btn {
                display: inline-flex; align-items: center; justify-content: center; gap: 5px;
                height: 32px; min-height: 32px; padding: 0 12px;
                border: 1.5px solid var(--sk-pro-border-pri, rgba(124, 107, 255, 0.58));
                border-radius: 7px;
                background: var(--sk-pro-pri-bg, linear-gradient(180deg, rgba(124, 107, 255, 0.26), rgba(90, 79, 216, 0.16)));
                color: var(--sk-ink);
                font: 600 12px/1 "Be Vietnam Pro", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
                font-style: normal; letter-spacing: 0; white-space: nowrap;
                box-shadow: var(--sk-pro-sh, 0 2px 6px rgba(0, 0, 0, 0.32));
                transition: border-color .14s ease, background-color .14s ease, box-shadow .14s ease;
            }
            .btn:hover:not(:disabled), .btn:focus-visible:not(:disabled) {
                border-color: var(--sk-pro-border-hover, #a78bfa);
                box-shadow: var(--sk-pro-sh-hover, 0 0 0 1px rgba(167, 139, 250, 0.32), 0 3px 10px rgba(124, 107, 255, 0.24));
            }
            .btn.alt {
                border-color: var(--sk-pro-border, #3b4358);
                background: var(--sk-pro-surface, #1b1f2a);
                box-shadow: var(--sk-pro-sh, 0 1px 4px rgba(0, 0, 0, 0.28));
            }
            .btn.alt:hover:not(:disabled), .btn.alt:focus-visible:not(:disabled) {
                border-color: var(--sk-pro-border-hover, #7c6cff);
                background: var(--sk-pro-surface-hover, #242938);
            }
            .btn.inv { background: var(--sk-ink); color: var(--sk-card); box-shadow: none; }
            .ok { width: calc(var(--ok, 0) * 16px); height: 13px; margin-left: calc(var(--ok, 0) * 4px); stroke-width: 3.4; }
        `,
        'sakuga-hold-button': `
            :host { display: inline-flex; align-items: center; vertical-align: middle; }
            .wrap { gap: 0; flex-direction: row; align-items: center; }
            .btn {
                min-width: 136px; height: 32px; padding: 0 14px;
                border: 1.5px solid var(--sk-pro-border-pri, rgba(124, 107, 255, 0.65));
                border-radius: 7px;
                background: var(--sk-pro-hold-bg, linear-gradient(180deg, rgba(124, 107, 255, 0.30), rgba(90, 79, 216, 0.20)));
                color: #f4f5ff;
                box-shadow: var(--sk-pro-sh, 0 2px 6px rgba(0, 0, 0, 0.34));
                font: 700 12px/1 "Be Vietnam Pro", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
                white-space: nowrap;
                transition: border-color .14s ease, box-shadow .14s ease;
            }
            .btn:hover, .btn:focus-visible {
                border-color: var(--sk-pro-border-hover, #a78bfa);
                box-shadow: var(--sk-pro-sh-hover, 0 0 0 1px rgba(167, 139, 250, 0.36), 0 3px 10px rgba(124, 107, 255, 0.28));
            }
            .btn.inv { background: var(--sk-ink); color: var(--sk-card); }
            .lbl { gap: 6px; }
            .chk { width: 15px; height: 12px; stroke-width: 3.6; }
            .tri { width: 12px; height: 12px; }
            .demo-btn { display: none !important; }
        `,
        'sakuga-agent-status': `
            :host { display: inline-flex; align-items: center; vertical-align: middle; }
            .box { gap: 0; }
            .pill {
                min-width: 96px; height: 30px; padding: 0 11px; gap: 7px;
                border: 1.5px solid var(--sk-pro-border, #3b4358);
                border-radius: 999px;
                background: var(--sk-pro-surface, #1b1f2a);
                color: var(--sk-ink);
                font: 600 12px/1 "Be Vietnam Pro", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
                box-shadow: var(--sk-pro-sh, 0 1px 4px rgba(0, 0, 0, 0.28));
                white-space: nowrap;
            }
            .ic { width: 12px; height: 12px; }
            .dot-h { width: 9px; height: 9px; border: 2px solid #34c785; background: rgba(52, 199, 133, 0.2); }
            .dot-l { width: 9px; height: 9px; }
            .dot-p { width: 9px; height: 9px; border-radius: 3px; }
            .chk { width: 14px; height: 11px; stroke-width: 3.4; }
            .nav { display: none !important; }
        `,
        'sakuga-popover': `
            :host { display: inline-flex; align-items: center; vertical-align: middle; width: auto; position: relative; z-index: 30; }
            .wrap { display: inline-flex; flex-direction: column; align-items: flex-end; position: relative; }
            .trig {
                height: 32px; padding: 0 11px; gap: 6px;
                border: 1.5px solid var(--sk-pro-border, #3b4358);
                border-radius: 7px;
                background: var(--sk-pro-surface, #1b1f2a);
                color: var(--sk-ink);
                font: 600 12px/1 "Be Vietnam Pro", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
                box-shadow: var(--sk-pro-sh, 0 1px 4px rgba(0, 0, 0, 0.28));
                white-space: nowrap;
                transition: border-color .14s ease, background-color .14s ease;
            }
            .trig:hover, .trig:focus-visible, .trig[aria-expanded="true"] {
                border-color: var(--sk-pro-border-hover, #7c6cff);
                background: var(--sk-pro-surface-hover, #242938);
            }
            .pop {
                position: absolute; top: calc(100% + 8px); right: 0; left: auto;
                margin-top: 0; z-index: 450; width: 176px;
                border: 1.5px solid var(--sk-pro-border-strong, #475569);
                border-radius: 10px;
                background: var(--sk-pro-menu-bg, #181c26);
                box-shadow: 0 14px 32px rgba(0, 0, 0, 0.62);
                padding: 4px 0;
            }
            .pop::before {
                left: auto; right: 18px; top: -6px; width: 10px; height: 10px; margin-left: 0;
                background: var(--sk-pro-menu-bg, #181c26);
                border-left: 1.5px solid var(--sk-pro-border-strong, #475569);
                border-top: 1.5px solid var(--sk-pro-border-strong, #475569);
            }
            .item {
                padding: 8px 12px;
                font: 600 12px/1.25 "Be Vietnam Pro", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
                color: var(--sk-ink);
            }
            .item:hover, .item.active { background: rgba(124, 107, 255, 0.22); color: #ffffff; }
        `,
        'sakuga-segmented': `
            :host { display: inline-flex; align-items: center; vertical-align: middle; }
            .bar {
                height: 30px; padding: 3px 5px; gap: 2px;
                border: 1.5px solid var(--sk-pro-border, #3b4358);
                border-radius: 999px;
                background: var(--sk-pro-well, #13161e);
                box-shadow: none;
                transition: border-color .14s ease;
            }
            .bar:hover { border-color: var(--sk-pro-border-hover, #7c6cff); }
            .ghost, .thumb { top: 3px; left: 5px; height: calc(100% - 6px); }
            .thumb path { fill: var(--sk-pri, #7c6bff); }
            button {
                height: 22px; padding: 0 10px;
                font: 600 11.5px/1 "Be Vietnam Pro", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
                color: #aeb6c8;
            }
            button[aria-pressed="true"] { color: #ffffff; }
            .bar.dashing button[aria-pressed="true"] { color: var(--sk-ink); }
        `,
        'sakuga-tooltip': `
            :host {
                display: inline-flex !important; align-items: center; justify-content: center;
                vertical-align: middle; margin: 0 !important;
                width: 20px; height: 20px; flex: 0 0 20px;
            }
            .help {
                width: 20px; height: 20px; padding: 0;
                border: 1.5px solid var(--sk-pro-border, #475569);
                border-radius: 50%;
                background: var(--sk-pro-surface, #1b1f2a);
                color: #b8c0d4;
                box-shadow: none;
                font: 700 11px/1 "Be Vietnam Pro", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
                transition: border-color .14s ease, color .14s ease, background-color .14s ease;
            }
            .help:hover, .help:focus-visible {
                border-color: var(--sk-pro-border-hover, #7c6cff);
                background: rgba(124, 107, 255, 0.22);
                color: #ffffff;
            }
            .tip {
                z-index: 700; bottom: calc(100% + 10px);
                max-width: 230px; min-width: 130px; padding: 7px 10px;
                border: 1.5px solid var(--sk-pro-border-strong, #475569);
                border-radius: 8px;
                background: var(--sk-pro-menu-bg, #181c26);
                color: var(--sk-ink);
                box-shadow: 0 10px 26px rgba(0, 0, 0, 0.62);
                font-size: 11.5px; font-weight: 500; line-height: 1.35;
            }
            .tip::after { margin-left: -6px; border: 6px solid transparent; border-top: 8px solid var(--sk-pro-border-strong, #475569); }
            .tip::before { top: calc(100% - 2.5px); margin-left: -4.5px; border: 4.5px solid transparent; border-top: 6px solid var(--sk-pro-menu-bg, #181c26); }
        `,
        'sakuga-select': `
            :host { display: block; position: relative; width: 100%; min-width: 0; }
            .sel { position: relative; width: 100%; }
            .trig {
                height: 32px; min-height: 32px; padding: 0 10px; gap: 6px;
                border: 1.5px solid var(--sk-pro-border, #3b4358);
                border-radius: 7px;
                background: var(--sk-pro-input, #13161e);
                color: var(--sk-ink);
                font: 500 12px/1.15 "Be Vietnam Pro", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
                box-shadow: none;
                transition: border-color .14s ease, box-shadow .14s ease;
            }
            .trig:hover, .trig:focus-visible, .sel.open .trig {
                border-color: var(--sk-pro-border-hover, #7c6cff);
                box-shadow: 0 0 0 2px rgba(124, 107, 255, 0.20);
            }
            .lbl { flex: 1 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; text-align: left; }
            .chev { width: 10px; height: 10px; flex: 0 0 10px; fill: #9ba3b0; }
            .menu {
                position: fixed; z-index: 1500; margin-top: 0;
                max-height: 220px; overflow-y: auto; overscroll-behavior: contain;
                border: 1.5px solid var(--sk-pro-border-strong, #475569);
                border-radius: 9px;
                background: var(--sk-pro-menu-bg, #181c26);
                box-shadow: 0 14px 36px rgba(0, 0, 0, 0.72);
                scrollbar-width: thin;
            }
            .menu.drop-up { transform-origin: 50% 100%; }
            .opt {
                padding: 8px 11px; gap: 8px;
                border-top: 1px solid rgba(255, 255, 255, 0.07);
                background: transparent; color: var(--sk-ink);
                font: 500 12px/1.25 "Be Vietnam Pro", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
            }
            .opt span { flex: 1 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
            .opt:hover, .opt:focus-visible { background: rgba(124, 107, 255, 0.22); color: #ffffff; }
            .opt[aria-selected="true"] { background: rgba(124, 107, 255, 0.30); color: #ffffff; font-weight: 600; }
            .chk { width: 14px; height: 11px; flex: 0 0 14px; stroke-width: 3.4; }
        `,
        'sakuga-dial': `
            :host { display: inline-flex; align-items: center; justify-content: center; width: 118px; flex: 0 0 118px; }
            .wrap { gap: 0; }
            .gauge { width: 118px; height: 96px; }
            .arc-sh { stroke: rgba(124, 107, 255, 0.32); stroke-width: 9; }
            .arc-out { stroke: var(--sk-pro-border-strong, #556078); stroke-width: 2.6; }
            .ticks line { stroke: #9ca3c9; }
            .needle, .hub { fill: var(--sk-ink); }
            .read {
                bottom: 2px;
                font: 800 9.5px/1 "JetBrains Mono", "Consolas", monospace;
                letter-spacing: -0.25px;
                color: var(--sk-ink);
                white-space: nowrap;
            }
            .read.hot { color: var(--sk-acc); }
            .presets { display: none !important; }
        `,
        'sakuga-tabs': `
            :host { display: block; width: 100%; margin-top: 0; }
            .tabs {
                width: 100%;
                border: 1.5px solid var(--sk-pro-border, #3b4358);
                border-radius: 8px;
                background: var(--sk-pro-well, #13161e);
                box-shadow: none;
            }
            .ind {
                top: -3px; bottom: -1px;
                border: 1.5px solid var(--sk-pro-border-hover, #7c6cff);
                border-bottom: 0; border-radius: 8px 8px 0 0;
                background: #202534;
                margin-left: -1.5px;
            }
            button {
                flex: 1 1 auto; min-width: 0; padding: 7px 5px;
                border-left: 1px solid rgba(255, 255, 255, 0.08);
                font: 600 11px/1.2 "Be Vietnam Pro", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
                color: #9ba3b0; overflow: hidden; text-overflow: ellipsis;
            }
            button:hover { color: var(--sk-ink); }
            button[aria-selected=true] { color: #ffffff; font-weight: 700; translate: 0 -2px; }
        `,
        'sakuga-slider': `
            :host { display: block; width: 100%; margin: 2px 0 0; }
            .sld { width: 100%; height: 24px; }
            .trk { top: 8px; height: 8px; border: 1.5px solid var(--sk-pro-border, #3b4358); border-radius: 999px; background: var(--sk-pro-input, #13161e); }
            .th { top: 2px; left: 3px; width: 19px; height: 19px; border: 2px solid var(--sk-pro-border-hover, #7c6cff); background: #eef0ff; }
            .val {
                top: -22px; left: -5px; min-width: 36px; padding: 2px 5px;
                border: 1.5px solid var(--sk-pro-border-strong, #475569);
                border-radius: 6px; background: var(--sk-pro-menu-bg, #181c26); color: var(--sk-ink);
                font: 700 10px/1.1 "JetBrains Mono", "Consolas", monospace;
                opacity: 0; pointer-events: none; transition: opacity .12s ease;
            }
            .sld:hover .val, .sld:focus-within .val { opacity: 1; }
            .val::after { margin-left: -4px; border: 4px solid transparent; border-top: 5px solid var(--sk-pro-border-strong, #475569); }
        `,
        'sakuga-star-rating': `
            .pill {
                padding: 4px 10px; gap: 2px;
                border: 1.5px solid var(--sk-pro-border, #3b4358);
                background: var(--sk-pro-surface, #1b1f2a);
                box-shadow: none;
            }
            .star { width: 24px; height: 24px; }
            .star svg { width: 20px; height: 20px; }
            .star path { stroke: #64748b; stroke-width: 2; }
        `,
        'sakuga-composer': `
            :host { display: block; width: 100%; }
            .wrap { gap: 0; }
            .bar {
                height: 36px; padding: 0 5px 0 12px;
                border: 1.5px solid var(--sk-pro-border, #3b4358);
                background: var(--sk-pro-input, #13161e);
                box-shadow: none;
            }
            .bar:focus-within { border-color: var(--sk-pro-border-hover, #7c6cff); }
            input { font-size: 12.5px; font-weight: 500; }
            .socket, .send { width: 26px; height: 26px; }
            .socket { background: rgba(124, 107, 255, 0.16); }
            .send svg { width: 14px; height: 14px; }
            .demo-btn { display: none !important; }
        `,
        'sakuga-dialog': `
            :host { display: inline-flex; width: auto; }
            .stage { min-height: 0; width: auto; }
            .trig {
                height: 32px; padding: 0 12px;
                border: 1.5px solid var(--sk-pro-border-pri, rgba(124, 107, 255, 0.58));
                border-radius: 7px;
                background: var(--sk-pro-pri-bg, rgba(124, 107, 255, 0.22));
                color: var(--sk-ink);
                font: 600 12px/1 "Be Vietnam Pro", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
                box-shadow: var(--sk-pro-sh, 0 2px 6px rgba(0, 0, 0, 0.32));
            }
            .trig:hover { border-color: var(--sk-pro-border-hover, #a78bfa); }
            .modal { position: fixed; left: 50%; top: 50%; translate: -50% -50%; z-index: 1400; }
        `,
        'sakuga-stepper': `
            .step {
                border: 1.5px solid var(--sk-pro-border, #3b4358);
                border-radius: 8px;
                background: var(--sk-pro-input, #13161e);
                box-shadow: none;
            }
            .step button { width: 28px; height: 28px; font-size: 14px; }
            .step button:hover { background: rgba(124, 107, 255, 0.22); }
        `,
        'sakuga-copy': `
            .pill {
                height: 30px; padding: 0 10px;
                border: 1.5px solid var(--sk-pro-border, #3b4358);
                border-radius: 7px;
                background: var(--sk-pro-surface, #1b1f2a);
                box-shadow: none; font-size: 11.5px;
            }
            .pill:hover { border-color: var(--sk-pro-border-hover, #7c6cff); }
        `,
    });

    // Minimal dark-mode contrast fixes kept inside Sakuga Motion Lab (preserves full showcase scale & demo controls)
    const LAB_DARK_FIX_CSS = Object.freeze({
        'sakuga-select': `
            .opt:hover, .opt:focus-visible { background: rgba(124, 107, 255, 0.24); color: #ffffff; }
            .menu { max-height: 220px; overflow-y: auto; }
        `,
        'sakuga-popover': `
            .item:hover, .item.active { background: rgba(124, 107, 255, 0.24); color: #ffffff; }
        `,
        'sakuga-tooltip': `
            :host { margin-top: 0; display: inline-flex; align-items: center; vertical-align: middle; }
        `,
        'sakuga-hold-button': `
            .demo-btn:hover { background: rgba(124, 107, 255, 0.24); color: #ffffff; }
        `,
        'sakuga-dial': `
            .presets button:hover { background: rgba(124, 107, 255, 0.24); color: #ffffff; }
        `,
        'sakuga-composer': `
            .demo-btn:hover { background: rgba(124, 107, 255, 0.24); color: #ffffff; }
        `,
    });

    function buildConstructedSheet(cssText) {
        if (!cssText || typeof CSSStyleSheet !== 'function') return null;
        try {
            const sheet = new CSSStyleSheet();
            sheet.replaceSync(cssText);
            return sheet;
        } catch (_) {
            return null;
        }
    }

    function getSheetForCtor(ctor) {
        if (sheetCache.has(ctor)) return sheetCache.get(ctor);
        const cssText = `${BASE_CSS}\n${ctor.css || ''}`;
        const sheet = buildConstructedSheet(cssText);
        sheetCache.set(ctor, sheet);
        return sheet;
    }

    function getOverrideSheet(tag, inLab) {
        const cache = inLab ? labFixSheetCache : proSheetCache;
        const table = inLab ? LAB_DARK_FIX_CSS : PRO_COMPONENT_CSS;
        if (cache.has(tag)) return cache.get(tag);
        const sheet = buildConstructedSheet(table[tag] || '');
        cache.set(tag, sheet);
        return sheet;
    }

    function ensureGlobalDismissHandlers() {
        if (globalDismissBound || !doc) return;
        globalDismissBound = true;
        doc.addEventListener('pointerdown', e => {
            const path = typeof e.composedPath === 'function' ? e.composedPath() : [];
            for (const sel of [...openSelects]) {
                if (!sel.isConnected || !sel.open) { openSelects.delete(sel); continue; }
                if (!path.includes(sel)) {
                    try { sel.close(false); } catch (_) { /* ignore */ }
                    openSelects.delete(sel);
                }
            }
            for (const pop of [...openPopovers]) {
                if (!pop.isConnected || !pop._open) { openPopovers.delete(pop); continue; }
                if (!path.includes(pop)) {
                    try { pop.close(); } catch (_) { /* ignore */ }
                    openPopovers.delete(pop);
                }
            }
        }, true);
        doc.addEventListener('keydown', e => {
            if (e.key !== 'Escape') return;
            for (const sel of [...openSelects]) {
                if (sel.open) try { sel.close(false); } catch (_) { /* ignore */ }
                openSelects.delete(sel);
            }
            for (const pop of [...openPopovers]) {
                if (pop._open) try { pop.close(); } catch (_) { /* ignore */ }
                openPopovers.delete(pop);
            }
        }, true);
        if (typeof root.addEventListener === 'function') {
            root.addEventListener('resize', () => {
                for (const sel of [...openSelects]) {
                    if (sel.open) try { sel.close(false); } catch (_) { /* ignore */ }
                    openSelects.delete(sel);
                }
            }, {passive: true});
        }
    }

    function positionFloatingSelectMenu(selEl) {
        if (!selEl || !selEl.trig || !selEl.menu) return;
        const trigRect = selEl.trig.getBoundingClientRect();
        if (trigRect.width <= 0 && trigRect.height <= 0) return;

        const vh = root.innerHeight || 900;
        const vw = root.innerWidth || 1280;
        const footerEl = doc ? (doc.querySelector('.editor-footer') || doc.querySelector('.console-dock')) : null;
        let bottomBound = vh - 8;
        if (footerEl) {
            const fr = footerEl.getBoundingClientRect();
            if (fr.height > 0 && fr.top > 120) {
                bottomBound = Math.min(bottomBound, fr.top - 6);
            }
        }
        const optCount = Math.max(1, (selEl.opts && selEl.opts.length) || 3);
        const estMenuH = Math.min(220, optCount * 32 + 10);
        const spaceBelow = bottomBound - trigRect.bottom;
        const spaceAbove = trigRect.top - 10;
        const dropUp = spaceBelow < estMenuH && spaceAbove > spaceBelow;

        const menuW = Math.max(Math.round(trigRect.width), 156);
        const clampedLeft = Math.max(8, Math.min(vw - menuW - 8, Math.round(trigRect.left)));
        const maxH = Math.max(92, Math.min(220, Math.floor((dropUp ? spaceAbove : spaceBelow) - 8)));

        const m = selEl.menu;
        m.style.left = `${clampedLeft}px`;
        m.style.width = `${menuW}px`;
        m.style.maxHeight = `${maxH}px`;
        if (dropUp) {
            m.classList.add('drop-up');
            m.style.top = 'auto';
            m.style.bottom = `${Math.max(8, Math.round(vh - trigRect.top + 6))}px`;
        } else {
            m.classList.remove('drop-up');
            m.style.bottom = 'auto';
            m.style.top = `${Math.round(trigRect.bottom + 6)}px`;
        }
    }

    function enhanceComponentInstance(el, tag, inLab) {
        if (el._skInstanceEnhanced) return;
        el._skInstanceEnhanced = true;

        if (tag === 'sakuga-agent-status') {
            const origSetState = typeof el.setState === 'function' ? el.setState.bind(el) : null;
            const applyIdleLabel = () => {
                if (el.txt && String(el.state || 'idle') === 'idle') {
                    el.txt.textContent = 'Sẵn sàng';
                }
            };
            if (origSetState) {
                el.setState = function patchedSetState(st) {
                    const res = origSetState(st);
                    applyIdleLabel();
                    return res;
                };
            }
            applyIdleLabel();
        } else if (tag === 'sakuga-dial') {
            const dMin = Number(el.getAttribute('data-display-min'));
            const dMax = Number(el.getAttribute('data-display-max'));
            const dUnit = el.getAttribute('data-display-unit') || '';
            if (Number.isFinite(dMin) && Number.isFinite(dMax) && dMax > dMin) {
                el.tagFor = v => {
                    const norm = Math.max(0, Math.min(2, Number(v) || 0));
                    const mapped = dMin + (norm / 2) * (dMax - dMin);
                    const numStr = `${mapped.toFixed(2)}${dUnit}`;
                    if (norm >= 1.95) return `${numStr} · MAX`;
                    if (norm >= 1.4) return `${numStr} · Turbo`;
                    if (norm >= 1.0) return `${numStr} · Rev`;
                    return `${numStr} · Calm`;
                };
            }
            const rawAttr = el.getAttribute('value');
            const initVal = rawAttr !== null && Number.isFinite(Number(rawAttr))
                ? Math.max(0, Math.min(2, Number(rawAttr)))
                : el._val;
            el._val = initVal;
            if (typeof el.valToAng === 'function') {
                const initAng = el.valToAng(initVal);
                if (el.ang) { el.ang.x = initAng; el.ang.to = initAng; el.ang.v = 0; }
                el.trailAng = initAng;
                if (el.ptr) el.ptr.setAttribute('transform', `translate(88 88) rotate(${initAng.toFixed(2)})`);
            }
            if (el.read && typeof el.tagFor === 'function') el.read.textContent = el.tagFor(initVal);
            if (el.gauge) el.gauge.setAttribute('aria-valuenow', String(initVal));
            if (typeof el.updateRedArc === 'function') el.updateRedArc(initVal);
        } else if (tag === 'sakuga-select' && !inLab) {
            ensureGlobalDismissHandlers();
            // Guarantee strictly closed default state
            el.open = false;
            if (el.sel) el.sel.classList.remove('open');
            if (el.menu) el.menu.classList.add('closed');
            if (el.trig) el.trig.setAttribute('aria-expanded', 'false');

            const origOpenMenu = typeof el.openMenu === 'function' ? el.openMenu.bind(el) : null;
            const origClose = typeof el.close === 'function' ? el.close.bind(el) : null;
            let boundScrollParent = null;
            const onAncestorScroll = () => {
                if (el.open) {
                    try { el.close(false); } catch (_) { /* ignore */ }
                }
            };
            if (origOpenMenu) {
                el.openMenu = function patchedOpenMenu(...args) {
                    for (const other of [...openSelects]) {
                        if (other !== el && other.open) {
                            try { other.close(false); } catch (_) { /* ignore */ }
                        }
                        openSelects.delete(other);
                    }
                    positionFloatingSelectMenu(el);
                    openSelects.add(el);
                    boundScrollParent = el.closest?.('.v4-inspector-body, .v4-drawer-body') || null;
                    if (boundScrollParent) {
                        boundScrollParent.addEventListener('scroll', onAncestorScroll, {passive: true, once: true});
                    }
                    const result = origOpenMenu(...args);
                    // Re-sync coordinates right before menu unhides after 140ms Katana slash
                    setTimeout(() => {
                        if (el.open) positionFloatingSelectMenu(el);
                    }, 125);
                    return result;
                };
            }
            if (origClose) {
                el.close = function patchedClose(...args) {
                    openSelects.delete(el);
                    if (boundScrollParent) {
                        boundScrollParent.removeEventListener('scroll', onAncestorScroll);
                        boundScrollParent = null;
                    }
                    return origClose(...args);
                };
            }
        } else if (tag === 'sakuga-popover' && !inLab) {
            ensureGlobalDismissHandlers();
            const origOpen = typeof el.open === 'function' ? el.open.bind(el) : null;
            const origClose = typeof el.close === 'function' ? el.close.bind(el) : null;
            if (origOpen) {
                el.open = function patchedPopOpen(...args) {
                    for (const other of [...openPopovers]) {
                        if (other !== el && other._open) {
                            try { other.close(); } catch (_) { /* ignore */ }
                        }
                        openPopovers.delete(other);
                    }
                    openPopovers.add(el);
                    return origOpen(...args);
                };
            }
            if (origClose) {
                el.close = function patchedPopClose(...args) {
                    openPopovers.delete(el);
                    return origClose(...args);
                };
            }
        }
    }

    function parseShadowFragment(markup) {
        if (!doc || typeof doc.createRange !== 'function') return null;
        const range = doc.createRange();
        if (doc.body) range.selectNodeContents(doc.body);
        return range.createContextualFragment(String(markup || ''));
    }

    // 1. Patch SakugaFX.Base.prototype.connectedCallback cleanly (zero vendor edits, zero `<style>` tags, zero idle RAF)
    const awakeElements = new Set();
    const WAKE_METHODS = [
        'cutIn', 'done', 'show', 'hide', 'open', 'openMenu', 'close', 'push', 'set', 'setState', 'setValue', 'trigger',
        'fire', 'reset', 'refresh', 'toggle', 'select', 'swipe', 'clearAll',
    ];
    let wakeElementFn = () => {};
    let sleepAllAwakeFn = () => {};

    if (fx && fx.Base && fx.Base.prototype && typeof fx.Base.prototype.connectedCallback === 'function') {
        const origConnected = fx.Base.prototype.connectedCallback;
        const origDisconnected = fx.Base.prototype.disconnectedCallback;

        const isElementVisible = el => {
            if (!el || !el.isConnected || el.hidden) return false;
            if (el.offsetParent !== null) return true;
            try {
                const style = root.getComputedStyle ? root.getComputedStyle(el) : null;
                return Boolean(style && style.display !== 'none' && style.visibility !== 'hidden' && style.position === 'fixed');
            } catch (_) {
                return false;
            }
        };

        const shouldStayAwake = el => {
            if (!el || !el.isConnected) return false;
            if (preload && !preload.isActive()) return false;
            if (el._skPointerActive) return true;
            const tag = String(el.tagName || '').toLowerCase();
            if (tag === 'sakuga-agent-status' && isElementVisible(el)) {
                const st = String(el.state || el.getAttribute('state') || 'idle').toLowerCase();
                if (st === 'thinking' || st === 'streaming') return true;
            }
            if (tag === 'sakuga-toast' && el.state && el.state > 0) {
                return true;
            }
            return false;
        };

        const sleepElement = el => {
            if (!el) return;
            if (el.layer && typeof el.layer === 'object') {
                el.layer.dead = true;
                el.layer = null;
            }
            if (!el._skTickActive) return;
            el._skTickActive = false;
            awakeElements.delete(el);
            if (typeof origDisconnected === 'function') {
                origDisconnected.call(el);
            }
        };

        const wakeElement = (el, durationMs = 2200) => {
            if (!el || !el.isConnected || !el.ready) return;
            if (preload && !preload.isActive()) return;
            const nowMs = (typeof performance !== 'undefined' && typeof performance.now === 'function')
                ? performance.now()
                : Date.now();
            const target = nowMs + Math.max(0, Number(durationMs) || 0);
            if (!el._skWakeUntil || target > el._skWakeUntil) {
                el._skWakeUntil = target;
            }
            const tag = String(el.tagName || '').toLowerCase();
            if (tag === 'sakuga-progress' && !el.layer && typeof el.paint === 'function' && fx && typeof fx.persist === 'function' && isElementVisible(el)) {
                el.layer = fx.persist((k, tt, dt) => el.paint(tt, dt));
            }
            if (!el._skTickActive) {
                el._skTickActive = true;
                awakeElements.add(el);
                origConnected.call(el);
            }
        };

        wakeElementFn = wakeElement;
        sleepAllAwakeFn = () => {
            for (const el of [...awakeElements]) {
                el._skPointerActive = false;
                sleepElement(el);
            }
        };

        const bindWakeHooks = el => {
            if (el._skWakeBound) return;
            el._skWakeBound = true;

            const onDown = () => { el._skPointerActive = true; wakeElement(el, 2600); };
            const onUp = () => { el._skPointerActive = false; wakeElement(el, 1800); };
            const onAct = () => { wakeElement(el, 2200); };

            const targets = el.root ? [el, el.root] : [el];
            for (const target of targets) {
                target.addEventListener('pointerdown', onDown, {passive: true});
                target.addEventListener('pointerup', onUp, {passive: true});
                target.addEventListener('pointercancel', onUp, {passive: true});
                for (const evt of ['pointerenter', 'pointermove', 'click', 'focusin', 'keydown', 'input', 'change', 'dragenter', 'dragover', 'drop', 'wheel']) {
                    target.addEventListener(evt, onAct, {passive: true});
                }
            }
            el.addEventListener('blur', onUp, {passive: true});

            for (const methodName of WAKE_METHODS) {
                if (typeof el[methodName] === 'function' && !el[methodName]._skWrapped) {
                    const origMethod = el[methodName];
                    const wrapped = function skWakeMethod(...args) {
                        wakeElement(this, 2400);
                        return origMethod.apply(this, args);
                    };
                    wrapped._skWrapped = true;
                    el[methodName] = wrapped;
                }
            }

            if (typeof MutationObserver === 'function') {
                const mo = new MutationObserver(() => {
                    if (isElementVisible(el)) wakeElement(el, 1800);
                });
                mo.observe(el, {attributes: true});
                el._skAttrObserver = mo;
            }
        };

        fx.Base.prototype.connectedCallback = function cspSafeConnectedCallback() {
            if (!this.ready && this.constructor.fromChildren && doc && doc.readyState === 'loading') {
                return origConnected.call(this);
            }
            const tag = String(this.tagName || '').toLowerCase();
            const inLab = Boolean(this.closest && this.closest('.sk-lab-root'));
            if (!this.ready) {
                this.ready = true;
                this._skInLab = inLab;
                const sheet = getSheetForCtor(this.constructor);
                const overrideSheet = getOverrideSheet(tag, inLab);
                if (this.root && 'adoptedStyleSheets' in this.root) {
                    this.root.adoptedStyleSheets = [sheet, overrideSheet].filter(Boolean);
                }
                const frag = parseShadowFragment(this.render());
                if (frag && this.root) {
                    this.root.replaceChildren(frag);
                }
                this.setup();
                enhanceComponentInstance(this, tag, inLab);
                bindWakeHooks(this);
            } else if (this.root && 'adoptedStyleSheets' in this.root && inLab !== this._skInLab) {
                this._skInLab = inLab;
                const sheet = getSheetForCtor(this.constructor);
                const overrideSheet = getOverrideSheet(tag, inLab);
                this.root.adoptedStyleSheets = [sheet, overrideSheet].filter(Boolean);
            }
            if (!this._skWrappedTick) {
                this._skWrappedTick = true;
                this.tickFn = dt => {
                    this.frame(dt);
                    const nowMs = (typeof performance !== 'undefined' && typeof performance.now === 'function')
                        ? performance.now()
                        : Date.now();
                    if (!shouldStayAwake(this) && nowMs >= (this._skWakeUntil || 0)) {
                        sleepElement(this);
                    }
                };
            }
            if (isElementVisible(this) && (!preload || preload.isActive())) {
                wakeElement(this, 180);
            } else {
                try { this.frame(0.016); } catch (_) { /* initial hidden paint */ }
                if (tag === 'sakuga-progress' && typeof queueMicrotask === 'function') {
                    queueMicrotask(() => {
                        if (!this._skTickActive && this.layer && typeof this.layer === 'object') {
                            this.layer.dead = true;
                            this.layer = null;
                        }
                    });
                }
            }
        };

        if (typeof origDisconnected === 'function') {
            fx.Base.prototype.disconnectedCallback = function cspSafeDisconnectedCallback() {
                this._skPointerActive = false;
                this._skTickActive = false;
                awakeElements.delete(this);
                openSelects.delete(this);
                openPopovers.delete(this);
                return origDisconnected.call(this);
            };
        }
    }

    // 2. Claim dedicated `canvas.sakuga-v2-fx` immediately before v3 VietSubVFX creates `canvas.sakuga-fx`
    function claimDedicatedV2Canvas() {
        if (!fx || !doc || !doc.body || v2CanvasEl) return;
        const existingBefore = new Set(doc.querySelectorAll('canvas.sakuga-fx'));
        fx.add(0.001, () => {});
        const after = [...doc.querySelectorAll('canvas.sakuga-fx')];
        const created = after.find(c => !existingBefore.has(c)) || after[after.length - 1] || null;
        if (created) {
            created.className = 'sakuga-v2-fx';
            created.dataset.sakugaEngine = 'v2';
            created.setAttribute('aria-hidden', 'true');
            v2CanvasEl = created;
        }
        if (preload && typeof preload.finishCanvasClaim === 'function') {
            preload.finishCanvasClaim();
        }
    }

    // 3. Dark Studio Palette & Theme Switching (tunes both `--sk-*` CSS vars and `SakugaFX.P` canvas palette)
    const THEMES = Object.freeze({
        'Dark Studio': {
            css: {
                '--sk-bg': '#111214',
                '--sk-card': '#1d2029',
                '--sk-ink': '#eef0ff',
                '--sk-dim': '#9ca3c9',
                '--sk-soft': '#5a4fd8',
                '--sk-pri': '#7c6bff',
                '--sk-pri-ink': '#ffffff',
                '--sk-on-pri': '#ffffff',
                '--sk-acc': '#ff4fa8',
                '--sk-track': '#2d3242',
                '--sk-r': '11px',
                '--sk-bw': '2.4px',
                '--sk-sh': '4px 4px 0 rgba(90, 79, 216, 0.55)',
                '--sk-tick': '#eef0ff',
                '--sk-fill': '#ff4fa8',
            },
            canvas: {
                fill: '#f8f9ff',
                shade: '#9b95ff',
                shadeDeep: '#6358e8',
                line: '#241d63',
                accent: '#ff4fa8',
                ink: '#171438',
                sfx: ['#ffffff', '#221a58'],
            },
        },
        'Classic Paper': {
            css: {
                '--sk-bg': '#f4f4fa',
                '--sk-card': '#ffffff',
                '--sk-ink': '#1d1a4a',
                '--sk-dim': '#6b6696',
                '--sk-soft': '#b8b3ff',
                '--sk-pri': '#8f8df7',
                '--sk-pri-ink': '#1d1a4a',
                '--sk-on-pri': '#ffffff',
                '--sk-acc': '#ff5fa8',
                '--sk-track': '#c9cbe0',
                '--sk-r': '13px',
                '--sk-bw': '2.8px',
                '--sk-sh': '5px 5px 0 var(--sk-soft)',
                '--sk-tick': '#1d1a4a',
                '--sk-fill': '#ff5fa8',
            },
            canvas: {
                fill: '#ffffff',
                shade: '#b8b3ff',
                shadeDeep: '#8f8df7',
                line: '#5a4fd8',
                accent: '#ff5fa8',
                ink: '#1d1a4a',
                sfx: ['#1d1a4a', '#ffffff'],
            },
        },
        'Manga Ink': {
            css: {
                '--sk-bg': '#121318',
                '--sk-card': '#1b1d24',
                '--sk-ink': '#f3f4f8',
                '--sk-dim': '#9fa4b5',
                '--sk-soft': '#505568',
                '--sk-pri': '#38e8ff',
                '--sk-pri-ink': '#0c1018',
                '--sk-on-pri': '#0c1018',
                '--sk-acc': '#ff4fa8',
                '--sk-track': '#2c303d',
                '--sk-r': '10px',
                '--sk-bw': '2.6px',
                '--sk-sh': '4px 4px 0 rgba(56, 232, 255, 0.35)',
                '--sk-tick': '#f3f4f8',
                '--sk-fill': '#ff4fa8',
            },
            canvas: {
                fill: '#ffffff',
                shade: '#cfd5e6',
                shadeDeep: '#8c94ab',
                line: '#11121c',
                accent: '#ff4fa8',
                ink: '#111118',
                sfx: ['#ffffff', '#111118'],
            },
        },
    });

    function applyTheme(name = 'Dark Studio') {
        const spec = THEMES[name] || THEMES['Dark Studio'];
        currentTheme = THEMES[name] ? name : 'Dark Studio';
        if (doc && doc.documentElement) {
            doc.documentElement.dataset.sakugaTheme = currentTheme.toLowerCase().replace(/\s+/g, '-');
            const st = doc.documentElement.style;
            for (const [k, v] of Object.entries(spec.css)) {
                st.setProperty(k, v);
            }
        }
        if (fx && fx.P) {
            Object.assign(fx.P, spec.canvas);
            if (fx.tune) {
                fx.tune.theme = currentTheme;
                fx.tune.accent = spec.canvas.accent;
            }
        }
        return currentTheme;
    }

    function setTune(partial = {}) {
        if (!fx || !fx.tune) return;
        if (Number.isFinite(partial.fxScale)) fx.tune.fxScale = Math.max(0.5, Math.min(1.6, partial.fxScale));
        if (Number.isFinite(partial.stiffness)) fx.tune.stiffness = Math.max(0.5, Math.min(2.0, partial.stiffness));
        if (typeof partial.onTwos === 'boolean') fx.tune.onTwos = partial.onTwos;
        if (Number.isFinite(partial.sfxSize)) fx.tune.sfxSize = Math.max(0.6, Math.min(1.5, partial.sfxSize));
        if (typeof partial.accent === 'string' && /^#[0-9a-f]{3,8}$/i.test(partial.accent)) {
            fx.tune.accent = partial.accent;
            if (fx.P) fx.P.accent = partial.accent;
            if (doc && doc.documentElement) {
                doc.documentElement.style.setProperty('--sk-acc', partial.accent);
                doc.documentElement.style.setProperty('--sk-fill', partial.accent);
            }
        }
    }

    function notifyHostListeners() {
        const snapshot = {
            enabled: preload ? preload.isMasterEnabled() : true,
            active: preload ? preload.isActive() : true,
            reducedMotion: preload ? preload.isOsReducedMotion() : false,
            theme: currentTheme,
        };
        for (const fn of [...hostListeners]) {
            try { fn(snapshot); } catch (_) { /* isolate */ }
        }
    }

    function setEnabled(next, {persist = true} = {}) {
        const val = preload ? preload.setMasterEnabled(next, {persist}) : Boolean(next);
        notifyHostListeners();
        return val;
    }

    function fireSfx(wordKey, targetEl = null) {
        if (!fx || fx.calm) return false;
        const key = String(wordKey || 'don');
        if (!fx.words || !fx.words[key]) return false;
        let x = Math.round((root.innerWidth || 1280) * 0.5);
        let y = Math.round((root.innerHeight || 720) * 0.42);
        if (targetEl && typeof targetEl.getBoundingClientRect === 'function') {
            const c = fx.at(targetEl, 0.5, 0.25);
            if (Number.isFinite(c.x) && Number.isFinite(c.y) && c.w > 0) {
                x = Math.max(84, Math.min((root.innerWidth || 1280) - 84, c.x));
                y = Math.max(64, Math.min((root.innerHeight || 720) - 64, c.y - 24));
            }
        }
        fx.burst(x, y, {r: 36, spikes: 11, life: 0.3});
        fx.sfx(key, x, y, {size: 76, rot: (Math.random() - 0.5) * 0.24});
        return true;
    }

    // Boot canvas claim and Dark Studio palette now (or on DOMContentLoaded if body not ready yet)
    if (doc && doc.body) {
        claimDedicatedV2Canvas();
        applyTheme('Dark Studio');
    } else if (doc) {
        doc.addEventListener('DOMContentLoaded', () => {
            claimDedicatedV2Canvas();
            applyTheme('Dark Studio');
        }, {once: true});
    }

    if (preload && typeof preload.subscribe === 'function') {
        preload.subscribe(() => {
            const active = preload.isActive();
            if (doc && doc.documentElement) {
                doc.documentElement.dataset.sakugaV2 = active ? 'on' : 'off';
            }
            if (!active) {
                sleepAllAwakeFn();
            }
            notifyHostListeners();
        });
    }

    root.SakugaV2Host = Object.freeze({
        version: '4.1.0',
        KATAKANA_SFX,
        COMPONENT_REGISTRY,
        THEMES: Object.freeze(Object.keys(THEMES)),
        isEnabled: () => (preload ? preload.isMasterEnabled() : true),
        isActive: () => (preload ? preload.isActive() : true),
        isOsReducedMotion: () => (preload ? preload.isOsReducedMotion() : false),
        setEnabled,
        applyTheme,
        getTheme: () => currentTheme,
        setTune,
        fireSfx,
        wake: (el, ms) => wakeElementFn(el, ms),
        getCanvas: () => v2CanvasEl,
        onChange(fn) {
            if (typeof fn !== 'function') return () => {};
            hostListeners.add(fn);
            return () => hostListeners.delete(fn);
        },
    });
})();
