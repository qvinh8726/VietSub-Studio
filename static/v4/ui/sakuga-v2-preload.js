/* VietSub Studio v4.1.0 — Sakuga VFX v2 CSP-Safe Preload Bridge.
 * Loaded immediately before unmodified upstream `static/v4/vendor/sakuga/core.js`.
 *
 * Responsibilities:
 * 1. Keeps strict `style-src 'self'` CSP with zero `'unsafe-inline'` by converting
 *    upstream core's single `<style>` injection (`canvas.sakuga-fx`) into a
 *    Constructable Stylesheet (`document.adoptedStyleSheets`).
 * 2. Wraps `matchMedia('(prefers-reduced-motion: reduce)')` strictly for Sakuga v2
 *    so the master toggle ("Hiệu ứng Sakuga VFX") toggles `SakugaFX.calm` in real
 *    time while always honoring OS `prefers-reduced-motion: reduce`.
 * 3. Never touches any upstream vendor file; zero innerHTML, zero inline styles.
 */
(() => {
    'use strict';

    const root = typeof window !== 'undefined' ? window : globalThis;
    const STORAGE_KEY = 'vietsub_sakuga_v2_enabled';

    function readSavedEnabled() {
        try {
            const raw = root.localStorage?.getItem(STORAGE_KEY);
            if (raw === 'false' || raw === '0') return false;
            return true; // Default ON (Full Sakuga VFX v2)
        } catch (_) {
            return true;
        }
    }

    function writeSavedEnabled(enabled) {
        try {
            root.localStorage?.setItem(STORAGE_KEY, enabled ? 'true' : 'false');
        } catch (_) {
            // Ignore private-mode storage restrictions
        }
    }

    let masterEnabled = readSavedEnabled();
    let bootCanvasForceActive = true; // Active only for the synchronous core.js canvas claim
    const reducedListeners = new Set();

    const nativeMatchMedia = typeof root.matchMedia === 'function'
        ? root.matchMedia.bind(root)
        : null;
    const realReducedMql = nativeMatchMedia
        ? nativeMatchMedia('(prefers-reduced-motion: reduce)')
        : {matches: false, media: '(prefers-reduced-motion: reduce)', addEventListener() {}, removeEventListener() {}};

    function effectiveCalm() {
        if (bootCanvasForceActive) return false;
        return Boolean(realReducedMql.matches) || !masterEnabled;
    }

    function emitCalmChange() {
        const calm = effectiveCalm();
        const event = {matches: calm, media: '(prefers-reduced-motion: reduce)'};
        for (const fn of [...reducedListeners]) {
            try {
                if (typeof fn === 'function') fn(event);
                else if (fn && typeof fn.handleEvent === 'function') fn.handleEvent(event);
            } catch (_) {
                // Isolate listener failure
            }
        }
    }

    if (typeof realReducedMql.addEventListener === 'function') {
        realReducedMql.addEventListener('change', emitCalmChange);
    } else if (typeof realReducedMql.addListener === 'function') {
        realReducedMql.addListener(emitCalmChange);
    }

    // Intercept matchMedia ONLY while core.js executes so core.js binds to our controlled proxy.
    let interceptingCore = true;
    if (nativeMatchMedia) {
        root.matchMedia = function patchedMatchMedia(query) {
            if (interceptingCore && String(query || '').trim() === '(prefers-reduced-motion: reduce)') {
                return {
                    get matches() { return effectiveCalm(); },
                    media: '(prefers-reduced-motion: reduce)',
                    addEventListener(type, fn) {
                        if (type === 'change' && fn) reducedListeners.add(fn);
                    },
                    removeEventListener(type, fn) {
                        if (type === 'change' && fn) reducedListeners.delete(fn);
                    },
                    addListener(fn) { if (fn) reducedListeners.add(fn); },
                    removeListener(fn) { if (fn) reducedListeners.delete(fn); },
                };
            }
            return nativeMatchMedia(query);
        };
    }

    // Intercept head.append ONLY for core.js's `<style>` block so `style-src 'self'` sees zero inline `<style>`.
    const doc = root.document;
    const nativeHeadAppend = doc && doc.head && typeof doc.head.append === 'function'
        ? doc.head.append.bind(doc.head)
        : null;

    if (nativeHeadAppend) {
        doc.head.append = function cspSafeHeadAppend(...nodes) {
            if (interceptingCore) {
                const kept = [];
                for (const node of nodes) {
                    const isSakugaStyle = node && node.nodeType === 1 && node.tagName === 'STYLE'
                        && typeof node.textContent === 'string'
                        && node.textContent.includes('canvas.sakuga-fx');
                    if (isSakugaStyle) {
                        if (typeof CSSStyleSheet === 'function' && 'adoptedStyleSheets' in doc) {
                            try {
                                const sheet = new CSSStyleSheet();
                                sheet.replaceSync(node.textContent);
                                doc.adoptedStyleSheets = [...doc.adoptedStyleSheets, sheet];
                            } catch (_) {
                                // External sakuga-v2-theme.css already defines these rules as fallback
                            }
                        }
                    } else {
                        kept.push(node);
                    }
                }
                if (!kept.length) return;
                return nativeHeadAppend(...kept);
            }
            return nativeHeadAppend(...nodes);
        };
    }

    root.SakugaV2Preload = {
        STORAGE_KEY,
        finishCoreBoot() {
            interceptingCore = false;
            if (nativeMatchMedia) root.matchMedia = nativeMatchMedia;
            if (nativeHeadAppend && doc && doc.head) doc.head.append = nativeHeadAppend;
        },
        finishCanvasClaim() {
            bootCanvasForceActive = false;
            emitCalmChange();
        },
        isMasterEnabled() {
            return masterEnabled;
        },
        isOsReducedMotion() {
            return Boolean(realReducedMql.matches);
        },
        isActive() {
            return !effectiveCalm();
        },
        setMasterEnabled(next, {persist = true} = {}) {
            masterEnabled = Boolean(next);
            if (persist) writeSavedEnabled(masterEnabled);
            if (doc && doc.documentElement) {
                doc.documentElement.dataset.sakugaV2 = masterEnabled && !realReducedMql.matches ? 'on' : 'off';
            }
            emitCalmChange();
            return masterEnabled;
        },
        subscribe(fn) {
            if (typeof fn !== 'function') return () => {};
            reducedListeners.add(fn);
            return () => reducedListeners.delete(fn);
        },
    };

    if (doc && doc.documentElement) {
        doc.documentElement.dataset.sakugaV2 = masterEnabled && !realReducedMql.matches ? 'on' : 'off';
    }
})();
