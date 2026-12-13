/* VietSub Studio v4.0 — Shared UI Utilities, Safe DOM Builders, Filename Sanitizer & Presets.
 * Pure vanilla JS (IIFE), zero build step, strict CSP ('self'), zero innerHTML with untrusted data.
 */
(() => {
    'use strict';

    const root = typeof window !== 'undefined' ? window : globalThis;
    const modules = root.VietSubV4UIModules || (root.VietSubV4UIModules = {});

    const WINDOWS_FORBIDDEN_RE = /[<>:"/\\|?*\x00-\x1f]/g;
    const WINDOWS_RESERVED_SET = new Set([
        'CON', 'PRN', 'AUX', 'NUL',
        'COM1', 'COM2', 'COM3', 'COM4', 'COM5', 'COM6', 'COM7', 'COM8', 'COM9',
        'LPT1', 'LPT2', 'LPT3', 'LPT4', 'LPT5', 'LPT6', 'LPT7', 'LPT8', 'LPT9',
    ]);
    const ALLOWED_VIDEO_EXTS = Object.freeze(['.mp4', '.mkv', '.mov']);
    const TEMPLATE_TOKENS = Object.freeze(['{series}', '{ep}', '{title}', '{date}', '{preset}']);

    const SPEAKER_PALETTE = Object.freeze([
        {stroke: '#4c8bf5', fill: 'rgba(76, 139, 245, 0.22)', badge: '#6ea3ff'},
        {stroke: '#34c785', fill: 'rgba(52, 199, 133, 0.20)', badge: '#54db9d'},
        {stroke: '#c084fc', fill: 'rgba(192, 132, 252, 0.22)', badge: '#d8b4fe'},
        {stroke: '#f59e0b', fill: 'rgba(245, 158, 11, 0.22)', badge: '#fbbf24'},
        {stroke: '#38bdf8', fill: 'rgba(56, 189, 248, 0.22)', badge: '#7dd3fc'},
        {stroke: '#fb7185', fill: 'rgba(251, 113, 133, 0.22)', badge: '#fda4af'},
        {stroke: '#a3e635', fill: 'rgba(163, 230, 53, 0.20)', badge: '#bef264'},
        {stroke: '#f472b6', fill: 'rgba(244, 114, 182, 0.22)', badge: '#f9a8d4'},
    ]);

    function getContracts() {
        return root.VietSubV4Contracts || globalThis.VietSubV4Contracts || null;
    }

    function clamp(value, min, max) {
        const num = Number(value);
        if (!Number.isFinite(num)) return min;
        return Math.min(max, Math.max(min, num));
    }

    function deepClone(value) {
        if (value === null || typeof value !== 'object') return value;
        if (typeof structuredClone === 'function') {
            try { return structuredClone(value); } catch (_) { /* fallback below */ }
        }
        return JSON.parse(JSON.stringify(value));
    }

    function generateId(prefix = 'id') {
        const cleanPrefix = String(prefix || 'id').replace(/[^A-Za-z0-9_-]/g, '') || 'id';
        const rand = Math.random().toString(36).slice(2, 8);
        const ts = Date.now().toString(36).slice(-4);
        return `${cleanPrefix}_${ts}${rand}`;
    }

    function slugifyId(text, fallback = 'item') {
        const base = String(text || '')
            .normalize('NFD')
            .replace(/[\u0300-\u036f]/g, '')
            .replace(/[đĐ]/g, 'd')
            .toLowerCase()
            .replace(/[^a-z0-9]+/g, '_')
            .replace(/^_+|_+$/g, '')
            .slice(0, 64);
        return base || fallback;
    }

    /** Safe DOM element builder — never uses innerHTML or string event handlers. */
    function el(tag, props = null, children = null) {
        const node = document.createElement(tag);
        if (props && typeof props === 'object') {
            for (const [key, val] of Object.entries(props)) {
                if (val === undefined || val === null) continue;
                if (key === 'className') {
                    node.className = String(val);
                } else if (key === 'text') {
                    node.textContent = String(val);
                } else if (key === 'dataset' && typeof val === 'object') {
                    for (const [dKey, dVal] of Object.entries(val)) {
                        if (dVal !== undefined && dVal !== null) node.dataset[dKey] = String(dVal);
                    }
                } else if (key === 'attrs' && typeof val === 'object') {
                    for (const [aKey, aVal] of Object.entries(val)) {
                        if (aVal === undefined || aVal === null || aVal === false) continue;
                        if (/^on/i.test(aKey)) continue; // Block inline handlers for strict CSP
                        node.setAttribute(aKey, aVal === true ? '' : String(aVal));
                    }
                } else if (key === 'on' && typeof val === 'object') {
                    for (const [evName, handler] of Object.entries(val)) {
                        if (typeof handler === 'function') node.addEventListener(evName, handler);
                    }
                } else if (key === 'style' && typeof val === 'object') {
                    for (const [sKey, sVal] of Object.entries(val)) {
                        if (sVal !== undefined && sVal !== null) node.style[sKey] = String(sVal);
                    }
                } else if (key === 'disabled' || key === 'checked' || key === 'hidden' || key === 'selected' || key === 'readOnly' || key === 'multiple') {
                    node[key] = Boolean(val);
                } else if (key === 'value' || key === 'type' || key === 'name' || key === 'id' || key === 'title' || key === 'placeholder' || key === 'role' || key === 'tabIndex' || key === 'min' || key === 'max' || key === 'step' || key === 'rows' || key === 'accept' || key === 'for' || key === 'htmlFor') {
                    if (key === 'for' || key === 'htmlFor') node.htmlFor = String(val);
                    else node[key] = val;
                } else if (!/^on/i.test(key) && key !== 'innerHTML' && key !== 'outerHTML') {
                    node.setAttribute(key, String(val));
                }
            }
        }
        if (children !== null && children !== undefined) {
            const list = Array.isArray(children) ? children : [children];
            for (const child of list) {
                if (child === null || child === undefined || child === false) continue;
                if (typeof child === 'string' || typeof child === 'number') {
                    node.appendChild(document.createTextNode(String(child)));
                } else if (typeof child === 'object' && typeof child.nodeType === 'number') {
                    node.appendChild(child);
                }
            }
        }
        return node;
    }

    function clearNode(node) {
        if (!node) return;
        if (typeof node.replaceChildren === 'function') {
            node.replaceChildren();
        } else {
            while (node.firstChild) node.removeChild(node.firstChild);
        }
    }

    function msToTimecode(ms, {compact = false} = {}) {
        const safe = Math.max(0, Math.round(Number(ms) || 0));
        const hours = Math.floor(safe / 3600000);
        const mins = Math.floor((safe % 3600000) / 60000);
        const secs = Math.floor((safe % 60000) / 1000);
        const millis = safe % 1000;
        const pad2 = n => String(n).padStart(2, '0');
        const pad3 = n => String(n).padStart(3, '0');
        if (compact) {
            const tenths = Math.floor(millis / 100);
            if (hours > 0) return `${pad2(hours)}:${pad2(mins)}:${pad2(secs)}.${tenths}`;
            return `${pad2(mins)}:${pad2(secs)}.${tenths}`;
        }
        return `${pad2(hours)}:${pad2(mins)}:${pad2(secs)}.${pad3(millis)}`;
    }

    function parseTimecode(str) {
        const text = String(str || '').trim();
        if (!text) return null;
        const match = /^(?:(\d+):)?(\d{1,2}):(\d{1,2})(?:[.,](\d{1,3}))?$/.exec(text);
        if (!match) return null;
        const h = Number(match[1] || 0);
        const m = Number(match[2] || 0);
        const s = Number(match[3] || 0);
        const msStr = (match[4] || '0').padEnd(3, '0').slice(0, 3);
        const ms = Number(msStr);
        if (m >= 60 || s >= 60) return null;
        return ((h * 3600) + (m * 60) + s) * 1000 + ms;
    }

    function sanitizeWindowsSegment(text, limit = 80) {
        let cleaned = String(text ?? '').replace(WINDOWS_FORBIDDEN_RE, '_');
        cleaned = cleaned.replace(/^[\s.]+|[\s.]+$/g, '');
        cleaned = cleaned.replace(/\s+/g, ' ');
        if (cleaned.length > limit) {
            cleaned = cleaned.slice(0, limit).replace(/[\s.]+$/g, '');
        }
        return cleaned || 'untitled';
    }

    function isWindowsReservedName(stem) {
        const base = String(stem || '').split('.')[0].trim().toUpperCase();
        return WINDOWS_RESERVED_SET.has(base);
    }

    /**
     * Format & sanitize output video filename safely for Windows.
     * Supports `{series}`, `{ep}`, `{title}`, `{date}`, `{preset}`.
     */
    function formatOutputFilename(template, vars = {}) {
        const warnings = [];
        let rawTemplate = String(template || '{series}_Tap{ep}_{title}.mp4').trim();
        if (!rawTemplate) rawTemplate = '{series}_Tap{ep}_{title}.mp4';

        // Extract allowed suffix or append .mp4
        let suffix = '.mp4';
        const lower = rawTemplate.toLowerCase();
        const matchedExt = ALLOWED_VIDEO_EXTS.find(ext => lower.endsWith(ext));
        let stemTemplate = rawTemplate;
        if (matchedExt) {
            suffix = rawTemplate.slice(-matchedExt.length).toLowerCase();
            stemTemplate = rawTemplate.slice(0, -matchedExt.length);
        } else {
            warnings.push('Đã tự thêm đuôi .mp4 an toàn.');
        }

        const nowDate = vars.date || new Date().toISOString().slice(0, 10);
        const epStr = vars.ep === null || vars.ep === undefined || vars.ep === ''
            ? '01'
            : String(vars.ep).replace(/[^A-Za-z0-9_-]/g, '');

        const rawInputs = [vars.series, vars.title, vars.preset, vars.date, stemTemplate];
        let hadForbidden = rawInputs.some(val => {
            WINDOWS_FORBIDDEN_RE.lastIndex = 0;
            return val !== undefined && val !== null && WINDOWS_FORBIDDEN_RE.test(String(val));
        });
        WINDOWS_FORBIDDEN_RE.lastIndex = 0;

        const replacements = {
            series: sanitizeWindowsSegment(vars.series || 'Series', 60),
            ep: epStr || '01',
            title: sanitizeWindowsSegment(vars.title || 'Episode', 80),
            date: sanitizeWindowsSegment(nowDate, 20),
            preset: sanitizeWindowsSegment(vars.preset || 'default', 40),
        };

        const rawExpanded = stemTemplate.replace(/\{([a-zA-Z0-9_]+)\}/g, (match, key) => {
            if (Object.prototype.hasOwnProperty.call(replacements, key)) {
                return replacements[key];
            }
            warnings.push(`Biến chưa hỗ trợ: ${match}`);
            return '_';
        });

        if (!hadForbidden) {
            WINDOWS_FORBIDDEN_RE.lastIndex = 0;
            hadForbidden = WINDOWS_FORBIDDEN_RE.test(rawExpanded);
            WINDOWS_FORBIDDEN_RE.lastIndex = 0;
        }
        if (hadForbidden) {
            warnings.push('Đã thay ký tự cấm trên Windows bằng dấu gạch dưới (_).');
        }

        let stem = sanitizeWindowsSegment(rawExpanded, 150);
        if (isWindowsReservedName(stem)) {
            stem = `_${stem}`;
            warnings.push('Tên trùng thiết bị hệ thống Windows — đã thêm tiền tố "_".');
        }

        const filename = `${stem}${suffix}`;
        return {
            filename,
            stem,
            suffix,
            sanitized: hadForbidden || warnings.length > 0,
            warnings,
        };
    }

    function getSpeakerColor(speakerId) {
        const key = String(speakerId || 'DEFAULT');
        let hash = 0;
        for (let i = 0; i < key.length; i++) {
            hash = ((hash << 5) - hash + key.charCodeAt(i)) | 0;
        }
        const idx = Math.abs(hash) % SPEAKER_PALETTE.length;
        return SPEAKER_PALETTE[idx];
    }

    function applyCaseMode(text, caseMode) {
        const str = String(text || '');
        if (caseMode === 'upper') return str.toLocaleUpperCase('vi-VN');
        if (caseMode === 'lower') return str.toLocaleLowerCase('vi-VN');
        if (caseMode === 'sentence') {
            return str.replace(/(^|[.!?]\s+)(\S)/g, (_, prefix, ch) => prefix + ch.toLocaleUpperCase('vi-VN'));
        }
        if (caseMode === 'title') {
            return str.replace(/(^|\s)(\S)/g, (_, space, ch) => space + ch.toLocaleUpperCase('vi-VN'));
        }
        return str;
    }

    /** 5 Built-in Style Presets strictly conforming to StylePresetFileV4 contract. */
    function getBuiltinStylePresets() {
        const c = getContracts();
        const mk = (id, name, desc, tags, styleOverrides, sampleText) => {
            if (c && typeof c.createDefaultStylePresetFileV4 === 'function') {
                return c.createDefaultStylePresetFileV4(id, name, {
                    description: desc,
                    author: 'VietSub Studio v4',
                    tags,
                    preview_sample_text: sampleText || 'Ba mươi năm Hà Đông, ba mươi năm Hà Tây!',
                    style: c.createDefaultSubtitleStylePreset({preset_id: id, name, ...styleOverrides}),
                });
            }
            return {
                format: 'vietsub-style-preset',
                version: '4.0',
                preset_id: id,
                name,
                description: desc,
                author: 'VietSub Studio v4',
                tags,
                preview_sample_text: sampleText || 'Ba mươi năm Hà Đông, ba mươi năm Hà Tây!',
                style: {
                    preset_id: id, name, font: 'Anton', size: 52,
                    primary_color: '#ffffff', secondary_color: '#ffd54a', outline_color: '#111111',
                    shadow_color: '#000000', back_color: '#000000', outline: 3.5, shadow: 1.5,
                    border_style: 'outline', alignment: 2, margin_l: 48, margin_r: 48, margin_v: 68,
                    highlight_color: '#ffd54a', pop_in_animation: 'word_pop',
                    safe_zone: {top_pct: 0.08, bottom_pct: 0.14, left_pct: 0.05, right_pct: 0.05},
                    case_mode: 'original', max_chars_per_line: 42, max_lines: 2,
                    ...styleOverrides,
                },
                blur_zone_template: [],
                exported_at: '',
            };
        };

        return [
            mk('preset_donghua_gold', 'Donghua Vàng Kim', 'Phụ đề tiên hiệp viền đậm, nhấn từ khóa vàng kim rực rỡ.', ['donghua', 'tien-hiep', 'word-pop'], {
                font: 'Anton', size: 52, primary_color: '#ffffff', secondary_color: '#ffd54a',
                outline_color: '#111111', shadow_color: '#000000', back_color: '#000000',
                outline: 3.5, shadow: 1.5, border_style: 'outline', alignment: 2,
                highlight_color: '#ffd54a', pop_in_animation: 'word_pop', case_mode: 'original',
            }, 'Ba mươi năm Hà Đông, ba mươi năm Hà Tây!'),
            mk('preset_anime_neon', 'Anime Sắc Nét', 'Phong cách Anime sạch, karaoke highlight xanh cyan nổi bật.', ['anime', 'karaoke', 'clean'], {
                font: 'Be Vietnam Pro', size: 46, primary_color: '#f5f8ff', secondary_color: '#38bdf8',
                outline_color: '#0b1220', shadow_color: '#020617', back_color: '#0b1220',
                outline: 3.0, shadow: 1.0, border_style: 'outline', alignment: 2,
                highlight_color: '#38bdf8', pop_in_animation: 'karaoke_highlight', case_mode: 'original',
            }, 'Đừng bao giờ từ bỏ giấc mơ của chính mình!'),
            mk('preset_review_box', 'Review Phim Hộp Nền', 'Hộp nền mờ dễ đọc cho video review phim, tóm tắt truyện.', ['review', 'box', 'readable'], {
                font: 'Be Vietnam Pro', size: 44, primary_color: '#ffffff', secondary_color: '#fbbf24',
                outline_color: '#000000', shadow_color: '#000000', back_color: '#111318',
                outline: 1.5, shadow: 0.5, border_style: 'box', alignment: 2,
                highlight_color: '#fbbf24', pop_in_animation: 'fade', case_mode: 'sentence',
            }, 'Cú lật kèo cuối phim khiến khán giả không thể ngờ tới.'),
            mk('preset_shorts_impact', 'Shorts / TikTok 9:16', 'Chữ to, viết hoa, nảy chữ, căn lề vùng an toàn dọc 9:16.', ['shorts', 'tiktok', '9:16'], {
                font: 'Anton', size: 58, primary_color: '#ffffff', secondary_color: '#ff5e5e',
                outline_color: '#000000', shadow_color: '#000000', back_color: '#000000',
                outline: 4.5, shadow: 2.0, border_style: 'outline', alignment: 2, margin_v: 180,
                highlight_color: '#ff5e5e', pop_in_animation: 'bounce', case_mode: 'upper',
                safe_zone: {top_pct: 0.14, bottom_pct: 0.24, left_pct: 0.06, right_pct: 0.16},
                max_chars_per_line: 24, max_lines: 2,
            }, 'ĐỪNG KHINH THIẾU NIÊN NGHÈO!'),
            mk('preset_cinema_clean', 'Điện Ảnh Tinh Gọn', 'Phụ đề điện ảnh tối giản, bóng dịu, không gây rối khung hình.', ['cinema', 'minimal', 'drama'], {
                font: 'Be Vietnam Pro', size: 40, primary_color: '#f2f4f8', secondary_color: '#e2e8f0',
                outline_color: '#121418', shadow_color: '#000000', back_color: '#000000',
                outline: 2.0, shadow: 2.0, border_style: 'outline', alignment: 2,
                highlight_color: '#ffd54a', pop_in_animation: 'none', case_mode: 'original',
                max_chars_per_line: 46, max_lines: 2,
            }, 'Có những lời hứa, cả đời này cũng không thể quên.'),
        ];
    }

    /** Parse CSV glossary text (`source,target,category,note`) safely. */
    function parseCsvGlossary(csvText) {
        const text = String(csvText || '').replace(/^\uFEFF/, '');
        const rows = [];
        let row = [];
        let field = '';
        let inQuotes = false;

        for (let i = 0; i < text.length; i++) {
            const ch = text[i];
            if (inQuotes) {
                if (ch === '"') {
                    if (text[i + 1] === '"') {
                        field += '"';
                        i++;
                    } else {
                        inQuotes = false;
                    }
                } else {
                    field += ch;
                }
            } else if (ch === '"') {
                inQuotes = true;
            } else if (ch === ',') {
                row.push(field);
                field = '';
            } else if (ch === '\r' || ch === '\n') {
                if (ch === '\r' && text[i + 1] === '\n') i++;
                row.push(field);
                if (row.some(cell => cell.trim() !== '')) rows.push(row);
                row = [];
                field = '';
            } else {
                field += ch;
            }
        }
        row.push(field);
        if (row.some(cell => cell.trim() !== '')) rows.push(row);

        const terms = [];
        const seen = new Set();
        for (let r = 0; r < rows.length; r++) {
            const cols = rows[r].map(s => String(s || '').trim());
            if (r === 0 && cols[0].toLowerCase() === 'source' && (cols[1] || '').toLowerCase() === 'target') {
                continue; // skip header
            }
            const source = cols[0] || '';
            const target = cols[1] || '';
            if (!source || !target) continue;
            const key = source.toLowerCase();
            if (seen.has(key)) continue;
            seen.add(key);
            const rawCategory = (cols[2] || 'term').replace(/[^A-Za-z0-9_.:-]/g, '_') || 'term';
            terms.push({
                source: source.slice(0, 120),
                target: target.slice(0, 120),
                category: rawCategory.slice(0, 40),
                note: (cols[3] || '').slice(0, 240),
            });
        }
        return terms;
    }

    function serializeCsvGlossary(terms) {
        const escapeCell = value => {
            const s = String(value ?? '');
            if (/[",\r\n]/.test(s)) return `"${s.replace(/"/g, '""')}"`;
            return s;
        };
        const lines = ['source,target,category,note'];
        for (const item of Array.isArray(terms) ? terms : []) {
            lines.push([
                escapeCell(item.source || ''),
                escapeCell(item.target || ''),
                escapeCell(item.category || 'term'),
                escapeCell(item.note || ''),
            ].join(','));
        }
        return lines.join('\r\n');
    }

    /**
     * Synthesize a short lightweight PCM WAV Blob locally for instant (<50ms)
     * proxy preview fallback when mock/offline server has no live TTS WAV endpoint.
     */
    function createProxySpeechWavBlob(text, {pitch = 0, rate = 1.0, volumeDb = 0, mode = 'tts'} = {}) {
        const sampleRate = 22050;
        const cleanText = String(text || 'Xin chào').trim();
        const words = cleanText.split(/\s+/).filter(Boolean);
        const safeRate = clamp(rate || 1.0, 0.5, 2.0);
        const durationSec = clamp((Math.max(2, words.length) * 0.24) / safeRate, 0.45, 2.6);
        const numSamples = Math.floor(sampleRate * durationSec);
        const buffer = new ArrayBuffer(44 + numSamples * 2);
        const view = new DataView(buffer);

        const writeStr = (offset, str) => {
            for (let i = 0; i < str.length; i++) view.setUint8(offset + i, str.charCodeAt(i));
        };
        writeStr(0, 'RIFF');
        view.setUint32(4, 36 + numSamples * 2, true);
        writeStr(8, 'WAVE');
        writeStr(12, 'fmt ');
        view.setUint32(16, 16, true);
        view.setUint16(20, 1, true); // PCM
        view.setUint16(22, 1, true); // Mono
        view.setUint32(24, sampleRate, true);
        view.setUint32(28, sampleRate * 2, true);
        view.setUint16(32, 2, true);
        view.setUint16(34, 16, true);
        writeStr(36, 'data');
        view.setUint32(40, numSamples * 2, true);

        const baseFreq = (mode === 'source' ? 185 : 235) * Math.pow(2, clamp(pitch, -12, 12) / 12);
        const gain = clamp(Math.pow(10, clamp(volumeDb, -24, 12) / 20) * 0.22, 0.04, 0.45);
        const syllableCount = Math.max(2, Math.min(12, words.length));

        let phase = 0;
        for (let i = 0; i < numSamples; i++) {
            const t = i / sampleRate;
            const progress = t / durationSec;
            const sylPos = (progress * syllableCount) % 1;
            const sylIdx = Math.floor(progress * syllableCount);
            const charCode = cleanText.charCodeAt(sylIdx % Math.max(1, cleanText.length)) || 65;
            const inflection = 0.88 + ((charCode % 7) * 0.04);
            const env = Math.sin(Math.PI * clamp(sylPos, 0, 1)) * (1 - 0.15 * progress);
            const freq = baseFreq * inflection * (1 + 0.03 * Math.sin(2 * Math.PI * 5 * t));
            phase += (2 * Math.PI * freq) / sampleRate;
            const wave = (0.65 * Math.sin(phase) + 0.25 * Math.sin(phase * 2) + 0.1 * Math.sin(phase * 3)) * env * gain;
            const sample = Math.max(-32767, Math.min(32767, Math.round(wave * 32767)));
            view.setInt16(44 + i * 2, sample, true);
        }

        if (typeof Blob !== 'undefined') {
            return new Blob([buffer], {type: 'audio/wav'});
        }
        return new Uint8Array(buffer);
    }

    /** Lightweight EventBus for cross-module UI coordination. */
    function createEventBus() {
        const listeners = new Map();
        return {
            on(eventName, fn) {
                if (typeof fn !== 'function') return () => {};
                if (!listeners.has(eventName)) listeners.set(eventName, new Set());
                listeners.get(eventName).add(fn);
                return () => this.off(eventName, fn);
            },
            off(eventName, fn) {
                const set = listeners.get(eventName);
                if (set) set.delete(fn);
            },
            emit(eventName, payload) {
                const set = listeners.get(eventName);
                if (!set) return;
                for (const fn of [...set]) {
                    try { fn(payload); } catch (_) { /* isolate listener failure */ }
                }
            },
            clear() {
                listeners.clear();
            },
        };
    }

    /** Download a JSON/CSV text file in browser or pywebview native dialog. */
    async function saveTextFile(suggestedName, content, mimeType = 'application/json', nativeMethod = null) {
        const bridge = root.pywebview?.api;
        if (nativeMethod && bridge && typeof bridge[nativeMethod] === 'function') {
            const savedPath = await bridge[nativeMethod](suggestedName, content);
            return {saved: Boolean(savedPath), path: savedPath || ''};
        }
        if (typeof Blob === 'undefined' || typeof URL === 'undefined' || typeof document === 'undefined') {
            return {saved: false, path: ''};
        }
        const blob = new Blob([content], {type: `${mimeType};charset=utf-8`});
        const url = URL.createObjectURL(blob);
        const anchor = document.createElement('a');
        anchor.href = url;
        anchor.download = suggestedName;
        document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        return {saved: true, path: suggestedName};
    }

    /** Pick a local text file via pywebview bridge or hidden `<input type="file">`. */
    function pickLocalFile({accept = '.json', readAsText = true, nativeMethod = null} = {}) {
        const bridge = root.pywebview?.api;
        if (nativeMethod && bridge && typeof bridge[nativeMethod] === 'function') {
            return Promise.resolve(bridge[nativeMethod]()).then(res => {
                if (!res) return null;
                if (typeof res === 'string') return {path: res, name: res.split(/[\\/]/).pop() || res, content: null};
                return res;
            });
        }
        if (typeof document === 'undefined') return Promise.resolve(null);
        return new Promise(resolve => {
            const input = document.createElement('input');
            input.type = 'file';
            input.accept = accept;
            input.hidden = true;
            input.addEventListener('change', () => {
                const file = input.files && input.files[0];
                input.remove();
                if (!file) { resolve(null); return; }
                if (!readAsText) {
                    resolve({path: file.name, name: file.name, file, content: null});
                    return;
                }
                const reader = new FileReader();
                reader.onload = () => resolve({path: file.name, name: file.name, content: String(reader.result || '')});
                reader.onerror = () => resolve(null);
                reader.readAsText(file, 'utf-8');
            }, {once: true});
            document.body.appendChild(input);
            input.click();
        });
    }

    modules.utils = Object.freeze({
        WINDOWS_RESERVED_SET,
        ALLOWED_VIDEO_EXTS,
        TEMPLATE_TOKENS,
        SPEAKER_PALETTE,
        getContracts,
        clamp,
        deepClone,
        generateId,
        slugifyId,
        el,
        clearNode,
        msToTimecode,
        parseTimecode,
        sanitizeWindowsSegment,
        isWindowsReservedName,
        formatOutputFilename,
        getSpeakerColor,
        applyCaseMode,
        getBuiltinStylePresets,
        parseCsvGlossary,
        serializeCsvGlossary,
        createProxySpeechWavBlob,
        createEventBus,
        saveTextFile,
        pickLocalFile,
    });
})();
