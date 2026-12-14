/* VietSub Studio v4.0 — Interactive 60fps Canvas Mini Waveform Timeline.
 * Features: HiDPI (devicePixelRatio) Canvas, 2 toggleable waveforms (Original + VI TTS),
 * Dynamic Blur Active Bar, auto multi-lane cue blocks, speed warnings + 1-click AI Shorten,
 * edge drag resize with 50ms snap + live speed_ratio, instant proxy WAV preview (Play / P),
 * Zoom (Ctrl+Wheel) & Pan (Shift+Wheel / slider), bidirectional playhead sync, double-click quick popover.
 */
(() => {
    'use strict';

    const root = typeof window !== 'undefined' ? window : globalThis;
    const modules = root.VietSubV4UIModules || (root.VietSubV4UIModules = {});

    const SNAP_GRID_MS = 50;
    const MIN_CUE_DURATION_MS = 200;
    const MIN_PX_PER_SEC = 18;
    const MAX_PX_PER_SEC = 360;
    const DEFAULT_PX_PER_SEC = 90;
    const RULER_H = 13;
    const WAVE_H = 19;
    const BLUR_BAR_H = 8;
    const LANE_H = 24;
    const LANE_GAP = 3;
    const TOP_PAD = 2;
    const EDGE_HIT_PX = 8;

    function getUtils() { return modules.utils; }
    function getContracts() { return root.VietSubV4Contracts || globalThis.VietSubV4Contracts; }

    /** Gentle magnetic snapping to 50ms grid (and optional nearby anchor timestamps). */
    function snapMs(rawMs, gridMs = SNAP_GRID_MS, anchors = [], anchorThresholdMs = 35) {
        const safe = Math.max(0, Math.round(Number(rawMs) || 0));
        if (Array.isArray(anchors) && anchors.length > 0 && anchorThresholdMs > 0) {
            let best = null;
            let bestDist = anchorThresholdMs + 1;
            for (const anchor of anchors) {
                if (typeof anchor !== 'number' || !Number.isFinite(anchor)) continue;
                const dist = Math.abs(safe - anchor);
                if (dist <= anchorThresholdMs && dist < bestDist) {
                    best = Math.round(anchor);
                    bestDist = dist;
                }
            }
            if (best !== null) return Math.max(0, best);
        }
        if (!gridMs || gridMs <= 1) return safe;
        return Math.max(0, Math.round(safe / gridMs) * gridMs);
    }

    /** Estimate natural spoken duration (ms) for Vietnamese TTS when duration_ms is absent. */
    function estimateSpeechDurationMs(cue) {
        const explicit = Number(cue?.tts?.duration_ms || 0);
        const speed = Number(cue?.tts?.speed_ratio || 1.0);
        if (explicit > 0) {
            // If cue already has a duration_ms & speed_ratio, recover base (1.0x) natural duration
            return Math.max(250, Math.round(explicit * Math.max(0.5, speed)));
        }
        const text = String(cue?.translated_text || cue?.raw_text || '').trim();
        return Math.max(350, text.length * 66);
    }

    /** Compute live TTS speed_ratio for a cue given candidate start_ms / end_ms. */
    function computeSpeedRatio(cue, startMs = null, endMs = null, baseSpeechMs = null) {
        const s = startMs !== null ? Number(startMs) : Number(cue?.start_ms || 0);
        const e = endMs !== null ? Number(endMs) : Number(cue?.end_ms || 1000);
        const windowMs = Math.max(MIN_CUE_DURATION_MS, e - s);
        const speechMs = baseSpeechMs !== null ? Number(baseSpeechMs) : estimateSpeechDurationMs(cue);
        const raw = speechMs / windowMs;
        const clamped = Math.min(4.0, Math.max(0.25, Math.max(1.0, raw)));
        return Math.round(clamped * 100) / 100;
    }

    /**
     * Auto-assign non-overlapping lanes (`lane_index`) and detect same-speaker overlap conflicts.
     * Returns `{ cues: [...], laneCount, overlapIds: Set<string>, sameSpeakerOverlapIds: Set<string> }`.
     */
    function assignCueLanes(cues) {
        const list = (Array.isArray(cues) ? cues : []).map((cue, idx) => ({
            origIndex: idx,
            cue,
            start: Number(cue.start_ms || 0),
            end: Number(cue.end_ms || 0),
            speaker: cue.speaker_id || 'DEFAULT',
        }));
        const sorted = [...list].sort((a, b) => (a.start - b.start) || (a.end - b.end) || (a.origIndex - b.origIndex));

        const laneEnds = [];
        const laneMap = new Map();
        const overlapIds = new Set();
        const sameSpeakerOverlapIds = new Set();

        for (let i = 0; i < sorted.length; i++) {
            const cur = sorted[i];
            for (let j = i + 1; j < sorted.length; j++) {
                const other = sorted[j];
                if (other.start >= cur.end) break;
                overlapIds.add(cur.cue.id);
                overlapIds.add(other.cue.id);
                if (cur.speaker === other.speaker) {
                    sameSpeakerOverlapIds.add(cur.cue.id);
                    sameSpeakerOverlapIds.add(other.cue.id);
                }
            }
            let assigned = -1;
            const preferred = Number.isInteger(cur.cue?.tts?.lane_index) ? cur.cue.tts.lane_index : 0;
            if (preferred >= 0 && preferred < laneEnds.length && laneEnds[preferred] <= cur.start) {
                assigned = preferred;
            } else {
                for (let l = 0; l < laneEnds.length; l++) {
                    if (laneEnds[l] <= cur.start) {
                        assigned = l;
                        break;
                    }
                }
            }
            if (assigned === -1) {
                assigned = laneEnds.length;
                laneEnds.push(cur.end);
            } else {
                laneEnds[assigned] = cur.end;
            }
            laneMap.set(cur.cue.id, assigned);
        }

        return {
            laneMap,
            laneCount: Math.max(1, laneEnds.length),
            overlapIds,
            sameSpeakerOverlapIds,
        };
    }

    /** Classify visual speed & overlap status for a cue block. */
    function classifyCueStatus(cue, sameSpeakerOverlapIds = new Set()) {
        const ratio = Number(cue?.tts?.speed_ratio || 1.0);
        const sameSpeakerConflict = sameSpeakerOverlapIds.has(cue?.id);
        if (sameSpeakerConflict || ratio > 1.50) {
            return {
                level: 'danger',
                speedRatio: ratio,
                sameSpeakerConflict,
                showAiShorten: true,
                badgeText: sameSpeakerConflict ? `Chồng vai · ${ratio.toFixed(2)}x` : `${ratio.toFixed(2)}x`,
            };
        }
        if (ratio > 1.25) {
            return {
                level: 'warn',
                speedRatio: ratio,
                sameSpeakerConflict: false,
                showAiShorten: false,
                badgeText: `${ratio.toFixed(2)}x`,
            };
        }
        return {
            level: 'ok',
            speedRatio: ratio,
            sameSpeakerConflict: false,
            showAiShorten: false,
            badgeText: ratio > 1.02 ? `${ratio.toFixed(2)}x` : '',
        };
    }

    /** Compute merged active time intervals for Dynamic Blur zones (with hysteresis & fade). */
    function computeBlurActiveIntervals(blurZones, cues) {
        const dynamicZones = (Array.isArray(blurZones) ? blurZones : []).filter(z => z && z.enabled && z.mode === 'dynamic');
        if (!dynamicZones.length || !Array.isArray(cues) || !cues.length) return [];
        const maxHysteresis = Math.max(...dynamicZones.map(z => Number(z.hysteresis_ms || 0)), 0);
        const maxFade = Math.max(...dynamicZones.map(z => Number(z.fade_ms || 0)), 0);

        const activeCues = cues
            .filter(c => (Array.isArray(c.ocr_bboxes) && c.ocr_bboxes.length > 0) || Boolean((c.raw_text || c.translated_text || '').trim()))
            .map(c => ({start: Number(c.start_ms || 0), end: Number(c.end_ms || 0)}))
            .filter(r => r.end > r.start)
            .sort((a, b) => a.start - b.start);

        if (!activeCues.length) return [];
        const merged = [{start_ms: activeCues[0].start, end_ms: activeCues[0].end, fade_ms: maxFade}];
        for (let i = 1; i < activeCues.length; i++) {
            const prev = merged[merged.length - 1];
            const cur = activeCues[i];
            if (cur.start - prev.end_ms <= maxHysteresis) {
                prev.end_ms = Math.max(prev.end_ms, cur.end);
            } else {
                merged.push({start_ms: cur.start, end_ms: cur.end, fade_ms: maxFade});
            }
        }
        return merged;
    }

    /** Apply an edge resize operation cleanly with 50ms snapping and contract bounds. */
    function resizeCueEdge(cues, cueId, edge, rawTargetMs, {gridMs = SNAP_GRID_MS, maxDurationMs = 86400000, baseSpeechMs = null} = {}) {
        const u = getUtils();
        const cloned = u.deepClone(cues || []);
        const idx = cloned.findIndex(item => item.id === cueId);
        if (idx === -1) return {cues: cloned, cue: null, changed: false};

        const target = cloned[idx];
        const anchors = [];
        for (const other of cloned) {
            if (other.id === cueId) continue;
            anchors.push(other.start_ms, other.end_ms);
        }
        const snapped = snapMs(rawTargetMs, gridMs, anchors, Math.min(35, gridMs));
        const prevStart = target.start_ms;
        const prevEnd = target.end_ms;

        if (edge === 'left') {
            const maxStart = Math.max(0, target.end_ms - MIN_CUE_DURATION_MS);
            target.start_ms = Math.round(u.clamp(snapped, 0, maxStart));
        } else if (edge === 'right') {
            const minEnd = target.start_ms + MIN_CUE_DURATION_MS;
            target.end_ms = Math.round(u.clamp(snapped, minEnd, Math.max(minEnd, maxDurationMs)));
        }

        const changed = target.start_ms !== prevStart || target.end_ms !== prevEnd;
        if (changed) {
            const nextRatio = computeSpeedRatio(target, target.start_ms, target.end_ms, baseSpeechMs);
            target.tts = {...target.tts, speed_ratio: nextRatio};
            const lanes = assignCueLanes(cloned);
            for (const item of cloned) {
                item.tts = {...item.tts, lane_index: lanes.laneMap.get(item.id) ?? 0};
            }
        }
        return {cues: cloned, cue: cloned[idx], changed};
    }

    /** Split a cue at playheadMs (falls back to midpoint if playhead is outside cue). */
    function splitCueAtPlayhead(cues, cueId, playheadMs) {
        const u = getUtils();
        const c = getContracts();
        const cloned = u.deepClone(cues || []);
        const idx = cloned.findIndex(item => item.id === cueId);
        if (idx === -1) return {cues: cloned, split: false};
        const orig = cloned[idx];
        const duration = orig.end_ms - orig.start_ms;
        if (duration < MIN_CUE_DURATION_MS * 2) return {cues: cloned, split: false};

        let splitAt = snapMs(playheadMs, SNAP_GRID_MS);
        if (splitAt <= orig.start_ms + MIN_CUE_DURATION_MS || splitAt >= orig.end_ms - MIN_CUE_DURATION_MS) {
            splitAt = snapMs(orig.start_ms + Math.floor(duration / 2), SNAP_GRID_MS);
        }
        const ratio = (splitAt - orig.start_ms) / duration;
        const words = String(orig.translated_text || '').trim().split(/\s+/).filter(Boolean);
        const cutIdx = words.length > 1 ? Math.max(1, Math.min(words.length - 1, Math.round(words.length * ratio))) : words.length;
        const firstText = words.slice(0, cutIdx).join(' ');
        const secondText = words.slice(cutIdx).join(' ') || orig.translated_text;

        const firstCue = {
            ...orig,
            end_ms: splitAt,
            translated_text: firstText,
            formatted_lines: firstText ? [firstText] : [],
            tts: {...orig.tts, speed_ratio: computeSpeedRatio({...orig, translated_text: firstText, tts: {...orig.tts, duration_ms: 0}}, orig.start_ms, splitAt)},
        };
        const newId = u.generateId('cue');
        const secondBase = c ? c.createDefaultCueV4({id: newId, index: orig.index + 1, start_ms: splitAt, end_ms: orig.end_ms}) : {
            id: newId, index: orig.index + 1, start_ms: splitAt, end_ms: orig.end_ms,
            raw_text: '', translated_text: '', formatted_lines: [], keywords: [], ocr_bboxes: [],
            speaker_id: orig.speaker_id, character_name: orig.character_name,
            tts: {audio_path: '', duration_ms: 0, speed_ratio: 1.0, lane_index: orig.tts.lane_index, pitch_shift: 0, status: 'pending', auto_shortened_count: 0},
            qc_flags: [],
        };
        const secondCue = {
            ...secondBase,
            raw_text: orig.raw_text,
            translated_text: secondText,
            formatted_lines: secondText ? [secondText] : [],
            ocr_bboxes: u.deepClone(orig.ocr_bboxes || []),
            speaker_id: orig.speaker_id,
            character_name: orig.character_name,
            tts: {
                ...secondBase.tts,
                lane_index: orig.tts.lane_index,
                speed_ratio: computeSpeedRatio({translated_text: secondText, tts: {duration_ms: 0}}, splitAt, orig.end_ms),
            },
        };

        cloned.splice(idx, 1, firstCue, secondCue);
        cloned.forEach((item, i) => { item.index = i + 1; });
        return {cues: cloned, split: true, firstCue, secondCue};
    }

    /** Merge cue with its next sequential cue. */
    function mergeCueWithNext(cues, cueId) {
        const u = getUtils();
        const cloned = u.deepClone(cues || []);
        const idx = cloned.findIndex(item => item.id === cueId);
        if (idx === -1 || idx >= cloned.length - 1) return {cues: cloned, merged: false};
        const first = cloned[idx];
        const next = cloned[idx + 1];
        const mergedText = [first.translated_text, next.translated_text].map(s => String(s || '').trim()).filter(Boolean).join(' ');
        const mergedRaw = [first.raw_text, next.raw_text].map(s => String(s || '').trim()).filter(Boolean).join(' ');
        first.end_ms = Math.max(first.end_ms, next.end_ms);
        first.raw_text = mergedRaw;
        first.translated_text = mergedText;
        first.formatted_lines = mergedText ? [mergedText] : [];
        first.ocr_bboxes = [...(first.ocr_bboxes || []), ...(next.ocr_bboxes || [])].slice(0, 200);
        first.tts = {
            ...first.tts,
            duration_ms: (first.tts?.duration_ms || 0) + (next.tts?.duration_ms || 0),
            speed_ratio: computeSpeedRatio({...first, translated_text: mergedText, tts: {...first.tts, duration_ms: 0}}, first.start_ms, first.end_ms),
        };
        cloned.splice(idx + 1, 1);
        cloned.forEach((item, i) => { item.index = i + 1; });
        return {cues: cloned, merged: true, cue: first};
    }

    /** Generate smooth deterministic waveform peaks for Original & VI TTS tracks. */
    function generateWavePeaks(durationMs, cues, {buckets = 600, mode = 'original'} = {}) {
        const safeDur = Math.max(1000, Number(durationMs || 10000));
        const count = Math.max(60, Math.min(2400, buckets));
        const peaks = new Float32Array(count);
        const list = Array.isArray(cues) ? cues : [];

        for (let i = 0; i < count; i++) {
            const tMs = (i / count) * safeDur;
            const n1 = Math.abs(Math.sin(i * 0.43) * Math.cos(i * 0.17));
            const n2 = Math.abs(Math.sin(i * 1.13 + 0.8));
            if (mode === 'original') {
                let amp = 0.14 + 0.22 * n1 + 0.12 * n2;
                for (const cue of list) {
                    if (tMs >= cue.start_ms && tMs <= cue.end_ms) {
                        const pos = (tMs - cue.start_ms) / Math.max(1, cue.end_ms - cue.start_ms);
                        const env = Math.sin(Math.PI * pos);
                        amp = Math.min(0.95, amp + 0.48 * env * (0.55 + 0.45 * n2));
                        break;
                    }
                }
                peaks[i] = amp;
            } else {
                let amp = 0.02;
                for (const cue of list) {
                    if (tMs >= cue.start_ms && tMs <= cue.end_ms && (cue.translated_text || '').trim()) {
                        const pos = (tMs - cue.start_ms) / Math.max(1, cue.end_ms - cue.start_ms);
                        const speedBoost = Math.min(1.25, Number(cue.tts?.speed_ratio || 1.0));
                        const syl = Math.abs(Math.sin(pos * Math.PI * 9 * speedBoost));
                        const env = Math.sin(Math.PI * pos);
                        amp = Math.max(amp, Math.min(0.98, 0.18 + 0.72 * env * (0.45 + 0.55 * syl * n1)));
                    }
                }
                peaks[i] = amp;
            }
        }
        return peaks;
    }

    class WaveformTimeline {
        constructor(container, options = {}) {
            this.container = container;
            this.api = options.api || null;
            this.bus = options.bus || null;
            this.onSeek = options.onSeek || null;
            this.onCuesChange = options.onCuesChange || null;
            this.onSelectCue = options.onSelectCue || null;
            this.onShortenCue = options.onShortenCue || null;
            this.onResynthesizeCue = options.onResynthesizeCue || null;
            this.onNotify = options.onNotify || null;

            this.project = null;
            this.playheadMs = 0;
            this.pxPerSec = DEFAULT_PX_PER_SEC;
            this.scrollMs = 0;
            this.showOrigWave = true;
            this.showTtsWave = true;
            this.selectedCueId = null;
            this.highlightCueId = null;
            this.playingCueId = null;

            this._origPeaks = new Float32Array(0);
            this._ttsPeaks = new Float32Array(0);
            this._blurIntervals = [];
            this._laneLayout = {laneMap: new Map(), laneCount: 1, overlapIds: new Set(), sameSpeakerOverlapIds: new Set()};
            this._blockRects = [];
            this._drag = null;
            this._isDirty = true;
            this._rafId = null;
            this._audioEl = null;
            this._audioUrl = '';
            this._popoverEl = null;
            this._resizeObserver = null;
            this._destroyed = false;

            this._buildDom();
            this._bindEvents();
            this._startLoop();
        }

        _buildDom() {
            const {el} = getUtils();
            this.rootEl = el('section', {className: 'v4-card v4-timeline-card', attrs: {'aria-label': 'Timeline sóng âm tương tác'}});

            // Toolbar
            this.origToggleBtn = el('button', {
                type: 'button', className: 'v4-chip-btn is-active', text: 'Sóng gốc',
                title: 'Bật/tắt lớp sóng âm thanh gốc (mờ)',
                on: {click: () => { this.showOrigWave = !this.showOrigWave; this.origToggleBtn.classList.toggle('is-active', this.showOrigWave); this._dirty = true; }},
            });
            this.ttsToggleBtn = el('button', {
                type: 'button', className: 'v4-chip-btn is-active', text: 'Sóng TTS Việt',
                title: 'Bật/tắt lớp sóng âm TTS tiếng Việt',
                on: {click: () => { this.showTtsWave = !this.showTtsWave; this.ttsToggleBtn.classList.toggle('is-active', this.showTtsWave); this._dirty = true; }},
            });
            this.timecodeEl = el('span', {className: 'v4-mono-badge', text: '00:00:00.000'});
            this.zoomLabelEl = el('span', {className: 'v4-timeline-zoom-label', text: '90 px/s'});
            this.previewBtn = el('button', {
                type: 'button', className: 'v4-btn-ghost v4-btn-sm', text: '▶ Nghe câu (P)',
                title: 'Nghe nhanh TTS câu đang chọn (phím P)',
                on: {click: () => this.playSelectedCue()},
            });
            this.shortenBtn = el('button', {
                type: 'button', className: 'v4-btn-danger v4-btn-sm', text: '⚡ Rút gọn AI',
                hidden: true,
                title: 'Rút gọn câu thoại vượt tốc độ 1.50x bằng AI',
                on: {click: () => { if (this.selectedCueId) this._triggerShorten(this.selectedCueId); }},
            });

            const toolbar = el('div', {className: 'v4-timeline-toolbar'}, [
                el('div', {className: 'v4-toolbar-group'}, [
                    el('span', {className: 'v4-section-title', text: 'Mini Waveform Timeline'}),
                    this.timecodeEl,
                    this.origToggleBtn,
                    this.ttsToggleBtn,
                ]),
                el('div', {className: 'v4-toolbar-group'}, [
                    this.previewBtn,
                    this.shortenBtn,
                    el('button', {type: 'button', className: 'v4-btn-ghost v4-btn-xs', text: '−', title: 'Thu nhỏ (Ctrl + Cuộn)', on: {click: () => this.setZoom(this.pxPerSec * 0.78)}}),
                    this.zoomLabelEl,
                    el('button', {type: 'button', className: 'v4-btn-ghost v4-btn-xs', text: '+', title: 'Phóng to (Ctrl + Cuộn)', on: {click: () => this.setZoom(this.pxPerSec * 1.28)}}),
                    el('button', {type: 'button', className: 'v4-btn-ghost v4-btn-xs', text: 'Vừa khung', on: {click: () => this.fitToView()}}),
                ]),
            ]);

            this.canvasWrap = el('div', {className: 'v4-timeline-canvas-wrap', tabIndex: 0, attrs: {'aria-label': 'Khung vẽ timeline sóng âm, bấm P để nghe thử câu đang chọn'}});
            this.canvas = el('canvas', {className: 'v4-timeline-canvas'});
            this.canvasWrap.appendChild(this.canvas);

            this.panSlider = el('input', {
                type: 'range', className: 'v4-timeline-pan', min: 0, max: 1000, step: 1, value: 0,
                attrs: {'aria-label': 'Thanh cuộn ngang timeline'},
                on: {input: () => this._onPanSliderInput()},
            });

            this.legendEl = el('div', {className: 'v4-timeline-legend'}, [
                el('span', {className: 'v4-legend-item'}, [el('i', {className: 'v4-dot v4-dot-ok'}), '≤ 1.25x']),
                el('span', {className: 'v4-legend-item'}, [el('i', {className: 'v4-dot v4-dot-warn'}), '1.25x–1.50x']),
                el('span', {className: 'v4-legend-item'}, [el('i', {className: 'v4-dot v4-dot-err'}), '> 1.50x / Chồng vai']),
                el('span', {className: 'v4-legend-item'}, [el('i', {className: 'v4-dot v4-dot-blur'}), 'Dynamic Blur đang bật']),
                el('span', {className: 'v4-legend-hint', text: 'Ctrl+Cuộn: Zoom · Shift+Cuộn: Pan · Kéo mép khối: Sửa giờ (snap 50ms) · Nhấp đúp: Sửa nhanh · P: Nghe thử'}),
            ]);

            this.rootEl.appendChild(toolbar);
            this.rootEl.appendChild(this.canvasWrap);
            this.rootEl.appendChild(el('div', {className: 'v4-timeline-footer'}, [this.panSlider, this.legendEl]));

            if (this.container) {
                getUtils().clearNode(this.container);
                this.container.appendChild(this.rootEl);
            }
        }

        _bindEvents() {
            this._onWheel = e => {
                if (!this.project) return;
                if (e.ctrlKey || e.metaKey) {
                    e.preventDefault();
                    const rect = this.canvas.getBoundingClientRect();
                    const cursorX = Math.max(0, e.clientX - rect.left);
                    const anchorMs = this._xToMs(cursorX);
                    const factor = e.deltaY < 0 ? 1.18 : 0.85;
                    this.setZoom(this.pxPerSec * factor, anchorMs, cursorX);
                } else if (e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
                    e.preventDefault();
                    const deltaPx = e.shiftKey ? (e.deltaY || e.deltaX) : e.deltaX;
                    const deltaMs = (deltaPx / this.pxPerSec) * 1000;
                    this.setScrollMs(this.scrollMs + deltaMs);
                }
            };

            this._onPointerDown = e => {
                if (e.button !== 0 || !this.project) return;
                this._closePopover();
                const rect = this.canvas.getBoundingClientRect();
                const x = e.clientX - rect.left;
                const y = e.clientY - rect.top;

                if (y <= RULER_H + WAVE_H) {
                    const ms = Math.max(0, Math.round(this._xToMs(x)));
                    this.seekTo(ms, true);
                    this._drag = {mode: 'scrub'};
                    this.canvas.setPointerCapture?.(e.pointerId);
                    return;
                }

                const hit = this._hitTest(x, y);
                if (!hit) {
                    const ms = Math.max(0, Math.round(this._xToMs(x)));
                    this.seekTo(ms, true);
                    return;
                }

                this.selectedCueId = hit.cue.id;
                this._syncSelectedActions();
                this._dirty = true;
                if (typeof this.onSelectCue === 'function') this.onSelectCue(hit.cue);

                if (hit.part === 'play') {
                    this.previewCue(hit.cue);
                    return;
                }
                if (hit.part === 'shorten') {
                    this._triggerShorten(hit.cue.id);
                    return;
                }
                if (hit.part === 'left' || hit.part === 'right') {
                    this._drag = {
                        mode: 'resize',
                        edge: hit.part,
                        cueId: hit.cue.id,
                        baseSpeechMs: estimateSpeechDurationMs(hit.cue),
                        changed: false,
                    };
                    this.canvas.setPointerCapture?.(e.pointerId);
                    return;
                }

                // Clicked block body -> seek playhead slightly inside or keep selection
                this.seekTo(hit.cue.start_ms, true);
            };

            this._onPointerMove = e => {
                if (!this.project) return;
                const rect = this.canvas.getBoundingClientRect();
                const x = e.clientX - rect.left;
                const y = e.clientY - rect.top;

                if (this._drag) {
                    const ms = Math.max(0, this._xToMs(x));
                    if (this._drag.mode === 'scrub') {
                        this.seekTo(Math.round(ms), true);
                        return;
                    }
                    if (this._drag.mode === 'resize') {
                        const res = resizeCueEdge(this.project.cues, this._drag.cueId, this._drag.edge, ms, {
                            gridMs: SNAP_GRID_MS,
                            maxDurationMs: this.getDurationMs(),
                            baseSpeechMs: this._drag.baseSpeechMs,
                        });
                        if (res.changed) {
                            this._drag.changed = true;
                            this.project.cues = res.cues;
                            this._recomputeDerived();
                            this._syncSelectedActions();
                            this._dirty = true;
                        }
                        return;
                    }
                }

                const hit = this._hitTest(x, y);
                if (hit && (hit.part === 'left' || hit.part === 'right')) {
                    this.canvas.style.cursor = 'ew-resize';
                } else if (hit && (hit.part === 'play' || hit.part === 'shorten')) {
                    this.canvas.style.cursor = 'pointer';
                } else {
                    this.canvas.style.cursor = 'default';
                }
            };

            this._onPointerUp = () => {
                if (!this._drag) return;
                const finished = this._drag;
                this._drag = null;
                if (finished.mode === 'resize' && finished.changed && this.project) {
                    this._commitCues(this.project.cues, 'Đã chỉnh mốc thời gian phụ đề');
                }
            };

            this._onDblClick = e => {
                if (!this.project) return;
                const rect = this.canvas.getBoundingClientRect();
                const hit = this._hitTest(e.clientX - rect.left, e.clientY - rect.top);
                if (hit && hit.cue) {
                    this._openQuickPopover(hit.cue, e.clientX, e.clientY);
                }
            };

            this._onKeyDown = e => {
                if (e.target && ['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target.tagName)) return;
                if ((e.key === 'p' || e.key === 'P') && !e.ctrlKey && !e.altKey) {
                    e.preventDefault();
                    this.playSelectedCue();
                } else if (e.key === 'Escape') {
                    this._closePopover();
                }
            };

            this.canvas.addEventListener('wheel', this._onWheel, {passive: false});
            this.canvas.addEventListener('pointerdown', this._onPointerDown);
            this.canvas.addEventListener('pointermove', this._onPointerMove);
            this.canvas.addEventListener('pointerup', this._onPointerUp);
            this.canvas.addEventListener('pointercancel', this._onPointerUp);
            this.canvas.addEventListener('dblclick', this._onDblClick);
            this.canvasWrap.addEventListener('keydown', this._onKeyDown);

            if (typeof ResizeObserver !== 'undefined') {
                this._resizeObserver = new ResizeObserver(() => {
                    this._dirty = true;
                });
                this._resizeObserver.observe(this.canvasWrap);
            }
        }

        setProject(project) {
            this.project = project ? getUtils().deepClone(project) : null;
            this._closePopover();
            this._recomputeDerived();
            if (this.project && this.project.cues.length && !this.project.cues.some(c => c.id === this.selectedCueId)) {
                this.selectedCueId = this.project.cues[0].id;
            }
            this._syncSelectedActions();
            this._syncPanSlider();
            this._dirty = true;
        }

        getDurationMs() {
            if (!this.project) return 30000;
            const metaDur = Number(this.project.video_meta?.duration_ms || 0);
            const maxCue = (this.project.cues || []).reduce((m, c) => Math.max(m, Number(c.end_ms || 0)), 0);
            return Math.max(10000, metaDur, maxCue + 2000);
        }

        _recomputeDerived() {
            if (!this.project) {
                this._origPeaks = new Float32Array(0);
                this._ttsPeaks = new Float32Array(0);
                this._blurIntervals = [];
                this._laneLayout = {laneMap: new Map(), laneCount: 1, overlapIds: new Set(), sameSpeakerOverlapIds: new Set()};
                return;
            }
            const dur = this.getDurationMs();
            const cues = this.project.cues || [];
            this._laneLayout = assignCueLanes(cues);
            this._blurIntervals = computeBlurActiveIntervals(this.project.blur_zones, cues);
            this._origPeaks = generateWavePeaks(dur, cues, {buckets: 720, mode: 'original'});
            this._ttsPeaks = generateWavePeaks(dur, cues, {buckets: 720, mode: 'tts'});
        }

        seekTo(ms, emit = false) {
            const safe = Math.max(0, Math.min(this.getDurationMs(), Math.round(Number(ms) || 0)));
            this.playheadMs = safe;
            this.timecodeEl.textContent = getUtils().msToTimecode(safe);
            this._ensureVisible(safe);
            this._dirty = true;
            if (emit) {
                if (typeof this.onSeek === 'function') this.onSeek(safe);
                if (this.bus) this.bus.emit('timeline:seek', {timestampMs: safe});
            }
        }

        highlightCue(cueId, timestampMs = null) {
            this.highlightCueId = cueId || null;
            if (cueId) this.selectedCueId = cueId;
            if (typeof timestampMs === 'number' && Number.isFinite(timestampMs)) {
                this.seekTo(timestampMs, false);
            } else if (cueId && this.project) {
                const found = this.project.cues.find(c => c.id === cueId);
                if (found) this.seekTo(found.start_ms, false);
            }
            this._syncSelectedActions();
            this._dirty = true;
        }

        setZoom(nextPxPerSec, anchorMs = null, anchorX = null) {
            const u = getUtils();
            const clamped = Math.round(u.clamp(nextPxPerSec, MIN_PX_PER_SEC, MAX_PX_PER_SEC));
            const targetAnchorMs = anchorMs !== null ? anchorMs : this.playheadMs;
            const prevAnchorX = anchorX !== null ? anchorX : this._msToX(targetAnchorMs);
            this.pxPerSec = clamped;
            this.zoomLabelEl.textContent = `${clamped} px/s`;
            const nextScroll = targetAnchorMs - (prevAnchorX / this.pxPerSec) * 1000;
            this.setScrollMs(nextScroll);
        }

        fitToView() {
            const width = Math.max(300, this.canvasWrap.clientWidth || 720);
            const durSec = Math.max(5, this.getDurationMs() / 1000);
            this.pxPerSec = Math.round(getUtils().clamp(width / durSec, MIN_PX_PER_SEC, MAX_PX_PER_SEC));
            this.zoomLabelEl.textContent = `${this.pxPerSec} px/s`;
            this.setScrollMs(0);
        }

        setScrollMs(nextMs) {
            const viewMs = this._getViewDurationMs();
            const maxScroll = Math.max(0, this.getDurationMs() - viewMs);
            this.scrollMs = Math.max(0, Math.min(maxScroll, Math.round(Number(nextMs) || 0)));
            this._syncPanSlider();
            this._dirty = true;
        }

        _getViewDurationMs() {
            const width = Math.max(200, this.canvasWrap.clientWidth || 640);
            return (width / this.pxPerSec) * 1000;
        }

        _ensureVisible(ms) {
            const viewMs = this._getViewDurationMs();
            if (ms < this.scrollMs) {
                this.setScrollMs(Math.max(0, ms - viewMs * 0.15));
            } else if (ms > this.scrollMs + viewMs) {
                this.setScrollMs(ms - viewMs * 0.75);
            }
        }

        _syncPanSlider() {
            const viewMs = this._getViewDurationMs();
            const maxScroll = Math.max(0, this.getDurationMs() - viewMs);
            this.panSlider.disabled = maxScroll <= 0;
            this.panSlider.max = String(Math.max(1, Math.round(maxScroll)));
            this.panSlider.value = String(Math.round(this.scrollMs));
        }

        _onPanSliderInput() {
            this.setScrollMs(Number(this.panSlider.value || 0));
        }

        _msToX(ms) {
            return ((ms - this.scrollMs) / 1000) * this.pxPerSec;
        }

        _xToMs(x) {
            return this.scrollMs + (x / this.pxPerSec) * 1000;
        }

        _syncSelectedActions() {
            if (!this.project || !this.selectedCueId) {
                this.shortenBtn.hidden = true;
                return;
            }
            const cue = this.project.cues.find(c => c.id === this.selectedCueId);
            if (!cue) { this.shortenBtn.hidden = true; return; }
            const status = classifyCueStatus(cue, this._laneLayout.sameSpeakerOverlapIds);
            this.shortenBtn.hidden = !status.showAiShorten;
        }

        async playSelectedCue() {
            if (!this.project) return;
            const cue = this.project.cues.find(c => c.id === this.selectedCueId) || this.project.cues[0];
            if (cue) await this.previewCue(cue);
        }

        async previewCue(cue) {
            if (!cue || !this.project) return;
            this.stopAudio();
            this.playingCueId = cue.id;
            this._dirty = true;
            const speaker = cue.speaker_id || 'DEFAULT';
            const cast = this.project.voice_cast?.[speaker] || {};

            try {
                let res;
                if (this.api && typeof this.api.previewCueTts === 'function') {
                    res = await this.api.previewCueTts(this.project.project_id, cue.id, {
                        text: cue.translated_text || cue.raw_text,
                        speaker_id: speaker,
                        voice_id: cast.voice_id || '',
                        provider: cast.provider || 'edge_tts',
                        pitch: cast.pitch ?? 0,
                        rate: cast.rate ?? 1.0,
                        volume_db: cast.volume_db ?? 0,
                    });
                } else {
                    const blob = getUtils().createProxySpeechWavBlob(cue.translated_text || 'Xin chào', cast);
                    res = {source: 'proxy-fallback', blob, url: typeof URL !== 'undefined' ? URL.createObjectURL(blob) : ''};
                }

                if (res && res.url && typeof Audio !== 'undefined') {
                    this._audioUrl = res.url;
                    const audio = new Audio(res.url);
                    this._audioEl = audio;
                    audio.addEventListener('ended', () => {
                        this.playingCueId = null;
                        this._dirty = true;
                    }, {once: true});
                    audio.addEventListener('error', () => {
                        this.playingCueId = null;
                        this._dirty = true;
                    }, {once: true});
                    await audio.play().catch(() => {
                        this.playingCueId = null;
                        this._dirty = true;
                    });
                    this.onNotify?.(`Đang phát nhanh TTS câu #${cue.index} (${res.source === 'server-wav' ? 'WAV máy chủ' : 'Proxy WAV'})`, 'info');
                } else {
                    this.playingCueId = null;
                    this._dirty = true;
                }
            } catch (err) {
                this.playingCueId = null;
                this._dirty = true;
                this.onNotify?.(err?.message || 'Không thể phát thử giọng TTS.', 'error');
            }
        }

        stopAudio() {
            if (this._audioEl) {
                try { this._audioEl.pause(); } catch (_) { /* ignore */ }
                this._audioEl = null;
            }
            if (this._audioUrl && typeof URL !== 'undefined') {
                try { URL.revokeObjectURL(this._audioUrl); } catch (_) { /* ignore */ }
                this._audioUrl = '';
            }
            this.playingCueId = null;
        }

        async _triggerShorten(cueId) {
            if (!this.project) return;
            const cue = this.project.cues.find(c => c.id === cueId);
            if (!cue) return;
            if (typeof this.onShortenCue === 'function') {
                await this.onShortenCue(cue);
                return;
            }
            if (this.api && typeof this.api.shortenCueAi === 'function') {
                try {
                    const res = await this.api.shortenCueAi(this.project.project_id, cue, this.project.cues);
                    if (res && Array.isArray(res.cues)) {
                        this.project.cues = res.cues;
                        this._recomputeDerived();
                        this._syncSelectedActions();
                        this._dirty = true;
                        this.onCuesChange?.(this.project.cues, {persisted: true, reason: 'shorten'});
                        this.onNotify?.(`AI đã rút gọn câu #${cue.index} về tốc độ an toàn.`, 'ok');
                    }
                } catch (err) {
                    this.onNotify?.(err?.message || 'Lỗi rút gọn AI.', 'error');
                }
            }
        }

        async _commitCues(cues, message = '') {
            if (!this.project) return;
            if (typeof this.onCuesChange === 'function') {
                await this.onCuesChange(cues, {persisted: false, message});
            } else if (this.api && typeof this.api.patchCues === 'function') {
                try {
                    await this.api.patchCues(this.project.project_id, cues);
                    if (message) this.onNotify?.(message, 'ok');
                } catch (err) {
                    this.onNotify?.(err?.message || 'Lưu phụ đề thất bại.', 'error');
                }
            }
        }

        _hitTest(x, y) {
            for (let i = this._blockRects.length - 1; i >= 0; i--) {
                const item = this._blockRects[i];
                if (x >= item.x - 3 && x <= item.x + item.w + 3 && y >= item.y && y <= item.y + item.h) {
                    if (item.playBtn && x >= item.playBtn.x && x <= item.playBtn.x + item.playBtn.w && y >= item.playBtn.y && y <= item.playBtn.y + item.playBtn.h) {
                        return {cue: item.cue, part: 'play'};
                    }
                    if (item.shortenBtn && x >= item.shortenBtn.x && x <= item.shortenBtn.x + item.shortenBtn.w && y >= item.shortenBtn.y && y <= item.shortenBtn.y + item.shortenBtn.h) {
                        return {cue: item.cue, part: 'shorten'};
                    }
                    if (x <= item.x + EDGE_HIT_PX) return {cue: item.cue, part: 'left'};
                    if (x >= item.x + item.w - EDGE_HIT_PX) return {cue: item.cue, part: 'right'};
                    return {cue: item.cue, part: 'body'};
                }
            }
            return null;
        }

        _closePopover() {
            if (this._popoverEl) {
                this._popoverEl.remove();
                this._popoverEl = null;
            }
        }

        _openQuickPopover(cue, clientX, clientY) {
            this._closePopover();
            const {el, msToTimecode} = getUtils();
            const speakers = new Set(Object.keys(this.project?.voice_cast || {}));
            for (const item of this.project?.cues || []) {
                if (item.speaker_id) speakers.add(item.speaker_id);
            }
            if (!speakers.size) speakers.add('SPK_01');

            const textInput = el('textarea', {
                className: 'v4-textarea', rows: 3, value: cue.translated_text || '',
                attrs: {'aria-label': 'Nội dung phụ đề tiếng Việt'},
            });
            const speakerSelect = el('select', {className: 'v4-select', attrs: {'aria-label': 'Nhân vật nói'}},
                [...speakers].map(spk => el('option', {value: spk, text: spk, selected: spk === (cue.speaker_id || '')}))
            );
            const charInput = el('input', {
                type: 'text', className: 'v4-input', value: cue.character_name || '',
                placeholder: 'Tên nhân vật (VD: Tiêu Viêm)',
            });

            const pop = el('div', {className: 'v4-popover', role: 'dialog', attrs: {'aria-label': `Chỉnh nhanh câu #${cue.index}`}}, [
                el('div', {className: 'v4-popover-head'}, [
                    el('strong', {text: `Sửa nhanh câu #${cue.index} (${msToTimecode(cue.start_ms, {compact: true})} – ${msToTimecode(cue.end_ms, {compact: true})})`}),
                    el('button', {type: 'button', className: 'v4-icon-close', text: '×', attrs: {'aria-label': 'Đóng'}, on: {click: () => this._closePopover()}}),
                ]),
                el('div', {className: 'v4-popover-body'}, [
                    el('label', {className: 'v4-field'}, [el('span', {text: 'Phụ đề tiếng Việt'}), textInput]),
                    el('div', {className: 'v4-grid-2'}, [
                        el('label', {className: 'v4-field'}, [el('span', {text: 'Mã giọng (Speaker ID)'}), speakerSelect]),
                        el('label', {className: 'v4-field'}, [el('span', {text: 'Tên nhân vật'}), charInput]),
                    ]),
                    el('div', {className: 'v4-popover-tools'}, [
                        el('button', {type: 'button', className: 'v4-btn-ghost v4-btn-xs', text: '✂ Tách tại Playhead', on: {click: async () => {
                            const res = splitCueAtPlayhead(this.project.cues, cue.id, this.playheadMs);
                            if (!res.split) { this.onNotify?.('Đoạn quá ngắn để tách cue.', 'warn'); return; }
                            this.project.cues = res.cues;
                            this._recomputeDerived();
                            this._dirty = true;
                            this._closePopover();
                            await this._commitCues(this.project.cues, 'Đã tách cue tại vị trí Playhead');
                        }}}),
                        el('button', {type: 'button', className: 'v4-btn-ghost v4-btn-xs', text: '⛓ Gộp câu kế tiếp', on: {click: async () => {
                            const res = mergeCueWithNext(this.project.cues, cue.id);
                            if (!res.merged) { this.onNotify?.('Không có câu kế tiếp để gộp.', 'warn'); return; }
                            this.project.cues = res.cues;
                            this._recomputeDerived();
                            this._dirty = true;
                            this._closePopover();
                            await this._commitCues(this.project.cues, 'Đã gộp với câu thoại kế tiếp');
                        }}}),
                        el('button', {type: 'button', className: 'v4-btn-ghost v4-btn-xs', text: '🎙 Tạo lại giọng câu này', on: {click: async () => {
                            this._closePopover();
                            if (typeof this.onResynthesizeCue === 'function') {
                                await this.onResynthesizeCue(cue);
                            } else {
                                await this.previewCue(cue);
                            }
                        }}}),
                    ]),
                ]),
                el('div', {className: 'v4-popover-foot'}, [
                    el('button', {type: 'button', className: 'v4-btn-ghost v4-btn-sm', text: 'Hủy', on: {click: () => this._closePopover()}}),
                    el('button', {type: 'button', className: 'v4-btn-primary v4-btn-sm', text: 'Lưu thay đổi', on: {click: async () => {
                        const target = this.project.cues.find(item => item.id === cue.id);
                        if (target) {
                            target.translated_text = textInput.value.trim();
                            target.formatted_lines = target.translated_text ? target.translated_text.split(/\r?\n/).filter(Boolean) : [];
                            target.speaker_id = speakerSelect.value || null;
                            target.character_name = charInput.value.trim() || null;
                            target.tts.speed_ratio = computeSpeedRatio({...target, tts: {...target.tts, duration_ms: 0}}, target.start_ms, target.end_ms);
                            this._recomputeDerived();
                            this._syncSelectedActions();
                            this._dirty = true;
                            await this._commitCues(this.project.cues, `Đã lưu câu #${target.index}`);
                        }
                        this._closePopover();
                    }}}),
                ]),
            ]);

            document.body.appendChild(pop);
            const vw = typeof window !== 'undefined' ? window.innerWidth : 1280;
            const vh = typeof window !== 'undefined' ? window.innerHeight : 720;
            const popW = 360;
            const popH = 260;
            const left = Math.max(12, Math.min(vw - popW - 12, clientX - popW / 2));
            const top = Math.max(12, Math.min(vh - popH - 12, clientY - popH - 14));
            pop.style.left = `${Math.round(left)}px`;
            pop.style.top = `${Math.round(top)}px`;
            this._popoverEl = pop;
            textInput.focus();
        }

        get _dirty() {
            return Boolean(this._isDirty);
        }

        set _dirty(val) {
            this._isDirty = Boolean(val);
            if (this._isDirty) this._scheduleRender();
        }

        _scheduleRender() {
            if (this._destroyed || this._rafId !== null) return;
            if (typeof requestAnimationFrame !== 'function') return;
            this._rafId = requestAnimationFrame(() => {
                this._rafId = null;
                if (this._destroyed) return;
                if (this._isDirty) {
                    this._isDirty = false;
                    this.renderCanvas();
                }
            });
        }

        _startLoop() {
            this._scheduleRender();
        }

        renderCanvas() {
            const ctx = this.canvas?.getContext?.('2d');
            if (!ctx) return;

            const dpr = (typeof window !== 'undefined' && window.devicePixelRatio) || 1;
            const laneCount = Math.max(1, Math.min(4, this._laneLayout.laneCount || 1));
            const cssWidth = Math.max(300, this.canvasWrap.clientWidth || 720);
            const contentHeight = RULER_H + WAVE_H + BLUR_BAR_H + TOP_PAD + laneCount * (LANE_H + LANE_GAP) + 1;
            const wrapHeight = Math.max(0, this.canvasWrap.clientHeight || 0);
            const cssHeight = Math.max(contentHeight, wrapHeight);

            const targetW = Math.round(cssWidth * dpr);
            const targetH = Math.round(cssHeight * dpr);
            if (this.canvas.width !== targetW || this.canvas.height !== targetH) {
                this.canvas.width = targetW;
                this.canvas.height = targetH;
                this.canvas.style.width = `${cssWidth}px`;
                this.canvas.style.height = `${cssHeight}px`;
            }

            ctx.save();
            ctx.scale(dpr, dpr);

            // Background
            ctx.fillStyle = '#0e1014';
            ctx.fillRect(0, 0, cssWidth, cssHeight);

            const durMs = this.getDurationMs();
            const viewStartMs = this.scrollMs;
            const viewEndMs = this._xToMs(cssWidth);

            // 1. Time Ruler
            ctx.fillStyle = '#16181c';
            ctx.fillRect(0, 0, cssWidth, RULER_H);
            ctx.strokeStyle = 'rgba(255,255,255,0.09)';
            ctx.beginPath();
            ctx.moveTo(0, RULER_H);
            ctx.lineTo(cssWidth, RULER_H);
            ctx.stroke();

            const stepSec = this.pxPerSec >= 140 ? 1 : this.pxPerSec >= 60 ? 2 : 5;
            const firstTick = Math.floor(viewStartMs / (stepSec * 1000)) * stepSec * 1000;
            ctx.font = '500 9.5px "JetBrains Mono", Consolas, monospace';
            ctx.fillStyle = '#8a92a1';
            for (let t = firstTick; t <= viewEndMs + stepSec * 1000; t += stepSec * 1000) {
                if (t < 0) continue;
                const tx = Math.round(this._msToX(t)) + 0.5;
                if (tx < -40 || tx > cssWidth + 40) continue;
                ctx.strokeStyle = 'rgba(255,255,255,0.12)';
                ctx.beginPath();
                ctx.moveTo(tx, RULER_H - 4);
                ctx.lineTo(tx, RULER_H);
                ctx.stroke();
                ctx.fillText(getUtils().msToTimecode(t, {compact: true}), tx + 3, 11);
            }

            // 2. Dual Waveform Band
            const waveMidY = RULER_H + WAVE_H / 2;
            ctx.fillStyle = '#111318';
            ctx.fillRect(0, RULER_H, cssWidth, WAVE_H);
            ctx.strokeStyle = 'rgba(255,255,255,0.06)';
            ctx.beginPath();
            ctx.moveTo(0, waveMidY);
            ctx.lineTo(cssWidth, waveMidY);
            ctx.stroke();

            const drawWave = (peaks, color) => {
                if (!peaks || !peaks.length) return;
                ctx.fillStyle = color;
                const bucketMs = durMs / peaks.length;
                const startIdx = Math.max(0, Math.floor(viewStartMs / bucketMs));
                const endIdx = Math.min(peaks.length - 1, Math.ceil(viewEndMs / bucketMs));
                const barW = Math.max(1.2, (bucketMs / 1000) * this.pxPerSec - 0.5);
                for (let i = startIdx; i <= endIdx; i++) {
                    const x = this._msToX(i * bucketMs);
                    const h = peaks[i] * (WAVE_H * 0.44);
                    ctx.fillRect(x, waveMidY - h, barW, h * 2);
                }
            };
            if (this.showOrigWave) drawWave(this._origPeaks, 'rgba(155, 163, 176, 0.30)');
            if (this.showTtsWave) drawWave(this._ttsPeaks, 'rgba(76, 139, 245, 0.78)');

            // 3. Dynamic Blur Active Bar
            const blurY = RULER_H + WAVE_H;
            ctx.fillStyle = '#13161d';
            ctx.fillRect(0, blurY, cssWidth, BLUR_BAR_H);
            for (const interval of this._blurIntervals) {
                const x1 = this._msToX(interval.start_ms);
                const x2 = this._msToX(interval.end_ms);
                if (x2 < 0 || x1 > cssWidth) continue;
                const bx = Math.max(0, x1);
                const bw = Math.max(2, Math.min(cssWidth, x2) - bx);
                ctx.fillStyle = 'rgba(56, 189, 248, 0.75)';
                ctx.fillRect(bx, blurY + 2, bw, Math.max(2, BLUR_BAR_H - 4));
            }
            ctx.fillStyle = 'rgba(155, 163, 176, 0.65)';
            ctx.font = '600 8.5px "Be Vietnam Pro", sans-serif';
            ctx.fillText('BLUR', 5, blurY + 7);

            // 4. Multi-Lane Cue Blocks
            this._blockRects = [];
            const cues = this.project?.cues || [];
            const lanesTop = blurY + BLUR_BAR_H + TOP_PAD;
            for (const cue of cues) {
                const x1 = this._msToX(cue.start_ms);
                const x2 = this._msToX(cue.end_ms);
                if (x2 < -10 || x1 > cssWidth + 10) continue;
                const lane = this._laneLayout.laneMap.get(cue.id) ?? 0;
                const y = lanesTop + lane * (LANE_H + LANE_GAP);
                const w = Math.max(18, x2 - x1);
                const spkColor = getUtils().getSpeakerColor(cue.speaker_id);
                const status = classifyCueStatus(cue, this._laneLayout.sameSpeakerOverlapIds);
                const isSelected = cue.id === this.selectedCueId;
                const isHighlighted = cue.id === this.highlightCueId;
                const isPlaying = cue.id === this.playingCueId;

                let bg = 'rgba(52, 199, 133, 0.14)';
                let border = spkColor.stroke;
                if (status.level === 'warn') {
                    bg = 'rgba(224, 168, 58, 0.22)';
                } else if (status.level === 'danger') {
                    bg = 'rgba(229, 91, 91, 0.28)';
                }

                // Block body
                ctx.fillStyle = bg;
                ctx.fillRect(x1, y, w, LANE_H);
                ctx.strokeStyle = isHighlighted ? '#ffd54a' : isSelected ? '#ffffff' : border;
                ctx.lineWidth = isHighlighted || isSelected ? 2 : 1.2;
                ctx.strokeRect(x1 + 0.5, y + 0.5, w - 1, LANE_H - 1);

                // Speaker left accent strip
                ctx.fillStyle = spkColor.stroke;
                ctx.fillRect(x1, y, 4, LANE_H);

                // Play button area inside block
                let playBtn = null;
                if (w >= 46) {
                    playBtn = {x: x1 + 6, y: y + 4, w: 17, h: 17};
                    ctx.fillStyle = isPlaying ? '#34c785' : 'rgba(255,255,255,0.12)';
                    ctx.fillRect(playBtn.x, playBtn.y, playBtn.w, playBtn.h);
                    ctx.fillStyle = isPlaying ? '#0a0b0d' : '#eceef2';
                    ctx.font = '700 9px sans-serif';
                    ctx.fillText(isPlaying ? '■' : '▶', playBtn.x + 5, playBtn.y + 12);
                }

                // Inline 1-click AI Shorten button on red danger cues
                let shortenBtn = null;
                if (status.showAiShorten && w >= 120) {
                    const sw = 70;
                    shortenBtn = {x: x1 + w - sw - 4, y: y + 3, w: sw, h: 19};
                    ctx.fillStyle = '#e55b5b';
                    ctx.fillRect(shortenBtn.x, shortenBtn.y, shortenBtn.w, shortenBtn.h);
                    ctx.fillStyle = '#ffffff';
                    ctx.font = '600 9.5px "Be Vietnam Pro", sans-serif';
                    ctx.fillText('Rút gọn AI', shortenBtn.x + 7, shortenBtn.y + 13);
                }

                // Label text (clipped cleanly inside block)
                ctx.save();
                const textLeft = playBtn ? playBtn.x + playBtn.w + 5 : x1 + 6;
                const textRight = shortenBtn ? shortenBtn.x - 4 : x1 + w - 5;
                if (textRight > textLeft + 10) {
                    ctx.beginPath();
                    ctx.rect(textLeft, y, textRight - textLeft, LANE_H);
                    ctx.clip();
                    ctx.fillStyle = spkColor.badge;
                    ctx.font = '600 9px "JetBrains Mono", monospace';
                    const spkLabel = cue.character_name || cue.speaker_id || `#${cue.index}`;
                    const head = status.badgeText ? `${spkLabel} · ${status.badgeText}` : spkLabel;
                    ctx.fillText(head, textLeft, y + 10);

                    ctx.fillStyle = '#eceef2';
                    ctx.font = '400 10px "Be Vietnam Pro", sans-serif';
                    ctx.fillText(cue.translated_text || cue.raw_text || '(Trống)', textLeft, y + 21);
                }
                ctx.restore();

                this._blockRects.push({cue, x: x1, y, w, h: LANE_H, playBtn, shortenBtn});
            }

            // 5. Playhead Line
            const phX = Math.round(this._msToX(this.playheadMs)) + 0.5;
            if (phX >= 0 && phX <= cssWidth) {
                ctx.strokeStyle = '#ff5e5e';
                ctx.lineWidth = 1.5;
                ctx.beginPath();
                ctx.moveTo(phX, 0);
                ctx.lineTo(phX, cssHeight);
                ctx.stroke();

                ctx.fillStyle = '#ff5e5e';
                ctx.beginPath();
                ctx.moveTo(phX - 5, 0);
                ctx.lineTo(phX + 5, 0);
                ctx.lineTo(phX, 8);
                ctx.closePath();
                ctx.fill();
            }

            ctx.restore();
        }

        destroy() {
            this._destroyed = true;
            if (this._rafId && typeof cancelAnimationFrame === 'function') {
                cancelAnimationFrame(this._rafId);
            }
            this.stopAudio();
            this._closePopover();
            if (this._resizeObserver) this._resizeObserver.disconnect();
            if (this.canvas) {
                this.canvas.removeEventListener('wheel', this._onWheel);
                this.canvas.removeEventListener('pointerdown', this._onPointerDown);
                this.canvas.removeEventListener('pointermove', this._onPointerMove);
                this.canvas.removeEventListener('pointerup', this._onPointerUp);
                this.canvas.removeEventListener('pointercancel', this._onPointerUp);
                this.canvas.removeEventListener('dblclick', this._onDblClick);
            }
            if (this.canvasWrap) {
                this.canvasWrap.removeEventListener('keydown', this._onKeyDown);
            }
        }
    }

    modules.waveformTimeline = Object.freeze({
        SNAP_GRID_MS,
        MIN_CUE_DURATION_MS,
        snapMs,
        estimateSpeechDurationMs,
        computeSpeedRatio,
        assignCueLanes,
        classifyCueStatus,
        computeBlurActiveIntervals,
        resizeCueEdge,
        splitCueAtPlayhead,
        mergeCueWithNext,
        generateWavePeaks,
        WaveformTimeline,
    });
})();
