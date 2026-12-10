/* VietSub Studio v4.0 — Interactive Multi-Zone Overlay, Safe Zone & Live Subtitle Preview.
 * Supports drag-to-draw, move, and 4-corner resize for:
 *   - Red: Crop OCR zones (`ocr_zones[]`)
 *   - Blue: Dynamic Blur zones (`blur_zones[]` mode="dynamic")
 *   - Purple: Static Blur zones (`blur_zones[]` mode="static")
 * Plus toggleable Safe Zone 16:9 / 9:16 guides and XSS-safe live subtitle preview.
 */
(() => {
    'use strict';

    const root = typeof window !== 'undefined' ? window : globalThis;
    const modules = root.VietSubV4UIModules || (root.VietSubV4UIModules = {});

    const MIN_BOX_SIZE = 0.03;
    const ZONE_TYPES = Object.freeze({
        ocr: {label: 'Crop OCR', color: '#e55b5b', cls: 'v4-zone-ocr'},
        blur_dynamic: {label: 'Blur Dynamic', color: '#4c8bf5', cls: 'v4-zone-blur-dynamic'},
        blur_static: {label: 'Blur Static', color: '#9d7bff', cls: 'v4-zone-blur-static'},
    });

    function getUtils() { return modules.utils; }
    function getContracts() { return root.VietSubV4Contracts || globalThis.VietSubV4Contracts; }

    function round4(n) {
        return Math.round(Number(n) * 10000) / 10000;
    }

    /** Guarantee normalized box satisfies contract: x,y in [0,1), w,h in (0,1], x+w<=1, y+h<=1. */
    function clampNormalizedBox(box) {
        const u = getUtils();
        let w = u.clamp(Number(box?.w ?? 0.2), MIN_BOX_SIZE, 1.0);
        let h = u.clamp(Number(box?.h ?? 0.1), MIN_BOX_SIZE, 1.0);
        let x = u.clamp(Number(box?.x ?? 0), 0, Math.max(0, 1.0 - w));
        let y = u.clamp(Number(box?.y ?? 0), 0, Math.max(0, 1.0 - h));
        x = round4(x);
        y = round4(y);
        w = round4(Math.min(1.0 - x, Math.max(MIN_BOX_SIZE, w)));
        h = round4(Math.min(1.0 - y, Math.max(MIN_BOX_SIZE, h)));
        if (x >= 1) x = round4(1 - MIN_BOX_SIZE);
        if (y >= 1) y = round4(1 - MIN_BOX_SIZE);
        if (x + w > 1) w = round4(1 - x);
        if (y + h > 1) h = round4(1 - y);
        return {x, y, w, h};
    }

    function moveNormalizedBox(box, dx, dy) {
        return clampNormalizedBox({
            x: Number(box.x || 0) + Number(dx || 0),
            y: Number(box.y || 0) + Number(dy || 0),
            w: Number(box.w || MIN_BOX_SIZE),
            h: Number(box.h || MIN_BOX_SIZE),
        });
    }

    function resizeNormalizedBox(box, handle, dx, dy) {
        let x1 = Number(box.x || 0);
        let y1 = Number(box.y || 0);
        let x2 = x1 + Number(box.w || MIN_BOX_SIZE);
        let y2 = y1 + Number(box.h || MIN_BOX_SIZE);

        if (handle.includes('w')) x1 = Math.min(x2 - MIN_BOX_SIZE, Math.max(0, x1 + dx));
        if (handle.includes('e')) x2 = Math.max(x1 + MIN_BOX_SIZE, Math.min(1, x2 + dx));
        if (handle.includes('n')) y1 = Math.min(y2 - MIN_BOX_SIZE, Math.max(0, y1 + dy));
        if (handle.includes('s')) y2 = Math.max(y1 + MIN_BOX_SIZE, Math.min(1, y2 + dy));

        return clampNormalizedBox({x: x1, y: y1, w: x2 - x1, h: y2 - y1});
    }

    function normalizeDrawRect(startX, startY, curX, curY) {
        const u = getUtils();
        const x1 = u.clamp(Math.min(startX, curX), 0, 1 - MIN_BOX_SIZE);
        const y1 = u.clamp(Math.min(startY, curY), 0, 1 - MIN_BOX_SIZE);
        const x2 = u.clamp(Math.max(startX, curX), x1 + MIN_BOX_SIZE, 1);
        const y2 = u.clamp(Math.max(startY, curY), y1 + MIN_BOX_SIZE, 1);
        return clampNormalizedBox({x: x1, y: y1, w: x2 - x1, h: y2 - y1});
    }

    /**
     * Split subtitle text into safe highlight segments without any HTML interpolation (XSS-safe).
     * Returns `Array<{ text: string, highlightColor: string | null }>`.
     */
    function buildSubtitleSegments(text, keywords, defaultHighlightColor = '#ffd54a') {
        const str = String(text || '');
        if (!str) return [];
        const list = Array.isArray(keywords) ? keywords : [];
        if (!list.length) return [{text: str, highlightColor: null}];

        const matches = [];
        const lowerStr = str.toLowerCase();
        for (const kw of list) {
            if (!kw || !kw.word) continue;
            const color = kw.color || defaultHighlightColor;
            if (Number.isInteger(kw.start_char) && Number.isInteger(kw.end_char) && kw.start_char >= 0 && kw.end_char <= str.length && kw.end_char > kw.start_char) {
                matches.push({start: kw.start_char, end: kw.end_char, color});
            } else {
                const idx = lowerStr.indexOf(String(kw.word).toLowerCase());
                if (idx >= 0) matches.push({start: idx, end: idx + String(kw.word).length, color});
            }
        }
        if (!matches.length) return [{text: str, highlightColor: null}];
        matches.sort((a, b) => a.start - b.start || (b.end - a.end));

        const segments = [];
        let cursor = 0;
        for (const m of matches) {
            if (m.start < cursor) continue;
            if (m.start > cursor) {
                segments.push({text: str.slice(cursor, m.start), highlightColor: null});
            }
            segments.push({text: str.slice(m.start, m.end), highlightColor: m.color});
            cursor = m.end;
        }
        if (cursor < str.length) {
            segments.push({text: str.slice(cursor), highlightColor: null});
        }
        return segments;
    }

    /** Render XSS-safe live subtitle DOM node for a given SubtitleStylePreset and cue text. */
    function renderSafeSubtitleNode(text, style, keywords = []) {
        const u = getUtils();
        const {el} = u;
        const formatted = u.applyCaseMode(String(text || ''), style?.case_mode || 'original');
        const segments = buildSubtitleSegments(formatted, keywords, style?.highlight_color || '#ffd54a');

        const outlineW = Math.max(0, Number(style?.outline ?? 3));
        const shadowW = Math.max(0, Number(style?.shadow ?? 1));
        const outlineColor = style?.outline_color || '#000000';
        const shadowColor = style?.shadow_color || '#000000';
        const isBox = style?.border_style === 'box';

        const shadows = [];
        if (outlineW > 0) {
            const r = Math.min(4, Math.max(1, Math.round(outlineW * 0.6)));
            shadows.push(
                `${-r}px ${-r}px 0 ${outlineColor}`, `${r}px ${-r}px 0 ${outlineColor}`,
                `${-r}px ${r}px 0 ${outlineColor}`, `${r}px ${r}px 0 ${outlineColor}`,
                `0 ${-r}px 0 ${outlineColor}`, `0 ${r}px 0 ${outlineColor}`,
                `${-r}px 0 0 ${outlineColor}`, `${r}px 0 0 ${outlineColor}`
            );
        }
        if (shadowW > 0) {
            shadows.push(`0 ${Math.round(shadowW * 1.5)}px ${Math.round(shadowW * 2.5)}px ${shadowColor}`);
        }

        const box = el('div', {
            className: `v4-live-sub-box v4-anim-${style?.pop_in_animation || 'none'}`,
            style: {
                fontFamily: `"${style?.font || 'Anton'}", "Be Vietnam Pro", sans-serif`,
                fontSize: `${Math.max(13, Math.min(34, Math.round((Number(style?.size || 48) / 48) * 20)))}px`,
                color: style?.primary_color || '#ffffff',
                backgroundColor: isBox ? (style?.back_color || '#111318') : 'transparent',
                textShadow: shadows.join(', ') || 'none',
            },
        });

        for (const seg of segments) {
            const span = el('span', {
                className: seg.highlightColor ? 'v4-live-sub-kw' : 'v4-live-sub-text',
                text: seg.text,
            });
            if (seg.highlightColor) {
                span.style.color = seg.highlightColor;
            }
            box.appendChild(span);
        }
        return box;
    }

    class ZoneOverlay {
        constructor(container, options = {}) {
            this.container = container;
            this.onZonesChange = options.onZonesChange || null;
            this.onSelectZone = options.onSelectZone || null;

            this.ocrZones = [];
            this.blurZones = [];
            this.stylePreset = null;
            this.activeCue = null;
            this.tool = 'select'; // 'select' | 'ocr' | 'blur_dynamic' | 'blur_static'
            this.safeZoneMode = 'off'; // 'off' | '16:9' | '9:16'
            this.selectedZone = null; // { kind: 'ocr' | 'blur', id: string }

            this._drag = null;
            this._draftEl = null;

            this._buildDom();
            this._bindEvents();
        }

        _buildDom() {
            const {el} = getUtils();
            this.rootEl = el('div', {className: 'v4-zone-overlay', dataset: {tool: this.tool}});
            this.safeZoneLayer = el('div', {className: 'v4-safe-zone-layer', hidden: true});
            this.subtitleLayer = el('div', {className: 'v4-live-subtitle-layer'});
            this.boxesLayer = el('div', {className: 'v4-zones-boxes-layer'});

            this.rootEl.appendChild(this.safeZoneLayer);
            this.rootEl.appendChild(this.subtitleLayer);
            this.rootEl.appendChild(this.boxesLayer);

            if (this.container) {
                this.container.appendChild(this.rootEl);
            }
        }

        _bindEvents() {
            this._onPointerDown = e => {
                if (e.button !== 0) return;
                const handleBtn = e.target.closest?.('[data-zone-handle]');
                const boxEl = e.target.closest?.('[data-zone-id]');
                const rect = this.rootEl.getBoundingClientRect();
                if (!rect.width || !rect.height) return;

                if (this.tool !== 'select' && !handleBtn) {
                    e.preventDefault();
                    const startX = (e.clientX - rect.left) / rect.width;
                    const startY = (e.clientY - rect.top) / rect.height;
                    this._drag = {mode: 'draw', tool: this.tool, rect, startX, startY, curX: startX, curY: startY};
                    this._draftEl = getUtils().el('div', {className: `v4-zone-box v4-zone-draft ${ZONE_TYPES[this.tool]?.cls || ''}`});
                    this.boxesLayer.appendChild(this._draftEl);
                    this.rootEl.setPointerCapture?.(e.pointerId);
                    return;
                }

                if (boxEl) {
                    const kind = boxEl.dataset.zoneKind;
                    const id = boxEl.dataset.zoneId;
                    const zone = this._findZone(kind, id);
                    if (!zone) return;
                    this.selectedZone = {kind, id};
                    this._renderBoxes();
                    this.onSelectZone?.(zone, kind);

                    if (e.target.closest?.('[data-zone-delete]')) {
                        this.removeZone(kind, id);
                        return;
                    }

                    e.preventDefault();
                    this._drag = {
                        mode: handleBtn ? 'resize' : 'move',
                        handle: handleBtn ? handleBtn.dataset.zoneHandle : null,
                        kind,
                        id,
                        rect,
                        startClientX: e.clientX,
                        startClientY: e.clientY,
                        origBox: {x: zone.x, y: zone.y, w: zone.w, h: zone.h},
                        changed: false,
                    };
                    this.rootEl.setPointerCapture?.(e.pointerId);
                }
            };

            this._onPointerMove = e => {
                if (!this._drag) return;
                const {rect} = this._drag;
                if (this._drag.mode === 'draw') {
                    this._drag.curX = (e.clientX - rect.left) / rect.width;
                    this._drag.curY = (e.clientY - rect.top) / rect.height;
                    const box = normalizeDrawRect(this._drag.startX, this._drag.startY, this._drag.curX, this._drag.curY);
                    if (this._draftEl) {
                        this._draftEl.style.left = `${box.x * 100}%`;
                        this._draftEl.style.top = `${box.y * 100}%`;
                        this._draftEl.style.width = `${box.w * 100}%`;
                        this._draftEl.style.height = `${box.h * 100}%`;
                    }
                    return;
                }

                const dx = (e.clientX - this._drag.startClientX) / rect.width;
                const dy = (e.clientY - this._drag.startClientY) / rect.height;
                const zone = this._findZone(this._drag.kind, this._drag.id);
                if (!zone) return;
                const next = this._drag.mode === 'move'
                    ? moveNormalizedBox(this._drag.origBox, dx, dy)
                    : resizeNormalizedBox(this._drag.origBox, this._drag.handle, dx, dy);
                Object.assign(zone, next);
                this._drag.changed = true;
                this._renderBoxes();
            };

            this._onPointerUp = () => {
                if (!this._drag) return;
                const finished = this._drag;
                this._drag = null;

                if (finished.mode === 'draw') {
                    if (this._draftEl) { this._draftEl.remove(); this._draftEl = null; }
                    const dist = Math.hypot(finished.curX - finished.startX, finished.curY - finished.startY);
                    if (dist >= 0.025) {
                        const box = normalizeDrawRect(finished.startX, finished.startY, finished.curX, finished.curY);
                        this._createZoneFromTool(finished.tool, box);
                    }
                    return;
                }

                if (finished.changed) {
                    this._emitChange();
                }
            };

            this.rootEl.addEventListener('pointerdown', this._onPointerDown);
            this.rootEl.addEventListener('pointermove', this._onPointerMove);
            this.rootEl.addEventListener('pointerup', this._onPointerUp);
            this.rootEl.addEventListener('pointercancel', this._onPointerUp);
        }

        _findZone(kind, id) {
            const list = kind === 'ocr' ? this.ocrZones : this.blurZones;
            return list.find(z => z.id === id) || null;
        }

        _createZoneFromTool(tool, box) {
            const u = getUtils();
            const c = getContracts();
            if (tool === 'ocr') {
                const id = u.generateId('ocr');
                const label = `Vùng OCR ${this.ocrZones.length + 1}`;
                const zone = c ? c.createDefaultOcrZone({id, label, ...box, priority: this.ocrZones.length + 1}) : {id, label, lang: 'ch', enabled: true, priority: this.ocrZones.length + 1, ...box};
                this.ocrZones.push(zone);
                this.selectedZone = {kind: 'ocr', id};
                this.onSelectZone?.(zone, 'ocr');
            } else {
                const mode = tool === 'blur_dynamic' ? 'dynamic' : 'static';
                const id = u.generateId('blur');
                const label = mode === 'dynamic' ? `Blur Dynamic ${this.blurZones.length + 1}` : `Blur Static ${this.blurZones.length + 1}`;
                const zone = c
                    ? c.createDefaultBlurZone({id, label, mode, mask_type: mode === 'dynamic' ? 'gaussian' : 'boxblur', ...box})
                    : {id, label, mode, mask_type: 'gaussian', feather_px: 12, padding_px: 8, hysteresis_ms: 250, fade_ms: 120, blur_sigma: 12, enabled: true, solid_color: '#111318', solid_opacity: 0.75, ...box};
                this.blurZones.push(zone);
                this.selectedZone = {kind: 'blur', id};
                this.onSelectZone?.(zone, 'blur');
            }
            this.setTool('select');
            this._renderBoxes();
            this._emitChange();
        }

        removeZone(kind, id) {
            if (kind === 'ocr') {
                this.ocrZones = this.ocrZones.filter(z => z.id !== id);
            } else {
                this.blurZones = this.blurZones.filter(z => z.id !== id);
            }
            if (this.selectedZone?.id === id) {
                this.selectedZone = null;
                this.onSelectZone?.(null, null);
            }
            this._renderBoxes();
            this._emitChange();
        }

        setTool(tool) {
            this.tool = tool || 'select';
            this.rootEl.dataset.tool = this.tool;
        }

        setSafeZoneMode(mode) {
            this.safeZoneMode = ['off', '16:9', '9:16'].includes(mode) ? mode : 'off';
            this._renderSafeZone();
        }

        setData({ocrZones, blurZones, stylePreset, activeCue} = {}) {
            const u = getUtils();
            if (Array.isArray(ocrZones)) this.ocrZones = u.deepClone(ocrZones);
            if (Array.isArray(blurZones)) this.blurZones = u.deepClone(blurZones);
            if (stylePreset !== undefined) this.stylePreset = stylePreset ? u.deepClone(stylePreset) : null;
            if (activeCue !== undefined) this.activeCue = activeCue ? u.deepClone(activeCue) : null;
            this._renderSafeZone();
            this._renderSubtitle();
            this._renderBoxes();
        }

        setActiveCue(cue) {
            this.activeCue = cue ? getUtils().deepClone(cue) : null;
            this._renderSubtitle();
        }

        setStylePreset(style) {
            this.stylePreset = style ? getUtils().deepClone(style) : null;
            this._renderSafeZone();
            this._renderSubtitle();
        }

        _emitChange() {
            const u = getUtils();
            this.onZonesChange?.({
                ocr_zones: u.deepClone(this.ocrZones),
                blur_zones: u.deepClone(this.blurZones),
            });
        }

        _renderSafeZone() {
            const u = getUtils();
            const {el} = u;
            u.clearNode(this.safeZoneLayer);
            if (this.safeZoneMode === 'off') {
                this.safeZoneLayer.hidden = true;
                return;
            }
            this.safeZoneLayer.hidden = false;
            const sz = this.stylePreset?.safe_zone || {top_pct: 0.08, bottom_pct: 0.14, left_pct: 0.05, right_pct: 0.05};
            const isVertical = this.safeZoneMode === '9:16';

            const frame = el('div', {
                className: `v4-safe-zone-guide ${isVertical ? 'is-vertical' : 'is-landscape'}`,
                style: {
                    top: `${(isVertical ? Math.max(0.12, sz.top_pct) : sz.top_pct) * 100}%`,
                    bottom: `${(isVertical ? Math.max(0.22, sz.bottom_pct) : sz.bottom_pct) * 100}%`,
                    left: `${(isVertical ? 0.34 : sz.left_pct) * 100}%`,
                    right: `${(isVertical ? 0.34 : sz.right_pct) * 100}%`,
                },
            }, [
                el('span', {className: 'v4-safe-zone-tag', text: isVertical ? 'Safe Zone 9:16 (TikTok / Shorts)' : 'Safe Zone 16:9 (YouTube / TV)'}),
            ]);
            this.safeZoneLayer.appendChild(frame);
        }

        _renderSubtitle() {
            const u = getUtils();
            u.clearNode(this.subtitleLayer);
            const text = this.activeCue?.translated_text || this.activeCue?.raw_text || '';
            if (!text || !this.stylePreset) return;

            const align = Number(this.stylePreset.alignment || 2);
            const vPos = align >= 7 ? 'top' : align >= 4 ? 'middle' : 'bottom';
            this.subtitleLayer.dataset.vpos = vPos;
            const node = renderSafeSubtitleNode(text, this.stylePreset, this.activeCue?.keywords || []);
            this.subtitleLayer.appendChild(node);
        }

        _renderBoxes() {
            const u = getUtils();
            const {el} = u;
            u.clearNode(this.boxesLayer);

            const makeBox = (zone, kind) => {
                const typeKey = kind === 'ocr' ? 'ocr' : (zone.mode === 'dynamic' ? 'blur_dynamic' : 'blur_static');
                const meta = ZONE_TYPES[typeKey];
                const isSelected = this.selectedZone?.kind === kind && this.selectedZone?.id === zone.id;
                const boxEl = el('div', {
                    className: `v4-zone-box ${meta.cls}${isSelected ? ' is-selected' : ''}${zone.enabled ? '' : ' is-disabled'}`,
                    dataset: {zoneId: zone.id, zoneKind: kind},
                    style: {
                        left: `${zone.x * 100}%`,
                        top: `${zone.y * 100}%`,
                        width: `${zone.w * 100}%`,
                        height: `${zone.h * 100}%`,
                    },
                }, [
                    el('div', {className: 'v4-zone-tag'}, [
                        el('span', {text: `${meta.label}: ${zone.label || zone.id}`}),
                        el('button', {
                            type: 'button', className: 'v4-zone-del-btn', text: '×',
                            dataset: {zoneDelete: '1'}, attrs: {'aria-label': `Xóa vùng ${zone.label || zone.id}`},
                        }),
                    ]),
                    ...['nw', 'ne', 'sw', 'se'].map(dir => el('button', {
                        type: 'button', className: `v4-zone-handle ${dir}`,
                        dataset: {zoneHandle: dir}, tabIndex: -1,
                        attrs: {'aria-label': `Đổi cỡ góc ${dir}`},
                    })),
                ]);
                return boxEl;
            };

            for (const z of this.ocrZones) this.boxesLayer.appendChild(makeBox(z, 'ocr'));
            for (const z of this.blurZones) this.boxesLayer.appendChild(makeBox(z, 'blur'));
        }

        destroy() {
            if (this.rootEl) {
                this.rootEl.removeEventListener('pointerdown', this._onPointerDown);
                this.rootEl.removeEventListener('pointermove', this._onPointerMove);
                this.rootEl.removeEventListener('pointerup', this._onPointerUp);
                this.rootEl.removeEventListener('pointercancel', this._onPointerUp);
                this.rootEl.remove();
            }
        }
    }

    modules.zoneOverlay = Object.freeze({
        MIN_BOX_SIZE,
        ZONE_TYPES,
        clampNormalizedBox,
        moveNormalizedBox,
        resizeNormalizedBox,
        normalizeDrawRect,
        buildSubtitleSegments,
        renderSafeSubtitleNode,
        ZoneOverlay,
    });
})();
