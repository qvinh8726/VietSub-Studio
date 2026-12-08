import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import vm from 'node:vm';

const source = readFileSync(new URL('../../static/animated-icons.js', import.meta.url), 'utf8');
const SVG_NS = 'http://www.w3.org/2000/svg';

function makeNode(tag, ns = null) {
    const attrs = {};
    const classes = new Set();
    const node = {
        tagName: tag.toUpperCase(),
        namespaceURI: ns,
        attributes: attrs,
        dataset: {},
        children: [],
        parentElement: null,
        id: '',
        setAttribute(name, value) {
            attrs[name] = String(value);
            if (name === 'class') {
                classes.clear();
                for (const part of String(value).split(/\s+/).filter(Boolean)) classes.add(part);
            }
            if (name.startsWith('data-')) {
                this.dataset[name.slice(5).replace(/-([a-z])/g, (_, x) => x.toUpperCase())] = String(value);
            }
        },
        getAttribute(name) { return attrs[name] ?? null; },
        classList: {
            add: c => classes.add(c),
            remove: c => classes.delete(c),
            contains: c => classes.has(c),
        },
        appendChild(child) { child.parentElement = this; this.children.push(child); return child; },
        prepend(child) { child.parentElement = this; this.children.unshift(child); },
        replaceWith(other) {
            if (!this.parentElement) return;
            const idx = this.parentElement.children.indexOf(this);
            if (idx >= 0) {
                other.parentElement = this.parentElement;
                this.parentElement.children.splice(idx, 1, other);
            }
        },
        matches(selector) {
            if (selector.includes('svg.is-icon-fired')) return this.tagName === 'SVG' && classes.has('is-icon-fired');
            if (selector.includes('svg.anim-icon')) return this.tagName === 'SVG' && classes.has('anim-icon');
            if (selector.includes('button')) return this.tagName === 'BUTTON';
            return false;
        },
        closest(selector) {
            let cur = this;
            while (cur) {
                if (cur.matches(selector)) return cur;
                cur = cur.parentElement;
            }
            return null;
        },
        querySelector(selector) {
            if (selector === '.btn-busy-label') return this.children.find(c => c.classList.contains('btn-busy-label')) || null;
            if (selector.includes('svg.anim-icon')) return this.children.find(c => c.tagName === 'SVG' && c.classList.contains('anim-icon')) || null;
            if (selector.includes('svg')) return this.children.find(c => c.tagName === 'SVG') || null;
            return null;
        },
        getBoundingClientRect() { return {left: 0, top: 0, width: 20, height: 20}; },
    };
    return node;
}

function harness() {
    const listeners = new Map();
    const byId = new Map();
    const document = {
        readyState: 'complete',
        documentElement: {dataset: {motion: 'on'}},
        createElementNS(ns, tag) { return makeNode(tag, ns); },
        getElementById(id) { return byId.get(id) || null; },
        querySelectorAll() { return []; },
        addEventListener(type, fn) { const list = listeners.get(type) || []; list.push(fn); listeners.set(type, list); },
        removeEventListener(type, fn) {
            const list = listeners.get(type) || [];
            const idx = list.indexOf(fn);
            if (idx >= 0) list.splice(idx, 1);
        },
        emit(type, event) { for (const fn of [...(listeners.get(type) || [])]) fn(event); },
    };
    const window = {};
    const context = vm.createContext({document, window, console});
    vm.runInContext(source, context, {filename: 'static/animated-icons.js'});
    return {icons: window.VietSubIcons, document, byId, listeners};
}

test('animated-icons uses zero timers/observers and builds valid CSP-safe SVGs for every catalog icon', () => {
    assert.doesNotMatch(source, /\b(?:setInterval|setTimeout|MutationObserver|ResizeObserver)\s*\(/);
    const h = harness();
    assert.ok(h.icons.names.length >= 43, 'icon library covers full studio workbench including Edit & Settings');
    for (const required of ['frame-mask', 'audio-wave', 'subtitles-style', 'export-rocket', 'sliders', 'translate-book', 'channel-preset', 'zap-bolt', 'feather-balance', 'dot-minimal', 'crop-reset', 'arrow-left', 'draft-capcut', 'users-account', 'calendar-send']) {
        assert.ok(h.icons.names.includes(required), `missing required kinematic icon: ${required}`);
    }
    for (const name of h.icons.names) {
        const svg = h.icons.create(name);
        assert.ok(svg, name);
        assert.equal(svg.namespaceURI, SVG_NS, name);
        assert.equal(svg.getAttribute('aria-hidden'), 'true', name);
        assert.equal(svg.getAttribute('style'), null, `${name} must not emit inline style`);
        assert.ok(svg.children.length > 0, `${name} must contain kinematic sub-shapes`);
    }
    assert.equal(h.icons.create('non-existent'), null);
});

test('hydrateButton preserves busy labels, avoids duplicate SVGs, and trigger cleans up on animationend', () => {
    const h = harness();
    const btn = makeNode('button');
    btn.id = 'prepare-btn';
    const first = h.icons.hydrateButton(btn);
    assert.ok(first);
    assert.equal(btn.children.length, 1);
    assert.equal(h.icons.hydrateButton(btn), first, 'second hydrateButton reuses existing SVG');

    h.icons.trigger(btn);
    assert.equal(first.classList.contains('is-icon-fired'), true);
    const childShape = first.children[0];
    h.document.emit('animationend', {target: childShape});
    assert.equal(first.classList.contains('is-icon-fired'), false, 'bubbled animationend clears fired class');

    const busyBtn = makeNode('button');
    busyBtn.id = 'start-queue-btn';
    const busy = makeNode('span'); busy.setAttribute('class', 'btn-busy-label');
    busyBtn.appendChild(busy);
    assert.equal(h.icons.hydrateButton(busyBtn), null, 'busy spinner button skips icon injection');

    h.icons.destroy();
    for (const list of h.listeners.values()) assert.equal(list.length, 0);
});
