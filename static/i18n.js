/* Interface strings. Each catalog in static/locales/<language>.js registers itself here; Vietnamese is the
   language the interface is written in and the fallback for a key another catalog lacks.

   The page runs in one language, the one in <html lang>: the server renders it from the saved setting.
   Switching language loads the page again in the new language (see switchLanguage in app.js), so every
   view, including what the scripts build later, comes out in that language with nothing left over.

   Markup keeps its Vietnamese text. data-i18n lists the catalog keys of an element's own text nodes, in order,
   separated by "|"; data-i18n-attr lists attribute keys as "title:key;aria-label:key". */
(() => {
    'use strict';
    const FALLBACK = 'vi';
    const catalogs = Object.create(null);
    const root = typeof document === 'undefined' ? null : document.documentElement;
    let language = String(root?.lang || FALLBACK).toLowerCase();
    let applied = language === FALLBACK;

    function entry(lang, key) {
        const catalog = catalogs[lang];
        return catalog && Object.hasOwn(catalog, key) ? catalog[key] : undefined;
    }

    // A message is a string, or {one, other} where English needs a plural; {name} is filled from params.
    function render(message, params, lang) {
        if (message && typeof message === 'object') {
            const count = Number(params?.count);
            const form = Number.isFinite(count) && typeof Intl !== 'undefined' ? new Intl.PluralRules(lang).select(count) : 'other';
            message = message[form] ?? message.other;
        }
        if (typeof message !== 'string') return undefined;
        return params ? message.replace(/\{(\w+)\}/g, (match, name) => Object.hasOwn(params, name) ? String(params[name]) : match) : message;
    }

    function t(key, params) {
        const own = entry(language, key);
        if (own !== undefined) return render(own, params, language);
        const fallback = entry(FALLBACK, key);
        return fallback === undefined ? key : render(fallback, params, FALLBACK);
    }

    // Text still showing `from` is replaced; text a script has already changed is left alone.
    function translateElement(element, from) {
        const keys = element.getAttribute('data-i18n');
        if (keys) {
            const list = keys.split('|');
            let index = 0;
            for (const node of element.childNodes) {
                if (node.nodeType !== 3 || !node.nodeValue.trim()) continue;
                const key = list[index++];
                if (!key) continue;
                const before = render(entry(from, key), null, from);
                if (before !== undefined && node.nodeValue.trim() !== before.trim()) continue;
                const value = node.nodeValue;
                node.nodeValue = value.match(/^\s*/)[0] + t(key) + value.match(/\s*$/)[0];
            }
        }
        const attributes = element.getAttribute('data-i18n-attr');
        if (!attributes) return;
        for (const pair of attributes.split(';')) {
            const [name, key] = pair.split(':');
            if (!name || !key) continue;
            const before = render(entry(from, key), null, from);
            const current = name === 'value' && 'value' in element ? element.value : element.getAttribute(name);
            if (before !== undefined && current !== before) continue;
            const translated = t(key);
            element.setAttribute(name, translated);
            if (name === 'value' && 'value' in element) element.value = translated;
        }
    }

    function apply(scope = document, from = FALLBACK) {
        if (!scope?.querySelectorAll) return;
        for (const element of scope.querySelectorAll('[data-i18n], [data-i18n-attr]')) translateElement(element, from);
    }

    function reveal() {
        if (root?.dataset) root.dataset.i18nPending = 'false';
    }

    function applyOnce() {
        if (applied || !catalogs[language]) return;
        applied = true;
        apply(document, FALLBACK);
        reveal();
    }

    function register(lang, messages) {
        catalogs[String(lang).toLowerCase()] = Object.freeze({...messages});
        applyOnce();
    }

    // Used by tests and tools; the app itself changes language by loading the page again.
    function setLanguage(next) {
        next = String(next || '').toLowerCase();
        if (!catalogs[next] || next === language) return false;
        const previous = language;
        language = next;
        applied = true;
        if (root) root.lang = next;
        apply(typeof document === 'undefined' ? null : document, previous);
        return true;
    }

    if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
        // A language without a catalog falls back to Vietnamese, which the markup already shows.
        document.addEventListener('DOMContentLoaded', () => {
            if (!catalogs[language]) { language = FALLBACK; if (root) root.lang = FALLBACK; }
            applyOnce();
            reveal();
        });
    }

    window.VietSubI18n = Object.freeze({t, register, apply, setLanguage,
        language: () => language, languages: () => Object.keys(catalogs), has: key => entry(FALLBACK, key) !== undefined});
})();
