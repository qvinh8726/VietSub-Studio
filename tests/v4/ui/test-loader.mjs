// Zero-dependency VM + lightweight DOM sandbox loader for VietSub v4 UI tests.
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const UI_SCRIPTS = [
    '../../../static/v4/contracts.js',
    '../../../static/v4/ui/v4-utils.js',
    '../../../static/v4/ui/v4-api.js',
    '../../../static/v4/ui/waveform-timeline.js',
    '../../../static/v4/ui/voice-cast-panel.js',
    '../../../static/v4/ui/zone-overlay.js',
    '../../../static/v4/ui/series-profile-manager.js',
    '../../../static/v4/ui/batch-render-queue.js',
    '../../../static/v4/ui/qc-panel.js',
    '../../../static/v4/ui/sakuga-motion-lab.js',
    '../../../static/v4/ui/v4-studio-shell.js',
];

export class FakeElement {
    constructor(tagName) {
        this.nodeType = 1;
        this.tagName = String(tagName || 'div').toUpperCase();
        this.children = [];
        this.parentNode = null;
        this.attributes = new Map();
        this.dataset = {};
        this.style = {};
        this.className = '';
        this.hidden = false;
        this.disabled = false;
        this.checked = false;
        this.value = '';
        this.tabIndex = -1;
        this.clientWidth = 800;
        this.clientHeight = 240;
        this._textContent = '';
        this._listeners = new Map();
        this.classList = {
            add: (...cls) => {
                const set = new Set(this.className.split(/\s+/).filter(Boolean));
                cls.forEach(c => set.add(c));
                this.className = [...set].join(' ');
            },
            remove: (...cls) => {
                const set = new Set(this.className.split(/\s+/).filter(Boolean));
                cls.forEach(c => set.delete(c));
                this.className = [...set].join(' ');
            },
            toggle: (c, force) => {
                const has = this.className.split(/\s+/).includes(c);
                const next = force === undefined ? !has : Boolean(force);
                if (next) this.classList.add(c); else this.classList.remove(c);
                return next;
            },
            contains: c => this.className.split(/\s+/).includes(c),
        };
    }

    get textContent() {
        if (this.children.length === 0) return this._textContent;
        return this.children.map(c => c.textContent ?? '').join('');
    }

    set textContent(val) {
        this._textContent = String(val ?? '');
        this.children = [];
    }

    get firstChild() { return this.children[0] || null; }

    appendChild(child) {
        if (!child) return child;
        child.parentNode = this;
        this.children.push(child);
        return child;
    }

    removeChild(child) {
        const idx = this.children.indexOf(child);
        if (idx >= 0) {
            this.children.splice(idx, 1);
            child.parentNode = null;
        }
        return child;
    }

    replaceChildren(...nodes) {
        for (const c of this.children) c.parentNode = null;
        this.children = [];
        this._textContent = '';
        for (const n of nodes) this.appendChild(n);
    }

    remove() {
        if (this.parentNode) this.parentNode.removeChild(this);
    }

    setAttribute(name, value) { this.attributes.set(name, String(value)); }
    getAttribute(name) { return this.attributes.has(name) ? this.attributes.get(name) : null; }

    addEventListener(type, fn) {
        if (!this._listeners.has(type)) this._listeners.set(type, new Set());
        this._listeners.get(type).add(fn);
    }

    removeEventListener(type, fn) {
        this._listeners.get(type)?.delete(fn);
    }

    dispatchEvent(event) {
        const ev = event && typeof event === 'object' ? event : {type: String(event)};
        ev.target = ev.target || this;
        ev.preventDefault = ev.preventDefault || (() => {});
        ev.stopPropagation = ev.stopPropagation || (() => {});
        for (const fn of [...(this._listeners.get(ev.type) || [])]) fn(ev);
    }

    click() {
        this.dispatchEvent({type: 'click'});
    }

    focus() {}

    getBoundingClientRect() {
        return {left: 0, top: 0, width: this.clientWidth, height: this.clientHeight, right: this.clientWidth, bottom: this.clientHeight};
    }

    getContext() {
        if (this.tagName !== 'CANVAS') return null;
        return {
            save() {}, restore() {}, scale() {}, fillRect() {}, strokeRect() {},
            beginPath() {}, moveTo() {}, lineTo() {}, closePath() {}, stroke() {},
            fill() {}, fillText() {}, rect() {}, clip() {},
        };
    }

    findAll(predicate) {
        const res = [];
        const walk = node => {
            if (node.nodeType === 1 && predicate(node)) res.push(node);
            for (const c of node.children || []) walk(c);
        };
        walk(this);
        return res;
    }
}

export class FakeTextNode {
    constructor(text) {
        this.nodeType = 3;
        this.textContent = String(text ?? '');
        this.parentNode = null;
    }
}

export function createFakeDocument() {
    const body = new FakeElement('body');
    return {
        body,
        createElement: tag => new FakeElement(tag),
        createTextNode: text => new FakeTextNode(text),
        querySelector: () => null,
    };
}

export function loadV4UiEnvironment(extraGlobals = {}) {
    const document = createFakeDocument();
    const win = {
        document,
        devicePixelRatio: 2,
        innerWidth: 1440,
        innerHeight: 900,
        addEventListener() {},
        removeEventListener() {},
        ...extraGlobals,
    };
    const sandbox = {
        window: win,
        globalThis: win,
        document,
        console,
        setTimeout,
        clearTimeout,
        URL,
        URLSearchParams,
        Blob,
        TextDecoder,
        AbortController,
        Float32Array,
        Uint8Array,
        ArrayBuffer,
        DataView,
        Math,
        Date,
        JSON,
        Number,
        String,
        Boolean,
        Array,
        Object,
        Map,
        Set,
        RegExp,
        Error,
        Promise,
        performance: {now: () => Date.now()},
        requestAnimationFrame: () => 0,
        cancelAnimationFrame: () => {},
        ...extraGlobals,
    };
    sandbox.globalThis = sandbox;
    sandbox.window = win;

    for (const relPath of UI_SCRIPTS) {
        const url = new URL(relPath, import.meta.url);
        const code = readFileSync(url, 'utf8');
        vm.runInNewContext(code, sandbox, {filename: relPath});
    }

    return {
        window: win,
        document,
        contracts: win.VietSubV4Contracts,
        ui: win.VietSubV4UI,
        modules: win.VietSubV4UIModules,
    };
}
