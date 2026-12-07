// Interface strings: the runtime, the two catalogs, and that the markup and the scripts take every string from them.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import vm from 'node:vm';

const read = name => readFileSync(new URL(`../../${name}`, import.meta.url), 'utf8').replace(/\r\n/g, '\n');
const SCRIPTS = ['static/app.js', 'static/editor.js', 'static/uploader.js', 'static/workbench.js'];
const VIETNAMESE = /[\u00c0-\u024f\u1e00-\u1eff]/;
const TRANSLATED_ATTRIBUTES = ['title', 'aria-label', 'placeholder', 'alt', 'aria-description', 'aria-roledescription', 'aria-valuetext', 'label', 'value'];
const ENTITIES = {amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: '\u00a0'};
const decode = text => text.replace(/&(#\d+|[a-z]+);/g, (match, name) => name[0] === '#' ? String.fromCodePoint(Number(name.slice(1))) : ENTITIES[name] ?? match);

function catalog(language) {
    let messages = null;
    vm.runInNewContext(read(`static/locales/${language}.js`), {window: {VietSubI18n: {register(lang, value) { assert.equal(lang, language); messages = value; }}}});
    return messages;
}
const vi = catalog('vi'), en = catalog('en');
const texts = message => typeof message === 'string' ? [message] : Object.values(message ?? {});
const placeholders = message => [...new Set(texts(message).flatMap(text => [...text.matchAll(/\{(\w+)\}/g)].map(match => match[1])))].sort();
const scriptKeys = source => [...source.matchAll(/\bt\('([\w.]+)'/g)].map(match => match[1]);

// Elements of the template with their own text nodes (non-blank, in order) and decoded attributes.
function templateElements() {
    const html = read('templates/index.html').replace(/<!--[\s\S]*?-->/g, '');
    const voids = new Set('area base br col embed hr img input link meta param source track wbr'.split(' '));
    const token = /<(\/?)([a-zA-Z][\w:-]*)((?:[^<>"']|"[^"]*"|'[^']*')*)>/g;
    const elements = [], stack = [];
    let last = 0, match;
    while ((match = token.exec(html))) {
        const between = html.slice(last, match.index);
        if (stack.length && between.trim()) stack.at(-1).texts.push(decode(between).trim());
        last = token.lastIndex;
        const [, closing, name, body] = match, tag = name.toLowerCase();
        if (closing) { const at = stack.findLastIndex(element => element.tag === tag); if (at >= 0) stack.splice(at); continue; }
        const attrs = {};
        for (const attr of body.matchAll(/([^\s=/]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+)))?/g)) attrs[attr[1].toLowerCase()] = decode(attr[2] ?? attr[3] ?? attr[4] ?? '');
        const element = {tag, attrs, texts: [], skip: attrs.translate === 'no' || ['script', 'style', 'title'].includes(tag) || stack.some(parent => parent.skip)};
        elements.push(element);
        if (!voids.has(tag) && !body.trim().endsWith('/')) stack.push(element);
    }
    return elements;
}

test('t() fills placeholders, picks plurals, falls back to Vietnamese and then to the key', () => {
    const context = vm.createContext({window: {}, document: {documentElement: {lang: 'en', dataset: {}}, addEventListener() {}}, Intl});
    vm.runInContext(read('static/i18n.js'), context);
    const i18n = context.window.VietSubI18n;
    i18n.register('vi', {'a.hello': 'Xin chào {name}', 'a.only_vi': 'Chỉ tiếng Việt', 'a.jobs': '{count} job'});
    i18n.register('en', {'a.hello': 'Hello {name}', 'a.jobs': {one: '{count} job', other: '{count} jobs'}});
    assert.equal(i18n.language(), 'en');
    assert.equal(i18n.t('a.hello', {name: 'An'}), 'Hello An');
    assert.equal(i18n.t('a.jobs', {count: 1}), '1 job');
    assert.equal(i18n.t('a.jobs', {count: 3}), '3 jobs');
    assert.equal(i18n.t('a.only_vi'), 'Chỉ tiếng Việt', 'a key missing in English falls back to Vietnamese');
    assert.equal(i18n.t('a.missing'), 'a.missing');
    assert.equal(i18n.t('a.hello', {}), 'Hello {name}', 'an unfilled placeholder stays visible');
    assert.equal(context.document.documentElement.dataset.i18nPending, 'false', 'the page is revealed once its catalog is applied');
});

test('markup is translated node by node and attribute by attribute, and text a script changed is left alone', () => {
    const node = value => ({nodeType: 3, nodeValue: value});
    const element = (attributes, childNodes) => ({attributes, childNodes,
        getAttribute(name) { return this.attributes[name] ?? null; }, setAttribute(name, value) { this.attributes[name] = value; }});
    const label = element({'data-i18n': 'a.one||a.two', 'data-i18n-attr': 'title:a.tip', title: 'Gợi ý'}, [node('\n  Một '), {nodeType: 1}, node(' FFmpeg '), node(' Hai\n')]);
    const changed = element({'data-i18n': 'a.one'}, [node('Một script đã đổi chữ này')]);
    const input = Object.assign(element({'data-i18n-attr': 'value:a.status', value: 'Chưa chuẩn bị'}, []), {value: 'Chưa chuẩn bị'});
    const dirtyInput = Object.assign(element({'data-i18n-attr': 'value:a.status', value: 'Chưa chuẩn bị'}, []), {value: 'Đang tải…'});
    const document = {documentElement: {lang: 'en', dataset: {}}, addEventListener() {}, querySelectorAll: () => [label, changed, input, dirtyInput]};
    const context = vm.createContext({window: {}, document, Intl});
    vm.runInContext(read('static/i18n.js'), context);
    const i18n = context.window.VietSubI18n;
    i18n.register('vi', {'a.one': 'Một', 'a.two': 'Hai', 'a.tip': 'Gợi ý', 'a.status': 'Chưa chuẩn bị'});
    assert.equal(label.childNodes[0].nodeValue, '\n  Một ', 'nothing happens before the page language has a catalog');
    i18n.register('en', {'a.one': 'One', 'a.two': 'Two', 'a.tip': 'Tip', 'a.status': 'Not prepared'});
    assert.deepEqual(label.childNodes.filter(child => child.nodeType === 3).map(child => child.nodeValue), ['\n  One ', ' FFmpeg ', ' Two\n']);
    assert.equal(label.attributes.title, 'Tip');
    assert.equal(input.attributes.value, 'Not prepared');
    assert.equal(input.value, 'Not prepared');
    assert.equal(dirtyInput.value, 'Đang tải…', 'a script-updated input value is left alone');
    assert.equal(changed.childNodes[0].nodeValue, 'Một script đã đổi chữ này');
    assert.equal(i18n.setLanguage('vi'), true);
    assert.equal(label.childNodes[3].nodeValue, ' Hai\n');
    assert.equal(input.attributes.value, 'Chưa chuẩn bị');
    assert.equal(input.value, 'Chưa chuẩn bị');
    assert.equal(document.documentElement.lang, 'vi');
    assert.equal(i18n.setLanguage('fr'), false, 'a language without a catalog is refused');
});

test('both catalogs have the same keys, real messages and the same placeholders', () => {
    assert.deepEqual(Object.keys(en).sort(), Object.keys(vi).sort());
    assert.ok(Object.keys(vi).length > 1000);
    for (const [key, message] of Object.entries(vi)) {
        for (const [language, value] of [['vi', message], ['en', en[key]]]) {
            assert.ok(texts(value).length && texts(value).every(text => typeof text === 'string' && text.trim()), `${language} ${key}`);
            if (typeof value === 'object') assert.ok(Object.hasOwn(value, 'other'), `${language} ${key} needs "other"`);
        }
        assert.deepEqual(placeholders(en[key]), placeholders(message), key);
    }
});

test('every Vietnamese text and attribute of the markup has a catalog key, and the markup shows the Vietnamese message', () => {
    for (const element of templateElements().filter(element => !element.skip)) {
        const keys = (element.attrs['data-i18n'] || '').split('|');
        assert.ok(keys.length <= Math.max(1, element.texts.length), `<${element.tag}> names more keys than it has texts`);
        element.texts.forEach((text, index) => {
            const key = keys[index] || '';
            if (VIETNAMESE.test(text)) assert.ok(key, `<${element.tag}> text without a key: ${text}`);
            if (key) assert.equal(vi[key], text, key);
        });
        const attributeKeys = Object.fromEntries((element.attrs['data-i18n-attr'] || '').split(';').filter(Boolean).map(pair => pair.split(':')));
        for (const name of TRANSLATED_ATTRIBUTES) {
            const value = element.attrs[name];
            if (value && VIETNAMESE.test(value) && !value.includes('{{')) assert.ok(attributeKeys[name], `<${element.tag} ${name}="${value}"> without a key`);
        }
        for (const [name, key] of Object.entries(attributeKeys)) assert.equal(vi[key], element.attrs[name], key);
    }
});

test('the scripts take every string from the catalog and only name keys that exist', () => {
    for (const name of SCRIPTS) {
        const source = read(name);
        const code = source.replace(/\/\*[\s\S]*?\*\//g, '').split('\n').map(line => line.replace(/^\s*\/\/.*$/, '').replace(/\s\/\/\s.*$/, ''));
        code.forEach((line, index) => assert.equal(VIETNAMESE.test(line), false, `${name}:${index + 1} has text outside the catalog: ${line.trim()}`));
        for (const key of scriptKeys(source)) assert.ok(Object.hasOwn(vi, key), `${name}: unknown key ${key}`);
    }
});

test('every catalog key is used by the markup or a script', () => {
    const html = read('templates/index.html'), used = new Set(SCRIPTS.flatMap(name => scriptKeys(read(name))));
    for (const [, keys] of html.matchAll(/data-i18n="([^"]*)"/g)) for (const key of keys.split('|').filter(Boolean)) used.add(key);
    for (const [, pairs] of html.matchAll(/data-i18n-attr="([^"]*)"/g)) for (const pair of pairs.split(';')) used.add(pair.split(':')[1]);
    assert.deepEqual(Object.keys(vi).filter(key => !used.has(key)), []);
});
