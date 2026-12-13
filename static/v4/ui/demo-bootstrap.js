/* Standalone Sandbox Bootstrapper for static/v4/ui/demo.html (strict CSP: zero inline JS). */
(() => {
    'use strict';

    function initDemo() {
        const mountEl = document.getElementById('v4-demo-mount');
        const urlInput = document.getElementById('v4-demo-api-url');
        const tokenInput = document.getElementById('v4-demo-token');
        const modeSelect = document.getElementById('v4-demo-mode');
        const reconnectBtn = document.getElementById('v4-demo-connect-btn');

        if (!mountEl || !window.VietSubV4UI) return;

        const defaultBaseUrl = urlInput ? urlInput.value.trim() : 'http://127.0.0.1:5040';
        const controller = window.VietSubV4UI.mount(mountEl, {
            apiBaseUrl: defaultBaseUrl,
            apiToken: tokenInput ? tokenInput.value.trim() : '',
            offlineFallback: true,
            forceOffline: modeSelect ? modeSelect.value === 'offline' : false,
        });

        window.__VietSubV4Demo = controller;

        if (reconnectBtn) {
            reconnectBtn.addEventListener('click', () => {
                controller.setApiConfig({
                    baseUrl: urlInput ? urlInput.value.trim() : 'http://127.0.0.1:5040',
                    token: tokenInput ? tokenInput.value.trim() : '',
                    forceOffline: modeSelect ? modeSelect.value === 'offline' : false,
                });
            });
        }
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', initDemo, {once: true});
    } else {
        initDemo();
    }
})();
