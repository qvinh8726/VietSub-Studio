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
    const hostListeners = new Set();
    let v2CanvasEl = null;
    let currentTheme = 'Dark Studio';

    function getSheetForCtor(ctor) {
        if (sheetCache.has(ctor)) return sheetCache.get(ctor);
        const cssText = `${BASE_CSS}\n${ctor.css || ''}`;
        let sheet = null;
        if (typeof CSSStyleSheet === 'function') {
            try {
                sheet = new CSSStyleSheet();
                sheet.replaceSync(cssText);
            } catch (_) {
                sheet = null;
            }
        }
        sheetCache.set(ctor, sheet);
        return sheet;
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
        'cutIn', 'done', 'show', 'open', 'close', 'push', 'setState', 'trigger',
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
                const st = String(el.getAttribute('state') || el.state || 'idle').toLowerCase();
                if (st !== 'idle') return true;
            }
            return false;
        };

        const sleepElement = el => {
            if (!el || !el._skTickActive) return;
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
            if (!this.ready) {
                this.ready = true;
                const sheet = getSheetForCtor(this.constructor);
                if (sheet && this.root && 'adoptedStyleSheets' in this.root) {
                    this.root.adoptedStyleSheets = [sheet];
                }
                const frag = parseShadowFragment(this.render());
                if (frag && this.root) {
                    this.root.replaceChildren(frag);
                }
                this.setup();
                bindWakeHooks(this);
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
            }
        };

        if (typeof origDisconnected === 'function') {
            fx.Base.prototype.disconnectedCallback = function cspSafeDisconnectedCallback() {
                this._skPointerActive = false;
                this._skTickActive = false;
                awakeElements.delete(this);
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
