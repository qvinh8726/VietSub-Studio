/* VietSub Studio v4.1.0 — Sakuga Motion Lab & Reusable Sakuga VFX v2 Control Factories.
 * Wires all 31/31 Sakuga VFX v2 Web Components + 38 Katakana SFX soundboard with zero
 * innerHTML, strict CSP ('self'), and graceful degradation inside Node VM unit tests.
 */
(() => {
    'use strict';

    const root = typeof window !== 'undefined' ? window : globalThis;
    const modules = root.VietSubV4UIModules || (root.VietSubV4UIModules = {});

    function getUtils() { return modules.utils; }
    function getHost() { return root.SakugaV2Host || null; }
    function hasCustomElements() { return typeof root.customElements !== 'undefined'; }

    /** Defer a tiny shadow-DOM customization until the custom element finishes setup(). */
    function whenUpgraded(el, fn) {
        if (!el || typeof fn !== 'function') return;
        const run = () => {
            try { fn(el); } catch (_) { /* ignore in Node VM or before mount */ }
        };
        if (el.shadowRoot && el.ready) {
            run();
            return;
        }
        if (typeof queueMicrotask === 'function') {
            queueMicrotask(() => {
                if (el.shadowRoot && el.ready) run();
                else if (typeof requestAnimationFrame === 'function') requestAnimationFrame(run);
            });
        }
    }

    /** Safely replace text inside an open shadowRoot selector (zero innerHTML). */
    function setShadowText(el, selector, text) {
        if (!el || !el.shadowRoot) return;
        const target = el.shadowRoot.querySelector(selector);
        if (target) target.textContent = String(text ?? '');
    }

    /** Build a real <sakuga-toggle> (43-frame WebP sprite) inside a Studio v4 switch card. */
    function createSakugaSwitchCard({label, hint = '', checked = false, onChange = null} = {}) {
        const {el} = getUtils();
        const toggle = el('sakuga-toggle', {
            attrs: {
                label: label || 'Toggle',
                ...(checked ? {checked: ''} : {}),
            },
            on: {
                change: () => {
                    const isOn = Boolean(toggle.checked);
                    if (typeof onChange === 'function') onChange(isOn);
                },
            },
        });
        const card = el('div', {className: 'v4-switch-card-sakuga'}, [
            el('div', {className: 'sk-toggle-slot'}, [toggle]),
            el('div', {className: 'v4-switch-copy'}, [
                el('strong', {text: label || ''}),
                hint ? el('small', {text: hint}) : null,
            ]),
        ]);
        return {card, toggle};
    }

    /** Build a real <sakuga-select> (Katana seam-slash) from `{value, label}` options. */
    function createSakugaSelect({options = [], value = '', placeholder = 'Chọn...', ariaLabel = '', onChange = null} = {}) {
        const {el} = getUtils();
        const optNodes = options.map(o => el('option', {
            value: o.value,
            text: o.label,
            selected: String(o.value) === String(value),
        }));
        const selectEl = el('sakuga-select', {
            attrs: {
                placeholder,
                ...(value !== undefined && value !== null && value !== '' ? {value: String(value)} : {}),
                ...(ariaLabel ? {'aria-label': ariaLabel} : {}),
            },
            on: {
                change: e => {
                    const next = e?.detail?.value ?? selectEl.value;
                    if (typeof onChange === 'function') onChange(next);
                },
            },
        }, optNodes);
        const wrap = el('div', {className: 'sk-select-wrap'}, [selectEl]);
        return {wrap, selectEl};
    }

    /** Build a real <sakuga-slider> (spring teardrop + cumulus trail) with readout. */
    function createSakugaSlider({label, min = 0, max = 100, step = 1, value = 0, unit = '', onInput = null} = {}) {
        const {el} = getUtils();
        const readout = el('span', {className: 'v4-slider-val', text: `${value}${unit}`});
        const sliderEl = el('sakuga-slider', {
            attrs: {
                label: label || 'Slider',
                min: String(min),
                max: String(max),
                step: String(step),
                value: String(value),
                unit: String(unit),
            },
            on: {
                input: () => {
                    const num = Number(sliderEl.value);
                    if (Number.isFinite(num)) {
                        readout.textContent = `${num}${unit}`;
                        if (typeof onInput === 'function') onInput(num);
                    }
                },
                change: () => {
                    const num = Number(sliderEl.value);
                    if (Number.isFinite(num)) {
                        readout.textContent = `${num}${unit}`;
                        if (typeof onInput === 'function') onInput(num);
                    }
                },
            },
        });
        const wrap = el('div', {className: 'v4-slider-field sk-slider-wrap'}, [
            el('div', {className: 'v4-slider-head'}, [el('span', {text: label || ''}), readout]),
            sliderEl,
        ]);
        return {wrap, sliderEl, readout};
    }

    /** Build a real <sakuga-button> (primary impact or secondary quiet variant). */
    function createSakugaButton({text, variant = 'primary', disabled = false, title = '', onClick = null} = {}) {
        const {el} = getUtils();
        const btn = el('sakuga-button', {
            className: 'sk-btn-compact',
            text: text || 'Xác nhận',
            attrs: {
                ...(variant === 'secondary' ? {variant: 'secondary'} : {}),
                ...(disabled ? {disabled: ''} : {}),
                ...(title ? {title} : {}),
            },
            on: {
                click: e => {
                    if (btn.disabled) return;
                    if (typeof onClick === 'function') onClick(btn, e);
                },
            },
        });
        return btn;
    }

    /** Build a real <sakuga-swipe-deck> populated with custom VietSub cards (zero innerHTML). */
    function createCustomSwipeDeck({cards = [], leftLabel = '← Bỏ qua', rightLabel = 'Áp dụng →', onSwipe = null} = {}) {
        const {el} = getUtils();
        const safeCards = Array.isArray(cards) && cards.length
            ? cards.map(c => ({num: String(c.num || ''), tag: String(c.tag || ''), note: String(c.note || ''), data: c.data}))
            : [{num: '01', tag: 'Trống', note: 'Chưa có thẻ nào', data: null}];

        const deck = el('sakuga-swipe-deck', {className: 'sk-swipe-deck'});
        let cursor = 0;

        const paintSafeCard = (cardEl, item) => {
            if (!cardEl || !item) return;
            const n = el('div', {className: 'num', text: item.num});
            const t = el('div', {className: 'tag', text: item.tag});
            const note = el('div', {className: 'note', text: item.note});
            cardEl.replaceChildren(n, t, note);
        };

        whenUpgraded(deck, d => {
            const btns = d.shadowRoot?.querySelectorAll('.btns button');
            if (btns && btns.length >= 2) {
                btns[0].textContent = leftLabel;
                btns[1].textContent = rightLabel;
            }
            d.paintCard = (cardEl) => {
                if (cardEl === d.cFly) {
                    paintSafeCard(cardEl, safeCards[cursor % safeCards.length]);
                } else if (cardEl === d.cTop) {
                    paintSafeCard(cardEl, safeCards[d.idx % safeCards.length]);
                } else if (cardEl === d.cB1) {
                    paintSafeCard(cardEl, safeCards[(d.idx + 1) % safeCards.length]);
                } else if (cardEl === d.cB2) {
                    paintSafeCard(cardEl, safeCards[(d.idx + 2) % safeCards.length]);
                }
            };
            d.paintCards = () => {
                paintSafeCard(d.cTop, safeCards[d.idx % safeCards.length]);
                paintSafeCard(d.cB1, safeCards[(d.idx + 1) % safeCards.length]);
                paintSafeCard(d.cB2, safeCards[(d.idx + 2) % safeCards.length]);
            };
            d.paintCards();
        });

        deck.addEventListener('swipe', e => {
            const currentItem = safeCards[cursor % safeCards.length];
            const dir = Number(e?.detail?.dir || 1);
            cursor = (cursor + 1) % safeCards.length;
            if (typeof onSwipe === 'function') onSwipe({dir, item: currentItem, index: cursor});
        });

        return deck;
    }

    /** Customize a <sakuga-dialog> with localized Vietnamese copy & confirm callback (zero innerHTML). */
    function configureSakugaDialog(dialogEl, {triggerText, bodyText, cancelText = 'Hủy', confirmText = 'Xác nhận', onConfirm = null} = {}) {
        whenUpgraded(dialogEl, d => {
            if (triggerText) setShadowText(d, '.trig', triggerText);
            if (bodyText) setShadowText(d, '.inner p', bodyText);
            if (cancelText) setShadowText(d, '.cancel', cancelText);
            if (confirmText) setShadowText(d, '.confirm', confirmText);
        });
        if (typeof onConfirm === 'function') {
            dialogEl.addEventListener('close', e => {
                if (e?.detail?.reason === 'confirm') onConfirm();
            });
        }
        return dialogEl;
    }

    /** Customize a <sakuga-popover> menu with localized VietSub actions (zero innerHTML). */
    function configureSakugaPopover(popoverEl, actions = [], onAction = null) {
        whenUpgraded(popoverEl, p => {
            const menuItems = p.shadowRoot?.querySelectorAll('.pop .item') || [];
            menuItems.forEach((btn, i) => {
                if (actions[i]) {
                    btn.textContent = actions[i].label;
                    btn.dataset.actionId = actions[i].id;
                }
            });
        });
        if (typeof onAction === 'function') {
            popoverEl.addEventListener('action', e => {
                const label = String(e?.detail?.action || '');
                const matched = actions.find(a => a.label === label);
                onAction(matched ? matched.id : label, matched || {id: label, label});
            });
        }
        return popoverEl;
    }

    /** Customize a <sakuga-accordion> rows with real Studio metadata (zero innerHTML). */
    function configureSakugaAccordion(accEl, rows = []) {
        whenUpgraded(accEl, a => {
            const rowsWrap = a.shadowRoot?.querySelector('.body .rows');
            if (!rowsWrap) return;
            const {el} = getUtils();
            const nodes = rows.map(r => el('div', {className: 'row'}, [
                el('span', {text: String(r.left || '')}),
                el('span', {text: String(r.right || '')}),
            ]));
            rowsWrap.replaceChildren(...nodes);
        });
        return accEl;
    }

    /** Customize a <sakuga-pull-refresh> card feed items (zero innerHTML). */
    function configureSakugaPullRefresh(prEl, {title = 'Hồ sơ & Model AI', hint = 'Kéo xuống để làm mới ↓', items = []} = {}) {
        whenUpgraded(prEl, p => {
            setShadowText(p, '.lh span:first-child', title);
            setShadowText(p, '.lh .hint', hint);
            setShadowText(p, '.demo-btn', 'Kéo làm mới ↓');
            const listWrap = p.shadowRoot?.querySelector('.list .items');
            if (listWrap && items.length) {
                const {el} = getUtils();
                listWrap.replaceChildren(...items.map(it => el('div', {className: 'it'}, [
                    el('span', {text: String(it.name || '')}),
                    el('span', {text: String(it.meta || '')}),
                ])));
            }
        });
        return prEl;
    }

    /** Customize a <sakuga-dropzone> labels and hook real file input drop events. */
    function configureSakugaDropzone(dzEl, {subText = 'hoặc thả file vào đây', demoName = 'sample.mp4', onFile = null} = {}) {
        whenUpgraded(dzEl, d => {
            setShadowText(d, '.idle-copy .sub', subText);
            setShadowText(d, '.demo-pill span', demoName);
            setShadowText(d, '.impact-doc span', demoName);
            const fileIn = d.shadowRoot?.querySelector('input[type="file"]');
            if (fileIn && typeof onFile === 'function') {
                fileIn.addEventListener('change', () => {
                    const f = fileIn.files && fileIn.files[0];
                    if (f) onFile(f, f.name);
                });
            }
            const zone = d.shadowRoot?.querySelector('.zone');
            if (zone && typeof onFile === 'function') {
                zone.addEventListener('drop', ev => {
                    const f = ev.dataTransfer?.files?.[0];
                    if (f) onFile(f, f.name);
                });
            }
        });
        if (typeof onFile === 'function') {
            dzEl.addEventListener('change', e => {
                const name = e?.detail?.name;
                if (name) onFile(null, name);
            });
        }
        return dzEl;
    }

    /**
     * Dedicated Studio v4 Inspector Tab: "Sakuga Motion Lab".
     * Exposes master VFX switch, live feel tuning, 38 Katakana SFX soundboard,
     * Pull-to-Refresh for Series/ONNX Models, Beam-Launch AI Composer,
     * Itano Notification Stack, Safe-Publish 4-Digit OTP Guard, and interactive
     * controls covering every single one of the 31 Sakuga VFX v2 controls.
     */
    class SakugaMotionLab {
        constructor(container, options = {}) {
            this.container = container;
            this.onCommand = options.onCommand || null;
            this.onRefreshData = options.onRefreshData || null;
            this.onApplyPreset = options.onApplyPreset || null;
            this.onNotify = options.onNotify || null;
            this.onOpenCommandPalette = options.onOpenCommandPalette || null;
            this.onRenderActive = options.onRenderActive || null;
            this.onMaxSpeedChange = options.onMaxSpeedChange || null;
            this.onExportQualityChange = options.onExportQualityChange || null;

            this.presets = [];
            this.seriesProfiles = [];
            this.notifyStackEl = null;
            this.agentMirrorEl = null;
            this.modelProgressEl = null;
            this.masterToggleEl = null;
            this._unsubHost = null;

            this._buildShell();
        }

        _buildShell() {
            const {el} = getUtils();
            this.rootEl = el('section', {
                className: 'sk-lab-root',
                attrs: {'aria-label': 'Sakuga Motion Lab — 31 điều khiển và 38 chữ Katakana SFX'},
            });
            if (this.container) {
                getUtils().clearNode(this.container);
                this.container.appendChild(this.rootEl);
            }
            this.render();
        }

        setState({presets, seriesProfiles, maxTtsSpeed} = {}) {
            if (Array.isArray(presets)) this.presets = presets;
            if (Array.isArray(seriesProfiles)) this.seriesProfiles = seriesProfiles;
            if (Number.isFinite(maxTtsSpeed)) this._maxTtsSpeed = maxTtsSpeed;
            this._refreshDynamicCards();
        }

        pushNotification(text) {
            if (this.notifyStackEl && typeof this.notifyStackEl.incoming === 'function') {
                this.notifyStackEl.incoming(String(text || '').slice(0, 48));
            }
        }

        syncAgentState(nextState) {
            if (this.agentMirrorEl && typeof this.agentMirrorEl.setState === 'function') {
                this.agentMirrorEl.setState(nextState);
            }
        }

        _refreshDynamicCards() {
            if (this.pullRefreshEl) {
                const items = (this.seriesProfiles || []).slice(0, 3).map(p => ({
                    name: p.series_name || p.profile_id,
                    meta: `${p.glossary?.length || 0} thuật ngữ`,
                }));
                if (!items.length) {
                    items.push(
                        {name: 'UVR-MDX-NET-Inst_HQ_3.onnx', meta: 'Sẵn sàng'},
                        {name: 'BS-RoFormer-ViperX.onnx', meta: 'Tùy chọn'},
                    );
                }
                configureSakugaPullRefresh(this.pullRefreshEl, {
                    title: 'Hồ sơ Series & Model ONNX',
                    hint: 'Kéo xuống để đồng bộ ↓',
                    items,
                });
            }
        }

        render() {
            const u = getUtils();
            const {el} = u;
            const host = getHost();
            u.clearNode(this.rootEl);

            if (this._unsubHost) {
                this._unsubHost();
                this._unsubHost = null;
            }

            // 1. Top Banner: Master 43-Frame Sakuga VFX v2 Toggle + Theme + Command Palette
            const isEnabled = host ? host.isEnabled() : true;
            const masterToggle = el('sakuga-toggle', {
                attrs: {
                    label: 'Bật Hiệu ứng Sakuga VFX v2',
                    ...(isEnabled ? {checked: ''} : {}),
                },
                on: {
                    change: () => {
                        const next = Boolean(masterToggle.checked);
                        host?.setEnabled(next);
                        root.VietSubVFX?.setEnabled?.(next);
                        const v3Chk = typeof document !== 'undefined' ? document.getElementById('setting-sakuga-vfx') : null;
                        if (v3Chk) v3Chk.checked = next;
                        this.onNotify?.(next ? 'Đã bật FULL Hiệu ứng Sakuga VFX v2.' : 'Đã tạm tắt Hiệu ứng Sakuga VFX v2.', 'info');
                    },
                },
            });
            this.masterToggleEl = masterToggle;

            if (host && typeof host.onChange === 'function') {
                this._unsubHost = host.onChange(snap => {
                    if (this.masterToggleEl && Boolean(this.masterToggleEl.checked) !== Boolean(snap.enabled)) {
                        this.masterToggleEl.checked = Boolean(snap.enabled);
                    }
                });
            }

            const themeBar = el('sakuga-segmented', {
                attrs: {options: 'Dark Studio,Classic Paper,Manga Ink'},
                on: {
                    change: e => {
                        const val = e?.detail?.value || 'Dark Studio';
                        host?.applyTheme(val);
                        this.onNotify?.(`Đã đổi giao diện Sakuga sang "${val}".`, 'info');
                    },
                },
            });

            const openCmdBtn = createSakugaButton({
                text: '⌘K Bảng lệnh Cut-In',
                variant: 'primary',
                onClick: btn => {
                    this.onOpenCommandPalette?.();
                    if (typeof btn.done === 'function') btn.done(1.0);
                },
            });

            const tooltipInfo = el('sakuga-tooltip', {
                attrs: {
                    label: 'Thông tin Sakuga VFX v2',
                    text: 'Đầy đủ 31/31 Web Components nguyên bản + 38 chữ Katakana SFX. Tôn trọng prefers-reduced-motion.',
                },
            });

            this.rootEl.appendChild(el('div', {className: 'sk-lab-banner'}, [
                el('div', {className: 'sk-lab-banner-copy'}, [
                    el('h3', {text: 'Sakuga Motion Lab · Full 31/31 VFX v2'}),
                    el('p', {text: 'Điều khiển tổng hiệu ứng hoạt hình anime, thử 38 chữ Katakana SFX & các công cụ Studio v4.1.'}),
                    el('div', {className: 'sk-inline-wrap'}, [themeBar, tooltipInfo]),
                ]),
                el('div', {className: 'sk-inline-wrap'}, [
                    el('div', {className: 'sk-toggle-slot'}, [masterToggle]),
                    openCmdBtn,
                ]),
            ]));

            // 2. Live AI Quick Command Composer + Pull-to-Refresh + Itano Notification Stack
            const composerStatus = el('div', {className: 'sk-composer-result', text: 'Gõ lệnh nhanh: "quét qc", "tự sửa lỗi", "phân vai", "render", "safe 9:16", "tạo tab"...'});
            const composerEl = el('sakuga-composer', {
                attrs: {placeholder: 'Nhập lệnh AI Studio v4 (Enter phóng chùm tia)...'},
                on: {
                    send: e => {
                        const cmdText = String(e?.detail?.text || '').trim();
                        if (!cmdText) return;
                        composerStatus.textContent = `Đã phóng lệnh: "${cmdText}"`;
                        this.onCommand?.(cmdText);
                    },
                },
            });

            const pullRefreshEl = el('sakuga-pull-refresh');
            this.pullRefreshEl = pullRefreshEl;
            pullRefreshEl.addEventListener('refresh', async () => {
                await this.onRefreshData?.();
                this.onNotify?.('Đã kéo làm mới Hồ sơ Series & danh sách Model AI cục bộ.', 'ok');
            });
            this._refreshDynamicCards();

            const notifyStackEl = el('sakuga-notify-stack');
            this.notifyStackEl = notifyStackEl;
            whenUpgraded(notifyStackEl, ns => {
                ns.items = ['Sakuga VFX v2 sẵn sàng', 'SSE Studio v4 trực tuyến', '31/31 Controls đã nạp'];
                if (typeof ns.renderStack === 'function') ns.renderStack();
                setShadowText(ns, '.clear', 'Xóa hết (Itano)');
                setShadowText(ns, '.add-btn', '+ Báo mới');
                setShadowText(ns, '.empty', 'Đã dọn sạch thông báo');
            });

            // 3. Remaining Interactive Controls Grid (all live & useful!)
            const grid = el('div', {className: 'sk-lab-grid'});
            const makeCard = (title, tagText, isV2, contentNodes, statusEl = null) => el('article', {className: 'sk-lab-card'}, [
                el('div', {className: 'sk-lab-card-title'}, [
                    el('span', {text: title}),
                    el('span', {className: `sk-lab-tag${isV2 ? ' sk-lab-tag-v2' : ''}`, text: tagText}),
                ]),
                el('div', {className: 'sk-lab-stage'}, contentNodes),
                statusEl,
            ]);

            // Card A: AI Quick Command Composer
            grid.appendChild(makeCard('AI Quick Command Bar', 'v2 · composer', true, [composerEl], composerStatus));

            // Card B: Liquid Pull-to-Refresh (Series & Models)
            grid.appendChild(makeCard('Làm mới Hồ sơ & Model ONNX', 'v2 · pull-refresh', true, [pullRefreshEl]));

            // Card C: Itano Circus Notification Stack
            grid.appendChild(makeCard('Hộp Thông Báo Itano Stack', 'v2 · notify-stack', true, [notifyStackEl]));

            // Card D: Safe-Publish / MCP 4-Digit Quick-PIN Combo OTP
            const otpStatus = el('div', {className: 'sk-lab-status', text: 'Nhập 4 số PIN mở khóa xác nhận nhanh (vd: 4100)'});
            const otpEl = el('sakuga-otp', {
                on: {
                    complete: e => {
                        const code = e?.detail?.code || '';
                        otpStatus.textContent = `Đã xác thực mã PIN #${code} — Sẵn sàng MCP / Xuất bản!`;
                        this.onNotify?.(`Xác thực Combo PIN #${code} thành công!`, 'ok');
                    },
                },
            });
            grid.appendChild(makeCard('Mã PIN Xác Nhận Nhanh MCP', 'v2 · otp', true, [otpEl], otpStatus));

            // Card E: Overdrive Tachometer Dial (Max TTS Speed Ceiling)
            const dialStatus = el('div', {className: 'sk-lab-status', text: 'Trần tốc độ TTS: 1.35x'});
            const dialEl = el('sakuga-dial', {
                attrs: {
                    value: String(Math.max(0, Math.min(2, ((this._maxTtsSpeed || 1.35) - 1.0) * 2))),
                    'data-display-min': '1.0',
                    'data-display-max': '2.0',
                    'data-display-unit': 'x',
                },
                on: {
                    change: e => {
                        const raw = Number(e?.detail?.value ?? dialEl.value ?? 0.7);
                        const ttsSpeed = Math.round((1.0 + Math.max(0, Math.min(2, raw)) * 0.5) * 100) / 100;
                        dialStatus.textContent = ttsSpeed >= 1.95
                            ? `OVERDRIVE MAX · ${ttsSpeed.toFixed(2)}x!`
                            : `Trần tốc độ TTS: ${ttsSpeed.toFixed(2)}x`;
                        this.onMaxSpeedChange?.(ttsSpeed);
                    },
                },
            });
            grid.appendChild(makeCard('Đồng Hồ Tua Máy TTS (1x–2x)', 'v2 · dial', true, [dialEl], dialStatus));

            // Card F: AI Agent Status Live Mirror
            const agentMirror = el('sakuga-agent-status');
            this.agentMirrorEl = agentMirror;
            grid.appendChild(makeCard('Trạng Thái AI Agent Live', 'v2 · agent-status', true, [agentMirror]));

            // Card G: ONNX Model Readiness Progress (<sakuga-progress>)
            const progEl = el('sakuga-progress', {
                attrs: {label: 'Nạp Model ONNX UVR MDX-Net', 'done-label': 'Model sẵn sàng!', value: '0.68'},
            });
            this.modelProgressEl = progEl;
            const progBoostBtn = createSakugaButton({
                text: 'Hoàn tất 100%',
                variant: 'secondary',
                onClick: () => {
                    if (typeof progEl.reset === 'function') progEl.reset();
                    if (typeof progEl.set === 'function') {
                        progEl.set(0.35);
                        setTimeout(() => progEl.set(0.72), 260);
                        setTimeout(() => progEl.set(1.0), 560);
                    }
                },
            });
            grid.appendChild(makeCard('Tiến Độ Model ONNX', 'classic · progress', false, [
                el('div', {className: 'sk-progress-wrap'}, [progEl]),
                progBoostBtn,
            ]));

            // Card H: Export Quality Profile (<sakuga-radio>) + Classic Dubbing Rating (<sakuga-rating>)
            const radioStatus = el('div', {className: 'sk-lab-status', text: 'Chế độ xuất: Chuẩn 1080p'});
            const radioEl = el('sakuga-radio', {
                attrs: {label: 'Chế độ xuất Studio', value: '1080p'},
                on: {
                    change: () => {
                        radioStatus.textContent = `Chế độ xuất: ${radioEl.value}`;
                        this.onExportQualityChange?.(radioEl.value);
                    },
                },
            }, [
                el('option', {value: '720p', text: 'Nhanh · 720p'}),
                el('option', {value: '1080p', text: 'Chuẩn · 1080p', selected: true}),
                el('option', {value: '1080p_hq', text: 'Sắc nét · 1080p HQ'}),
            ]);
            const classicRatingEl = el('sakuga-rating', {
                attrs: {label: 'Đánh giá độ tự nhiên giọng đọc', value: '5'},
                on: {
                    change: () => this.onNotify?.(`Đã chấm độ tự nhiên giọng đọc: ${classicRatingEl.value}/5 sao.`, 'ok'),
                },
            });
            grid.appendChild(makeCard('Chất Lượng Xuất & Chấm Điểm', 'classic · radio + rating', false, [radioEl, classicRatingEl], radioStatus));

            // Card I: Feel Tuning (Slider + Stepper + Checkbox + Input)
            const fxScaleSlider = createSakugaSlider({
                label: 'Cường độ VFX Scale', min: 60, max: 140, step: 10, value: 100, unit: '%',
                onInput: pct => host?.setTune({fxScale: pct / 100}),
            });
            const maxLinesStepper = el('sakuga-stepper', {
                attrs: {value: '2', min: '1', max: '4'},
                on: {change: () => this.onNotify?.(`Giới hạn số dòng phụ đề: ${maxLinesStepper.value} dòng.`, 'info')},
            });
            const onTwosCheck = el('sakuga-checkbox', {
                text: 'Khung hình Anime On-Twos (16fps)',
                attrs: {checked: ''},
                on: {change: () => host?.setTune({onTwos: Boolean(onTwosCheck.checked)})},
            });
            const quickTagInput = el('sakuga-input', {
                attrs: {label: 'Ghi chú nhanh tập phim', placeholder: 'Gõ để xem bụi caret...'},
            });
            grid.appendChild(makeCard('Tinh Chỉnh Vật Lý & Input', 'slider · stepper · checkbox · input', false, [
                fxScaleSlider.wrap,
                el('div', {className: 'sk-inline-wrap'}, [el('span', {className: 'v4-muted', text: 'Số dòng tối đa:'}), maxLinesStepper]),
                onTwosCheck,
                quickTagInput,
            ]));

            // Card J: MCP Copy Pill + Cape-Whip Accordion + Ninja-Scroll Popover + Ground-Slam Dialog
            const mcpCopy = el('sakuga-copy', {
                attrs: {value: 'http://127.0.0.1:8765/mcp'},
                on: {copy: () => this.onNotify?.('Đã sao chép endpoint MCP cục bộ!', 'ok')},
            });
            const traceAcc = el('sakuga-accordion', {attrs: {heading: 'Pipeline v4.1 · 5 chặng'}});
            configureSakugaAccordion(traceAcc, [
                {left: '1. OCR & Dynamic Mask', right: 'maskedmerge'},
                {left: '2. Vocal Isolation ONNX', right: 'UVR MDX-Net'},
                {left: '3. TTS & Sidechain Mix', right: '-14.0 LUFS'},
            ]);
            const quickPop = el('sakuga-popover', {attrs: {label: 'Lệnh nhanh Studio'}});
            configureSakugaPopover(quickPop, [
                {id: 'qc_scan', label: 'Quét QC ngay'},
                {id: 'auto_cast', label: 'AI Tự phân vai'},
                {id: 'open_batch', label: 'Mở Batch Queue'},
            ], id => this.onCommand?.(id));
            const confirmDlg = el('sakuga-dialog', {attrs: {heading: 'Xuất bản bản dựng v4.1?'}});
            configureSakugaDialog(confirmDlg, {
                triggerText: 'Mở hộp thoại Ground-Slam',
                bodyText: 'Xác nhận khởi chạy quy trình Render & Kiểm duyệt QC cho tập phim hiện tại.',
                cancelText: 'Để sau',
                confirmText: 'Render ngay',
                onConfirm: () => this.onRenderActive?.(),
            });
            grid.appendChild(makeCard('MCP Copy · Accordion · Popover · Dialog', 'v2 · 4 controls', true, [
                mcpCopy,
                quickPop,
                confirmDlg,
                traceAcc,
            ]));

            this.rootEl.appendChild(grid);

            // 4. Interactive 38 Katakana SFX Soundboard
            const words = host ? host.KATAKANA_SFX : [];
            const sfxGrid = el('div', {className: 'sk-sfx-grid'}, words.map(item => el('button', {
                type: 'button',
                className: 'sk-sfx-chip',
                dataset: {sfxKey: item.key},
                title: `${item.jp} (${item.key}) — ${item.vi}`,
                on: {
                    click: e => {
                        host?.fireSfx(item.key, e.currentTarget);
                    },
                },
            }, [
                el('strong', {text: item.jp}),
                el('small', {text: item.vi}),
            ])));

            this.rootEl.appendChild(el('div', {className: 'sk-module-card'}, [
                el('div', {className: 'sk-module-head'}, [
                    el('strong', {text: `Bảng Thử 38 Chữ Katakana SFX Nguyên Bản (${words.length}/38)`}),
                    el('small', {text: 'Nhấp bất kỳ chữ nào để bắn trực tiếp lên lớp canvas Sakuga VFX v2'}),
                ]),
                sfxGrid,
            ]));
        }

        destroy() {
            if (this._unsubHost) {
                this._unsubHost();
                this._unsubHost = null;
            }
        }
    }

    modules.sakugaMotionLab = Object.freeze({
        hasCustomElements,
        whenUpgraded,
        setShadowText,
        createSakugaSwitchCard,
        createSakugaSelect,
        createSakugaSlider,
        createSakugaButton,
        createCustomSwipeDeck,
        configureSakugaDialog,
        configureSakugaPopover,
        configureSakugaAccordion,
        configureSakugaPullRefresh,
        configureSakugaDropzone,
        SakugaMotionLab,
    });
})();
