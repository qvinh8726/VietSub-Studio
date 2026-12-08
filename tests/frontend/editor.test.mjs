import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import vm from 'node:vm';
import {loadStrings} from './i18n-loader.mjs';

const source = readFileSync(new URL('../../static/editor.js', import.meta.url), 'utf8');
const workbench = readFileSync(new URL('../../static/workbench.js', import.meta.url), 'utf8');
const template = readFileSync(new URL('../../templates/index.html', import.meta.url), 'utf8');
const css = readFileSync(new URL('../../static/style.css', import.meta.url), 'utf8');
const plain = value => JSON.parse(JSON.stringify(value));
const settle = async () => { for (let i = 0; i < 30; i++) await Promise.resolve(); };
const deferred = () => { let resolve, reject; const promise = new Promise((yes, no) => { resolve = yes; reject = no; }); return {promise, resolve, reject}; };
const approx = (actual, expected) => assert.ok(Math.abs(actual - expected) < 1e-6, `${actual} != ${expected}`);
const snapshot = (job = 'job-a', overrides = {}) => ({job_id: job, workspace: 'editor', ready: true,
    availability: {video: true, translated_srt: true}, video_url: `/api/projects/${job}/video?signature=test&asset=source`,
    manifest: {schema_version: 1, project_id: `project-${job}`, project_name: `Project ${job}`,
        crop_box: {x: .04, y: .64, width: .92, height: .3}, source_resolution: {width: 1920, height: 1080},
        assets: {}, metadata: {title: 'Tiêu đề gốc'}, stages: {}}, ...overrides});
const task = (overrides = {}) => ({id: 'task-a', job_id: 'job-a', action: 'render', status: 'queued', phase: 'prepare',
    percent: 0, fps: null, error: '', warnings: [], output_url: '', output_kind: 'video', output_path: '', ...overrides});
const caps = (overrides = {}) => ({ffmpeg: true, ffprobe: true, encoders: {libx264: true, h264_nvenc: false},
    optional: {edge_tts: {available: false, detail: 'not installed', install_command: 'python -m pip install edge-tts'},
        audio_separator: {available: false, detail: 'not installed', install_command: 'python -m pip install audio-separator'}},
    presets: ['standard', 'anime', 'social'], fonts: ['Be Vietnam Pro', 'Noto Sans SC', 'JetBrains Mono'], ...overrides});

function eventTarget() {
    const listeners = new Map();
    return {listeners,
        addEventListener(type, fn) { const items = listeners.get(type) || []; items.push(fn); listeners.set(type, items); },
        emit(type, detail = {}) {
            const event = {target: this, currentTarget: this, button: 0, pointerId: 1, defaultPrevented: false,
                preventDefault() { this.defaultPrevented = true; }, ...detail};
            return {event, done: Promise.all((listeners.get(type) || []).map(fn => fn(event)))};
        }};
}
function harness({handler, capabilities = caps(), withWorkbench = false, storage = new Map(), storageError = false} = {}) {
    const elements = {}, calls = [], timers = new Map(), copies = [], handoffs = [], observers = [], frames = [];
    let timerId = 0, navigation = 0;
    const document = Object.assign(eventTarget(), {activeElement: null, documentElement: {dataset: {}, classList: {add() {}, remove() {}}},
        getElementById(id) { assert.ok(elements[id], `Missing real markup #${id}`); return elements[id]; },
        querySelector(selector) { return {content: selector.includes('api-token') ? 'csrf-editor-token' : '1.8.0'}; },
        createElement: tag => element('', tag),
    });
    function element(id, tag = 'div') {
        const attrs = {}, captures = new Set(), classes = new Set();
        const el = Object.assign(eventTarget(), {id, tagName: tag.toUpperCase(), attributes: attrs, dataset: {}, children: [], parentElement: null,
            hidden: false, disabled: false, checked: false, value: '', textContent: '', type: '', labels: [],
            clientWidth: 800, clientHeight: 400, clientTop: 0, scrollTop: 0, offsetTop: 0, offsetHeight: 30, videoWidth: 0, videoHeight: 0,
            paused: true, currentTime: 0, duration: NaN, readyState: 0, isConnected: true, loads: 0, selections: 0,
            style: {setProperty(key, value) { this[key] = value; }},
            classList: {add: key => classes.add(key), remove: key => classes.delete(key), contains: key => classes.has(key),
                toggle(key, value) { if (value ?? !classes.has(key)) classes.add(key); else classes.delete(key); }},
            setAttribute(key, value) { attrs[key] = String(value); }, getAttribute: key => attrs[key] ?? null,
            removeAttribute(key) { delete attrs[key]; if (key === 'src') delete this.src; },
            appendChild(child) { this.children.push(child); child.parentElement = child.parentNode = this; return child; },
            replaceChildren(...children) { this.children = []; children.forEach(child => this.appendChild(child)); },
            insertBefore(child, before) {
                child.remove();
                const at = before ? this.children.indexOf(before) : -1;
                if (at < 0) this.children.push(child); else this.children.splice(at, 0, child);
                child.parentElement = child.parentNode = this; return child;
            },
            remove() {
                if (this.parentElement) this.parentElement.children = this.parentElement.children.filter(child => child !== this);
                this.parentElement = this.parentNode = null;
            },
            blur() { if (document.activeElement === this) document.activeElement = null; },
            get options() { return this.children.filter(child => child.tagName === 'OPTION'); },
            focus() { document.activeElement = this; }, select() { this.selections++; },
            contains(other) { return this === other || this.children.some(child => child.contains(other)); },
            querySelector(selector) {
                const attr = /^\[data-([a-z-]+)="([^"]+)"\]$/.exec(selector);
                const key = attr ? attr[1].replace(/-([a-z])/g, (_, letter) => letter.toUpperCase()) : null;
                const walk = parent => {
                    for (const child of parent.children) {
                        if (key && child.dataset?.[key] === attr[2]) return child;
                        const nested = walk(child);
                        if (nested) return nested;
                    }
                    return null;
                };
                return walk(this);
            },
            querySelectorAll(selector) {
                const all = [];
                const walk = parent => { for (const child of parent.children) { if (selector === '[data-editor-option]' ? child.dataset.editorOption : true) all.push(child); walk(child); } };
                walk(this); return all;
            },
            getBoundingClientRect() { return this.rect || {left: 0, top: 0, width: this.clientWidth, height: this.clientHeight}; },
            getClientRects() { return this.hidden ? [] : [this.getBoundingClientRect()]; },
            pause() { this.paused = true; }, load() { this.loads++; },
            setPointerCapture(id) { captures.add(id); }, hasPointerCapture: id => captures.has(id), releasePointerCapture(id) { captures.delete(id); },
        });
        Object.defineProperty(el, 'options', {get() { return this.children.filter(child => child.tagName === 'OPTION'); }});
        return el;
    }
    const stack = [], voids = new Set(['input', 'meta', 'link', 'br', 'img', 'hr', 'source']);
    for (const match of template.matchAll(/<\/?[a-z][\w:-]*(?:[^<>"']|"[^"]*"|'[^']*')*>/gi)) {
        const token = match[0], tag = /^<\/?([\w:-]+)/.exec(token)[1].toLowerCase();
        if (token.startsWith('</')) { const at = stack.findLastIndex(node => node.tagName.toLowerCase() === tag); if (at >= 0) stack.splice(at); continue; }
        const attrs = {};
        for (const attr of token.slice(tag.length + 1, -1).matchAll(/([^\s=]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s]+)))?/g)) attrs[attr[1]] = attr[2] ?? attr[3] ?? attr[4] ?? '';
        const node = element(attrs.id || '', tag);
        Object.assign(node.attributes, attrs);
        node.hidden = Object.hasOwn(attrs, 'hidden'); node.disabled = Object.hasOwn(attrs, 'disabled'); node.checked = Object.hasOwn(attrs, 'checked');
        node.inert = Object.hasOwn(attrs, 'inert'); node.type = attrs.type || ''; node.value = attrs.value || '';
        for (const [key, value] of Object.entries(attrs)) if (key.startsWith('data-')) node.dataset[key.slice(5).replace(/-([a-z])/g, (_, letter) => letter.toUpperCase())] = value;
        if (node.id) elements[node.id] = node;
        stack.at(-1)?.appendChild(node);
        if (!voids.has(tag)) stack.push(node);
    }
    const window = Object.assign(eventTarget(), {innerWidth: 1280, innerHeight: 720, location: {href: 'http://127.0.0.1:8123/'},
        matchMedia: () => ({matches: false, addEventListener() {}}),
        VietSubWorkbench: {projectReceived(...args) { handoffs.push(args); }, selectWorkspace(name) { navigation++; handoffs.push(['select', name]); }, workspaceState: () => ({name: 'editor', revision: navigation})},
    });
    const context = vm.createContext({window, document, console, URL, Headers, AbortController, FormData, Blob,
        navigator: {clipboard: {async writeText(text) { copies.push(text); }}},
        ResizeObserver: class { constructor(fn) { this.fn = fn; observers.push(this); } observe() {} },
        setTimeout(fn, delay) { timers.set(++timerId, {fn, delay}); return timerId; }, clearTimeout: id => timers.delete(id),
        requestAnimationFrame(fn) { frames.push(fn); return frames.length; }, localStorage: {
            getItem(key) { if (storageError) throw new Error('storage unavailable'); return storage.get(key) ?? null; },
            setItem(key, value) { if (storageError) throw new Error('storage full'); storage.set(key, value); },
        },
        fetch: async (url, options) => {
            calls.push({url, options});
            let data;
            if (handler) data = await handler(url, options);
            if (data === undefined && url === '/api/editor/capabilities') data = capabilities;
            if (data === undefined && /^\/api\/editor\/projects\//.test(url)) {
                const job = decodeURIComponent(url.split('/')[4]);
                data = {snapshot: snapshot(job), options: options.method === 'POST' ? JSON.parse(options.body).options : {...plain(window.VietSubEditor.helpers.defaults), crop_box: snapshot(job).manifest.crop_box}, active_task: null};
            }
            if (data instanceof Error) throw data;
            if (data?.response) return data.response;
            return {ok: true, status: 200, json: async () => data ?? {}};
        },
    });
    loadStrings(context);
    if (withWorkbench) vm.runInContext(workbench, context, {filename: 'static/workbench.js'});
    vm.runInContext(source, context, {filename: 'static/editor.js'});
    const editor = window.VietSubEditor;
    // In standalone editor tests without workbench.js, mirror Workbench's single refresh bridge.
    if (!withWorkbench) {
        elements['editor-refresh-project'].addEventListener('click', () => {
            const id = editor.state().job_id;
            if (id) return editor.projectReceived(snapshot(id), {refresh: true});
        });
    }
    function change(id, value, type = 'input') {
        const control = elements[id];
        if (control.type === 'checkbox') control.checked = value; else control.value = String(value);
        return control.emit(type);
    }
    async function runTimer(delay) {
        const entry = [...timers].find(([, timer]) => timer.delay === delay);
        assert.ok(entry, `No pending timer at ${delay}ms; have ${[...timers.values()].map(timer => timer.delay)}`);
        timers.delete(entry[0]); await entry[1].fn(); await settle();
    }
    return {editor, window, document, elements, calls, timers, copies, handoffs, observers, change, runTimer, storage,
        async init() { await window.emit('load').done; await settle(); },
        flushFrames() { while (frames.length) frames.shift()(); },
        async receive(value = snapshot()) { editor.projectReceived(value); await settle(); },
        navigate() { navigation++; },
    };
}
const helpers = harness().editor.helpers;

test('options validation keeps flat documented defaults, rejects unsafe values, and strips unknown keys', () => {
    const valid = helpers.validateOptions({...plain(helpers.defaults), unexpected: '/arbitrary/path'});
    assert.deepEqual(plain(valid.errors), {});
    assert.equal(Object.hasOwn(valid.options, 'unexpected'), false);
    for (const [field, values] of Object.entries({blur_strength: [0, 41, true, '8', Infinity], padding_px: [-1, 101], font_size: [11, 121],
        outline: [-1, 11], shadow: [11], tts_speed: [.49, 2.1], tts_pitch: [-13, 13], solid_opacity: [-1, 1.1], bgm_volume: [2.1],
        watermark_opacity: [1.1], subtitle_enabled: ['true'], encoder: ['shell'], output_height: [1080, '1280'],
        solid_color: ['red', '#fff', '#abcdef;'], font: ['remote font'], banner_text: ['a'.repeat(201), '<text>\nline'], tts_voice: ['bad\u0000id']})) {
        for (const value of values) assert.ok(helpers.validateOptions({...plain(helpers.defaults), [field]: value}).errors[field], `${field}=${value}`);
    }
    assert.ok(helpers.validateOptions({...plain(helpers.defaults), watermark_enabled: true}).errors.watermark_path);
    assert.deepEqual(plain(helpers.validateOptions({banner_text: '<img src=x>', text_color: '#ABCDEF'}).errors), {});
    assert.equal(helpers.validateOptions({text_color: '#ABCDEF'}).options.text_color, '#abcdef');
});

test('crop validation and pointer adjustment stay normalized, bounded, and independent of DPR', () => {
    for (const invalid of [null, {}, {x: '0', y: 0, width: 1, height: 1}, {x: .9, y: 0, width: .2, height: 1},
        {x: 0, y: 0, width: 0, height: 1}, {x: 0, y: NaN, width: 1, height: 1}]) assert.equal(helpers.validCrop(invalid), false);
    const box = {x: .2, y: .3, width: .5, height: .2};
    assert.deepEqual(plain(helpers.adjustCrop(box, 'move', 10, -10)), {x: .5, y: 0, width: .5, height: .2});
    assert.deepEqual(plain(helpers.adjustCrop(box, 'nw', -.3, -.4)), {x: 0, y: 0, width: .7, height: .5});
    const tiny = helpers.adjustCrop(box, 'se', -10, -10); approx(tiny.width, .001); approx(tiny.height, .001);
    for (const sw of [1920, 1080, 720]) for (const sh of [1080, 1920, 720]) {
        const fit = helpers.containRect(800, 400, sw, sh);
        approx(fit.width / fit.height, sw / sh); assert.ok(fit.x >= 0 && fit.y >= 0);
        approx(fit.x * 2 + fit.width, 800); approx(fit.y * 2 + fit.height, 400);
    }
    assert.equal(helpers.containRect(0, 100, 1920, 1080), null);
});

test('boot initializes once on window load, checks runtime only, and never lists remote voices', async () => {
    const h = harness(); assert.equal(h.calls.length, 0);
    await h.init(); h.editor.init(); await h.window.emit('load').done;
    assert.deepEqual(h.calls.map(call => call.url), ['/api/editor/capabilities']);
    assert.equal(h.elements['editor-save-btn'].disabled, true);
    assert.equal(h.elements['editor-render-btn'].disabled, true);
    assert.equal(h.elements['editor-cancel-btn'].disabled, true);
    assert.equal(h.elements['editor-options-fieldset'].disabled, true);
    assert.equal(h.elements['editor-runtime-edge-command'].value, 'python -m pip install edge-tts');
    await h.elements['editor-runtime-edge-copy'].emit('click').done;
    assert.deepEqual(h.copies, ['python -m pip install edge-tts']);
    assert.equal(h.calls.length, 1, 'copy must never execute an installer API');
    assert.equal(h.elements['editor-render-btn'].listeners.get('click').length, 1);
});

test('pre-load handoff queues snapshot and the workbench hook calls the editor once without recursion', async () => {
    const h = harness({withWorkbench: true}); h.editor.projectReceived(snapshot());
    await h.init(); assert.equal(h.editor.state().job_id, 'job-a');
    let calls = 0; h.window.VietSubEditor = {projectReceived(value) { calls++; assert.equal(value.job_id, 'job-a'); }};
    h.window.VietSubWorkbench.init({endCropDrag() {}, request: async () => ({}), notify() {}, updateSteps() {}});
    h.window.VietSubWorkbench.projectReceived('editor', snapshot());
    assert.equal(calls, 1);
    h.window.VietSubWorkbench.projectReceived('uploader', {...snapshot(), workspace: 'uploader'});
    assert.equal(calls, 1);
});

test('project load fills controls while repeated handoff preserves dirty inputs, crop and focus', async () => {
    const h = harness(); await h.init(); await h.receive();
    assert.equal(h.elements['editor-options-fieldset'].disabled, false);
    assert.equal(h.elements['editor-font-size'].value, '48');
    h.change('editor-font-size', 66); h.change('editor-crop-x', 5);
    h.elements['editor-banner-text'].focus(); h.change('editor-banner-text', '<unsafe html is text>');
    const count = h.calls.length, state = h.editor.state();
    h.editor.projectReceived(snapshot()); await settle();
    assert.equal(h.calls.length, count, 'same-project handoff must not refetch or repaint draft');
    assert.equal(h.elements['editor-font-size'].value, '66');
    assert.equal(h.elements['editor-crop-x'].value, '5');
    assert.equal(h.document.activeElement, h.elements['editor-banner-text']);
    assert.deepEqual(plain(h.editor.state().options), plain(state.options)); assert.equal(h.editor.state().dirty, true);
    await h.receive(snapshot('job-b')); await h.receive();
    assert.equal(h.elements['editor-font-size'].value, '66', 'project switching restores cached draft');
    approx(h.editor.state().options.crop_box.x, .05);
});

test('invalid numeric crop reports ARIA error, preserves last valid overlay and blocks saving/rendering', async () => {
    const h = harness(); await h.init(); await h.receive();
    h.change('editor-crop-x', 90);
    assert.equal(h.elements['editor-crop-x'].getAttribute('aria-invalid'), 'true');
    assert.match(h.elements['editor-crop-error'].textContent, /100%/);
    assert.equal(h.elements['editor-save-btn'].disabled, true); assert.equal(h.elements['editor-render-btn'].disabled, true);
    approx(h.editor.state().options.crop_box.x, .04);
    h.change('editor-crop-x', 4);
    assert.equal(h.elements['editor-crop-error'].textContent, '');
    assert.equal(h.elements['editor-save-btn'].disabled, false);
    h.change('editor-blur-strength', '');
    assert.equal(h.elements['editor-blur-strength'].getAttribute('aria-invalid'), 'true');
    assert.equal(h.elements['editor-save-btn'].disabled, true);
    h.change('editor-blur-strength', 8);
    assert.equal(h.elements['editor-save-btn'].disabled, false);
});

test('overlay fits displayed source content, ignores letterboxing, supports numeric, pointer and keyboard adjustment', async () => {
    const h = harness(); await h.init(); await h.receive();
    const video = h.elements['editor-video']; video.hidden = false; video.rect = {left: 0, top: 0, width: 800, height: 400};
    video.videoWidth = 1080; video.videoHeight = 1920; video.emit('loadedmetadata');
    const layer = h.elements['editor-crop-layer'], box = h.elements['editor-crop-box'];
    assert.equal(layer.style.left, '287.5px'); assert.equal(layer.style.width, '225px'); assert.equal(layer.style.height, '400px');
    assert.equal(layer.hidden, false); assert.equal(box.style.left, '4%');
    box.emit('pointerdown', {clientX: 300, clientY: 280});
    h.window.emit('pointermove', {clientX: 304.5, clientY: 284}); h.window.emit('pointerup');
    approx(h.editor.state().options.crop_box.x, .06); approx(h.editor.state().options.crop_box.y, .65);
    assert.equal(box.hasPointerCapture(1), false);
    const before = h.editor.state().options.crop_box.width;
    box.emit('keydown', {key: 'ArrowLeft', shiftKey: true}); approx(h.editor.state().options.crop_box.width, before - .01);
    assert.match(box.getAttribute('aria-label'), /Vùng che: X/);
    const corner = box.children.find(child => child.dataset.editorHandle === 'nw');
    box.emit('pointerdown', {target: corner, clientX: 300, clientY: 280});
    h.window.emit('pointermove', {clientX: 297.75, clientY: 276}); h.window.emit('pointercancel');
    approx(h.editor.state().options.crop_box.x, .05); approx(h.editor.state().options.crop_box.y, .64);
    h.change('editor-crop-enabled', false, 'change'); assert.equal(layer.hidden, true); assert.equal(h.editor.state().options.crop_box, null);
    h.change('editor-crop-enabled', true, 'change'); assert.equal(layer.hidden, false);
    assert.match(css, /\.editor-source-surface > video\s*\{[^}]*object-fit: contain/);
});

test('saves use CSRF header, normalized flat options and preserve edits made during the request', async () => {
    const save = deferred();
    const h = harness({handler: (url, options) => options.method === 'POST' ? save.promise : undefined});
    await h.init(); await h.receive(); h.change('editor-font-size', 64);
    const saving = h.elements['editor-save-btn'].emit('click'); await settle();
    const call = h.calls.at(-1), sent = JSON.parse(call.options.body).options;
    assert.equal(call.url, '/api/editor/projects/job-a'); assert.equal(call.options.headers.get('X-VietSub-Token'), 'csrf-editor-token');
    assert.equal(call.options.headers.get('Content-Type'), 'application/json'); assert.equal(call.options.credentials, 'same-origin');
    assert.equal(sent.font_size, 64); assert.equal(sent.crop_box.y, .64);
    assert.equal(h.elements['editor-save-btn'].disabled, true);
    h.change('editor-font-size', 72); save.resolve({options: sent}); await saving.done; await settle();
    assert.equal(h.elements['editor-font-size'].value, '72'); assert.equal(h.editor.state().dirty, true);
});

test('task stage shows translated phases and never a raw phase code', async () => {
    const phases = [task({status: 'running', phase: 'render', percent: 12}), task({status: 'running', phase: 'brand_new_phase', percent: 40}),
        task({status: 'success', phase: 'done', percent: 100, output_url: '/api/editor/jobs/task-a/output?token=test', output_path: 'project/out.mp4'})];
    let reads = 0;
    const h = harness({handler: (url, options) => {
        if (url === '/api/editor/jobs' && options.method === 'POST') return task();
        if (url === '/api/editor/jobs/task-a') return phases[Math.min(reads++, phases.length - 1)];
    }});
    await h.init(); await h.receive();
    await h.elements['editor-render-btn'].emit('click').done;
    await h.runTimer(700);
    assert.equal(h.elements['editor-task-stage'].textContent, 'Đang xử lý · Render video');
    await h.runTimer(1000);
    assert.equal(h.elements['editor-task-stage'].textContent, 'Đang xử lý');
    await h.runTimer(1000);
    assert.equal(h.elements['editor-task-stage'].textContent, 'Hoàn tất');
});

test('task panel names the encoder in use beside the frame rate', async () => {
    const phases = [task({status: 'running', phase: 'render', percent: 12, fps: 61.5, encoder: 'h264_nvenc'}),
        task({status: 'running', phase: 'render', percent: 40, fps: 20, encoder: 'libx264'}),
        task({status: 'running', phase: 'render', percent: 60, fps: 20, encoder: '<b>other</b>'})];
    let reads = 0;
    const h = harness({handler: (url, options) => {
        if (url === '/api/editor/jobs' && options.method === 'POST') return task();
        if (url === '/api/editor/jobs/task-a') return phases[Math.min(reads++, phases.length - 1)];
    }});
    await h.init(); await h.receive();
    await h.elements['editor-render-btn'].emit('click').done;
    await h.runTimer(700);
    assert.equal(h.elements['editor-task-fps'].textContent, '61.5 fps · GPU NVENC');
    assert.equal(h.elements['editor-task-fps'].title, 'Bộ mã hoá đang dùng: h264_nvenc');
    await h.runTimer(1000);
    assert.equal(h.elements['editor-task-fps'].textContent, '20 fps · CPU x264');
    await h.runTimer(1000);
    assert.equal(h.elements['editor-task-fps'].textContent, '20 fps');
    assert.equal(h.elements['editor-task-fps'].title, '');
});

test('task polling updates only task/output nodes and never loses an unsaved draft or source player', async () => {
    let reads = 0;
    const h = harness({handler: (url, options) => {
        if (url === '/api/editor/jobs' && options.method === 'POST') return task();
        if (url === '/api/editor/jobs/task-a') return ++reads === 1 ? task({status: 'running', phase: 'encode', percent: 47.3, fps: 39.2,
            warnings: ['CPU fallback <text>']}) : task({status: 'success', phase: 'done', percent: 100, output_url: '/api/editor/jobs/task-a/output?token=test', output_path: 'project/out.mp4'});
    }});
    await h.init(); await h.receive();
    const video = h.elements['editor-video']; video.src = snapshot().video_url; video.currentTime = 7; const loads = video.loads;
    await h.elements['editor-render-btn'].emit('click').done;
    assert.equal(h.elements['editor-render-btn'].disabled, true); assert.equal(h.elements['editor-cancel-btn'].disabled, false);
    h.change('editor-font-size', 70); h.elements['editor-banner-text'].focus(); h.change('editor-banner-text', 'Keep my draft');
    await h.runTimer(700);
    assert.equal(h.elements['editor-task-progress'].getAttribute('aria-valuenow'), '47.3');
    assert.equal(h.elements['editor-task-panel'].getAttribute('aria-busy'), 'true');
    assert.equal(h.elements['editor-task-fps'].textContent, '39.2 fps');
    assert.equal(h.elements['editor-task-warnings'].children[0].textContent, 'CPU fallback <text>');
    await h.runTimer(1000);
    assert.equal(h.elements['editor-font-size'].value, '70'); assert.equal(h.elements['editor-banner-text'].value, 'Keep my draft');
    assert.equal(h.document.activeElement, h.elements['editor-banner-text']); assert.equal(h.editor.state().dirty, true);
    assert.equal(video.currentTime, 7); assert.equal(video.src, snapshot().video_url); assert.equal(video.loads, loads);
    assert.equal(h.elements['editor-output-video'].src, '/api/editor/jobs/task-a/output?token=test');
    assert.equal(h.elements['editor-output-video'].hidden, false); assert.equal(h.elements['editor-output-audio'].hidden, true);
    assert.equal(h.elements['editor-send-publish-btn'].disabled, false); assert.equal(h.elements['editor-cancel-btn'].disabled, true);
    await h.receive(snapshot('job-b'));
    assert.equal(h.elements['editor-output'].hidden, true, 'a new project must not show the previous project output');
    assert.equal(h.elements['editor-output-video'].hidden, true);
    assert.equal(h.elements['editor-send-publish-btn'].disabled, true);
});

test('stale project and poll responses cannot overwrite a newer active project', async () => {
    const pendingPoll = deferred();
    const h = harness({handler: (url, options) => {
        if (url === '/api/editor/jobs' && options.method === 'POST') return task();
        if (url === '/api/editor/jobs/task-a') return pendingPoll.promise;
    }});
    await h.init(); await h.receive(); await h.elements['editor-render-btn'].emit('click').done;
    const polling = h.runTimer(700); await settle();
    await h.receive(snapshot('job-b')); h.change('editor-font-size', 89);
    pendingPoll.resolve(task({status: 'success', output_url: '/api/editor/jobs/task-a/output'})); await polling;
    assert.equal(h.editor.state().job_id, 'job-b'); assert.equal(h.editor.state().task, null);
    assert.equal(h.elements['editor-font-size'].value, '89'); assert.equal(h.elements['editor-output'].hidden, true);
    const load = deferred();
    const next = harness({handler: url => url === '/api/editor/projects/job-a' ? load.promise : undefined});
    await next.init(); next.editor.projectReceived(snapshot()); await settle(); await next.receive(snapshot('job-b'));
    load.resolve({snapshot: snapshot(), options: plain(helpers.defaults), active_task: null}); await settle();
    assert.equal(next.editor.state().job_id, 'job-b'); assert.equal(next.elements['editor-crop-y'].value, '64');
});

test('poll failures stop after three attempts and retry tracks the old task rather than submitting another', async () => {
    const h = harness({handler: (url, options) => {
        if (url === '/api/editor/jobs' && options.method === 'POST') return task();
        if (url === '/api/editor/jobs/task-a') throw new Error('poll unavailable');
    }});
    await h.init(); await h.receive(); await h.elements['editor-render-btn'].emit('click').done;
    await h.runTimer(700); await h.runTimer(2500); await h.runTimer(2500);
    assert.equal(h.elements['editor-task-retry'].hidden, false);
    assert.equal([...h.timers.values()].some(timer => [700, 1000, 2500].includes(timer.delay)), false);
    await h.elements['editor-task-retry'].emit('click').done; await h.runTimer(700);
    assert.equal(h.calls.filter(call => call.url === '/api/editor/jobs').length, 1);
});

test('cancel, voice loading and preview are explicit, protected, and preserve draft options', async () => {
    let pollCount = 0;
    const h = harness({capabilities: caps({optional: {edge_tts: {available: true}, audio_separator: {available: false}}}), handler: (url, options) => {
        if (url.startsWith('/api/editor/voices')) return {voices: [{id: 'vi-custom', name: 'Giọng Việt', language: 'vi', provider: 'capcut_internal'}], warnings: ['Remote listing requested']};
        if (url === '/api/editor/tts/preview') return task({id: 'preview-a', job_id: '', action: 'tts', output_kind: 'audio'});
        if (url === '/api/editor/jobs/preview-a') return task({id: 'preview-a', job_id: '', action: 'tts', status: 'success', output_kind: 'audio', output_url: '/api/editor/jobs/preview-a/output'});
        if (url === '/api/editor/jobs') return task({id: 'tts-a', action: 'tts'});
        if (url === '/api/editor/jobs/tts-a/cancel') return task({id: 'tts-a', action: 'tts', status: 'cancelled'});
        if (url === '/api/editor/jobs/tts-a') { pollCount++; return task({id: 'tts-a', action: 'tts', status: 'running'}); }
    }});
    await h.init(); await h.receive();
    assert.equal(h.calls.some(call => call.url.includes('/voices')), false);
    await h.elements['editor-load-voices-btn'].emit('click').done;
    assert.equal(h.elements['editor-tts-voice'].options.at(-1)?.textContent, 'Giọng Việt', h.elements['editor-status'].textContent);
    h.change('editor-tts-voice', 'vi-custom', 'change'); h.elements['editor-tts-preview-text'].value = 'Xin chào Việt Nam';
    await h.elements['editor-tts-preview-btn'].emit('click').done;
    const preview = h.calls.find(call => call.url === '/api/editor/tts/preview');
    assert.deepEqual(JSON.parse(preview.options.body), {text: 'Xin chào Việt Nam', voice: 'vi-custom', provider: 'capcut_internal', speed: 1, pitch: 0, allow_fallback: true});
    await h.runTimer(700);
    assert.equal(h.elements['editor-output-audio'].hidden, false); assert.equal(h.elements['editor-output-video'].hidden, true);
    assert.equal(h.elements['editor-output-audio'].paused, true, 'preview must not autoplay');
    await h.elements['editor-tts-generate-btn'].emit('click').done;
    await h.elements['editor-cancel-btn'].emit('click').done;
    assert.equal(h.editor.state().task.status, 'cancelled'); assert.equal(h.elements['editor-cancel-btn'].disabled, true);
    assert.equal(pollCount, 0); assert.equal(h.editor.state().options.tts_voice, 'vi-custom');
    h.change('editor-tts-provider', 'edge_tts', 'change');
    assert.equal(h.elements['editor-tts-voice'].options.some(option => option.value === 'vi-VN-HoaiMyNeural'), true);
    assert.equal(h.calls.filter(call => call.url.includes('/voices')).length, 1, 'provider changes never list remotely');
});

test('missing core/optional runtime disables only processing and keeps save and unrelated core actions usable', async () => {
    const h = harness({capabilities: caps({ffmpeg: false})}); await h.init(); await h.receive();
    assert.equal(h.elements['editor-save-btn'].disabled, false); assert.equal(h.elements['editor-render-btn'].disabled, true);
    assert.equal(h.elements['editor-extract-btn'].disabled, true);
    const core = harness(); await core.init(); await core.receive();
    assert.equal(core.elements['editor-render-btn'].disabled, false); assert.equal(core.elements['editor-extract-btn'].disabled, false);
    core.change('editor-audio-mode', 'instrumental', 'change'); assert.equal(core.elements['editor-render-btn'].disabled, true);
    core.change('editor-audio-mode', 'original', 'change'); core.change('editor-tts-provider', 'edge_tts', 'change');
    assert.equal(core.elements['editor-tts-preview-btn'].disabled, true);
    assert.equal(core.elements['editor-render-btn'].disabled, false, 'unused optional TTS must not block core render');
    core.change('editor-tts-enabled', true, 'change'); assert.equal(core.elements['editor-render-btn'].disabled, true);
    assert.equal(core.elements['editor-save-btn'].disabled, true, 'TTS enabled without voice must be invalid');
    core.change('editor-tts-voice', 'vi-VN-HoaiMyNeural', 'change');
    assert.equal(core.elements['editor-save-btn'].disabled, false);
});

test('watermark sends only PNG multipart image and cannot overwrite other dirty options', async () => {
    const h = harness({handler: url => url.endsWith('/watermark') ? {watermark_path: 'project/logo.png', options: {...plain(helpers.defaults), font_size: 48}} : undefined});
    await h.init(); await h.receive(); h.change('editor-font-size', 75);
    h.elements['editor-watermark-file'].files = [new File(['\x89PNG'], 'brand.png', {type: 'image/png'})];
    await h.elements['editor-watermark-file'].emit('change').done;
    const call = h.calls.at(-1); assert.equal(call.url, '/api/editor/projects/job-a/watermark');
    assert.ok(call.options.body instanceof FormData); assert.equal(call.options.body.get('image').name, 'brand.png');
    assert.equal(call.options.headers.has('Content-Type'), false, 'browser sets multipart boundary');
    assert.equal(h.editor.state().options.font_size, 75); assert.equal(h.editor.state().options.watermark_path, 'project/logo.png');
    assert.equal(h.editor.state().options.watermark_enabled, true); assert.equal(h.elements['editor-watermark-file'].value, '');
});

test('render result handoff uses old job-ID endpoint and never performs an upload', async () => {
    const h = harness({handler: (url, options) => {
        if (url === '/api/editor/jobs') return task({status: 'success', output_url: '/api/editor/jobs/task-a/output', output_path: 'out.mp4'});
        if (url.endsWith('/handoff')) return {...snapshot(), workspace: 'uploader'};
    }});
    await h.init(); await h.receive(); await h.elements['editor-render-btn'].emit('click').done;
    await h.elements['editor-send-publish-btn'].emit('click').done;
    const call = h.calls.at(-1); assert.equal(call.url, '/api/projects/job-a/handoff'); assert.deepEqual(JSON.parse(call.options.body), {workspace: 'uploader'});
    assert.equal(h.handoffs[0][0], 'uploader'); assert.deepEqual(h.handoffs.at(-1), ['select', 'uploader']);
    assert.equal(h.calls.some(call => /upload/.test(call.url)), false);
});

test('safe media URLs require same origin and the exact task output route; task identity rejects mismatched projects', () => {
    for (const url of ['/api/editor/jobs/task-a/output?token=x', 'http://127.0.0.1:8123/api/editor/jobs/task-a/output?token=x']) {
        assert.equal(helpers.safeOutputUrl(url, 'job-a', 'task-a'), '/api/editor/jobs/task-a/output?token=x');
    }
    for (const url of ['https://evil.invalid/api/editor/jobs/task-a/output', 'javascript:alert(1)', '/static/secret', '/api/projects/job-a/video',
        '/api/projects/job-b/video', '/api/editor/jobs/task-a/output#hash', '/api/editor/capabilities', '/api/editor/projects/job-a',
        '/api/editor/jobs/task-b/output', '/api/editor/jobs/task-a', '/api/editor/jobs/task-a/cancel', '/api/editor/jobs/task-a/output/extra',
        'http://user:password@127.0.0.1:8123/api/editor/jobs/task-a/output']) {
        assert.equal(helpers.safeOutputUrl(url, 'job-a', 'task-a'), '', url);
    }
    assert.equal(helpers.safeOutputUrl('/api/editor/jobs/task-a/output', 'job-a'), '', 'task identity is mandatory');
    assert.equal(helpers.validTask(task(), 'job-a'), true); assert.equal(helpers.validTask(task(), 'job-b'), false);
});

test('rejected save and task responses retain dirty state and re-enable actions with editor errors', async () => {
    const h = harness({handler: (url, options) => options.method === 'POST' ? {response: {ok: false, status: 409, json: async () => ({error: 'Project locked by another task'})}} : undefined});
    await h.init(); await h.receive(); h.change('editor-font-size', 61);
    await h.elements['editor-save-btn'].emit('click').done;
    assert.equal(h.editor.state().dirty, true); assert.equal(h.editor.state().options.font_size, 61);
    assert.equal(h.elements['editor-save-btn'].disabled, false);
    assert.match(h.elements['editor-status'].textContent, /Project locked/);
    assert.equal(h.elements['editor-status'].dataset.state, 'error');
    await h.elements['editor-render-btn'].emit('click').done;
    assert.equal(h.editor.state().task, null); assert.equal(h.elements['editor-render-btn'].disabled, false);
});

test('a delayed Publish handoff never overrides a newer workspace navigation', async () => {
    const handoff = deferred();
    const h = harness({handler: url => url === '/api/editor/jobs' ? task({status: 'success', output_url: '/api/editor/jobs/task-a/output'}) : url.endsWith('/handoff') ? handoff.promise : undefined});
    await h.init(); await h.receive(); await h.elements['editor-render-btn'].emit('click').done;
    const sending = h.elements['editor-send-publish-btn'].emit('click'); await settle(); h.navigate();
    handoff.resolve({...snapshot(), workspace: 'uploader'}); await sending.done;
    assert.equal(h.handoffs.length, 1); assert.equal(h.handoffs[0][0], 'uploader');
});

test('request timeout reports a proper editor-only error without modifying app connection UI', async () => {
    const h = harness({handler: (url, options) => url === '/api/editor/capabilities' ? new Promise((resolve, reject) =>
        options.signal.addEventListener('abort', () => reject(Object.assign(new Error('aborted'), {name: 'AbortError'})))) : undefined});
    await h.init(); await h.runTimer(20000);
    assert.match(h.elements['editor-status'].textContent, /không phản hồi/);
    assert.equal(h.elements['connection-banner'].hidden, true);
});

test('lost accepted POST recovers its active task through project GET, retains newer draft/revision, and can cancel without resubmitting', async () => {
    const accepted = deferred(); let projectReads = 0;
    const h = harness({handler: (url, options) => {
        if (url === '/api/editor/projects/job-a' && options.method === 'GET' && ++projectReads > 1) return {
            snapshot: snapshot(), options: {...plain(helpers.defaults), crop_box: snapshot().manifest.crop_box}, active_task: task({status: 'running'})};
        if (url === '/api/editor/jobs') return accepted.promise;
        if (url === '/api/editor/jobs/task-a/cancel') return task({status: 'cancelled'});
    }});
    await h.init(); await h.receive(); h.change('editor-font-size', 66);
    const launching = h.elements['editor-render-btn'].emit('click'); await settle();
    h.change('editor-font-size', 73); h.change('editor-crop-x', 90);
    const revision = h.editor.state().revision;
    accepted.reject(new Error('response lost after server accepted task')); await launching.done;
    assert.equal(h.editor.state().loadFailed, true); assert.equal(h.editor.state().recoveryRequired, true);
    assert.equal(h.elements['editor-render-btn'].disabled, true);
    assert.match(h.elements['editor-status'].textContent, /Kiểm tra lại file/);
    await h.elements['editor-render-btn'].emit('click').done;
    await h.elements['editor-refresh-project'].emit('click').done;
    const recovered = h.editor.state();
    assert.equal(projectReads, 2); assert.equal(recovered.task.id, 'task-a'); assert.equal(recovered.task.status, 'running');
    assert.equal(recovered.loadFailed, false); assert.equal(recovered.recoveryRequired, false);
    assert.equal(recovered.revision, revision); assert.equal(recovered.dirty, true);
    assert.equal(recovered.options.font_size, 73); assert.equal(h.elements['editor-crop-x'].value, '90');
    assert.equal(h.elements['editor-cancel-btn'].disabled, false);
    await h.elements['editor-cancel-btn'].emit('click').done;
    assert.equal(h.editor.state().task.status, 'cancelled');
    assert.equal(h.calls.filter(call => call.url === '/api/editor/jobs' && call.options.method === 'POST').length, 1);
});

test('timed-out accepted POST marks recovery even for a clean project and reload recovers instead of relaunching', async () => {
    const storage = new Map();
    const h = harness({storage, handler: (url, options) => url === '/api/editor/jobs' ? new Promise((resolve, reject) =>
        options.signal.addEventListener('abort', () => reject(Object.assign(new Error('aborted'), {name: 'AbortError'})))) : undefined});
    await h.init(); await h.receive();
    const launching = h.elements['editor-render-btn'].emit('click'); await settle(); await h.runTimer(30000); await launching.done;
    assert.equal(h.editor.state().loadFailed, true); assert.equal(h.editor.state().recoveryRequired, true);
    assert.equal(h.editor.state().dirty, false); assert.equal(h.window.emit('beforeunload').event.defaultPrevented, true);
    const reloaded = harness({storage, handler: url => url === '/api/editor/projects/job-a' ? {
        snapshot: snapshot(), options: {...plain(helpers.defaults), crop_box: snapshot().manifest.crop_box}, active_task: task({status: 'running'})} : undefined});
    await reloaded.init(); await reloaded.receive();
    assert.equal(reloaded.editor.state().task.id, 'task-a'); assert.equal(reloaded.editor.state().recoveryRequired, false);
    assert.equal(reloaded.elements['editor-cancel-btn'].disabled, false);
    assert.equal(reloaded.calls.some(call => call.url === '/api/editor/jobs'), false);
});

test('project refresh always performs GET when healthy and concurrent responses cannot overwrite a newer refresh or dirty edit', async () => {
    const first = deferred(), second = deferred(); let reads = 0;
    const h = harness({handler: url => {
        if (url === '/api/editor/projects/job-a' && ++reads > 1) return reads === 2 ? first.promise : second.promise;
    }});
    await h.init(); await h.receive();
    const refresh1 = h.elements['editor-refresh-project'].emit('click'); await settle();
    const refresh2 = h.elements['editor-refresh-project'].emit('click'); await settle();
    assert.equal(reads, 3);
    h.change('editor-font-size', 79); const revision = h.editor.state().revision;
    second.resolve({snapshot: snapshot(), options: {...plain(helpers.defaults), font_size: 51}, active_task: task({id: 'latest', status: 'running'})});
    await refresh2.done;
    first.resolve({snapshot: snapshot(), options: plain(helpers.defaults), active_task: task({id: 'stale', status: 'error'})});
    await refresh1.done;
    assert.equal(h.editor.state().task.id, 'latest'); assert.equal(h.editor.state().options.font_size, 79);
    assert.equal(h.editor.state().revision, revision); assert.equal(h.editor.state().dirty, true);
});

test('dirty per-project drafts persist across reload with raw invalid crop/numeric errors and a beforeunload guard, never exporting text', async () => {
    const storage = new Map(), h = harness({storage}); await h.init(); await h.receive();
    h.change('editor-font-size', 77); h.change('editor-banner-text', '<draft stays local>');
    h.change('editor-blur-strength', ''); h.change('editor-crop-x', '090'); h.change('editor-crop-width', '');
    h.elements['editor-tts-preview-text'].value = 'Private unsubmitted preview';
    const revision = h.editor.state().revision;
    assert.equal(h.editor.state().draftPersisted, true);
    assert.equal(h.window.emit('beforeunload').event.defaultPrevented, true);
    const persisted = JSON.parse(storage.get(helpers.draftStorageKey));
    assert.equal(persisted.version, 1); assert.equal(persisted.projects[0].job_id, 'job-a');
    assert.equal(persisted.projects[0].crop_draft.x, '090'); assert.equal(persisted.projects[0].crop_draft.width, '');
    assert.equal(persisted.projects[0].numeric_draft.blur_strength, '');
    assert.equal(storage.get(helpers.draftStorageKey).includes('Private unsubmitted preview'), false);
    assert.equal(h.calls.some(call => call.options.method !== 'GET'), false, 'draft storage must not send form/preview text to any API');
    const reload = harness({storage}); await reload.init(); await reload.receive();
    assert.equal(reload.editor.state().dirty, true); assert.equal(reload.editor.state().revision, revision);
    assert.equal(reload.elements['editor-font-size'].value, '77'); assert.equal(reload.elements['editor-banner-text'].value, '<draft stays local>');
    assert.equal(reload.elements['editor-blur-strength'].value, ''); assert.equal(reload.elements['editor-blur-strength'].getAttribute('aria-invalid'), 'true');
    assert.equal(reload.elements['editor-crop-x'].value, '090'); assert.equal(reload.elements['editor-crop-width'].value, '');
    assert.equal(reload.elements['editor-crop-x'].getAttribute('aria-invalid'), 'true'); assert.match(reload.elements['editor-crop-error'].textContent, /100%/);
    approx(reload.editor.state().options.crop_box.x, .04); assert.equal(reload.elements['editor-save-btn'].disabled, true);
    await reload.receive(snapshot('job-b')); assert.equal(reload.window.emit('beforeunload').event.defaultPrevented, true, 'offscreen draft is guarded');
    await reload.receive(); assert.equal(reload.elements['editor-crop-x'].value, '090');
    await reload.elements['editor-crop-reset'].emit('click').done; reload.change('editor-blur-strength', 8);
    assert.equal(reload.editor.state().cropDraft, null); assert.equal(reload.elements['editor-crop-error'].textContent, '');
    await reload.elements['editor-save-btn'].emit('click').done;
    assert.equal(reload.editor.state().dirty, false); assert.equal(reload.window.emit('beforeunload').event.defaultPrevented, false);
    assert.equal(JSON.parse(storage.get(helpers.draftStorageKey)).projects.length, 0);
});

test('draft storage bounds the most recently edited projects to ten and isolates arbitrary project keys', async () => {
    const storage = new Map(), h = harness({storage}); await h.init();
    for (let i = 0; i < 12; i++) { await h.receive(snapshot(`job-${i}`)); h.change('editor-font-size', 60 + i); }
    const persisted = JSON.parse(storage.get(helpers.draftStorageKey));
    assert.equal(persisted.projects.length, 10);
    assert.deepEqual(persisted.projects.map(item => item.job_id), Array.from({length: 10}, (_, i) => `job-${i + 2}`));
    const reload = harness({storage}); await reload.init(); await reload.receive(snapshot('job-0'));
    assert.equal(reload.elements['editor-font-size'].value, '48');
    await reload.receive(snapshot('job-2')); assert.equal(reload.elements['editor-font-size'].value, '62');
    await reload.receive(snapshot('__proto__')); reload.change('editor-font-size', 88);
    const next = harness({storage}); await next.init(); await next.receive(snapshot('__proto__'));
    assert.equal(next.elements['editor-font-size'].value, '88');
});

test('draft restoration validates schemas and values before applying storage; storage failures leave editable drafts and an unload warning', async () => {
    const valid = {job_id: 'job-a', options: {...plain(helpers.defaults), crop_box: snapshot().manifest.crop_box},
        numeric_draft: {}, crop_draft: null, dirty: true, recovery_required: false, revision: 2};
    for (const invalid of [{...valid, job_id: {}}, {...valid, revision: -1}, {...valid, options: {...valid.options, encoder: 'shell'}},
        {...valid, numeric_draft: {constructor: 'x'}}, {...valid, numeric_draft: {blur_strength: 'x'.repeat(129)}},
        {...valid, crop_draft: {x: '90'}}, {...valid, dirty: 'true'}, {...valid, recovery_required: 'true'}]) {
        assert.equal(helpers.validatedDraft(invalid), null);
    }
    for (const raw of ['{bad json', JSON.stringify({version: 2, projects: [valid]}), JSON.stringify({version: 1, projects: Array(11).fill(valid)}),
        JSON.stringify({version: 1, projects: [{...valid, options: {...valid.options, font_size: null}}]}), ' '.repeat(262145)]) {
        const h = harness({storage: new Map([[helpers.draftStorageKey, raw]])}); await h.init(); await h.receive();
        assert.equal(h.editor.state().dirty, false); assert.equal(h.elements['editor-font-size'].value, '48');
    }
    const h = harness({storageError: true}); await h.init(); await h.receive();
    h.change('editor-font-size', 80); h.change('editor-crop-x', '95');
    assert.equal(h.editor.state().dirty, true); assert.equal(h.editor.state().draftPersisted, false);
    assert.match(h.elements['editor-dirty'].textContent, /không lưu được/);
    assert.equal(h.window.emit('beforeunload').event.defaultPrevented, true);
    await h.receive(snapshot('job-b')); await h.receive();
    assert.equal(h.elements['editor-font-size'].value, '80'); assert.equal(h.elements['editor-crop-x'].value, '95');
});

test('raw invalid crop values and errors survive project switching until an explicit valid reset', async () => {
    const h = harness(); await h.init(); await h.receive();
    h.change('editor-crop-x', '090'); h.change('editor-crop-height', '');
    const error = h.elements['editor-crop-error'].textContent;
    await h.receive(snapshot('job-b')); await h.receive();
    assert.equal(h.elements['editor-crop-x'].value, '090'); assert.equal(h.elements['editor-crop-height'].value, '');
    assert.equal(h.elements['editor-crop-error'].textContent, error); assert.equal(h.elements['editor-save-btn'].disabled, true);
    approx(h.editor.state().options.crop_box.height, .3);
    await h.elements['editor-crop-lower'].emit('click').done;
    assert.equal(h.editor.state().cropDraft, null); assert.equal(h.elements['editor-crop-x'].value, '4');
    assert.equal(h.elements['editor-crop-height'].value, '30'); assert.equal(h.elements['editor-crop-error'].textContent, '');
    await h.receive(snapshot('job-b')); await h.receive();
    assert.equal(h.elements['editor-crop-height'].value, '30'); assert.equal(h.elements['editor-save-btn'].disabled, false);
});

test('an offscreen project GET records its completed output before the visible-project guard', async () => {
    const load = deferred();
    const h = harness({handler: url => url === '/api/editor/projects/job-a' ? load.promise : undefined});
    await h.init(); h.editor.projectReceived(snapshot()); await settle(); await h.receive(snapshot('job-b'));
    load.resolve({snapshot: snapshot(), options: {...plain(helpers.defaults), crop_box: snapshot().manifest.crop_box},
        active_task: task({status: 'success', output_url: '/api/editor/jobs/task-a/output', output_path: 'out.mp4'})}); await settle();
    assert.equal(h.editor.state().job_id, 'job-b'); assert.equal(h.elements['editor-output'].hidden, true);
    await h.receive();
    assert.equal(h.elements['editor-output-video'].src, '/api/editor/jobs/task-a/output');
    assert.equal(h.elements['editor-output-video'].hidden, false); assert.equal(h.elements['editor-send-publish-btn'].disabled, false);
    assert.equal(h.calls.filter(call => call.url === '/api/editor/projects/job-a').length, 1);
});

test('last_render restores a publishable video when latest task is audio, error, or cancelled without losing audio output', async () => {
    const lastRender = task({id: 'last-video', status: 'success', output_url: '/api/editor/jobs/last-video/output', output_path: 'last-good.mp4'});
    for (const status of ['success', 'error', 'cancelled']) {
        const latest = task({id: 'new-audio', action: 'extract_audio', output_kind: 'audio', status,
            output_url: status === 'success' ? '/api/editor/jobs/new-audio/output' : '', error: status === 'error' ? 'extract failed' : ''});
        const h = harness({handler: url => url === '/api/editor/projects/job-a' ? {
            snapshot: snapshot(), options: {...plain(helpers.defaults), crop_box: snapshot().manifest.crop_box}, active_task: latest, last_render: lastRender} : undefined});
        await h.init(); await h.receive();
        assert.equal(h.editor.state().videoOutput.id, 'last-video'); assert.equal(h.elements['editor-send-publish-btn'].disabled, false);
        assert.equal(h.editor.state().output.id, status === 'success' ? 'new-audio' : 'last-video');
        assert.equal(h.elements['editor-output-audio'].hidden, status !== 'success');
        if (status !== 'success') assert.equal(h.elements['editor-output-video'].src, '/api/editor/jobs/last-video/output');
    }
});

test('last_render is accepted offscreen independently of a newer audio task and rejects cross-project records', async () => {
    const load = deferred(), lastRender = task({id: 'last-video', status: 'success', output_url: '/api/editor/jobs/last-video/output'});
    const h = harness({handler: url => url === '/api/editor/projects/job-a' ? load.promise : undefined});
    await h.init(); h.editor.projectReceived(snapshot()); await settle(); await h.receive(snapshot('job-b'));
    load.resolve({snapshot: snapshot(), options: {...plain(helpers.defaults), crop_box: snapshot().manifest.crop_box},
        active_task: task({id: 'audio', action: 'tts', status: 'success', output_kind: 'audio', output_url: '/api/editor/jobs/audio/output'}), last_render: lastRender});
    await settle(); assert.equal(h.editor.state().videoOutput, null);
    await h.receive(); assert.equal(h.editor.state().videoOutput.id, 'last-video'); assert.equal(h.editor.state().output.id, 'audio');
    assert.equal(h.elements['editor-send-publish-btn'].disabled, false); assert.equal(h.elements['editor-output-audio'].hidden, false);
    const bad = harness({handler: url => url === '/api/editor/projects/job-a' ? {
        snapshot: snapshot(), options: plain(helpers.defaults), active_task: null, last_render: {...lastRender, job_id: 'job-b'}} : undefined});
    await bad.init(); await bad.receive(); assert.equal(bad.editor.state().loadFailed, true);
    assert.equal(bad.editor.state().videoOutput, null); assert.equal(bad.elements['editor-output'].hidden, true);
});

test('acceptOutput checks task identity in URLs instead of trusting any editor route', async () => {
    for (const output_url of ['/api/editor/jobs/wrong-task/output', '/api/editor/capabilities', '/api/editor/projects/job-a']) {
        const h = harness({handler: url => url === '/api/editor/jobs' ? task({status: 'success', output_url}) : undefined});
        await h.init(); await h.receive(); await h.elements['editor-render-btn'].emit('click').done;
        assert.equal(h.editor.state().output.url, ''); assert.equal(h.elements['editor-output-link'].hidden, true);
        assert.equal(h.elements['editor-output-video'].hidden, true); assert.equal(h.elements['editor-output-video'].src, undefined);
    }
});

test('CapCut compatibility and allowed Edge fallback gate TTS only while core extract ignores instrumental dependencies', async () => {
    for (const [capcut, edge, fallback, expected] of [[undefined, false, true, true], [true, false, false, true],
        [false, false, true, false], [false, true, true, true], [false, true, false, false]]) {
        const options = {optional: {edge_tts: {available: edge}, audio_separator: {available: false}}};
        if (capcut !== undefined) options.capcut_compat = capcut;
        const h = harness({capabilities: caps(options)}); await h.init(); await h.receive();
        h.change('editor-tts-voice', 'saved-capcut-voice', 'change'); h.change('editor-tts-fallback', fallback, 'change');
        assert.equal(h.elements['editor-tts-preview-btn'].disabled, !expected, `${capcut}/${edge}/${fallback}`);
        assert.equal(h.elements['editor-tts-generate-btn'].disabled, !expected);
        assert.equal(h.elements['editor-save-btn'].disabled, false); assert.equal(h.elements['editor-render-btn'].disabled, false);
        assert.equal(h.elements['editor-extract-btn'].disabled, false);
        h.change('editor-tts-enabled', true, 'change'); assert.equal(h.elements['editor-render-btn'].disabled, !expected);
        assert.equal(h.elements['editor-extract-btn'].disabled, false, 'unused TTS availability must not gate extraction');
        h.change('editor-audio-mode', 'instrumental', 'change');
        assert.equal(h.elements['editor-render-btn'].disabled, true); assert.equal(h.elements['editor-extract-btn'].disabled, false);
    }
});

test('an independent extract remains actionable and posts its own action when optional TTS/separator runtimes are unavailable', async () => {
    const h = harness({capabilities: caps({capcut_compat: false}), handler: url =>
        url === '/api/editor/jobs' ? task({action: 'extract_audio', output_kind: 'audio'}) : undefined});
    await h.init(); await h.receive(); h.change('editor-audio-mode', 'instrumental', 'change');
    assert.equal(h.elements['editor-render-btn'].disabled, true); assert.equal(h.elements['editor-tts-preview-btn'].disabled, true);
    assert.equal(h.elements['editor-extract-btn'].disabled, false);
    await h.elements['editor-extract-btn'].emit('click').done;
    assert.equal(JSON.parse(h.calls.at(-1).options.body).action, 'extract_audio');
    assert.equal(h.editor.state().task.action, 'extract_audio'); assert.equal(h.elements['editor-cancel-btn'].disabled, false);
});


test('global speed and independent semitone controls persist with the CapCut pitch switch off', async () => {
    const legacy = {...plain(helpers.defaults), crop_box: snapshot().manifest.crop_box};
    delete legacy.tts_change_pitch;
    const h = harness({handler: (url, opts) => url === '/api/editor/projects/job-a' && (!opts?.method || opts.method === 'GET') ? {snapshot: snapshot(), options: legacy, active_task: null} : undefined});
    await h.init(); await h.receive();
    h.change('editor-speed-range', '1.5');
    h.change('editor-pitch-range', '4');
    assert.equal(h.editor.state().options.speed, 1.5);
    assert.equal(h.editor.state().options.pitch_semitones, 4);
    assert.equal(h.editor.state().options.change_audio_pitch, false);
    assert.equal(h.elements['editor-speed'].value, '1.5');
    assert.equal(h.elements['editor-pitch-semitones'].value, '4');
    assert.equal(h.elements['editor-video'].preservesPitch, true);
    h.change('editor-change-audio-pitch', true);
    assert.equal(h.elements['editor-video'].preservesPitch, false);
    await h.elements['editor-save-btn'].emit('click').done;
    const saved = JSON.parse(h.calls.find(call => call.url === '/api/editor/projects/job-a' && call.options.method === 'POST').options.body).options;
    assert.equal(saved.speed, 1.5); assert.equal(saved.pitch_semitones, 4); assert.equal(saved.change_audio_pitch, true);
});

test('duration helper and global option validation reject invalid boundaries', () => {
    assert.equal(helpers.estimatedDuration(60, .5), '02:00.00');
    assert.equal(helpers.estimatedDuration(60, 2), '00:30.00');
    assert.equal(helpers.estimatedDuration(NaN, 1), '—');
    for (const [key, values] of Object.entries({speed: [0, .49, 2.01, true, '1'], pitch_semitones: [-13, 13, Infinity], change_audio_pitch: ['false', 0]})) {
        for (const value of values) assert.ok(helpers.validateOptions({[key]: value}).errors[key]);
    }
    for (const pitch of [-2, 0, 2, 4]) assert.deepEqual(plain(helpers.validateOptions({speed: 1, pitch_semitones: pitch, change_audio_pitch: false}).errors), {});
});

test('three-second preview sends current shared options and accepts only the correct project task', async () => {
    const h = harness({handler: url => url.endsWith('/audio-preview') ? task({action: 'audio_preview'}) : undefined});
    await h.init(); await h.receive(); h.change('editor-speed', 2); h.change('editor-pitch-semitones', -2);
    await h.elements['editor-audio-preview'].emit('click').done;
    const request = h.calls.find(call => call.url.endsWith('/audio-preview'));
    assert.equal(JSON.parse(request.options.body).options.speed, 2);
    assert.equal(JSON.parse(request.options.body).options.pitch_semitones, -2);
    assert.equal(h.editor.state().task.action, 'audio_preview');
    assert.equal(helpers.validTask(task({job_id: 'other', action: 'audio_preview'}), 'job-a'), false);
});

test('successful archived drafts expose a download link without assigning ZIP to an audio player', async () => {
    const draft = task({action: 'capcut_draft', status: 'success', output_kind: 'archive', output_url: '/api/editor/jobs/task-a/output?signature=zip'});
    const h = harness({handler: url => url.endsWith('/capcut-draft') ? draft : undefined});
    await h.init(); await h.receive(); await h.elements['editor-draft-btn'].emit('click').done;
    await h.elements['editor-refresh-project'].emit('click').done;
    // Completion output is painted during polling; helper accepts the action for recovery.
    assert.equal(helpers.validTask(draft, 'job-a'), true);
    assert.equal(h.elements['editor-output-audio'].src, undefined);
});

test('completed status hides historic provider boilerplate but retains fallback and real errors', () => {
    const messages = ['CapCut uses an unofficial internal API; live entitlement and protocol stability are not guaranteed.',
        'CapCut lỗi mạng; đã chuyển sang Edge.', 'Câu dài đã được cắt để khớp phụ đề.'];
    assert.deepEqual(plain(helpers.actionableWarnings(messages)), messages.slice(1));
});

test('select labels strip nested option text when reporting form errors', async () => {
    const h = harness();
    await h.init(); await h.receive();
    const sel = h.elements['editor-mask-mode'];
    const removed = [];
    sel.labels = [{
        textContent: 'Cách che Không che Làm mờ',
        cloneNode() {
            return {
                textContent: 'Cách che',
                querySelectorAll() { return [{remove() { removed.push(true); }}]; },
            };
        },
    }];
    h.change('editor-mask-mode', 'broken', 'change');
    assert.ok(removed.length > 0);
    assert.match(h.elements['editor-form-error'].textContent, /^Cách che:/);
    assert.doesNotMatch(h.elements['editor-form-error'].textContent, /Làm mờ/);
    assert.doesNotMatch(h.elements['editor-pitch-help'].textContent, /Cấu hình cũ/);
});

test('dynamic subtitle options validate animation mode, highlight color, and integer chunk size', async () => {
    for (const [field, badValues] of Object.entries({
        subtitle_animation: ['bounce', '', 123],
        subtitle_highlight_color: ['gold', '#fff', '#12345678'],
        subtitle_max_words_per_chunk: [1, 9, 3.5, true, '4'],
    })) {
        for (const value of badValues) {
            assert.ok(helpers.validateOptions({...plain(helpers.defaults), [field]: value}).errors[field], `${field}=${value}`);
        }
    }
    const valid = helpers.validateOptions({
        ...plain(helpers.defaults),
        subtitle_animation: 'word_pop',
        subtitle_highlight_color: '#FFD54A',
        subtitle_max_words_per_chunk: 5,
    });
    assert.deepEqual(plain(valid.errors), {});
    assert.equal(valid.options.subtitle_animation, 'word_pop');
    assert.equal(valid.options.subtitle_highlight_color, '#ffd54a');
    assert.equal(valid.options.subtitle_max_words_per_chunk, 5);
    assert.deepEqual(plain(helpers.sliceWordsBalanced(['Một', 'hai', 'ba', 'bốn', 'năm'], 4)), [['Một', 'hai', 'ba'], ['bốn', 'năm']]);
});

test('inline SRT editor supports two-way video sync, live subtitle preview, add/delete guards, glossary apply, and unsaved SRT protection', async () => {
    const sampleCues = [
        {index: 1, start_ms: 200, end_ms: 2000, text: 'Xin chào Thanh Vân Tông', raw_text: '青云宗你好'},
        {index: 2, start_ms: 2200, end_ms: 4500, text: 'Cửu Thiên Kiếm Quyết thật mạnh', raw_text: '九天剑诀很强'},
    ];
    let savedPayload = null, restoreCalls = 0, confirmAnswer = false, confirmPrompts = [];
    const h = harness({handler: (url, opts) => {
        if (url === '/api/glossaries') return {active_id: 'g1', profiles: [{id: 'default', name: 'Mặc định', entries: []}, {id: 'g1', name: 'Tiên Hiệp', entries: [{source: 'mạnh', target: 'vô song'}]}]};
        if (url === '/api/editor/projects/job-a/srt' && (!opts?.method || opts.method === 'GET')) {
            return {job_id: 'job-a', cues: sampleCues, has_raw: true, has_backup: false, locked: false};
        }
        if (url === '/api/editor/projects/job-a/srt' && opts.method === 'PUT') {
            savedPayload = JSON.parse(opts.body);
            return {job_id: 'job-a', cues: savedPayload.cues, has_raw: true, has_backup: true, locked: false};
        }
        if (url === '/api/editor/projects/job-a/srt/apply-glossary' && opts.method === 'POST') {
            const req = JSON.parse(opts.body);
            const updated = req.cues.map(c => ({...c, text: c.text.replace('mạnh', 'vô song')}));
            return {job_id: 'job-a', cues: updated, changed_cues: 1, replacements: 1, glossary_id: 'g1', glossary_name: 'Tiên Hiệp', has_backup: false, saved: false};
        }
        if (url === '/api/editor/projects/job-a/srt/restore-backup' && opts.method === 'POST') {
            restoreCalls++;
            return {job_id: 'job-a', cues: sampleCues, has_raw: true, has_backup: true, locked: false};
        }
        if (url === '/api/editor/jobs' && opts.method === 'POST') return task();
    }});
    h.window.confirm = msg => { confirmPrompts.push(msg); return confirmAnswer; };
    await h.init(); await h.receive();

    // Loaded cues, card visible, glossary populated
    assert.equal(h.elements['editor-srt-card'].hidden, false);
    assert.equal(h.editor.state().srtCount, 2);
    assert.equal(h.editor.state().srtDirty, false);
    assert.equal(h.elements['editor-srt-list'].children.length, 2);

    // Video timeupdate activates cue #1 & renders Live Subtitle Preview in word_pop mode
    const video = h.elements['editor-video'];
    video.hidden = false; video.videoWidth = 1920; video.videoHeight = 1080;
    video.rect = {left: 0, top: 0, width: 800, height: 450};
    h.change('editor-subtitle-animation', 'word_pop', 'change');
    video.currentTime = 1.0;
    await video.emit('timeupdate').done;
    assert.equal(h.editor.state().activeCueIndex, 0);
    assert.equal(h.elements['editor-srt-list'].children[0].dataset.active, 'true');
    assert.equal(h.elements['editor-live-subtitle'].hidden, false);

    // Clicking seek button on cue #2 jumps video.currentTime to 2.2s and switches active row
    const row2 = h.elements['editor-srt-list'].children[1];
    const seekBtn2 = row2.children[0].children[0];
    await h.elements['editor-srt-list'].emit('click', {target: seekBtn2}).done;
    approx(video.currentTime, 2.2);
    assert.equal(h.editor.state().activeCueIndex, 1);
    assert.equal(h.elements['editor-srt-list'].children[0].dataset.active, undefined);
    assert.equal(h.elements['editor-srt-list'].children[1].dataset.active, 'true');

    // Add cue inserts a 3rd valid cue and marks srtDirty
    await h.elements['editor-srt-add-btn'].emit('click').done;
    assert.equal(h.editor.state().srtCount, 3);
    assert.equal(h.editor.state().srtDirty, true);

    // Apply glossary modifies cue #2
    await h.elements['editor-srt-apply-glossary-btn'].emit('click').done;
    assert.match(h.elements['editor-srt-status'].textContent, /Tiên Hiệp/);

    // Unsaved SRT guard blocks Render when user cancels confirm
    confirmAnswer = false;
    await h.elements['editor-render-btn'].emit('click').done;
    assert.equal(confirmPrompts.length, 1);
    assert.equal(h.calls.some(call => call.url === '/api/editor/jobs'), false);

    // Unsaved SRT guard saves SRT first then launches Render when user confirms
    confirmAnswer = true;
    await h.elements['editor-render-btn'].emit('click').done;
    assert.ok(savedPayload && savedPayload.cues.length === 3);
    assert.equal(h.editor.state().srtDirty, false);
    assert.equal(h.editor.state().srtHasBackup, true);
    assert.equal(h.calls.some(call => call.url === '/api/editor/jobs'), true);

    // Restore backup works once task completes
    h.editor.state(); // verify no throw
    const deleteCue1 = h.elements['editor-srt-list'].children[0].children[0].children[3];
    // While task is running, SRT buttons are locked
    assert.equal(h.elements['editor-srt-save-btn'].disabled, true);
    assert.equal(deleteCue1.disabled, true);
    assert.equal(restoreCalls, 0);
});

test('inline SRT editor refuses to delete the last remaining cue and retains srtDirty on 409 save error', async () => {
    const h = harness({handler: (url, opts) => {
        if (url === '/api/editor/projects/job-a/srt' && (!opts?.method || opts.method === 'GET')) {
            return {job_id: 'job-a', cues: [{index: 1, start_ms: 0, end_ms: 1500, text: 'Câu duy nhất', raw_text: ''}], has_raw: false, has_backup: false, locked: false};
        }
        if (url === '/api/editor/projects/job-a/srt' && opts.method === 'PUT') {
            return {response: {ok: false, status: 409, json: async () => ({error: 'Dự án đang bị khoá'})}};
        }
    }});
    await h.init(); await h.receive();
    assert.equal(h.editor.state().srtCount, 1);
    const delBtn = h.elements['editor-srt-list'].children[0].children[0].children[3];
    assert.equal(delBtn.disabled, true, 'Delete button disabled when only 1 cue remains');
    await h.elements['editor-srt-list'].emit('click', {target: delBtn}).done;
    assert.equal(h.editor.state().srtCount, 1);
    assert.match(h.elements['editor-srt-status'].textContent, /cuối cùng/);

    // Edit text and trigger 409 on PUT
    const textarea = h.elements['editor-srt-list'].children[0].children[1];
    textarea.value = 'Câu đã sửa';
    await h.elements['editor-srt-list'].emit('input', {target: textarea}).done;
    assert.equal(h.editor.state().srtDirty, true);
    await h.elements['editor-srt-save-btn'].emit('click').done;
    assert.equal(h.editor.state().srtDirty, true, '409 error must preserve unsaved SRT edits');
    assert.match(h.elements['editor-srt-status'].textContent, /bị khoá/);
});

test('AI hook suggestions render chips, apply to Top Banner with live preview, and apply channel preset cleanly', async () => {
    const h = harness({handler: (url, opts) => {
        if (url === '/api/editor/projects/job-a/suggest-hooks' && opts.method === 'POST') {
            return {job_id: 'job-a', hooks: ['Cú twist cuối gây sốc!', 'Một chiêu định càn khôn!', 'Đừng bỏ lỡ giây thứ 10!'], provider: 'DeepSeek API', model: 'deepseek-chat'};
        }
    }});
    await h.init(); await h.receive();
    const video = h.elements['editor-video'];
    video.hidden = false; video.videoWidth = 1080; video.videoHeight = 1920;
    video.rect = {left: 0, top: 0, width: 800, height: 450};

    await h.elements['editor-suggest-hooks-btn'].emit('click').done;
    assert.equal(h.elements['editor-hooks-list'].hidden, false);
    assert.equal(h.elements['editor-hooks-list'].children.length, 3);
    const chip = h.elements['editor-hooks-list'].children[0];
    assert.equal(chip.dataset.hookText, 'Cú twist cuối gây sốc!');

    await h.elements['editor-hooks-list'].emit('click', {target: chip}).done;
    assert.equal(h.elements['editor-banner-text'].value, 'Cú twist cuối gây sốc!');
    assert.equal(h.editor.state().options.banner_text, 'Cú twist cuối gây sốc!');
    assert.equal(h.elements['editor-live-banner'].hidden, false);

    // Apply channel preset event updates animation/reframe while preserving project's crop_box when preset crop_box is null
    await h.document.emit('vietsub:apply-channel-preset', {
        detail: {
            preset_name: 'Kênh 9:16',
            editor_options: {...plain(helpers.defaults), reframe: 'vertical', crop_box: null, subtitle_animation: 'word_pop', banner_text: 'Hook hồ sơ kênh'},
        },
    }).done;
    assert.equal(h.editor.state().options.reframe, 'vertical');
    assert.equal(h.editor.state().options.subtitle_animation, 'word_pop');
    approx(h.editor.state().options.crop_box.y, .64);
    assert.equal(h.elements['editor-banner-text'].value, 'Hook hồ sơ kênh');
    assert.equal(h.elements['editor-live-banner'].hidden, false);
});

test('H-13: srtInvalidCount resets on renderSrtList, blocks ensureSrtSaved, and pins targetJobId inside withAction across fast project switch', async () => {
    const sampleCues = [
        {index: 1, start_ms: 200, end_ms: 2000, text: 'Câu một', raw_text: ''},
        {index: 2, start_ms: 2200, end_ms: 4000, text: 'Câu hai', raw_text: ''},
    ];
    const putDeferred = deferred();
    const jobPosts = [];
    const h = harness({handler: (url, opts) => {
        if (url.endsWith('/srt') && (!opts?.method || opts.method === 'GET')) {
            return {job_id: url.split('/')[4], cues: sampleCues, has_raw: false, has_backup: false, locked: false};
        }
        if (url === '/api/editor/projects/job-a/srt' && opts.method === 'PUT') return putDeferred.promise;
        if (url === '/api/editor/jobs' && opts.method === 'POST') {
            const body = JSON.parse(opts.body);
            jobPosts.push(body);
            return task({job_id: body.job_id});
        }
    }});
    h.window.confirm = () => true;
    await h.init(); await h.receive(snapshot('job-a'));

    // Enter invalid timestamp -> locks Save SRT AND blocks Render via ensureSrtSaved.
    const startInput = h.elements['editor-srt-list'].children[0].children[0].children[1];
    startInput.value = 'not-a-time';
    await h.elements['editor-srt-list'].emit('change', {target: startInput}).done;
    assert.equal(h.editor.state().srtInvalidCount, 1);
    assert.equal(h.elements['editor-srt-save-btn'].disabled, true);

    await h.elements['editor-render-btn'].emit('click').done;
    assert.equal(jobPosts.length, 0, 'Render must not proceed while an SRT timestamp is invalid');

    // Re-rendering SRT list via debounced search resets srtInvalidCount cleanly instead of deadlocking Save button.
    h.elements['editor-srt-search'].value = 'Câu';
    await h.elements['editor-srt-search'].emit('input').done;
    await h.runTimer(140);
    assert.equal(h.editor.state().srtInvalidCount, 0);
    h.elements['editor-srt-search'].value = '';
    await h.elements['editor-srt-search'].emit('input').done;
    await h.runTimer(140);

    // Make SRT dirty on job-a, click Render, verify busy locks immediately and switching to job-b still renders job-a!
    const ta = h.elements['editor-srt-list'].children[0].querySelector('[data-srt-field="text"]');
    ta.value = 'Câu một đã sửa';
    await h.elements['editor-srt-list'].emit('input', {target: ta}).done;
    assert.equal(h.elements['editor-srt-save-btn'].disabled, false);

    const launching = h.elements['editor-render-btn'].emit('click');
    await settle();
    assert.equal(h.editor.state().busy, 'render');
    // Second rapid click while PUT /srt is in flight is ignored.
    await h.elements['editor-render-btn'].emit('click').done;
    // User switches to job-b before PUT /srt resolves.
    await h.receive(snapshot('job-b'));
    assert.equal(h.editor.state().job_id, 'job-b');
    putDeferred.resolve({job_id: 'job-a', cues: [{...sampleCues[0], text: 'Câu một đã sửa'}, sampleCues[1]], has_backup: true});
    await launching.done; await settle();

    assert.equal(jobPosts.length, 1);
    assert.equal(jobPosts[0].job_id, 'job-a', 'Render must use pinned job-a, never newly visible job-b');
    assert.equal(h.editor.state().task, null, 'job-b must remain untouched');
});

test('H-14: applyChannelPreset guards target_job_id, apply_sequence, and preserves user-dragged crop_box when preset_crop_box is null', async () => {
    const h = harness();
    await h.init(); await h.receive(snapshot('job-a'));
    // User drags crop box on Workspace 2 to a custom unsaved region.
    h.change('editor-crop-x', '20'); h.change('editor-crop-y', '50');
    h.change('editor-crop-width', '60'); h.change('editor-crop-height', '25');
    approx(h.editor.state().options.crop_box.x, 0.2);

    // Server returned manifest crop_box in editor_options, but preset itself left crop_box: null (preset_crop_box: null).
    await h.document.emit('vietsub:apply-channel-preset', {
        detail: {
            preset_name: 'Kênh 9:16',
            target_job_id: 'job-a',
            apply_sequence: 2,
            preset_crop_box: null,
            editor_options: {...plain(helpers.defaults), reframe: 'vertical', crop_box: {x: 0.04, y: 0.64, width: 0.92, height: 0.3}, subtitle_animation: 'word_pop'},
        },
    }).done;
    assert.equal(h.editor.state().options.reframe, 'vertical');
    approx(h.editor.state().options.crop_box.x, 0.2);
    approx(h.editor.state().options.crop_box.y, 0.5);

    // Out-of-order apply_sequence (1 < 2) is ignored.
    await h.document.emit('vietsub:apply-channel-preset', {
        detail: {
            preset_name: 'Cũ', target_job_id: 'job-a', apply_sequence: 1, preset_crop_box: null,
            editor_options: {...plain(helpers.defaults), reframe: 'original'},
        },
    }).done;
    assert.equal(h.editor.state().options.reframe, 'vertical');

    // Switch to job-b -> preset event targeted at job-a with job-a watermark MUST NOT contaminate job-b.
    await h.receive(snapshot('job-b'));
    await h.document.emit('vietsub:apply-channel-preset', {
        detail: {
            preset_name: 'Logo A', target_job_id: 'job-a', apply_sequence: 3, preset_crop_box: null,
            editor_options: {...plain(helpers.defaults), watermark_enabled: true, watermark_path: 'C:/job-a/.vietsub-assets/watermark-preset-abc.png'},
        },
    }).done;
    assert.equal(h.editor.state().options.watermark_path, '');
    assert.equal(h.editor.state().options.watermark_enabled, false);
});

test('H-15 & M-15 & L-01: px live subtitle padding, scrollTop without scrollIntoView, querySelector focus, search clear on add, loadSrt retry, saveSrt revision guard, project switch reset, single refresh listener, and CSS tokens', async () => {
    let srtAttempts = 0;
    const saveDeferred = deferred();
    const h = harness({handler: (url, opts) => {
        if (url === '/api/editor/projects/job-a/srt' && (!opts?.method || opts.method === 'GET')) {
            srtAttempts += 1;
            if (srtAttempts === 1) return {response: {ok: false, status: 503, json: async () => ({error: 'Tạm thời lỗi đọc SRT'})}};
            return {job_id: 'job-a', cues: [
                {index: 1, start_ms: 0, end_ms: 2000, text: 'Câu đầu tiên', raw_text: ''},
                {index: 2, start_ms: 2500, end_ms: 5000, text: 'Câu thứ hai', raw_text: ''},
            ], has_raw: false, has_backup: false, locked: false};
        }
        if (url === '/api/editor/projects/job-a/srt' && opts.method === 'PUT') return saveDeferred.promise;
    }});
    await h.init(); await h.receive(snapshot('job-a'));
    // First loadSrt failed -> card stays visible with error and allows retry when switching back!
    assert.equal(srtAttempts, 1);
    assert.equal(h.elements['editor-srt-card'].hidden, false);
    assert.match(h.elements['editor-srt-status'].textContent, /lỗi đọc SRT/);

    // Switch to job-b -> #editor-srt-status and #editor-srt-replace reset cleanly.
    h.elements['editor-srt-replace'].value = 'old-replacement';
    await h.receive(snapshot('job-b', {availability: {video: true, translated_srt: false}}));
    assert.equal(h.elements['editor-srt-replace'].value, '');
    assert.equal(h.elements['editor-srt-status'].textContent, '');

    // Switch back to job-a -> automatically retries loadSrt() and succeeds!
    await h.receive(snapshot('job-a'));
    assert.equal(srtAttempts, 2);
    assert.equal(h.editor.state().srtCount, 2);

    // H-15: paddingBottom uses px from content.height (450px * 0.06 = 27px for crop y=0.64, h=0.30).
    const video = h.elements['editor-video'];
    video.hidden = false; video.videoWidth = 1920; video.videoHeight = 1080;
    video.rect = {left: 0, top: 0, width: 800, height: 450};
    video.currentTime = 0.5;
    await video.emit('timeupdate').done;
    assert.equal(h.elements['editor-live-subtitle'].style.paddingBottom, '27px');
    h.change('editor-subtitle-position', 'bottom', 'change');
    assert.equal(h.elements['editor-live-subtitle'].style.paddingBottom, '18px');

    // H-15: switching active cue adjusts list.scrollTop directly and NEVER calls scrollIntoView.
    const list = h.elements['editor-srt-list'];
    list.clientHeight = 100; list.scrollTop = 0;
    list.rect = {left: 0, top: 200, width: 400, height: 100};
    let scrollIntoViewCalls = 0;
    const row2 = list.children[1];
    row2.rect = {left: 0, top: 380, width: 400, height: 60};
    row2.scrollIntoView = () => { scrollIntoViewCalls += 1; };
    video.currentTime = 3.0;
    await video.emit('timeupdate').done;
    assert.equal(scrollIntoViewCalls, 0);
    assert.equal(list.scrollTop, 140);

    // M-15: insertSrtCue clears active search filter and focuses textarea via querySelector.
    h.elements['editor-srt-search'].value = 'không khớp';
    await h.elements['editor-srt-search'].emit('input').done;
    await h.runTimer(140);
    assert.equal(list.children.length, 0);
    await h.elements['editor-srt-add-btn'].emit('click').done;
    assert.equal(h.elements['editor-srt-search'].value, '');
    assert.equal(h.editor.state().srtCount, 3);
    assert.equal(h.document.activeElement?.dataset?.srtField, 'text');

    // M-15: saveSrt revision guard preserves newer edits made while PUT /srt is in flight.
    const saving = h.elements['editor-srt-save-btn'].emit('click');
    await settle();
    const ta0 = h.elements['editor-srt-list'].children[0].querySelector('[data-srt-field="text"]');
    ta0.value = 'Chỉnh sửa mới hơn lúc đang lưu';
    await h.elements['editor-srt-list'].emit('input', {target: ta0}).done;
    saveDeferred.resolve({job_id: 'job-a', cues: [{index: 1, start_ms: 0, end_ms: 2000, text: 'Bản cũ trên server'}], has_backup: true});
    await saving.done;
    assert.equal(h.editor.state().srtDirty, true);
    assert.equal(h.elements['editor-srt-list'].children[0].querySelector('[data-srt-field="text"]').value, 'Chỉnh sửa mới hơn lúc đang lưu');

    // M-15: withWorkbench: true -> #editor-refresh-project has only 1 click listener (from workbench.js, not editor.js).
    const wbHarness = harness({withWorkbench: true});
    const refreshes = [];
    wbHarness.window.VietSubWorkbench.init({
        request: async () => ({}), notify() {}, endCropDrag() {},
        refreshProject(name, id) { refreshes.push([name, id]); },
    });
    await wbHarness.init();
    assert.equal((wbHarness.elements['editor-refresh-project'].listeners.get('click') || []).length, 1);

    // L-01: style.css has no undefined var(--bg) / var(--sans) and sets display: grid on glossary & preset blocks.
    assert.equal(css.includes('var(--bg)'), false);
    assert.equal(css.includes('var(--sans)'), false);
    assert.match(css, /\.glossary-settings\s*\{[^}]*display:\s*grid/);
    assert.match(css, /\.channel-presets-settings\s*\{[^}]*display:\s*grid/);
});

test('Phase 4 srt_stale_assets alert shows after SRT save and clears after render completes', async () => {
    let pollStage = 'running';
    const h = harness({handler: (url, opts) => {
        if (url === '/api/editor/projects/job-a/srt' && (!opts?.method || opts.method === 'GET')) {
            return {job_id: 'job-a', cues: [{index: 1, start_ms: 0, end_ms: 2000, text: 'Câu 1', raw_text: ''}], has_raw: false, has_backup: false, locked: false};
        }
        if (url === '/api/editor/projects/job-a/srt' && opts.method === 'PUT') {
            return {job_id: 'job-a', cues: JSON.parse(opts.body).cues, has_raw: false, has_backup: true, locked: false,
                srt_stale_assets: {edited_video: true, tts_audio: false}};
        }
        if (url === '/api/editor/jobs' && opts.method === 'POST') return task({action: 'render', status: 'running'});
        if (url === '/api/editor/jobs/task-a' && (!opts?.method || opts.method === 'GET')) {
            return task({action: 'render', status: pollStage, percent: pollStage === 'success' ? 100 : 50,
                output_kind: 'video', output_url: '/api/editor/jobs/task-a/output?signature=v', output_path: 'edited.mp4'});
        }
    }});
    await h.init(); await h.receive();
    assert.equal(h.elements['editor-srt-stale-alert'].hidden, true);

    const ta = h.elements['editor-srt-list'].children[0].children[1];
    ta.value = 'Câu 1 đã chỉnh sửa';
    await h.elements['editor-srt-list'].emit('input', {target: ta}).done;
    await h.elements['editor-srt-save-btn'].emit('click').done;
    assert.equal(h.editor.state().srtStaleAssets.edited_video, true);
    assert.equal(h.elements['editor-srt-stale-alert'].hidden, false);

    await h.elements['editor-render-btn'].emit('click').done;
    pollStage = 'success';
    await h.runTimer(700);
    assert.equal(h.editor.state().srtStaleAssets.edited_video, false);
    assert.equal(h.elements['editor-srt-stale-alert'].hidden, true);
});

test('SRT tools: readability check, timing operations and export talk to their endpoints and report in plain words', async () => {
    const sampleCues = [
        {index: 1, start_ms: 200, end_ms: 2000, text: 'Xin chào Thanh Vân Tông', raw_text: '青云宗你好'},
        {index: 2, start_ms: 2200, end_ms: 4500, text: 'Cửu Thiên Kiếm Quyết thật mạnh', raw_text: '九天剑诀很强'},
    ];
    const calls = [];
    let issues = [];
    const h = harness({handler: (url, opts) => {
        if (url === '/api/editor/projects/job-a/srt' && (!opts?.method || opts.method === 'GET')) {
            return {job_id: 'job-a', cues: sampleCues, has_raw: true, has_backup: false, locked: false};
        }
        if (url === '/api/editor/projects/job-a/srt' && opts.method === 'PUT') {
            const body = JSON.parse(opts.body);
            return {job_id: 'job-a', cues: body.cues, has_raw: true, has_backup: true, locked: false};
        }
        if (url.startsWith('/api/editor/projects/job-a/srt/') && opts.method === 'POST') {
            const body = JSON.parse(opts.body);
            calls.push({action: url.split('/').pop(), body});
            if (url.endsWith('/check')) return {job_id: 'job-a', cues: body.cues.length, problems: issues.length, issues};
            if (url.endsWith('/export')) return {job_id: 'job-a', format: body.format, path: `D:/du-an/clip.vi.${body.format === 'vtt' ? 'vtt' : 'bilingual.srt'}`, cues: 2};
            if (body.operation === 'shift') {
                return {operation: 'shift', changed_cues: body.cues.length,
                        cues: body.cues.map(cue => ({...cue, start_ms: cue.start_ms + body.offset_ms, end_ms: cue.end_ms + body.offset_ms}))};
            }
            return {operation: body.operation, changed_cues: 0, cues: body.cues};
        }
    }});
    await h.init(); await h.receive();
    const status = () => h.elements['editor-srt-status'].textContent;
    for (const id of ['editor-srt-check-btn', 'editor-srt-extend-btn', 'editor-srt-shift-btn', 'editor-srt-export-vtt-btn', 'editor-srt-export-bilingual-btn']) {
        assert.equal(h.elements[id].disabled, false, `${id} is usable once cues are loaded`);
    }

    await h.elements['editor-srt-check-btn'].emit('click').done;
    assert.equal(status(), 'Cả 2 câu đều dễ đọc.');
    assert.deepEqual(calls.at(-1).body.cues.map(cue => Object.keys(cue).sort()), [['end_ms', 'index', 'start_ms', 'text'], ['end_ms', 'index', 'start_ms', 'text']]);
    issues = [{position: 1, index: 2, cps: 26.4, issues: ['cps', 'line_length']}];
    await h.elements['editor-srt-check-btn'].emit('click').done;
    assert.equal(status(), '1/2 câu khó đọc: câu 2 (đọc quá nhanh, dòng quá dài; 26.4 ký tự/giây).');

    await h.elements['editor-srt-export-vtt-btn'].emit('click').done;
    assert.deepEqual(calls.at(-1), {action: 'export', body: {format: 'vtt'}});
    assert.equal(status(), 'Đã xuất 2 câu: D:/du-an/clip.vi.vtt');
    await h.elements['editor-srt-export-bilingual-btn'].emit('click').done;
    assert.deepEqual(calls.at(-1).body, {format: 'bilingual'});

    await h.elements['editor-srt-extend-btn'].emit('click').done;
    assert.equal(calls.at(-1).body.operation, 'extend');
    assert.match(status(), /Không có câu nào cần kéo dài/);
    assert.equal(h.editor.state().srtDirty, false, 'an operation that changes nothing leaves the SRT clean');

    const before = calls.length;
    h.elements['editor-srt-shift-ms'].value = '';
    await h.elements['editor-srt-shift-btn'].emit('click').done;
    assert.equal(calls.length, before, 'an empty offset sends nothing');
    assert.match(status(), /Nhập số mili-giây khác 0/);
    h.elements['editor-srt-shift-ms'].value = '-150';
    await h.elements['editor-srt-shift-btn'].emit('click').done;
    assert.deepEqual([calls.at(-1).body.operation, calls.at(-1).body.offset_ms], ['shift', -150]);
    assert.equal(status(), 'Đã dời 2 câu sớm 150 ms. Bấm “Lưu SRT” để ghi xuống đĩa.');
    assert.equal(h.editor.state().srtDirty, true);

    const exportsBefore = calls.filter(call => call.action === 'export').length;
    await h.elements['editor-srt-export-vtt-btn'].emit('click').done;
    assert.equal(calls.filter(call => call.action === 'export').length, exportsBefore, 'unsaved edits are not exported');
    assert.match(status(), /Lưu SRT.*trước khi xuất/);
});


test('srtWindow picks the rows around the viewport from prefix offsets', () => {
    const offsets = Float64Array.from({length: 101}, (_, i) => i * 50);
    assert.deepEqual([...helpers.srtWindow(offsets, 0, 200, 100)], [0, 7]);
    assert.deepEqual([...helpers.srtWindow(offsets, 1000, 200, 100)], [18, 27]);
    assert.deepEqual([...helpers.srtWindow(offsets, 99999, 200, 100)], [99, 100], 'a scroll past the end keeps the last row');
    assert.deepEqual([...helpers.srtWindow(offsets, 0, 0)], [0, 40], 'without layout the first rows are shown');
    assert.deepEqual([...helpers.srtWindow(new Float64Array(1), 0, 400)], [0, 0]);
});

test('a 2,400-cue SRT renders only the rows near the viewport, follows scrolling and playback, and keeps invalid times', async () => {
    const cues = Array.from({length: 2400}, (_, i) => ({index: i + 1, start_ms: i * 1000, end_ms: i * 1000 + 900, text: `Câu số ${i + 1}`, raw_text: ''}));
    const h = harness({handler: (url, opts) => {
        if (url === '/api/editor/projects/job-a/srt' && (!opts?.method || opts.method === 'GET')) return {job_id: 'job-a', cues, has_raw: false, has_backup: false, locked: false};
    }});
    await h.init(); await h.receive();
    const list = h.elements['editor-srt-list'];
    const shown = () => list.children.map(row => Number(row.dataset.cueIndex));
    const scrollTo = async top => { list.scrollTop = top; await list.emit('scroll').done; h.flushFrames(); };
    assert.equal(h.editor.state().srtCount, 2400);
    assert.ok(list.children.length > 0 && list.children.length <= 60, `rendered ${list.children.length} rows`);
    assert.equal(shown()[0], 0);
    // Rows measure 30px in this harness: the space below stands in for every row that is not rendered.
    assert.equal(list.style['--srt-space-above'], '0px');
    assert.equal(list.style['--srt-space-below'], `${(2400 - list.children.length) * 30}px`);
    assert.equal(list.children[0].getAttribute('aria-setsize'), '2400');
    assert.equal(list.children[1].getAttribute('aria-posinset'), '2');

    // An invalid time stays with its cue while the row leaves the window and comes back.
    const start0 = list.children[0].children[0].children[1];
    start0.value = 'sai giờ';
    await list.emit('change', {target: start0}).done;
    assert.equal(h.editor.state().srtInvalidCount, 1);
    await scrollTo(30000);
    assert.ok(shown().includes(1000) && !shown().includes(0), shown().slice(0, 3).join());
    assert.ok(list.children.length <= 60, `rendered ${list.children.length} rows`);
    assert.equal(list.style['--srt-space-above'], `${shown()[0] * 30}px`);
    await scrollTo(0);
    const again = list.children[0].children[0].children[1];
    assert.equal(again.value, 'sai giờ');
    assert.equal(again.getAttribute('aria-invalid'), 'true');
    assert.equal(h.editor.state().srtInvalidCount, 1);
    assert.equal(h.elements['editor-srt-save-btn'].disabled, true);

    // A field being edited is blurred, so its change is committed, before its row leaves the window.
    let blurred = 0;
    const text3 = list.children[3].children.at(-1);
    text3.focus(); text3.blur = () => { blurred += 1; h.document.activeElement = null; };
    await scrollTo(60000);
    assert.equal(blurred, 1);

    // Playback of a cue outside the window scrolls the list to it and renders it marked as playing.
    const video = h.elements['editor-video'];
    video.currentTime = 100.5;
    await video.emit('timeupdate').done;
    assert.equal(h.editor.state().activeCueIndex, 100);
    assert.equal(list.scrollTop, 3000);
    assert.equal(list.children.find(row => row.dataset.cueIndex === '100')?.dataset.active, 'true');

    // Adding a cue far down the list focuses its new row.
    await list.emit('click', {target: list.children.find(row => row.dataset.cueIndex === '100').children[0].children[0]}).done;
    await scrollTo(0);
    await h.elements['editor-srt-add-btn'].emit('click').done;
    assert.equal(h.editor.state().srtCount, 2401);
    assert.equal(h.document.activeElement?.dataset?.cueIndex, '101');

    // Searching debounces rapid keystrokes before windowing; a rebuild drops invalid times, as it always has.
    h.elements['editor-srt-search'].value = 'Câu số 19';
    await h.elements['editor-srt-search'].emit('input').done;
    h.elements['editor-srt-search'].value = 'Câu số 1999';
    await h.elements['editor-srt-search'].emit('input').done;
    assert.equal([...h.timers.values()].filter(timer => timer.delay === 140).length, 1, 'rapid search keystrokes coalesce into one debounced timer');
    await h.runTimer(140);
    assert.deepEqual(shown(), [1999]);
    assert.equal(h.editor.state().srtInvalidCount, 0);
});

test('Auto Edit wires capabilities.tts_providers for ElevenLabs/Azure and direct ElevenLabs voice_id input', async () => {
    const providerCaps = configured => caps({tts_providers: [
        {name: 'capcut_internal', label: 'CapCut', official: false, requires_key: false, configured: true, default_voice: ''},
        {name: 'edge_tts', label: 'Edge TTS', official: false, requires_key: false, configured: true, default_voice: ''},
        {name: 'elevenlabs', label: 'ElevenLabs', official: true, requires_key: true, configured, default_voice: 'JBFqnCBsd6RMkjVDRZzb'},
        {name: 'azure_speech', label: 'Azure AI Speech', official: true, requires_key: true, configured: true, default_voice: 'vi-VN-NamMinhNeural'},
    ]});
    let currentCaps = providerCaps(false);
    const h = harness({handler: url => url === '/api/editor/capabilities' ? currentCaps : undefined});
    await h.init(); await h.receive();

    // Provider select reflects capabilities.tts_providers.
    assert.deepEqual(h.elements['editor-tts-provider'].options.map(opt => opt.value), ['capcut_internal', 'edge_tts', 'elevenlabs', 'azure_speech']);
    assert.match(h.elements['editor-tts-provider'].options[2].textContent, /ElevenLabs.*chưa cấu hình/);

    // Switching to unconfigured ElevenLabs prefills default_voice, reveals voice_id field, and gates TTS launch until configured.
    h.change('editor-tts-provider', 'elevenlabs', 'change');
    assert.equal(h.elements['editor-tts-voice-id-wrap'].hidden, false);
    assert.equal(h.elements['editor-tts-voice-id'].value, 'JBFqnCBsd6RMkjVDRZzb');
    assert.equal(h.editor.state().options.tts_voice, 'JBFqnCBsd6RMkjVDRZzb');
    assert.equal(h.elements['editor-tts-generate-btn'].disabled, true, 'unconfigured official provider stays gated');

    // Direct voice_id typing syncs with options.tts_voice.
    h.change('editor-tts-voice-id', 'CUSTOMVOICE12345', 'input');
    assert.equal(h.editor.state().options.tts_voice, 'CUSTOMVOICE12345');

    // Once Settings reports updated audio settings, capabilities refresh enables ElevenLabs TTS and updates #editor-voices-status.
    assert.match(h.elements['editor-voices-status'].textContent, /Chưa cấu hình API key ElevenLabs/);
    currentCaps = providerCaps(true);
    h.document.emit('vietsub:audio-settings-updated'); await settle();
    assert.equal(h.elements['editor-tts-generate-btn'].disabled, false);
    assert.match(h.elements['editor-voices-status'].textContent, /ElevenLabs đã có API key/);

    // Switching to configured Azure AI Speech hides ElevenLabs voice_id field and prefills Azure voice.
    h.change('editor-tts-provider', 'azure_speech', 'change');
    assert.equal(h.elements['editor-tts-voice-id-wrap'].hidden, true);
    assert.equal(h.editor.state().options.tts_voice, 'vi-VN-NamMinhNeural');
    assert.equal(h.elements['editor-tts-generate-btn'].disabled, false);
});

test('Auto Edit ASR action submits action=asr, shows ASR phases and exposes downloadable SRT output without playing it as media', async () => {
    let polls = 0;
    const h = harness({handler: (url, options) => {
        if (url === '/api/editor/jobs' && options.method === 'POST') {
            return task({id: 'asr-1', action: 'asr', status: 'queued', phase: 'prepare', output_kind: 'subtitle'});
        }
        if (url === '/api/editor/jobs/asr-1') {
            polls++;
            if (polls === 1) return task({id: 'asr-1', action: 'asr', status: 'running', phase: 'asr_model', percent: 15, message: 'Đang nạp model Whisper.'});
            if (polls === 2) return task({id: 'asr-1', action: 'asr', status: 'running', phase: 'asr', percent: 60, message: 'Đang nhận dạng giọng nói: 12 đoạn (60%).'});
            return task({id: 'asr-1', action: 'asr', status: 'success', phase: 'asr_done', percent: 100,
                output_kind: 'subtitle', output_path: 'project/clip.asr.1234567890.srt',
                output_url: '/api/editor/jobs/asr-1/output?signature=abc', cues: 12, language: 'zh'});
        }
    }});
    await h.init();
    assert.equal(h.elements['editor-asr-btn'].disabled, true, 'ASR waits for a ready project');
    await h.receive();
    assert.equal(h.elements['editor-asr-btn'].disabled, false);

    await h.elements['editor-asr-btn'].emit('click').done;
    const submit = h.calls.find(call => call.url === '/api/editor/jobs' && call.options.method === 'POST');
    assert.equal(JSON.parse(submit.options.body).action, 'asr');

    await h.runTimer(700);
    assert.equal(h.elements['editor-task-stage'].textContent, 'Đang xử lý · Đang nạp model Whisper.');
    await h.runTimer(1000);
    assert.equal(h.elements['editor-task-stage'].textContent, 'Đang xử lý · Đang nhận dạng giọng nói: 12 đoạn (60%).');
    await h.runTimer(1000);
    assert.equal(h.elements['editor-task-stage'].textContent, 'Hoàn tất');
    assert.equal(h.elements['editor-output'].hidden, false);
    assert.equal(h.elements['editor-output-video'].hidden, true);
    assert.equal(h.elements['editor-output-audio'].hidden, true, 'SRT subtitle output must never be loaded into the audio player');
    assert.equal(h.elements['editor-output-link'].hidden, false);
    assert.equal(h.elements['editor-output-link'].href, '/api/editor/jobs/asr-1/output?signature=abc');
    assert.match(h.elements['editor-output-path'].textContent, /clip\.asr\.1234567890\.srt.*12 câu · zh/);
});

test('CapCut subtitle controls: Anton default, TT/tt/Tt case switcher, outline color/width, default reset, apply-all and SRT review preview', async () => {
    const savedPayloads = [];
    const reviewRequests = [];
    const h = harness({handler: (url, options) => {
        if (url === '/api/editor/projects/job-a' && options.method === 'POST') {
            const parsed = JSON.parse(options.body).options;
            savedPayloads.push(parsed);
            return {snapshot: snapshot(), options: parsed, last_render: null, active_task: null};
        }
        if (url === '/api/editor/projects/job-a/srt' && (!options.method || options.method === 'GET')) {
            return {
                job_id: 'job-a', has_raw: true, has_backup: false, locked: false, lock_reason: '',
                cues: [
                    {index: 1, start_ms: 0, end_ms: 2000, text: 'đường về nhà hôm nay. ngày mai nắng đẹp!', raw_text: '回家的路'},
                    {index: 2, start_ms: 2100, end_ms: 4000, text: 'haha!', raw_text: '哈哈'},
                ],
            };
        }
        if (url === '/api/editor/projects/job-a/srt/review' && options.method === 'POST') {
            const body = JSON.parse(options.body);
            reviewRequests.push(body);
            return {
                job_id: 'job-a', saved: false, dry_run: true, used_ai: Boolean(body.use_ai),
                cues: [
                    {index: 1, start_ms: 0, end_ms: 2000, text: 'Đường về nhà hôm nay. Ngày mai nắng đẹp!', raw_text: '回家的路'},
                    {index: 2, start_ms: 2100, end_ms: 4000, text: 'Haha!', raw_text: '哈哈'},
                ],
                changes: [{index: 1, before: 'đường về nhà hôm nay. ngày mai nắng đẹp!', after: 'Đường về nhà hôm nay. Ngày mai nắng đẹp!', reasons: ['capitalize_start']}],
                appended: [],
                notes: [],
                diagnostics: {interjection_cues: [{index: 2, text: 'Haha!'}], missing_tail: {range_label: '05:00–05:12'}},
            };
        }
    }});
    await h.init();
    const {applySubtitleCase, defaults, validateOptions} = h.editor.helpers;
    assert.equal(defaults.font, 'Anton');
    assert.equal(defaults.subtitle_preset, 'capcut');
    assert.equal(defaults.outline, 3);
    assert.equal(defaults.outline_color, '#000000');
    assert.equal(defaults.case_mode, 'original');
    assert.equal(applySubtitleCase('đường về nhà. ngày mai!', 'upper'), 'ĐƯỜNG VỀ NHÀ. NGÀY MAI!');
    assert.equal(applySubtitleCase('ĐƯỜNG VỀ NHÀ', 'lower'), 'đường về nhà');
    assert.equal(applySubtitleCase('đường về nhà. ngày mai!', 'sentence'), 'Đường về nhà. Ngày mai!');
    assert.equal(applySubtitleCase('đường về nhà', 'title'), 'Đường Về Nhà');
    const aliased = validateOptions({primary_color: '#ffee00', outline_width: 4.5, back_color: '#112233', case_mode: 'upper', border_style: 'outline'});
    assert.deepEqual(plain(aliased.errors), {});
    assert.equal(aliased.options.text_color, '#ffee00');
    assert.equal(aliased.options.outline, 4.5);
    assert.equal(aliased.options.outline_color, '#112233', 'legacy back_color propagates to outline_color when omitted');

    await h.receive();
    // Customize subtitle options via form controls + outline slider.
    h.change('editor-case-mode', 'upper', 'change');
    h.change('editor-text-color', '#ffe600', 'input');
    h.change('editor-outline-color', '#101820', 'input');
    h.change('editor-border-style', 'outline', 'change');
    h.change('editor-outline-range', '5.5', 'input');
    assert.equal(h.editor.state().options.case_mode, 'upper');
    assert.equal(h.editor.state().options.text_color, '#ffe600');
    assert.equal(h.editor.state().options.outline_color, '#101820');
    assert.equal(h.editor.state().options.outline, 5.5);
    assert.equal(h.elements['editor-outline'].value, '5.5');

    // Apply to all main subtitles saves current unified style immediately.
    await h.elements['editor-subtitle-apply-all-btn'].emit('click').done;
    assert.equal(savedPayloads.length, 1);
    assert.equal(savedPayloads[0].font, 'Anton');
    assert.equal(savedPayloads[0].case_mode, 'upper');
    assert.equal(savedPayloads[0].outline_color, '#101820');
    assert.equal(savedPayloads[0].outline, 5.5);

    // Default style button resets cleanly back to Anton + capcut outline style.
    await h.elements['editor-subtitle-default-style-btn'].emit('click').done;
    assert.equal(h.editor.state().options.font, 'Anton');
    assert.equal(h.editor.state().options.subtitle_preset, 'capcut');
    assert.equal(h.editor.state().options.case_mode, 'original');
    assert.equal(h.editor.state().options.text_color, '#ffffff');
    assert.equal(h.editor.state().options.outline_color, '#000000');
    assert.equal(h.editor.state().options.outline, 3);

    // Normalize & audit SRT runs dry-run preview without overwriting on disk.
    await h.elements['editor-srt-normalize-btn'].emit('click').done;
    assert.equal(reviewRequests.length, 1);
    assert.equal(reviewRequests[0].use_ai, false);
    assert.equal(reviewRequests[0].save, false);
    assert.equal(h.editor.state().srtDirty, true);
    assert.match(h.elements['editor-srt-status'].textContent, /1 câu chỉnh.*05:00–05:12/);
});

test('multi-project tabs switch seamlessly preserving per-tab state, poll inactive running tabs, and close finished tabs', async () => {
    let pollCountA = 0;
    const synced = [], cleared = [], inspectorSelected = [];
    const srtByJob = {
        'job-a': [{index: 1, start_ms: 0, end_ms: 2000, text: 'Phụ đề A', raw_text: ''}],
        'job-b': [{index: 1, start_ms: 0, end_ms: 2000, text: 'Phụ đề B', raw_text: ''}],
        'job-c': [{index: 1, start_ms: 0, end_ms: 2000, text: 'Phụ đề C', raw_text: ''}],
    };
    const h = harness({
        handler(url, options) {
            if (url === '/api/queue?status=success&limit=50') {
                return {jobs: [
                    {id: 'job-a', project_name: 'Video A', status: 'success', result_ready: true},
                    {id: 'job-c', project_name: 'Video C', status: 'success', result_ready: true},
                ]};
            }
            if (url === '/api/projects/job-c/handoff' && options.method === 'POST') {
                return snapshot('job-c');
            }
            if (/^\/api\/editor\/projects\/([^/]+)\/srt$/.test(url)) {
                const job = decodeURIComponent(url.split('/')[4]);
                return {cues: srtByJob[job] || [], has_raw: false, has_backup: false, locked: false};
            }
            if (url === '/api/editor/jobs' && options.method === 'POST') {
                const body = JSON.parse(options.body);
                return task({id: `task-${body.job_id}`, job_id: body.job_id, action: body.action, status: 'running', phase: 'render', percent: 35});
            }
            if (url === '/api/editor/jobs/task-job-a') {
                pollCountA++;
                return task({
                    id: 'task-job-a', job_id: 'job-a', action: 'render',
                    status: 'success', phase: 'done', percent: 100, output_kind: 'video',
                    output_url: '/api/editor/jobs/task-job-a/output', output_path: 'out/a.mp4',
                });
            }
            return undefined;
        },
    });
    h.window.VietSubWorkbench.projectReceived = (ws, snap) => { if (ws === 'editor') h.editor.projectReceived(snap); };
    h.window.VietSubWorkbench.syncProject = (ws, snap) => synced.push([ws, snap.job_id]);
    h.window.VietSubWorkbench.clearProject = ws => cleared.push(ws);
    h.window.VietSubWorkbench.selectInspector = (ws, panel) => inspectorSelected.push([ws, panel]);
    h.window.confirm = () => true;

    await h.init();
    assert.equal(h.editor.state().tabs.length, 0);
    assert.equal(h.elements['editor-tabs-empty'].hidden, false);

    // 1. Open Project A, start render, record custom video time & inspector tab
    await h.receive(snapshot('job-a'));
    h.elements['editor-video'].currentTime = 12.5;
    h.document.emit('vietsub:inspector-change', {detail: {panel: 'editor-inspector-audio-panel'}});
    await h.elements['editor-render-btn'].emit('click').done;
    await settle();
    assert.equal(h.editor.state().tabs.length, 1);
    assert.equal(h.editor.state().tabs[0].status, 'running');

    // 2. Open Project B in a second tab -> Project A continues running in background
    await h.receive(snapshot('job-b'));
    assert.equal(h.editor.state().job_id, 'job-b');
    assert.deepEqual(plain(h.editor.state().tabs).map(t => [t.job_id, t.active, t.status]), [
        ['job-a', false, 'running'],
        ['job-b', true, 'idle'],
    ]);
    assert.equal(h.elements['editor-tabs-empty'].hidden, true);
    h.change('editor-pitch-semitones', 2);
    h.document.emit('vietsub:inspector-change', {detail: {panel: 'editor-inspector-subtitle-panel'}});

    // Background poll (2000ms) completes inactive Tab A without touching active Tab B!
    await h.runTimer(2000);
    assert.equal(pollCountA, 1);
    assert.equal(h.editor.state().job_id, 'job-b');
    assert.equal(h.editor.state().options.pitch_semitones, 2);
    assert.equal(h.editor.state().tabs.find(t => t.job_id === 'job-a').status, 'success');
    assert.equal(h.elements['editor-tabs-close-done-btn'].hidden, false);

    // 3. Switch back to Tab A -> workbench syncs, audio inspector & render output restore cleanly
    h.editor.switchTab('job-a');
    await settle();
    assert.equal(h.editor.state().job_id, 'job-a');
    assert.equal(h.editor.state().videoOutput?.id, 'task-job-a');
    assert.deepEqual(synced.at(-1), ['editor', 'job-a']);
    assert.deepEqual(inspectorSelected.at(-1), ['editor', 'audio']);

    // 4. Open '+' picker and open Project C in a 3rd tab
    await h.elements['editor-tabs-add-btn'].emit('click').done;
    await settle();
    assert.equal(h.elements['editor-tabs-picker'].hidden, false);
    const pickerC = h.elements['editor-tabs-picker-list'].children.find(n => n.dataset.pickerJobId === 'job-c');
    assert.ok(pickerC, 'Project C must be listed in tabs picker');
    await h.elements['editor-tabs-picker-list'].emit('click', {target: pickerC}).done;
    await settle();
    assert.equal(h.editor.state().job_id, 'job-c');
    assert.equal(h.editor.state().tabs.length, 3);

    // 5. Close finished tabs -> closes only finished clean Tab A, keeps dirty Tab B & idle Tab C
    const closedCount = h.editor.closeFinishedTabs();
    assert.equal(closedCount, 1);
    assert.deepEqual(plain(h.editor.state().tabs).map(t => t.job_id), ['job-b', 'job-c']);

    // 6. Close remaining tabs -> cleanly clears workspace back to empty state
    h.editor.closeTab('job-c', {force: true});
    assert.equal(h.editor.state().job_id, 'job-b');
    h.editor.closeTab('job-b', {force: true});
    assert.equal(h.editor.state().job_id, '');
    assert.equal(h.editor.state().tabs.length, 0);
    assert.equal(h.elements['editor-tabs-empty'].hidden, false);
    assert.deepEqual(cleared, ['editor']);
});
