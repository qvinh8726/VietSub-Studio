// Supplies the per-launch API token to every request helper.
// In the desktop window the page is served without a token and asks the native bridge
// for it, so another program that fetches the page over loopback gets nothing.
// In browser mode (--server) the token is already in the meta tag.
(() => {
    'use strict';
    const meta = document.querySelector('meta[name="api-token"]');
    const read = () => (meta && meta.content) || '';
    const fromBridge = async () => { meta.content = String(await window.pywebview.api.get_api_token() || ''); };
    const ready = read() ? Promise.resolve() : new Promise(resolve => {
        // A failed bridge call still resolves: requests then get 403 and the UI reports it.
        const load = () => fromBridge().then(resolve, resolve);
        if (window.pywebview && window.pywebview.api && window.pywebview.api.get_api_token) load();
        else window.addEventListener('pywebviewready', load, {once: true});
    });
    window.VietSubToken = Object.freeze({ready, get: read});
})();
