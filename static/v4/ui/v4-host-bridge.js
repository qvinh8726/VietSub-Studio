/* VietSub Studio v4.0 — Host Bridge mounting Studio v4 UI into the main Auto Edit workspace.
 * Zero innerHTML, zero inline scripts/styles/handlers, strict CSP ('self').
 * Lazy-mounts on first open so v3 startup and Playwright tests stay fast with zero idle API calls.
 */
(() => {
    'use strict';

    const root = typeof window !== 'undefined' ? window : globalThis;

    function createHostBridge() {
        let controller = null;
        let isV4Open = false;

        function getNodes() {
            if (typeof document === 'undefined') return null;
            return {
                workspace: document.getElementById('workspace-editor'),
                toggleBtn: document.getElementById('editor-v4-mode-btn'),
                host: document.getElementById('v4-studio-host'),
                legacyProject: document.getElementById('editor-project'),
                legacyHeader: document.querySelector('#workspace-editor .editor-header'),
                videoEl: document.getElementById('editor-video'),
                projectIdEl: document.getElementById('editor-project-id'),
            };
        }

        function ensureMounted(nodes) {
            if (controller) return controller;
            if (!nodes || !nodes.host || !root.VietSubV4UI || typeof root.VietSubV4UI.mount !== 'function') {
                return null;
            }
            controller = root.VietSubV4UI.mount(nodes.host, {
                apiBaseUrl: '',
                offlineFallback: false,
                onEvent(eventName, payload) {
                    if (eventName === 'qc:jump' && nodes.videoEl && payload && Number.isFinite(payload.timestampMs)) {
                        try {
                            nodes.videoEl.currentTime = Math.max(0, payload.timestampMs / 1000);
                        } catch (_) {
                            // Ignore if source video is not loaded yet.
                        }
                    }
                },
            });
            return controller;
        }

        async function syncActiveV3Project(nodes) {
            if (!controller || !controller.api || !nodes || !nodes.projectIdEl) return;
            const jobId = String(nodes.projectIdEl.textContent || '').trim();
            if (!jobId) return;
            try {
                await controller.api.createProject({migrate_from_job_id: jobId});
                if (typeof controller.refresh === 'function') {
                    await controller.refresh();
                }
            } catch (_) {
                // Non-fatal: user may have no active v3 job or it is already present in v4.
            }
        }

        function setMode(openV4) {
            const nodes = getNodes();
            if (!nodes || !nodes.host || !nodes.legacyProject) return false;
            isV4Open = Boolean(openV4);
            if (nodes.workspace) {
                nodes.workspace.classList.toggle('is-v4-mode', isV4Open);
                nodes.workspace.dataset.v4Open = isV4Open ? 'true' : 'false';
            }
            nodes.host.hidden = !isV4Open;
            nodes.legacyProject.hidden = isV4Open;
            if (nodes.legacyHeader) {
                nodes.legacyHeader.hidden = isV4Open;
            }
            if (nodes.toggleBtn) {
                nodes.toggleBtn.setAttribute('aria-pressed', String(isV4Open));
                nodes.toggleBtn.classList.toggle('is-active', isV4Open);
                nodes.toggleBtn.textContent = isV4Open ? '← Về Auto Edit v3' : '✨ Studio v4.1';
            }
            if (isV4Open) {
                const mounted = ensureMounted(nodes);
                if (mounted) {
                    syncActiveV3Project(nodes);
                }
            }
            return isV4Open;
        }

        function init() {
            const nodes = getNodes();
            if (!nodes || !nodes.toggleBtn) return;
            nodes.toggleBtn.addEventListener('click', () => {
                setMode(!isV4Open);
            });
        }

        if (typeof document !== 'undefined') {
            if (document.readyState === 'loading') {
                document.addEventListener('DOMContentLoaded', init, {once: true});
            } else {
                init();
            }
        }

        return Object.freeze({
            open: () => setMode(true),
            close: () => setMode(false),
            toggle: () => setMode(!isV4Open),
            isOpen: () => isV4Open,
            getController: () => controller,
        });
    }

    root.VietSubV4Host = createHostBridge();
})();
