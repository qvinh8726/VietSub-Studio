/* VietSub Studio v4.1.0 — Global Command Palette (Ctrl+K), Master Sakuga v2 Switch & Static v3 Enhancer.
 *
 * Guarantees:
 * - Preserves 100% of v3.3 existing animations (VietSubVFX, motion.css, animated-icons.js).
 * - Preserves 100% of all 115 legacy DOM IDs, tag types, options, visibility & Playwright selectors.
 * - Zero innerHTML, zero inline styles/handlers, strict CSP ('self').
 */
(() => {
    'use strict';

    const root = typeof window !== 'undefined' ? window : globalThis;
    const doc = root.document;

    function getHost() { return root.SakugaV2Host || null; }
    function getFx() { return root.SakugaFX || null; }
    function getLabMod() { return root.VietSubV4UIModules?.sakugaMotionLab || null; }

    function createGlobalCommandPalette() {
        if (!doc || !doc.body) return null;
        if (doc.getElementById('sakuga-command-overlay')) return null;

        const overlay = doc.createElement('div');
        overlay.id = 'sakuga-command-overlay';
        overlay.className = 'sk-cmd-overlay';
        overlay.hidden = true;
        overlay.setAttribute('role', 'dialog');
        overlay.setAttribute('aria-modal', 'true');
        overlay.setAttribute('aria-label', 'Bảng lệnh nhanh VietSub Studio (Ctrl+K)');

        const box = doc.createElement('div');
        box.className = 'sk-cmd-dialog-box';

        const head = doc.createElement('div');
        head.className = 'sk-cmd-overlay-head';
        const title = doc.createElement('strong');
        title.textContent = 'Bảng lệnh nhanh Cut-In · Ctrl+K';
        const closeBtn = doc.createElement('button');
        closeBtn.type = 'button';
        closeBtn.className = 'sk-cmd-close-btn';
        closeBtn.textContent = 'Esc · Đóng';
        head.appendChild(title);
        head.appendChild(closeBtn);

        const cmdEl = doc.createElement('sakuga-command');
        cmdEl.id = 'sakuga-global-command';

        box.appendChild(head);
        box.appendChild(cmdEl);
        overlay.appendChild(box);
        doc.body.appendChild(overlay);

        const COMMAND_ITEMS = [
            {id: 'open_studio_v4', label: 'Mở Studio v4.1 (Waveform & Multi-Voice)', activeText: 'Đang mở Studio v4...'},
            {id: 'auto_cast', label: 'AI Tự phân vai giọng đọc', activeText: 'Đang phân vai AI...'},
            {id: 'qc_scan', label: 'Quét Kiểm duyệt QC', activeText: 'Đang quét QC...'},
            {id: 'qc_autofix', label: 'AI Tự sửa lỗi QC', activeText: 'AI đang tự sửa QC...'},
            {id: 'open_batch', label: 'Mở Batch Render Queue', activeText: 'Đang mở Batch Queue...'},
            {id: 'cycle_safe_zone', label: 'Đổi Safe Zone (Tắt / 16:9 / 9:16)', activeText: 'Đang chuyển Safe Zone...'},
            {id: 'open_motion_lab', label: 'Mở Sakuga Motion Lab (31 VFX + 38 SFX)', activeText: 'Đang mở Motion Lab...'},
            {id: 'toggle_sakuga_v2', label: 'Bật / Tắt Hiệu ứng Sakuga VFX v2', activeText: 'Đang chuyển trạng thái VFX...'},
        ];

        const applyItems = () => {
            if (!cmdEl.ready) return;
            cmdEl.items = COMMAND_ITEMS.map(x => ({...x}));
            cmdEl.filtered = [...cmdEl.items];
            cmdEl.idx = 0;
            cmdEl.execIdx = -1;
            if (typeof cmdEl.renderRows === 'function') cmdEl.renderRows();
            const inp = cmdEl.shadowRoot?.querySelector('.bar input');
            if (inp) inp.placeholder = 'Tìm lệnh nhanh Studio v4...';
            const kbd = cmdEl.shadowRoot?.querySelector('.bar .k');
            if (kbd) kbd.textContent = 'Ctrl+K';
            const trigLbl = cmdEl.shadowRoot?.querySelector('.trig span:last-child');
            if (trigLbl) trigLbl.textContent = 'Cut-In lại';
        };

        const openPalette = () => {
            overlay.hidden = false;
            applyItems();
            if (typeof cmdEl.cutIn === 'function') cmdEl.cutIn();
        };

        const closePalette = () => {
            overlay.hidden = true;
        };

        const ensureV4OpenAndRun = fn => {
            const editorTab = doc.getElementById('workspace-editor-tab');
            if (editorTab && editorTab.getAttribute('aria-selected') !== 'true') {
                editorTab.click();
            }
            if (root.VietSubV4Host && !root.VietSubV4Host.isOpen()) {
                root.VietSubV4Host.open();
            }
            const ctrl = root.VietSubV4Host?.getController?.();
            if (ctrl && typeof fn === 'function') fn(ctrl);
        };

        cmdEl.addEventListener('execute', e => {
            const id = e?.detail?.item?.id;
            if (!id) return;
            setTimeout(() => closePalette(), 360);

            if (id === 'toggle_sakuga_v2') {
                const host = getHost();
                if (host) {
                    const next = !host.isEnabled();
                    host.setEnabled(next);
                    root.VietSubVFX?.setEnabled?.(next);
                    const v3Chk = doc.getElementById('setting-sakuga-vfx');
                    if (v3Chk) v3Chk.checked = next;
                }
                return;
            }
            if (id === 'open_studio_v4') {
                ensureV4OpenAndRun();
                return;
            }
            ensureV4OpenAndRun(ctrl => {
                if (typeof ctrl.executeCommand === 'function') {
                    ctrl.executeCommand(id);
                }
            });
        });

        closeBtn.addEventListener('click', closePalette);
        overlay.addEventListener('click', e => {
            if (e.target === overlay) closePalette();
        });

        doc.addEventListener('keydown', e => {
            if ((e.ctrlKey || e.metaKey) && String(e.key || '').toLowerCase() === 'k') {
                e.preventDefault();
                if (overlay.hidden) openPalette();
                else closePalette();
            } else if (e.key === 'Escape' && !overlay.hidden) {
                e.preventDefault();
                closePalette();
            }
        });

        // Mount compact Ctrl+K trigger button inside .brand (preserves 3-column .topbar grid)
        const brandBar = doc.querySelector('.topbar .brand');
        if (brandBar && !doc.getElementById('sakuga-cmd-open-btn')) {
            const trigBtn = doc.createElement('button');
            trigBtn.id = 'sakuga-cmd-open-btn';
            trigBtn.type = 'button';
            trigBtn.className = 'sk-cmd-trigger-btn';
            trigBtn.title = 'Mở Bảng lệnh nhanh Sakuga Cut-In (Ctrl+K)';
            const labelSpan = doc.createElement('span');
            labelSpan.className = 'sk-cmd-trigger-label';
            labelSpan.textContent = 'Lệnh';
            const kbdSpan = doc.createElement('span');
            kbdSpan.className = 'sk-cmd-trigger-kbd';
            kbdSpan.textContent = 'Ctrl+K';
            trigBtn.appendChild(labelSpan);
            trigBtn.appendChild(kbdSpan);
            trigBtn.addEventListener('click', openPalette);
            brandBar.appendChild(trigBtn);
        }

        if (typeof queueMicrotask === 'function') queueMicrotask(applyItems);

        return {open: openPalette, close: closePalette, element: cmdEl};
    }

    /** Sync the Settings Drawer with a real 43-frame Sakuga v2 master switch + MCP Copy Pill. */
    function enhanceSettingsPanel() {
        const host = getHost();
        const v3Checkbox = doc.getElementById('setting-sakuga-vfx');
        if (v3Checkbox && host) {
            // Two-way sync: toggling v3 setting also toggles Sakuga VFX v2
            v3Checkbox.addEventListener('change', () => {
                host.setEnabled(Boolean(v3Checkbox.checked));
            });

            // Add non-destructive Sakuga VFX v2 43-frame master toggle card inside settings
            const vfxField = v3Checkbox.closest('.setting-field');
            if (vfxField && !doc.getElementById('sakuga-v2-master-toggle')) {
                const card = doc.createElement('div');
                card.className = 'sk-v3-master-card';
                const copy = doc.createElement('div');
                copy.className = 'sk-v3-master-copy';
                const title = doc.createElement('strong');
                title.textContent = 'Hiệu ứng Sakuga VFX v2 (31 điều khiển + 38 Katakana SFX)';
                const hint = doc.createElement('small');
                hint.textContent = 'Bật/tắt tức thì toàn bộ hiệu ứng Sakuga v2 (lưu localStorage, tôn trọng Reduced Motion).';
                copy.appendChild(title);
                copy.appendChild(hint);

                const slot = doc.createElement('div');
                slot.className = 'sk-toggle-slot';
                const toggle = doc.createElement('sakuga-toggle');
                toggle.id = 'sakuga-v2-master-toggle';
                toggle.setAttribute('label', 'Hiệu ứng Sakuga VFX v2');
                if (host.isEnabled()) toggle.setAttribute('checked', '');
                toggle.addEventListener('change', () => {
                    host.setEnabled(Boolean(toggle.checked));
                });
                slot.appendChild(toggle);

                card.appendChild(copy);
                card.appendChild(slot);
                vfxField.appendChild(card);

                host.onChange(snap => {
                    if (Boolean(toggle.checked) !== Boolean(snap.enabled)) {
                        toggle.checked = Boolean(snap.enabled);
                    }
                });
            }
        }

        // Mount Impact Copy Pill in MCP settings card (additive companion)
        const mcpCard = doc.getElementById('mcp-bridge-settings');
        if (mcpCard && !doc.getElementById('sakuga-mcp-copy-pill')) {
            const portInput = doc.getElementById('setting-mcp-bridge-port');
            const port = portInput ? (portInput.value || '8765') : '8765';
            const row = doc.createElement('div');
            row.className = 'sk-mcp-copy-row';
            const pill = doc.createElement('sakuga-copy');
            pill.id = 'sakuga-mcp-copy-pill';
            pill.setAttribute('value', `http://127.0.0.1:${port}/mcp`);
            row.appendChild(pill);
            mcpCard.appendChild(row);
        }
    }

    /** Add Crater Dropzone companion in v3 local panel without modifying #local-drop-zone or #local-video-input. */
    function enhanceV3LocalDropzone() {
        const localPanel = doc.getElementById('source-local-panel');
        const localFileInput = doc.getElementById('local-video-input');
        const legacyDropZone = doc.getElementById('local-drop-zone');
        if (!localPanel || !localFileInput || doc.getElementById('sakuga-v3-dropzone')) return;

        const wrap = doc.createElement('div');
        wrap.className = 'sk-v3-dropzone-wrap';
        const dz = doc.createElement('sakuga-dropzone');
        dz.id = 'sakuga-v3-dropzone';
        dz.setAttribute('label', 'Thả video MP4/MKV (Sakuga Crater)');
        dz.setAttribute('accept', 'video/mp4,video/x-matroska,.mp4,.mkv');
        wrap.appendChild(dz);

        const labMod = getLabMod();
        if (labMod && typeof labMod.configureSakugaDropzone === 'function') {
            labMod.configureSakugaDropzone(dz, {
                subText: 'Kéo thả MP4 / MKV hoặc bấm thử',
                demoName: 'tap_01.mp4',
                onFile: file => {
                    if (!file || typeof DataTransfer === 'undefined') return;
                    try {
                        const dt = new DataTransfer();
                        dt.items.add(file);
                        localFileInput.files = dt.files;
                        localFileInput.dispatchEvent(new Event('change', {bubbles: true}));
                    } catch (_) {
                        // Fallback if synthetic DataTransfer is unavailable
                    }
                },
            });
        }

        // Insert right after #local-drop-zone, keeping all legacy elements intact & visible
        if (legacyDropZone && legacyDropZone.parentElement === localPanel) {
            legacyDropZone.insertAdjacentElement('afterend', wrap);
        } else {
            localPanel.appendChild(wrap);
        }

        // Also trigger Sakuga v2 crater cubes when user drops directly onto legacy #local-drop-zone
        if (legacyDropZone) {
            legacyDropZone.addEventListener('drop', () => {
                const fx = getFx();
                if (!fx || fx.calm) return;
                const c = fx.at(legacyDropZone, 0.5, 0.5);
                fx.yutaponCubes(c.x, c.y, {n: 10, spread: 70, life: 0.58});
                fx.smokePlume(c.x - 24, c.y, {ang: -2.2, len: 74, headR: 20, life: 0.44});
                fx.smokePlume(c.x + 24, c.y, {ang: -0.9, len: 74, headR: 20, life: 0.44});
                fx.sfx('dogon', c.x, c.y - 26, {size: 68});
            });
        }
    }

    /** Attach non-destructive Sakuga v2 canvas reactions to static v3 controls that lacked animations. */
    function bindStaticV3ControlVfx() {
        if (!doc) return;
        let lastRangeFxAt = 0;

        // Static <select> controls (Katana seam-slash + smoke ring パチン! on change)
        doc.addEventListener('change', e => {
            const fx = getFx();
            if (!fx || fx.calm) return;
            const target = e.target;
            if (!target || target.nodeType !== 1) return;
            if (target.closest?.('#v4-studio-host')) return; // Studio v4 uses native <sakuga-*> controls

            if (target.tagName === 'SELECT' && target.classList.contains('select-input')) {
                const c = fx.at(target, 0.5, 0.5);
                if (c.w <= 0 || c.h <= 0) return;
                fx.seamSlash(c.x, c.y + c.h * 0.45, c.w * 0.9, {life: 0.3});
                fx.donut(c.x + c.w * 0.3, c.y, {r: 13, vx: 24, vy: -28, life: 0.52});
                fx.sfx('pachin', c.x + Math.min(48, c.w * 0.25), c.y - 18, {size: 48, ...fx.hollow()});
            }
        });

        // Static <input type="text|search|url"> caret dust puffs while typing
        doc.addEventListener('input', e => {
            const fx = getFx();
            if (!fx || fx.calm) return;
            const target = e.target;
            if (!target || target.nodeType !== 1 || target.tagName !== 'INPUT') return;
            if (target.closest?.('#v4-studio-host')) return;

            if (target.type === 'text' || target.type === 'search' || target.type === 'url') {
                const c = fx.at(target, 0.85, 0.5);
                if (c.w <= 0 || c.h <= 0) return;
                fx.puff(c.x, c.y, {n: 2, size: 5.5, vx: 10, vy: -14, life: 0.36});
            } else if (target.type === 'range') {
                const now = Date.now();
                if (now - lastRangeFxAt < 110) return;
                lastRangeFxAt = now;
                const min = Number(target.min || 0);
                const max = Number(target.max || 100);
                const val = Number(target.value || 0);
                const frac = max > min ? (val - min) / (max - min) : 0.5;
                const c = fx.at(target, Math.max(0.05, Math.min(0.95, frac)), 0.5);
                if (c.w <= 0 || c.h <= 0) return;
                fx.puff(c.x, c.y - 4, {n: 3, size: 7, vx: -12, vy: -16, life: 0.42});
            }
        });
    }

    function init() {
        const cmdApi = createGlobalCommandPalette();
        enhanceSettingsPanel();
        enhanceV3LocalDropzone();
        bindStaticV3ControlVfx();

        root.SakugaV2Enhancer = Object.freeze({
            openCommandPalette: () => cmdApi?.open(),
            closeCommandPalette: () => cmdApi?.close(),
            getCommandElement: () => cmdApi?.element || null,
        });
    }

    if (doc) {
        if (doc.readyState === 'loading') {
            doc.addEventListener('DOMContentLoaded', init, {once: true});
        } else {
            init();
        }
    }
})();
