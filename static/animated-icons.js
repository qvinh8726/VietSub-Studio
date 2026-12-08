/* VietSub Studio Kinematic Animated SVG Icons (100% Offline, CSP-safe).
 * Inspired by PulsoIcon (kinematic sub-shape decomposition & motion recipes),
 * Lucide Animated, useAnimations and Lordicon.
 *
 * Rules:
 * - Zero inline style="..." attributes (all transform origins & keyframes live in motion.css).
 * - Zero timers or MutationObservers; triggers on hover/focus/active via CSS + one-shot click class.
 * - Preserves button innerText semantics (every SVG carries aria-hidden="true").
 */
(() => {
    'use strict';
    const SVG_NS = 'http://www.w3.org/2000/svg';

    // Each icon definition: { viewBox, strokeWidth?, fill?, parts: [[tag, attrs], ...] }
    // Part classes (ic-*) bind directly to kinematic keyframes in static/motion.css.
    const ICONS = {
        subtitles: {
            viewBox: '0 0 24 24',
            parts: [
                ['rect', {x: '2.5', y: '4.5', width: '19', height: '15', rx: '3', class: 'ic-frame'}],
                ['path', {d: 'M6.5 9.5h7', class: 'ic-bar ic-bar-1', pathLength: '1'}],
                ['path', {d: 'M6.5 13h11', class: 'ic-bar ic-bar-2', pathLength: '1'}],
                ['path', {d: 'M6.5 16.2h5.5m3 0h2.5', class: 'ic-bar ic-bar-3', pathLength: '1'}],
            ],
        },
        scissors: {
            viewBox: '0 0 24 24',
            parts: [
                ['g', {class: 'ic-blade-top'}, [
                    ['circle', {cx: '6', cy: '6.5', r: '2.6'}],
                    ['path', {d: 'M8.2 8.2 19.5 18.5'}],
                ]],
                ['g', {class: 'ic-blade-bot'}, [
                    ['circle', {cx: '6', cy: '17.5', r: '2.6'}],
                    ['path', {d: 'M8.2 15.8 19.5 5.5'}],
                ]],
            ],
        },
        upload: {
            viewBox: '0 0 24 24',
            parts: [
                ['path', {d: 'M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4', class: 'ic-tray'}],
                ['g', {class: 'ic-arrow-up'}, [
                    ['path', {d: 'M12 15.5V4'}],
                    ['path', {d: 'm7.2 8.6 4.8-4.8 4.8 4.8'}],
                ]],
            ],
        },
        'rail-toggle': {
            viewBox: '0 0 24 24',
            parts: [
                ['rect', {x: '3', y: '4', width: '18', height: '16', rx: '2.5', class: 'ic-frame'}],
                ['path', {d: 'M9 4v16', class: 'ic-divider'}],
                ['path', {d: 'm13.5 9.5 2.5 2.5-2.5 2.5', class: 'ic-chevron-x'}],
            ],
        },
        settings: {
            viewBox: '0 0 24 24',
            parts: [
                ['g', {class: 'ic-gear'}, [
                    ['path', {d: 'm9.5 3-.6 2.2-2 .9-2-.6-2.4 4.1 1.6 1.6v2.2l-1.6 1.5 2.4 4.2 2-.6 2 .9.6 2.2h5l.6-2.2 2-.9 2 .6 2.4-4.2-1.6-1.5v-2.2l1.6-1.6-2.4-4.1-2 .6-2-.9L14.5 3z'}],
                ]],
                ['circle', {cx: '12', cy: '12', r: '3', class: 'ic-hub'}],
            ],
        },
        link: {
            viewBox: '0 0 24 24',
            parts: [
                ['path', {d: 'M10 13a4.2 4.2 0 0 0 6 .3l2.4-2.4a4.2 4.2 0 0 0-6-6l-1.2 1.2', class: 'ic-link-a'}],
                ['path', {d: 'M14 11a4.2 4.2 0 0 0-6-.3L5.6 13a4.2 4.2 0 0 0 6 6l1.2-1.2', class: 'ic-link-b'}],
            ],
        },
        folder: {
            viewBox: '0 0 24 24',
            parts: [
                ['path', {d: 'M3 6.5A1.5 1.5 0 0 1 4.5 5h4.7l2 2h8.3A1.5 1.5 0 0 1 21 8.5V18a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 18z', class: 'ic-folder-back'}],
                ['path', {d: 'M3 10.5h18', class: 'ic-folder-flap'}],
            ],
        },
        'film-drop': {
            viewBox: '0 0 32 32',
            strokeWidth: '1.5',
            parts: [
                ['rect', {x: '4.5', y: '4', width: '23', height: '24', rx: '3.5', class: 'ic-frame'}],
                ['path', {d: 'M4.5 10h23M4.5 22h23M10.5 4v6m11-6v6m-11 12v6m11-6v6', class: 'ic-sprocket'}],
                ['path', {d: 'm13.5 12.6 6.2 3.4-6.2 3.4z', class: 'ic-play-core'}],
            ],
        },
        'preview-load': {
            viewBox: '0 0 24 24',
            parts: [
                ['rect', {x: '3', y: '4.5', width: '18', height: '14', rx: '2.5', class: 'ic-frame'}],
                ['path', {d: 'm10 9 5.5 2.5L10 14z', class: 'ic-nudge-r'}],
                ['path', {d: 'M8 21h8', class: 'ic-stand'}],
            ],
        },
        'layers-plus': {
            viewBox: '0 0 24 24',
            parts: [
                ['path', {d: 'm12 3.5 8.5 4.5-8.5 4.5L3.5 8z', class: 'ic-layer-top'}],
                ['path', {d: 'm3.5 12.5 8.5 4.5 8.5-4.5', class: 'ic-layer-mid'}],
                ['path', {d: 'm3.5 16.5 8.5 4.5 8.5-4.5', class: 'ic-layer-bot'}],
            ],
        },
        'queue-add': {
            viewBox: '0 0 24 24',
            parts: [
                ['path', {d: 'M4 7h10M4 12h7M4 17h7', class: 'ic-bars'}],
                ['g', {class: 'ic-plus-pop'}, [
                    ['path', {d: 'M17.5 11.5v7M14 15h7'}],
                ]],
            ],
        },
        'play-launch': {
            viewBox: '0 0 24 24',
            parts: [
                ['polygon', {points: '6.5,4.5 19.5,12 6.5,19.5', class: 'ic-nudge-r'}],
            ],
        },
        'stop-cancel': {
            viewBox: '0 0 24 24',
            parts: [
                ['rect', {x: '5.5', y: '5.5', width: '13', height: '13', rx: '2.5', class: 'ic-shake'}],
            ],
        },
        monitor: {
            viewBox: '0 0 24 24',
            parts: [
                ['rect', {x: '3', y: '4', width: '18', height: '13', rx: '2', class: 'ic-frame'}],
                ['path', {d: 'M8 21h8m-4-4v4', class: 'ic-stand'}],
                ['path', {d: 'M7 10.5h10', class: 'ic-scan', pathLength: '1'}],
            ],
        },
        'step-back': {
            viewBox: '0 0 24 24',
            parts: [
                ['path', {d: 'M6 5v14', class: 'ic-wall'}],
                ['path', {d: 'M18 5 9.2 12 18 19z', class: 'ic-nudge-l'}],
            ],
        },
        'step-forward': {
            viewBox: '0 0 24 24',
            parts: [
                ['path', {d: 'M18 5v14', class: 'ic-wall'}],
                ['path', {d: 'M6 5 14.8 12 6 19z', class: 'ic-nudge-r'}],
            ],
        },
        crop: {
            viewBox: '0 0 24 24',
            parts: [
                ['path', {d: 'M7 3v14h14', class: 'ic-crop-a'}],
                ['path', {d: 'M3 7h14v14', class: 'ic-crop-b'}],
            ],
        },
        terminal: {
            viewBox: '0 0 24 24',
            parts: [
                ['path', {d: 'm5 7 5 5-5 5', class: 'ic-nudge-r'}],
                ['path', {d: 'M12.5 17H19', class: 'ic-cursor'}],
            ],
        },
        'check-circle': {
            viewBox: '0 0 24 24',
            parts: [
                ['circle', {cx: '12', cy: '12', r: '9', class: 'ic-frame'}],
                ['path', {d: 'm8.2 12.4 2.6 2.6 5.2-5.6', class: 'ic-check-draw', pathLength: '1'}],
            ],
        },
        'chevron-down': {
            viewBox: '0 0 24 24',
            parts: [
                ['path', {d: 'm6.5 9.5 5.5 5.5 5.5-5.5', class: 'ic-chevron-y'}],
            ],
        },
        close: {
            viewBox: '0 0 24 24',
            parts: [
                ['g', {class: 'ic-x-spin'}, [
                    ['path', {d: 'm6 6 12 12'}],
                    ['path', {d: 'M18 6 6 18'}],
                ]],
            ],
        },
        trash: {
            viewBox: '0 0 24 24',
            parts: [
                ['g', {class: 'ic-lid'}, [
                    ['path', {d: 'M4 7h16'}],
                    ['path', {d: 'M9 7V4.8A1.3 1.3 0 0 1 10.3 3.5h3.4A1.3 1.3 0 0 1 15 4.8V7'}],
                ]],
                ['path', {d: 'M6.5 7 7.5 19.2A1.8 1.8 0 0 0 9.3 21h5.4a1.8 1.8 0 0 0 1.8-1.8L17.5 7', class: 'ic-bin'}],
                ['path', {d: 'M10 11v6m4-6v6', class: 'ic-bin'}],
            ],
        },
        refresh: {
            viewBox: '0 0 24 24',
            parts: [
                ['g', {class: 'ic-spin'}, [
                    ['path', {d: 'M20 11a8 8 0 1 0 1.5 5.2'}],
                    ['path', {d: 'M20 4.5V11h-6.5'}],
                ]],
            ],
        },
        save: {
            viewBox: '0 0 24 24',
            parts: [
                ['path', {d: 'M5 4h11l3 3v12a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 5 19V5.5A1.5 1.5 0 0 1 6.5 4z', class: 'ic-frame'}],
                ['path', {d: 'M8.5 4v5.5h6.5V4', class: 'ic-tray'}],
                ['rect', {x: '8', y: '13.5', width: '8', height: '7', rx: '1', class: 'ic-pop'}],
            ],
        },
        'film-render': {
            viewBox: '0 0 24 24',
            parts: [
                ['path', {d: 'M4 10h16v9a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 19z', class: 'ic-frame'}],
                ['g', {class: 'ic-clapper'}, [
                    ['path', {d: 'M4 10 19.5 6.2 18.6 3.2 3.2 7z'}],
                ]],
            ],
        },
        sparkles: {
            viewBox: '0 0 24 24',
            parts: [
                ['path', {d: 'M11 3.5 12.6 8.4 17.5 10 12.6 11.6 11 16.5 9.4 11.6 4.5 10 9.4 8.4z', class: 'ic-spark-a'}],
                ['path', {d: 'M18 14.5 18.9 17.1 21.5 18 18.9 18.9 18 21.5 17.1 18.9 14.5 18 17.1 17.1z', class: 'ic-spark-b'}],
            ],
        },
        'status-queued': {
            viewBox: '0 0 16 16',
            strokeWidth: '1.6',
            parts: [
                ['circle', {cx: '8', cy: '8', r: '6', class: 'ic-frame'}],
                ['path', {d: 'M8 4.8V8l2.2 1.4', class: 'ic-hand'}],
            ],
        },
        'status-running': {
            viewBox: '0 0 16 16',
            strokeWidth: '1.7',
            parts: [
                ['path', {d: 'M8 2.2a5.8 5.8 0 1 1-4.6 2.3', class: 'ic-orbit'}],
                ['circle', {cx: '8', cy: '8', r: '1.8', class: 'ic-hub'}],
            ],
        },
        'status-success': {
            viewBox: '0 0 16 16',
            strokeWidth: '1.8',
            parts: [
                ['circle', {cx: '8', cy: '8', r: '6', class: 'ic-frame'}],
                ['path', {d: 'm5.2 8.2 2 2 3.6-4.2', class: 'ic-check-draw', pathLength: '1'}],
            ],
        },
        'status-error': {
            viewBox: '0 0 16 16',
            strokeWidth: '1.7',
            parts: [
                ['circle', {cx: '8', cy: '8', r: '6', class: 'ic-frame'}],
                ['path', {d: 'M8 4.8v3.8M8 11.2h.01', class: 'ic-shake'}],
            ],
        },
        'status-cancelled': {
            viewBox: '0 0 16 16',
            strokeWidth: '1.7',
            parts: [
                ['circle', {cx: '8', cy: '8', r: '6', class: 'ic-frame'}],
                ['path', {d: 'm5.6 5.6 4.8 4.8m0-4.8-4.8 4.8', class: 'ic-x-spin'}],
            ],
        },
        'frame-mask': {
            viewBox: '0 0 24 24',
            parts: [
                ['rect', {x: '3.5', y: '4.5', width: '17', height: '15', rx: '2.5', class: 'ic-frame'}],
                ['path', {d: 'M7.5 14.5h9', class: 'ic-bar ic-bar-1', pathLength: '1'}],
                ['rect', {x: '7', y: '8', width: '10', height: '4', rx: '1', class: 'ic-pop'}],
            ],
        },
        'audio-wave': {
            viewBox: '0 0 24 24',
            parts: [
                ['path', {d: 'M4.5 10v4', class: 'ic-wave ic-wave-1'}],
                ['path', {d: 'M9.5 6.5v11', class: 'ic-wave ic-wave-2'}],
                ['path', {d: 'M14.5 4.5v15', class: 'ic-wave ic-wave-3'}],
                ['path', {d: 'M19.5 8.5v7', class: 'ic-wave ic-wave-4'}],
            ],
        },
        'subtitles-style': {
            viewBox: '0 0 24 24',
            parts: [
                ['rect', {x: '3', y: '5', width: '18', height: '14', rx: '2.5', class: 'ic-frame'}],
                ['path', {d: 'M7 14h6.5', class: 'ic-bar ic-bar-1', pathLength: '1'}],
                ['path', {d: 'M16.5 8.2 17.2 10l1.8.7-1.8.7-.7 1.8-.7-1.8-1.8-.7 1.8-.7z', class: 'ic-spark-a'}],
            ],
        },
        'export-rocket': {
            viewBox: '0 0 24 24',
            parts: [
                ['path', {d: 'M4.5 14.5V18a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2v-3.5', class: 'ic-tray'}],
                ['g', {class: 'ic-arrow-up'}, [
                    ['path', {d: 'M12 14.5V4'}],
                    ['path', {d: 'm7.8 8.2 4.2-4.2 4.2 4.2'}],
                ]],
            ],
        },
        sliders: {
            viewBox: '0 0 24 24',
            parts: [
                ['path', {d: 'M4 7h16M4 12h16M4 17h16', class: 'ic-frame'}],
                ['circle', {cx: '9', cy: '7', r: '2', class: 'ic-slider-a'}],
                ['circle', {cx: '15.5', cy: '12', r: '2', class: 'ic-slider-b'}],
                ['circle', {cx: '10.5', cy: '17', r: '2', class: 'ic-slider-a'}],
            ],
        },
        'translate-book': {
            viewBox: '0 0 24 24',
            parts: [
                ['path', {d: 'M4.5 6.5h9M9 4.5v2c0 3.2-1.8 6-4.5 7.6', class: 'ic-bar ic-bar-1', pathLength: '1'}],
                ['path', {d: 'M6.8 9.2c1 1.7 2.4 3.2 4.2 4.3', class: 'ic-bar ic-bar-2', pathLength: '1'}],
                ['path', {d: 'm13.5 19.5 3.2-8.5 3.3 8.5m-5.5-2.6h4.5', class: 'ic-nudge-r'}],
            ],
        },
        'channel-preset': {
            viewBox: '0 0 24 24',
            parts: [
                ['path', {d: 'm12 3.8 8.2 4.2-8.2 4.2L3.8 8z', class: 'ic-layer-top'}],
                ['path', {d: 'm3.8 12.2 8.2 4.2 8.2-4.2', class: 'ic-layer-mid'}],
                ['path', {d: 'm3.8 16.4 8.2 4.2 8.2-4.2', class: 'ic-layer-bot'}],
            ],
        },
        'zap-bolt': {
            viewBox: '0 0 24 24',
            parts: [
                ['path', {d: 'M13.2 2.8 5 13.2h6.4L10.6 21.2 19 10.8h-6.4z', class: 'ic-bolt-flash'}],
            ],
        },
        'feather-balance': {
            viewBox: '0 0 24 24',
            parts: [
                ['circle', {cx: '12', cy: '12', r: '8.5', class: 'ic-frame'}],
                ['path', {d: 'M6.5 13c2-3.5 4.2-3.5 5.5 0s3.5 3.5 5.5 0', class: 'ic-wave-pulse'}],
            ],
        },
        'dot-minimal': {
            viewBox: '0 0 24 24',
            parts: [
                ['circle', {cx: '12', cy: '12', r: '8.2', class: 'ic-frame'}],
                ['circle', {cx: '12', cy: '12', r: '2.8', class: 'ic-pop'}],
            ],
        },
        'crop-reset': {
            viewBox: '0 0 24 24',
            parts: [
                ['g', {class: 'ic-spin'}, [
                    ['path', {d: 'M20 11a8 8 0 1 0 1.4 5'}],
                    ['path', {d: 'M20 4.8V11h-6.2'}],
                ]],
                ['rect', {x: '9.2', y: '9.2', width: '5.6', height: '5.6', rx: '1', class: 'ic-pop'}],
            ],
        },
        'arrow-left': {
            viewBox: '0 0 24 24',
            parts: [
                ['path', {d: 'M19 12H5.5m5.5-5.5L5.5 12l5.5 5.5', class: 'ic-nudge-l'}],
            ],
        },
        'draft-capcut': {
            viewBox: '0 0 24 24',
            parts: [
                ['rect', {x: '3.5', y: '5', width: '17', height: '14', rx: '2.5', class: 'ic-frame'}],
                ['path', {d: 'm9.2 9.5 5.8 2.5-5.8 2.5m0-5v5', class: 'ic-nudge-r'}],
                ['path', {d: 'M16.2 9v6', class: 'ic-pop'}],
            ],
        },
        'users-account': {
            viewBox: '0 0 24 24',
            parts: [
                ['circle', {cx: '12', cy: '8.5', r: '3.6', class: 'ic-pop'}],
                ['path', {d: 'M5 19.5c1.2-3.4 3.8-5 7-5s5.8 1.6 7 5', class: 'ic-frame'}],
            ],
        },
        'calendar-send': {
            viewBox: '0 0 24 24',
            parts: [
                ['rect', {x: '3.5', y: '5.5', width: '17', height: '15', rx: '2.5', class: 'ic-frame'}],
                ['path', {d: 'M8 3.5v3.5M16 3.5v3.5M3.5 10h17', class: 'ic-tray'}],
                ['path', {d: 'm10.5 15.2 5-2.2-2.2 5-.8-2z', class: 'ic-nudge-r'}],
            ],
        },
    };

    // Map known control IDs to their kinematic icon name when no inline SVG already lives in HTML.
    const BUTTON_ICON_MAP = {
        'prepare-btn': 'preview-load',
        'batch-queue-btn': 'layers-plus',
        'local-video-btn': 'folder',
        'local-batch-btn': 'layers-plus',
        'add-queue-btn': 'queue-add',
        'start-queue-btn': 'play-launch',
        'cancel-btn': 'stop-cancel',
        'clear-finished-btn': 'trash',
        'bulk-delete-btn': 'trash',
        'console-result-tab': 'check-circle',
        'editor-save-btn': 'save',
        'editor-render-btn': 'film-render',
        'editor-draft-btn': 'draft-capcut',
        'editor-empty-back-btn': 'arrow-left',
        'editor-srt-save-btn': 'save',
        'editor-suggest-hooks-btn': 'sparkles',
        'editor-refresh-project': 'refresh',
        'vfx-showcase-btn': 'zap-bolt',
        'setting-crop-reset-btn': 'crop-reset',
        'uploader-generate-metadata': 'sparkles',
        'uploader-save-metadata': 'save',
        'uploader-queue-submit': 'upload',
        'uploader-profiles-refresh': 'refresh',
        'uploader-queue-refresh': 'refresh',
        'uploader-queue-clear-finished': 'trash',
        'uploader-refresh-project': 'refresh',
        'health-btn': 'refresh',
    };

    let initialized = false;
    const listeners = [];

    function buildNode(spec) {
        const [tag, attrs = {}, children = []] = spec;
        const node = document.createElementNS(SVG_NS, tag);
        for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, String(v));
        for (const child of children) node.appendChild(buildNode(child));
        return node;
    }

    function create(name, extraClass = '') {
        const def = ICONS[name];
        if (!def || typeof document.createElementNS !== 'function') return null;
        const svg = document.createElementNS(SVG_NS, 'svg');
        svg.setAttribute('viewBox', def.viewBox || '0 0 24 24');
        svg.setAttribute('fill', def.fill || 'none');
        svg.setAttribute('stroke', 'currentColor');
        svg.setAttribute('stroke-width', def.strokeWidth || '1.7');
        svg.setAttribute('stroke-linecap', 'round');
        svg.setAttribute('stroke-linejoin', 'round');
        svg.setAttribute('aria-hidden', 'true');
        svg.setAttribute('class', `icon anim-icon anim-icon-${name}${extraClass ? ' ' + extraClass : ''}`);
        svg.dataset.animIcon = name;
        for (const part of def.parts) svg.appendChild(buildNode(part));
        return svg;
    }

    function replaceOrPrependIcon(el, name) {
        if (!el || !ICONS[name]) return null;
        const existing = el.querySelector?.(':scope > svg.anim-icon');
        if (existing && existing.dataset?.animIcon === name) return existing;
        const svg = create(name);
        if (!svg) return null;
        const oldSvg = el.querySelector?.(':scope > svg');
        if (oldSvg) oldSvg.replaceWith(svg);
        else el.prepend(svg);
        return svg;
    }

    function hydrateButton(button, forcedName) {
        if (!button) return null;
        const name = forcedName || button.dataset?.icon || BUTTON_ICON_MAP[button.id];
        if (!name || !ICONS[name]) return null;
        // Do not prepend icon while button shows a busy spinner wrapper.
        if (button.querySelector?.('.btn-busy-label')) return null;
        if (button.querySelector?.(':scope > svg.anim-icon')) return button.querySelector(':scope > svg.anim-icon');
        const svg = create(name);
        if (!svg) return null;
        button.prepend(svg);
        return svg;
    }

    function trigger(el) {
        if (document.documentElement.dataset.motion !== 'on') return;
        const icon = el?.matches?.('svg.anim-icon') ? el : el?.querySelector?.('svg.anim-icon, svg.icon');
        if (!icon?.classList) return;
        icon.classList.remove('is-icon-fired');
        // Force style flush so repeated clicks replay the finite kinematic pulse cleanly.
        void icon.getBoundingClientRect?.();
        icon.classList.add('is-icon-fired');
    }

    function hydrateAll(root = document) {
        if (!root?.querySelectorAll) return;
        // 1. Replace declarative SVG placeholders carrying data-anim-icon
        for (const slot of root.querySelectorAll('[data-anim-icon]')) {
            const name = slot.getAttribute('data-anim-icon');
            if (!name || !ICONS[name]) continue;
            if (slot.tagName.toLowerCase() === 'svg') {
                if (!slot.classList.contains('anim-icon')) {
                    const fresh = create(name, slot.getAttribute('class')?.replace(/\bicon\b/g, '').trim() || '');
                    if (fresh) slot.replaceWith(fresh);
                }
            } else {
                replaceOrPrependIcon(slot, name);
            }
        }
        // 2. Hydrate known interactive controls by ID
        for (const [id, name] of Object.entries(BUTTON_ICON_MAP)) {
            const btn = document.getElementById(id);
            if (btn) hydrateButton(btn, name);
        }
    }

    function listen(target, type, fn, opts) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, fn, opts);
        listeners.push(() => target.removeEventListener?.(type, fn, opts));
    }

    function init() {
        if (initialized) return;
        initialized = true;
        hydrateAll(document);
        listen(document, 'click', event => {
            const host = event.target?.closest?.('button, [role="tab"], [role="button"], summary');
            if (!host || host.disabled || host.getAttribute?.('aria-disabled') === 'true') return;
            trigger(host);
        }, true);
        listen(document, 'animationend', event => {
            const fired = event.target?.closest?.('svg.is-icon-fired');
            if (fired) fired.classList.remove('is-icon-fired');
        });
    }

    function destroy() {
        for (const off of listeners.splice(0)) off();
        initialized = false;
    }

    if (typeof document !== 'undefined') {
        if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, {once: true});
        else init();
    }

    window.VietSubIcons = {
        init, destroy, create, hydrateAll, hydrateButton, trigger,
        names: Object.keys(ICONS),
    };
})();
