// static/api-token.js: the token comes from the page in browser mode and from the native bridge in the desktop window.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const source = readFileSync(new URL('../../static/api-token.js', import.meta.url), 'utf8');

function load({token = '', pywebview} = {}) {
    const meta = {content: token};
    const listeners = new Map();
    const window = {
        pywebview,
        addEventListener(type, handler) { listeners.set(type, handler); },
    };
    const document = {querySelector: selector => (selector === 'meta[name="api-token"]' ? meta : null)};
    vm.runInContext(source, vm.createContext({window, document, Promise, String, Object}));
    return {meta, window, listeners, token: window.VietSubToken};
}

test('browser mode: the token in the page is ready at once and the bridge is not needed', async () => {
    const page = load({token: 'from-page'});
    await page.token.ready;
    assert.equal(page.token.get(), 'from-page');
    assert.equal(page.listeners.size, 0);
    assert.ok(Object.isFrozen(page.token));
});

test('desktop window: an empty page waits for the bridge and then carries its token', async () => {
    const page = load();
    let settled = false;
    page.token.ready.then(() => { settled = true; });
    await Promise.resolve();
    assert.equal(settled, false, 'requests wait until the bridge exists');
    assert.equal(page.token.get(), '');
    page.window.pywebview = {api: {get_api_token: async () => 'from-bridge'}};
    page.listeners.get('pywebviewready')();
    await page.token.ready;
    assert.equal(page.token.get(), 'from-bridge');
    assert.equal(page.meta.content, 'from-bridge');
});

test('desktop window: a bridge that is already injected is used without waiting for the event', async () => {
    const page = load({pywebview: {api: {get_api_token: async () => 'early-bridge'}}});
    await page.token.ready;
    assert.equal(page.token.get(), 'early-bridge');
    assert.equal(page.listeners.size, 0);
});

test('a failing bridge does not hang the page: requests proceed without a token', async () => {
    const page = load({pywebview: {api: {get_api_token: async () => { throw new Error('bridge down'); }}}});
    await page.token.ready;
    assert.equal(page.token.get(), '');
});
