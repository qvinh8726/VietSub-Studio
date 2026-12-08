/* Presentation-only adapter. Business handlers, API requests and crop state stay in app.js. */
(() => {
    'use strict';
    // Interface strings come from static/locales (see static/i18n.js).
    const t = (key, params) => window.VietSubI18n?.t(key, params) ?? key;
    const STORAGE_KEY = 'vietsub.studio.workbench.v1';
    const $ = id => document.getElementById(id);
    const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
    const positive = value => typeof value === 'number' && Number.isFinite(value) && value > 0;
    function validLayout(value) {
        return Boolean(value && typeof value === 'object' && Object.keys(value).length === 4 && value.version === 1 &&
            positive(value.sidebar_ratio) && value.sidebar_ratio < 1 &&
            positive(value.console_ratio) && value.console_ratio < 1 &&
            typeof value.console_collapsed === 'boolean');
    }
    function layoutPixels(layout, width, height) {
        // Keep a useful centre stage at every desktop width, including restored older layouts.
        const minSidebar = width * .16;
        const maxSidebar = width * .185;
        const maxConsole = Math.max(36, height * .4);
        return {
            sidebar: clamp(width * layout.sidebar_ratio, minSidebar, maxSidebar),
            console: layout.console_collapsed ? 36 : clamp(height * layout.console_ratio, Math.min(112, maxConsole), maxConsole),
            minSidebar, maxSidebar, maxConsole,
        };
    }
    function fitRect(width, height, sourceWidth, sourceHeight) {
        if (![width, height, sourceWidth, sourceHeight].every(positive)) return {width: 0, height: 0};
        const scale = Math.min(width / sourceWidth, height / sourceHeight);
        return {width: sourceWidth * scale, height: sourceHeight * scale};
    }
    function formatTime(seconds) {
        const ms = Math.max(0, Math.round((Number.isFinite(seconds) ? seconds : 0) * 1000));
        const hours = Math.floor(ms / 3600000);
        const minutes = Math.floor(ms / 60000) % 60, secs = Math.floor(ms / 1000) % 60;
        return `${hours ? String(hours).padStart(2, '0') + ':' : ''}${String(minutes).padStart(2, '0')}:${String(secs).padStart(2, '0')}.${String(ms % 1000).padStart(3, '0')}`;
    }
    function frameTime(time, direction, fps, duration) {
        if (!positive(fps) || !positive(duration)) return null;
        return clamp((Math.round(time * fps) + direction) / fps, 0, Math.max(0, duration - 1 / fps));
    }
    let initialized = false, adapter = {}, layout = null, layoutDirty = false, hasStoredLayout = false;
    let saveChain = Promise.resolve(), saveSequence = 0, saveScheduled = false, pendingLayout = null, fitRaf = 0, resizeObserver = null, pillResizeObserver = null, pillUnlockRaf = 0;
    let sourceMode = 'link', consoleTab = 'log', preview = null, mediaFailed = false;
    let drawerOpen = false, drawerTimer = 0, drawerAnimation = null, restoreFocus = null;
    let splitDrag = null, motionSaved = true, motionSaving = false, vfxIntensitySaved = 'full', vfxIntensitySaving = false, lastResult = '';
    let railExpanded = false, prevPlayingState = null;
    const VFX_INTENSITIES = ['full', 'balanced', 'minimal'];
    const RAIL_STORAGE_KEY = 'vietsub.studio.rail.v1';
    const validVfxIntensity = value => (typeof value === 'string' && VFX_INTENSITIES.includes(value) ? value : 'full');
    let workspace = 'vietsub', workspaceRevision = 0;
    const workspaceNames = ['vietsub', 'editor', 'uploader'];
    const projects = {editor: null, uploader: null};
    const downloads = {preview: null, job: null};
    function dimensions() {
        const shell = $('workbench-shell');
        return {width: shell.clientWidth, height: Math.max(100, shell.clientHeight - 52 - ($('update-banner').hidden ? 0 : $('update-banner').offsetHeight))};
    }
    function readLayout() {
        try {
            const saved = JSON.parse(localStorage.getItem(STORAGE_KEY));
            if (validLayout(saved)) { hasStoredLayout = true; return saved; }
        } catch (_) { /* Private browsing, unavailable storage or an older layout: use defaults. */ }
        return {version: 1, sidebar_ratio: .18, console_ratio: .14, console_collapsed: false};
    }
    function localSave() {
        try { localStorage.setItem(STORAGE_KEY, JSON.stringify(layout)); } catch (_) {}
    }
    function readRailExpanded() {
        if (typeof sessionStorage === 'undefined') return false;
        try { return sessionStorage.getItem(RAIL_STORAGE_KEY) === '1'; } catch (_) { return false; }
    }
    function saveRailExpanded(value) {
        if (typeof sessionStorage === 'undefined') return;
        try { sessionStorage.setItem(RAIL_STORAGE_KEY, value ? '1' : '0'); } catch (_) {}
    }
    function fmtPx(value) {
        const rounded = Math.round(value * 100) / 100;
        return `${rounded}px`;
    }
    function measureRelativeRect(container, tab) {
        // offsetLeft/Top/Width/Height measure the padding-box layout coordinates immune to
        // CSS transforms (Rubber Hose spring scale, :active press, drawer slide WAAPI).
        const x = tab.offsetLeft, y = tab.offsetTop, w = tab.offsetWidth, h = tab.offsetHeight;
        if ([x, y, w, h].every(Number.isFinite) && w > 0 && h > 0) {
            return {x, y, w, h};
        }
        const cRect = typeof container.getBoundingClientRect === 'function' ? container.getBoundingClientRect() : null;
        const tRect = typeof tab.getBoundingClientRect === 'function' ? tab.getBoundingClientRect() : null;
        if (cRect && tRect && cRect.width > 0 && tRect.width > 0 && tRect.height > 0) {
            const rx = tRect.left - cRect.left - (Number.isFinite(container.clientLeft) ? container.clientLeft : 0);
            const ry = tRect.top - cRect.top - (Number.isFinite(container.clientTop) ? container.clientTop : 0);
            if ([rx, ry, tRect.width, tRect.height].every(Number.isFinite)) {
                return {x: rx, y: ry, w: tRect.width, h: tRect.height};
            }
        }
        return null;
    }
    function withInstantPills(fn) {
        const root = document.documentElement;
        if (root?.classList) root.classList.add('is-pill-instant');
        try {
            fn();
        } finally {
            if (root?.classList) {
                if (typeof requestAnimationFrame === 'function') {
                    if (pillUnlockRaf && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(pillUnlockRaf);
                    pillUnlockRaf = requestAnimationFrame(() => {
                        pillUnlockRaf = 0;
                        root.classList.remove('is-pill-instant');
                    });
                } else {
                    root.classList.remove('is-pill-instant');
                }
            }
        }
    }
    function syncRailPill() {
        const tabs = $('workspace-tabs'), active = $(`workspace-${workspace}-tab`);
        if (!tabs || !active) return;
        let top = 0, height = 58;
        if (Number.isFinite(active.offsetTop) && Number.isFinite(active.offsetHeight) && active.offsetHeight > 0) {
            top = active.offsetTop;
            height = active.offsetHeight;
        } else {
            const measured = measureRelativeRect(tabs, active);
            if (measured) { top = measured.y; height = measured.h; }
        }
        tabs.style?.setProperty?.('--rail-pill-y', fmtPx(top));
        tabs.style?.setProperty?.('--rail-pill-h', fmtPx(height));
        if (tabs.dataset) tabs.dataset.pillReady = '1';
    }
    function syncTabPill(containerId, activeTabId) {
        const container = $(containerId), tab = $(activeTabId);
        if (!container || !tab) return;
        const measured = measureRelativeRect(container, tab);
        if (!measured) return;
        container.style?.setProperty?.('--tab-pill-x', fmtPx(measured.x));
        container.style?.setProperty?.('--tab-pill-y', fmtPx(measured.y));
        container.style?.setProperty?.('--tab-pill-w', fmtPx(measured.w));
        container.style?.setProperty?.('--tab-pill-h', fmtPx(measured.h));
        if (container.dataset) container.dataset.pillReady = '1';
    }
    function syncAllTabPills() {
        syncTabPill('source-pane', `source-${sourceMode}-tab`);
        syncTabPill('editor-inspector-tabs', `editor-inspector-${inspectorSelection.editor}-tab`);
        syncTabPill('uploader-inspector-tabs', `uploader-inspector-${inspectorSelection.uploader}-tab`);
        syncTabPill('settings-tabs', `settings-${settingsTab}-tab`);
    }
    function syncAllPills(instant = false) {
        const run = () => {
            syncRailPill();
            syncAllTabPills();
        };
        if (instant) withInstantPills(run);
        else run();
    }
    function positionFloatingTip(anchorRect, tipWidth, tipHeight, viewW, viewH) {
        const pad = 10, gap = 8;
        const w = positive(tipWidth) ? tipWidth : 260;
        const h = positive(tipHeight) ? tipHeight : 64;
        const vw = positive(viewW) ? viewW : 1280;
        const vh = positive(viewH) ? viewH : 720;
        let top = anchorRect.bottom + gap;
        let origin = 'top center';
        if (top + h > vh - pad && anchorRect.top - gap - h >= pad) {
            top = anchorRect.top - gap - h;
            origin = 'bottom center';
        } else {
            top = clamp(top, pad, Math.max(pad, vh - h - pad));
        }
        const rawLeft = anchorRect.left + (anchorRect.width || 0) / 2 - w / 2;
        const left = clamp(rawLeft, pad, Math.max(pad, vw - w - pad));
        return {x: Math.round(left), y: Math.round(top), origin};
    }
    let activeHelpTrigger = null;
    function hideFloatingTip() {
        activeHelpTrigger = null;
        const tip = $('floating-help-tip');
        if (!tip) return;
        tip.classList?.remove('is-visible');
        tip.setAttribute?.('aria-hidden', 'true');
    }
    function showFloatingTip(trigger) {
        const tip = $('floating-help-tip');
        if (!tip || !trigger) return;
        const pop = trigger.querySelector?.('.help-tip-pop');
        const text = pop?.textContent?.trim();
        if (!text) { hideFloatingTip(); return; }
        activeHelpTrigger = trigger;
        tip.textContent = text;
        tip.classList?.add('is-visible');
        tip.setAttribute?.('aria-hidden', 'false');
        const rect = trigger.getBoundingClientRect?.();
        if (!rect || (!rect.width && !rect.height && !rect.left && !rect.top)) return;
        const tipRect = tip.getBoundingClientRect?.();
        const pos = positionFloatingTip(
            rect,
            tipRect?.width || 272,
            tipRect?.height || 64,
            window.innerWidth || 1280,
            window.innerHeight || 720,
        );
        tip.style?.setProperty?.('--tip-x', `${pos.x}px`);
        tip.style?.setProperty?.('--tip-y', `${pos.y}px`);
        tip.style?.setProperty?.('--tip-origin', pos.origin);
    }
    function bindFloatingTooltips() {
        const tip = $('floating-help-tip');
        if (!tip) return;
        if (document.documentElement?.dataset) document.documentElement.dataset.floatingTooltips = '1';
        document.addEventListener('pointerover', event => {
            const trigger = event.target?.closest?.('.help-tip');
            if (trigger) showFloatingTip(trigger);
        });
        document.addEventListener('pointerout', event => {
            if (!activeHelpTrigger) return;
            const leaving = event.target?.closest?.('.help-tip');
            if (leaving && leaving === activeHelpTrigger && !leaving.contains?.(event.relatedTarget)) {
                hideFloatingTip();
            }
        });
        document.addEventListener('focusin', event => {
            const trigger = event.target?.closest?.('.help-tip');
            if (trigger) showFloatingTip(trigger);
        });
        document.addEventListener('focusout', event => {
            if (!activeHelpTrigger) return;
            if (event.target?.closest?.('.help-tip') === activeHelpTrigger) hideFloatingTip();
        });
        document.addEventListener('keydown', event => {
            if (event.key === 'Escape' && activeHelpTrigger) hideFloatingTip();
        });
        document.addEventListener('scroll', () => {
            if (activeHelpTrigger) hideFloatingTip();
        }, true);
    }
    function parseCropMetrics(value) {
        let obj = value;
        if (typeof value === 'string') {
            const trimmed = value.trim();
            if (trimmed.startsWith('{')) {
                try { obj = JSON.parse(trimmed); } catch (_) { obj = null; }
            } else {
                obj = null;
            }
        }
        if (obj && typeof obj === 'object' && [obj.crop_x, obj.crop_y, obj.crop_width, obj.crop_height].every(v => typeof v === 'number' && Number.isFinite(v))) {
            return {
                x: clamp(obj.crop_x, 0, 1),
                y: clamp(obj.crop_y, 0, 1),
                w: clamp(obj.crop_width, 0, 1),
                h: clamp(obj.crop_height, 0, 1),
            };
        }
        return {x: 0, y: 0, w: 1, h: 1};
    }
    function formatCropPercent(ratio) {
        const pct = Math.round(clamp(ratio, 0, 1) * 1000) / 10;
        return `${Number.isInteger(pct) ? pct : pct.toFixed(1)}%`;
    }
    function syncDefaultCropBadges(value) {
        const m = parseCropMetrics(value);
        const map = {x: m.x, y: m.y, w: m.w, h: m.h};
        for (const [k, v] of Object.entries(map)) {
            const node = $(`setting-crop-badge-${k}`);
            if (node) node.textContent = formatCropPercent(v);
        }
    }
    async function resetDefaultCrop() {
        const btn = $('setting-crop-reset-btn');
        if (btn) btn.disabled = true;
        try {
            await adapter.request('/api/settings', {method: 'POST', body: JSON.stringify({crop_coords: null})});
            const input = $('setting-crop');
            if (input) input.value = t('app.toan_khung_hinh');
            syncDefaultCropBadges(null);
            if (typeof CustomEvent === 'function') {
                document.dispatchEvent?.(new CustomEvent('vietsub:saved', {detail: {target: btn}}));
            }
            adapter.notify(t('workbench.da_dat_lai_crop_mac_dinh'));
        } catch (error) {
            adapter.notify(error.message, 'error');
        } finally {
            if (btn) btn.disabled = false;
        }
    }
    function setRailExpanded(expanded, animate = false) {
        railExpanded = Boolean(expanded);
        const shell = $('workbench-shell');
        if (shell?.dataset) shell.dataset.railExpanded = String(railExpanded);
        const toggle = $('rail-toggle-btn');
        if (toggle) {
            toggle.setAttribute('aria-expanded', String(railExpanded));
            toggle.setAttribute('aria-label', railExpanded ? t('workbench.thu_gon_thanh_dieu_huong') : t('shell.mo_rong_thanh_dieu_huong'));
            const label = toggle.querySelector?.('.rail-toggle-label');
            if (label) label.textContent = railExpanded ? t('workbench.thu_gon') : t('workbench.mo_rong');
            if (animate) {
                window.VietSubVFX?.smoke?.(toggle);
                window.VietSubIcons?.trigger?.(toggle);
            }
        }
        saveRailExpanded(railExpanded);
        applyLayout();
        syncAllPills(true);
        if (typeof requestAnimationFrame === 'function') requestAnimationFrame(() => syncAllPills(true));
    }
    function setRunningJobs(name, count) {
        const id = name === 'vietsub' ? 'rail-running-badge' : name === 'uploader' ? 'rail-uploader-badge' : '';
        if (!id) return;
        const badge = $(id);
        if (!badge) return;
        const total = Math.max(0, Math.round(Number(count) || 0));
        badge.textContent = String(total);
        badge.hidden = total <= 0;
    }
    function applyLayout() {
        if (!initialized) return;
        const {width, height} = dimensions(), px = layoutPixels(layout, width, height);
        const shell = $('workbench-shell');
        shell.style.setProperty('--sidebar-width', `${px.sidebar}px`);
        shell.style.setProperty('--console-height', `${px.console}px`);
        shell.classList.toggle('console-collapsed', layout.console_collapsed);
        const toggle = $('console-toggle-btn');
        toggle.setAttribute('aria-expanded', String(!layout.console_collapsed));
        toggle.setAttribute('aria-label', layout.console_collapsed ? t('workbench.mo_rong_bang_nhat_ky') : t('workbench.thu_gon_bang_nhat_ky'));
        toggle.title = layout.console_collapsed ? t('workbench.mo_rong_nhat_ky') : t('workbench.thu_gon_nhat_ky');
        const toggleLabel = toggle.querySelector?.('.btn-label');
        const toggleText = layout.console_collapsed ? t('workbench.mo_rong') : t('workbench.thu_gon');
        if (toggleLabel) toggleLabel.textContent = toggleText;
        else if (!toggle.querySelector?.('svg')) toggle.textContent = toggleText;
        const side = $('sidebar-resizer'), bottom = $('console-resizer');
        for (const [el, min, max, value] of [[side, px.minSidebar, px.maxSidebar, px.sidebar], [bottom, 36, px.maxConsole, px.console]]) {
            el.setAttribute('aria-valuemin', String(Math.round(min)));
            el.setAttribute('aria-valuemax', String(Math.round(max)));
            el.setAttribute('aria-valuenow', String(Math.round(value)));
            el.setAttribute('aria-valuetext', `${Math.round(value)} pixel`);
        }
        syncAllPills(true);
        scheduleFit();
    }
    async function flushSavedLayout() {
        try {
            while (pendingLayout) {
                const saved = pendingLayout, sequence = saveSequence;
                pendingLayout = null;
                try {
                    await adapter.request('/api/settings', {
                        method: 'POST', body: JSON.stringify({workbench_layout: saved}),
                    });
                } catch (error) {
                    if (sequence === saveSequence) adapter.notify(t('workbench.bo_cuc_da_luu_tren', {message: error.message}), 'error');
                }
            }
        } finally {
            saveScheduled = false;
            if (pendingLayout) scheduleLayoutSave();
        }
    }
    function scheduleLayoutSave() {
        if (saveScheduled) return saveChain;
        saveScheduled = true;
        // Serialize and coalesce rapid preference writes so only the latest layout is posted.
        saveChain = saveChain.then(flushSavedLayout);
        return saveChain;
    }
    function saveLayout() {
        layoutDirty = true; localSave();
        pendingLayout = {...layout};
        ++saveSequence;
        return scheduleLayoutSave();
    }
    function setCollapsed(value, persist = true) {
        if (value && $('console-body').contains(document.activeElement)) $('console-toggle-btn').focus();
        layout.console_collapsed = value; applyLayout();
        if (persist) saveLayout();
    }
    function selectConsole(tab, expand = false) {
        consoleTab = tab === 'result' ? 'result' : 'log';
        const moveFocus = ['log', 'result'].some(name => name !== consoleTab && $(`console-${name}-panel`).contains(document.activeElement));
        for (const name of ['log', 'result']) {
            const selected = name === consoleTab, button = $(`console-${name}-tab`), panel = $(`console-${name}-panel`);
            button.setAttribute('aria-selected', String(selected)); button.tabIndex = selected ? 0 : -1;
            panel.hidden = !selected; panel.inert = !selected;
        }
        if (moveFocus && !drawerOpen) $(`console-${consoleTab}-tab`).focus();
        if (expand) setCollapsed(false, false);
    }
    function selectSource(mode, animate = false) {
        sourceMode = mode === 'local' ? 'local' : 'link';
        const pane = $('source-pane');
        if (pane?.dataset) pane.dataset.activeTab = sourceMode;
        for (const name of ['link', 'local']) {
            const selected = name === sourceMode, button = $(`source-${name}-tab`), panel = $(`source-${name}-panel`);
            if (!selected && panel.contains(document.activeElement) && workspace === 'vietsub' && !drawerOpen) $(`source-${sourceMode}-tab`).focus();
            button.setAttribute('aria-selected', String(selected)); button.tabIndex = selected ? 0 : -1;
            panel.hidden = !selected; panel.inert = !selected;
        }
        syncTabPill('source-pane', `source-${sourceMode}-tab`);
        if (animate) {
            const tab = $(`source-${sourceMode}-tab`);
            if (typeof window.VietSubVFX?.tabChanged === 'function') window.VietSubVFX.tabChanged(tab);
            else window.VietSubVFX?.smoke?.(tab);
            window.VietSubIcons?.trigger?.(tab);
        }
    }
    function bindTabs(names, prefix, choose) {
        names.forEach((name, index) => {
            const el = $(`${prefix}-${name}-tab`);
            el.addEventListener('click', () => choose(name, true));
            el.addEventListener('keydown', event => {
                if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
                event.preventDefault();
                const next = event.key === 'Home' ? 0 : event.key === 'End' ? names.length - 1 :
                    (index + (event.key === 'ArrowRight' ? 1 : -1) + names.length) % names.length;
                choose(names[next], true); $(`${prefix}-${names[next]}-tab`).focus();
            });
        });
    }
    const settingsTabNames = ['general', 'translation', 'presets'];
    let settingsTab = 'general';
    function selectSettingsTab(name, focus = false) {
        if (!settingsTabNames.includes(name) || !$('settings-general-tab')) return false;
        const previous = settingsTab;
        const previousPanel = $(`settings-${previous}-panel`);
        const moveFocus = focus || previousPanel?.contains(document.activeElement);
        settingsTab = name;
        for (const item of settingsTabNames) {
            const selected = item === name, tab = $(`settings-${item}-tab`), panel = $(`settings-${item}-panel`);
            if (!tab || !panel) continue;
            tab.setAttribute('aria-selected', String(selected)); tab.tabIndex = selected ? 0 : -1;
            panel.hidden = !selected; panel.inert = !selected;
        }
        syncTabPill('settings-tabs', `settings-${name}-tab`);
        if (previous !== name) {
            const activeTab = $(`settings-${name}-tab`);
            window.VietSubVFX?.tabChanged?.(activeTab);
            window.VietSubIcons?.trigger?.(activeTab);
        }
        if (moveFocus && drawerOpen) $(`settings-${name}-tab`)?.focus({preventScroll: true});
        return true;
    }
    const inspectorNames = {editor: ['frame', 'audio', 'subtitle', 'export'], uploader: ['accounts', 'publish']};
    const inspectorSelection = {editor: 'frame', uploader: 'accounts'};
    function selectInspector(name, panel, focus = false) {
        if (!initialized || !inspectorNames[name]?.includes(panel)) return false;
        const previous = inspectorSelection[name], prefix = `${name}-inspector`;
        const previousPanel = $(`${prefix}-${previous}-panel`);
        const moveFocus = focus || previousPanel.contains(document.activeElement);
        inspectorSelection[name] = panel;
        for (const item of inspectorNames[name]) {
            const selected = item === panel, tab = $(`${prefix}-${item}-tab`), content = $(`${prefix}-${item}-panel`);
            tab.setAttribute('aria-selected', String(selected)); tab.tabIndex = selected ? 0 : -1;
            content.hidden = !selected; content.inert = !selected;
        }
        syncTabPill(`${prefix}-tabs`, `${prefix}-${panel}-tab`);
        if (moveFocus && workspace === name && !drawerOpen) $(`${prefix}-${panel}-tab`).focus({preventScroll: true});
        if (previous !== panel) {
            window.VietSubIcons?.trigger?.($(`${prefix}-${panel}-tab`));
            document.dispatchEvent(new CustomEvent('vietsub:inspector-change', {
                detail: {panel: `${prefix}-${panel}-panel`, previous: `${prefix}-${previous}-panel`},
            }));
        }
        return true;
    }
    function bindInspectors() {
        for (const [name, items] of Object.entries(inspectorNames)) {
            bindTabs(items, `${name}-inspector`, (panel, focus) => selectInspector(name, panel, focus));
            selectInspector(name, inspectorSelection[name]);
        }
    }
    function workspacePanel(name) { return $(name === 'vietsub' ? 'workbench' : `workspace-${name}`); }
    function canFocus(element) {
        if (!element?.isConnected || element.disabled || !element.getClientRects().length) return false;
        for (let node = element; node; node = node.parentElement) if (node.hidden || node.inert) return false;
        return true;
    }
    function selectWorkspace(name, focus = false) {
        if (!initialized || !workspaceNames.includes(name)) return false;
        const previous = workspacePanel(workspace), changed = name !== workspace;
        const moveFocus = focus || (changed && previous.contains(document.activeElement));
        if (changed || focus) workspaceRevision++;
        if (changed) {
            finishSplit(); adapter.endCropDrag();
            // Do not touch VietSub's src, currentTime, crop or source mode. Only staging media pauses.
            if (workspace !== 'vietsub') $(`${workspace}-video`).pause();
        }
        workspace = name;
        $('workbench-shell').dataset.workspace = name;
        for (const item of workspaceNames) {
            const selected = item === name, panel = workspacePanel(item), button = $(`workspace-${item}-tab`);
            panel.hidden = !selected; panel.inert = !selected;
            button.setAttribute('aria-selected', String(selected)); button.tabIndex = selected ? 0 : -1;
        }
        syncRailPill();
        withInstantPills(syncAllTabPills);
        if (typeof requestAnimationFrame === 'function') requestAnimationFrame(() => withInstantPills(syncAllTabPills));
        if (moveFocus && !drawerOpen) $(`workspace-${name}-tab`).focus({preventScroll: true});
        scheduleFit();
        if (changed) {
            window.VietSubIcons?.trigger?.($(`workspace-${name}-tab`));
            document.dispatchEvent(new CustomEvent('vietsub:workspace-change', {detail: {panel: workspacePanel(name).id, previous: previous.id === 'workbench' ? 'vietsub' : previous.id.replace('workspace-', '')}}));
        }
        return true;
    }
    function bindWorkspaces() {
        workspaceNames.forEach((name, index) => {
            const button = $(`workspace-${name}-tab`);
            button.addEventListener('click', () => selectWorkspace(name, true));
            button.addEventListener('keydown', event => {
                if (!['ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) return;
                event.preventDefault();
                const next = event.key === 'Home' ? 0 : event.key === 'End' ? workspaceNames.length - 1 :
                    (index + (event.key === 'ArrowDown' ? 1 : -1) + workspaceNames.length) % workspaceNames.length;
                selectWorkspace(workspaceNames[next], true);
            });
        });
        $('preview-skip-link').addEventListener('click', event => {
            event.preventDefault(); selectWorkspace('vietsub'); $('preview-viewport').focus();
        });
        $('editor-empty-back-btn')?.addEventListener('click', () => selectWorkspace('vietsub', true));
        for (const name of ['editor', 'uploader']) {
            $(`${name}-back-source`).addEventListener('click', () => selectWorkspace('vietsub', true));
            $(`${name}-refresh-project`).addEventListener('click', () => adapter.refreshProject?.(name, projects[name]?.job_id));
            $(`${name}-video`).addEventListener('error', () => {
                $(`${name}-video-status`).textContent = t('workbench.khong_phat_duoc_video_trong');
            });
        }
    }
    function cropText(box) {
        if (!box) return t('workbench.chua_co_vung_ocr_trong');
        const {x, y, width, height} = box;
        if (![x, y, width, height].every(Number.isFinite) || x < 0 || y < 0 || width <= 0 || height <= 0 || x + width > 1.000001 || y + height > 1.000001) return t('workbench.crop_khong_hop_le_can');
        return t('workbench.x_fixed_y_fixed2_rong', {fixed: x.toFixed(4), fixed2: y.toFixed(4), fixed3: width.toFixed(4), fixed4: height.toFixed(4)});
    }
    function projectVideoUrl(value, jobId) {
        if (typeof value !== 'string' || !value || !jobId) return '';
        try {
            const base = new URL(window.location?.href || 'http://localhost/'), url = new URL(value, base);
            if (url.origin !== base.origin || url.username || url.password || url.hash ||
                url.pathname !== `/api/projects/${encodeURIComponent(jobId)}/video`) return '';
            return url.pathname + url.search;
        } catch (_) { return ''; }
    }
    function projectStatus(name, message, state = '') {
        if (!initialized || !projects.hasOwnProperty(name)) return;
        const status = $(`${name}-project-status`);
        status.textContent = message; status.dataset.state = state;
        workspacePanel(name).setAttribute('aria-busy', String(state === 'loading'));
        $(`${name}-refresh-project`).disabled = state === 'loading' || !projects[name];
    }
    function paintProject(name, snapshot) {
        projects[name] = snapshot;
        const manifest = snapshot.manifest, assets = manifest.assets || {}, metadata = manifest.metadata || {}, source = manifest.source || {};
        const text = (field, value) => {
            const node = $(`${name}-${field}`);
            const formatted = typeof value === 'string' && value ? value : t('workbench.chua_co');
            node.textContent = formatted;
            if (['video-path', 'srt', 'manifest', 'source'].includes(field)) node.title = formatted;
        };
        text('project-name', manifest.project_name || manifest.project_id);
        text('project-id', `${snapshot.job_id} / ${manifest.project_id || '—'}`);
        text('source', [source.url, source.video_id, source.original_video].filter(value => typeof value === 'string' && value).join(' · '));
        const selectedVideo = name === 'uploader' && assets.edited_video ? assets.edited_video : assets.video || assets.source_video;
        text('video-path', snapshot.availability?.video === true ? selectedVideo : t('workbench.video_khong_con_kha_dung'));
        text('srt', snapshot.availability?.translated_srt === true ? assets.translated_srt : t('workbench.phu_de_viet_khong_con'));
        text('crop', cropText(manifest.crop_box));
        const resolution = manifest.source_resolution;
        text('resolution', positive(resolution?.width) && positive(resolution?.height) ? t('workbench.width_height', {width: resolution.width, height: resolution.height}) : t('workbench.chua_co_do_phan_giai'));
        text('manifest', snapshot.manifest_path);
        text('title', metadata.title); text('description', metadata.description);
        text('hashtags', Array.isArray(metadata.hashtags) ? metadata.hashtags.filter(value => typeof value === 'string').join(' ') : metadata.hashtags);
        const stageNames = {vietsub: 'VietSub', editor: 'Auto Edit', uploader: t('workbench.dang_da_nen_tang')};
        const statuses = {success: t('workbench.hoan_tat'), not_started: t('workbench.chua_bat_dau'), ready: t('workbench.san_sang'), queued: t('workbench.dang_cho'), running: t('workbench.dang_chay'), error: t('workbench.loi'), cancelled: t('workbench.da_huy')};
        text('stages', Object.entries(stageNames).map(([key, label]) => `${label}: ${statuses[manifest.stages?.[key]?.status] || manifest.stages?.[key]?.status || t('workbench.chua_bat_dau')}`).join(' · '));
        const player = $(`${name}-video`), url = snapshot.availability?.video === true ? projectVideoUrl(snapshot.video_url, snapshot.job_id) : '';
        if (player.dataset.projectUrl !== url) {
            player.pause(); player.dataset.projectUrl = url;
            if (url) player.src = url; else player.removeAttribute('src');
            player.load();
        }
        player.hidden = !url; $(`${name}-video-placeholder`).hidden = Boolean(url);
        $(`${name}-video-status`).textContent = url ? t('workbench.preview_video_cua_dung_job') : t('workbench.khong_co_video_preview_kha');
        $(`${name}-empty`).hidden = true; $(`${name}-project`).hidden = false;
        projectStatus(name, snapshot.ready === true ? t('workbench.da_nhan_project_chi_chuan') : t('workbench.project_thieu_video_hoac_srt'), snapshot.ready === true ? 'ready' : 'error');
    }
    function projectReceived(name, snapshot, options = {}) {
        if (!initialized || !projects.hasOwnProperty(name) || !snapshot?.manifest) return;
        paintProject(name, snapshot);
        // Auto Edit owns its draft and task state; never repaint its form from queue polling.
        if (name === 'editor') window.VietSubEditor?.projectReceived(snapshot, options);
        if (name === 'uploader') window.VietSubUploader?.projectReceived(snapshot, options);
        adapter.projectReceived?.(name, snapshot);
    }
    function syncProject(name, snapshot) {
        if (!initialized || !projects.hasOwnProperty(name) || !snapshot?.manifest) return;
        paintProject(name, snapshot);
        adapter.projectReceived?.(name, snapshot);
    }
    function clearProject(name) {
        if (!initialized || !projects.hasOwnProperty(name)) return;
        projects[name] = null;
        for (const field of ['project-name', 'project-id', 'source', 'video-path', 'srt', 'crop', 'resolution', 'manifest', 'stages', 'title', 'description', 'hashtags']) {
            const node = $(`${name}-${field}`);
            if (node) { node.textContent = ''; node.title = ''; }
        }
        const player = $(`${name}-video`);
        if (player) {
            player.pause?.();
            delete player.dataset.projectUrl;
            player.removeAttribute('src');
            player.load?.();
            player.hidden = true;
        }
        const placeholder = $(`${name}-video-placeholder`);
        if (placeholder) placeholder.hidden = false;
        const videoStatus = $(`${name}-video-status`);
        if (videoStatus) videoStatus.textContent = '';
        const empty = $(`${name}-empty`);
        if (empty) empty.hidden = false;
        projectStatus(name, '', '');
        adapter.projectReceived?.(name, null);
    }
    function setDrawer(open) {
        clearTimeout(drawerTimer); drawerAnimation?.cancel(); drawerOpen = open;
        const drawer = $('settings-drawer'), shell = $('workbench-shell');
        $('settings-open-btn').setAttribute('aria-expanded', String(open));
        $('settings-backdrop').hidden = !open; shell.inert = open; drawer.inert = !open;
        if (open) {
            restoreFocus = document.activeElement; drawer.hidden = false;
            $('settings-close-btn').focus();
            withInstantPills(() => syncTabPill('settings-tabs', `settings-${settingsTab}-tab`));
            if (typeof requestAnimationFrame === 'function') {
                requestAnimationFrame(() => withInstantPills(() => syncTabPill('settings-tabs', `settings-${settingsTab}-tab`)));
            }
        } else {
            hideFloatingTip();
            (canFocus(restoreFocus) ? restoreFocus : $(`workspace-${workspace}-tab`)).focus();
        }
        const motion = document.documentElement.dataset.motion === 'on';
        if (motion && drawer.animate) {
            drawerAnimation = drawer.animate(open ?
                [{transform: 'translateX(28px)', opacity: 0}, {transform: 'translateX(0)', opacity: 1}] :
                [{transform: 'translateX(0)', opacity: 1}, {transform: 'translateX(28px)', opacity: 0}],
            {duration: open ? 220 : 150, easing: 'cubic-bezier(.2,.8,.2,1)', fill: 'both'});
        }
        if (!open) {
            if (motion) drawerTimer = setTimeout(() => { if (!drawerOpen) drawer.hidden = true; }, 150);
            else drawer.hidden = true;
        }
    }
    function drawerKeys(event) {
        if (!drawerOpen) return;
        if (event.key === 'Escape') { event.preventDefault(); setDrawer(false); return; }
        if (event.key !== 'Tab') return;
        const controls = [...$('settings-drawer').querySelectorAll('button, input, select, textarea, a[href], [tabindex="0"]')]
            .filter(el => !el.disabled && el.getClientRects().length);
        const first = controls[0], last = controls[controls.length - 1];
        if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
        else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
    }
    function finishSplit() {
        if (!splitDrag) return;
        const drag = splitDrag; splitDrag = null;
        if (drag.el.hasPointerCapture?.(drag.pointerId)) drag.el.releasePointerCapture(drag.pointerId);
        document.documentElement.classList.remove('is-resizing');
        if (drag.moved === true) saveLayout();
    }
    function bindSplitter(id, axis) {
        const el = $(id);
        el.addEventListener('pointerdown', event => {
            if (event.button !== 0) return;
            event.preventDefault(); adapter.endCropDrag();
            const {width, height} = dimensions(), px = layoutPixels(layout, width, height);
            splitDrag = {el, pointerId: event.pointerId, axis, x: event.clientX, y: event.clientY, width, height, px, moved: false};
            el.setPointerCapture(event.pointerId); el.focus(); document.documentElement.classList.add('is-resizing');
        });
        el.addEventListener('pointermove', event => {
            const d = splitDrag;
            if (!d || d.el !== el || d.pointerId !== event.pointerId) return;
            if (event.clientX === d.x && event.clientY === d.y && !d.moved) return;
            d.moved = true;
            if (axis === 'x') layout.sidebar_ratio = clamp(d.px.sidebar + event.clientX - d.x, d.px.minSidebar, d.px.maxSidebar) / d.width;
            else {
                layout.console_collapsed = false;
                layout.console_ratio = clamp(d.px.console + d.y - event.clientY, Math.min(112, d.px.maxConsole), d.px.maxConsole) / d.height;
            }
            layoutDirty = true; applyLayout();
        });
        for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) el.addEventListener(type, finishSplit);
        el.addEventListener('dblclick', () => {
            if (axis === 'x') layout.sidebar_ratio = .18;
            else { layout.console_ratio = .14; layout.console_collapsed = false; }
            applyLayout(); saveLayout();
        });
        el.addEventListener('keydown', event => {
            const keys = axis === 'x' ? ['ArrowLeft', 'ArrowRight'] : ['ArrowDown', 'ArrowUp'];
            if (![...keys, 'Home', 'End'].includes(event.key)) return;
            event.preventDefault(); adapter.endCropDrag();
            const {width, height} = dimensions(), px = layoutPixels(layout, width, height);
            const min = axis === 'x' ? px.minSidebar : Math.min(112, px.maxConsole), max = axis === 'x' ? px.maxSidebar : px.maxConsole;
            const current = axis === 'x' ? px.sidebar : px.console;
            const value = event.key === 'Home' ? min : event.key === 'End' ? max : clamp(current + (event.key === keys[1] ? 1 : -1) * (event.shiftKey ? 32 : 8), min, max);
            if (axis === 'x') layout.sidebar_ratio = value / width;
            else { layout.console_collapsed = false; layout.console_ratio = value / height; }
            applyLayout(); saveLayout();
        });
    }
    function fitVideo() {
        fitRaf = 0;
        if (workspace !== 'vietsub' || !preview) return;
        const viewport = $('preview-viewport'), stage = $('video-stage'), player = $('preview-player');
        const width = player.videoWidth || preview?.video_resolution?.width || 16;
        const height = player.videoHeight || preview?.video_resolution?.height || 9;
        const fit = fitRect(viewport.clientWidth, viewport.clientHeight, width, height);
        if (!fit.width || !fit.height) return;
        const w = `${fit.width.toFixed(3)}px`, h = `${fit.height.toFixed(3)}px`;
        if (stage.style.width !== w || stage.style.height !== h) {
            adapter.endCropDrag(); stage.style.width = w; stage.style.height = h;
        }
    }
    function scheduleFit() { if (!fitRaf && initialized) fitRaf = requestAnimationFrame(fitVideo); }
    function refreshTransport() {
        if (!initialized) return;
        const player = $('preview-player'), dataMatches = preview && player.dataset.previewId === preview.id;
        const duration = player.duration, ready = dataMatches && !mediaFailed && player.readyState >= 1 && positive(duration);
        const fps = preview?.video_metadata?.frame_rate;
        const playBtn = $('play-pause-btn');
        playBtn.disabled = !ready;
        const isPlaying = ready && !player.paused;
        if (playBtn.dataset) playBtn.dataset.playing = String(isPlaying);
        if (prevPlayingState !== null && prevPlayingState !== isPlaying) {
            playBtn.classList?.remove('is-morphing');
            playBtn.classList?.add('is-morphing');
            playBtn.addEventListener?.('animationend', () => playBtn.classList?.remove('is-morphing'), {once: true});
            window.VietSubIcons?.trigger?.(playBtn);
        }
        prevPlayingState = isPlaying;
        const playLabel = playBtn.querySelector?.('.btn-label');
        const playPath = playBtn.querySelector?.('svg path');
        if (playLabel) playLabel.textContent = player.paused ? t('workbench.phat') : t('workbench.tam_dung');
        else if (!playPath) playBtn.textContent = player.paused ? t('workbench.phat') : t('workbench.tam_dung');
        if (playPath) playPath.setAttribute('d', player.paused ? 'm8 5 11 7-11 7z' : 'M7 5h4v14H7zm6 0h4v14h-4z');
        playBtn.setAttribute('aria-label', player.paused ? t('workbench.phat_video_preview') : t('workbench.tam_dung_video_preview'));
        for (const id of ['frame-back-btn', 'frame-forward-btn']) {
            $(id).disabled = !ready || !positive(fps);
            $(id).title = positive(fps) ? t('workbench.mot_khung_theo_fixed_fps', {fixed: fps.toFixed(3)}) : t('workbench.chua_co_fps_nguon_de');
        }
        const seek = $('video-seek'); seek.disabled = !ready; seek.max = ready ? String(duration) : '1';
        seek.value = ready ? String(player.currentTime) : '0';
        seek.setAttribute('aria-valuetext', formatTime(player.currentTime));
        $('video-timecode').textContent = `${formatTime(ready ? player.currentTime : 0)} / ${formatTime(ready ? duration : preview?.video_metadata?.duration)}`;
        const width = player.videoWidth || preview?.video_resolution?.width, height = player.videoHeight || preview?.video_resolution?.height;
        const details = [];
        if (width && height) details.push(t('workbench.width_height', {width, height}));
        if (positive(fps)) details.push(`${Number(fps.toFixed(2))} fps`);
        $('video-metadata').textContent = details.join(' · ') || 'Video preview';
        syncAllPills(true);
        scheduleFit();
    }
    async function togglePlayback() {
        const player = $('preview-player');
        if ($('play-pause-btn').disabled) return;
        if (!player.paused) { player.pause(); return; }
        try { await player.play(); } catch (error) { adapter.notify(t('workbench.khong_phat_duoc_preview_message', {message: error.message}), 'error'); }
    }
    function stepFrame(direction) {
        const player = $('preview-player');
        if ($('frame-forward-btn').disabled) return;
        const next = frameTime(player.currentTime, direction, preview?.video_metadata?.frame_rate, player.duration);
        if (next !== null) {
            player.pause(); player.currentTime = next; refreshTransport();
            window.VietSubIcons?.trigger?.($(direction < 0 ? 'frame-back-btn' : 'frame-forward-btn'));
        }
    }
    function previewChanged(data) {
        if (!initialized) return;
        preview = data || null; mediaFailed = false;
        if (preview) selectSource(preview.source_type === 'local' ? 'local' : 'link');
        refreshTransport(); refreshMetrics();
    }
    function refreshMetrics() {
        const download = downloads.preview?.active ? downloads.preview : downloads.job?.active ? downloads.job : null;
        $('metric-connections').textContent = Number.isInteger(download?.connections) && download.connections > 0 ? String(download.connections) : '—';
        $('metric-speed').textContent = positive(download?.speed) ? (download.speed / 1048576).toLocaleString('vi-VN', {minimumFractionDigits: 1, maximumFractionDigits: 1}) : '—';
        const bitrate = preview?.video_metadata?.bit_rate;
        $('metric-bitrate').textContent = positive(bitrate) ? `${(bitrate / 1000000).toLocaleString('vi-VN', {maximumFractionDigits: 2})} Mb/s` : '—';
        $('metric-bitrate').title = t('workbench.bitrate_cua_video_preview');
    }
    function downloadChanged(download, prefix) {
        if (!initialized) return;
        downloads[prefix] = download; refreshMetrics();
        if (download?.active && download.notice && layout.console_collapsed) setCollapsed(false, false);
    }
    function progressChanged(data) {
        if (!initialized) return;
        // Reconcile the OS preference on the existing progress tick as well as
        // its change event: Windows/headless browsers may defer that event while
        // an offscreen settings drawer is closing. No new animation/poll loop.
        if (!motionSaving) window.VietSubVFX?.setEnabled(motionSaved);
        motionHelp();
        $('workflow-progress').dataset.status = data.status;
        if (data.status === 'idle') {
            if (data.download?.active) {
                $('workflow-progress').dataset.status = 'running';
                adapter.updateSteps(data.download.phase === 'download' ? 'download' : 'resolve', 'running');
            } else {
                for (const name of ['resolve', 'download', 'ocr', 'translate', 'done']) $(`step-${name}`).className = 'step';
                $('workflow-progress').setAttribute('aria-valuenow', '0');
                if ($('connection-banner').hidden) $('process-caption').textContent = t('workbench.san_sang');
            }
        }
        window.VietSubVFX?.pipeline({jobId: data.job_id, step: data.step, status: data.status,
            resultReady: data.result_ready, translatedSrt: data.result?.translated_srt});
    }
    function resultShown(result, scroll) {
        if (!initialized) return;
        const key = result.translated_srt || result.project_dir || '';
        if (scroll || (key && key !== lastResult)) selectConsole('result', true);
        lastResult = key;
    }
    function resultHidden() { if (initialized && consoleTab === 'result') selectConsole('log'); lastResult = ''; }
    function focusSource() {
        if (!initialized) return;
        if (drawerOpen) setDrawer(false);
        selectWorkspace('vietsub'); selectSource('link'); $('url-input').focus();
    }
    function motionHelp() {
        const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
        $('motion-help').textContent = reduced ? t('workbench.windows_dang_yeu_cau_giam') : t('workbench.phan_hoi_nhe_khi_thao');
    }
    function syncVfxTierCards(activeTier = vfxIntensitySaved) {
        const disabled = !motionSaved || vfxIntensitySaving;
        const tiers = document.querySelectorAll?.('[data-vfx-tier]') || [];
        for (const card of tiers) {
            const active = card.dataset?.vfxTier === activeTier;
            card.setAttribute('aria-checked', String(active));
            card.disabled = disabled;
        }
        const showcaseBtn = $('vfx-showcase-btn');
        if (showcaseBtn) showcaseBtn.disabled = !motionSaved;
        const demos = document.querySelectorAll?.('[data-vfx-demo]') || [];
        for (const chip of demos) chip.disabled = !motionSaved;
    }
    function applySettings(data) {
        if (!initialized) return;
        if (!motionSaving) {
            motionSaved = data.sakuga_vfx_enabled !== false;
            $('setting-sakuga-vfx').checked = motionSaved;
            window.VietSubVFX?.setEnabled(motionSaved); motionHelp();
        }
        if (!vfxIntensitySaving && data.vfx_intensity !== undefined) {
            vfxIntensitySaved = validVfxIntensity(data.vfx_intensity);
        }
        const intensitySelect = $('setting-vfx-intensity');
        if (intensitySelect) {
            if (!vfxIntensitySaving) intensitySelect.value = vfxIntensitySaved;
            intensitySelect.disabled = !motionSaved || vfxIntensitySaving;
        }
        syncVfxTierCards();
        if (Object.hasOwn(data, 'crop_coords')) syncDefaultCropBadges(data.crop_coords);
        window.VietSubVFX?.setIntensity?.(vfxIntensitySaved);
        if (!layoutDirty && validLayout(data.workbench_layout)) {
            layout = {...data.workbench_layout}; applyLayout(); localSave();
        } else if (!layoutDirty && data.workbench_layout == null && hasStoredLayout) saveLayout();
    }
    async function saveMotion() {
        const checkbox = $('setting-sakuga-vfx');
        if (motionSaving) return;
        motionSaving = true; checkbox.disabled = true;
        const next = checkbox.checked; window.VietSubVFX?.setEnabled(next);
        try {
            await adapter.request('/api/settings', {method: 'POST', body: JSON.stringify({sakuga_vfx_enabled: next})});
            motionSaved = next; adapter.notify(next ? t('workbench.da_bat_hieu_ung_chuyen') : t('workbench.da_tat_hieu_ung_chuyen'));
        } catch (error) {
            checkbox.checked = motionSaved; window.VietSubVFX?.setEnabled(motionSaved); adapter.notify(error.message, 'error');
        } finally {
            motionSaving = false; checkbox.disabled = false;
            const intensitySelect = $('setting-vfx-intensity');
            if (intensitySelect) intensitySelect.disabled = !motionSaved || vfxIntensitySaving;
            syncVfxTierCards();
            motionHelp();
        }
    }
    async function saveVfxIntensity() {
        const select = $('setting-vfx-intensity');
        if (!select || vfxIntensitySaving) return;
        const previous = vfxIntensitySaved;
        const next = validVfxIntensity(select.value);
        vfxIntensitySaving = true; select.disabled = true;
        syncVfxTierCards(next);
        window.VietSubVFX?.setIntensity?.(next);
        const labels = {
            full: t('settings.vfx_full_sakuga'),
            balanced: t('settings.vfx_balanced'),
            minimal: t('settings.vfx_minimal'),
        };
        try {
            await adapter.request('/api/settings', {method: 'POST', body: JSON.stringify({vfx_intensity: next})});
            vfxIntensitySaved = next;
            adapter.notify(t('workbench.da_doi_muc_hieu_ung', {label: labels[next] || next}));
        } catch (error) {
            vfxIntensitySaved = previous;
            select.value = vfxIntensitySaved;
            window.VietSubVFX?.setIntensity?.(vfxIntensitySaved);
            adapter.notify(error.message, 'error');
        } finally {
            vfxIntensitySaving = false;
            select.disabled = !motionSaved;
            syncVfxTierCards();
        }
    }
    function init(options) {
        if (initialized || !$('workbench-shell')) return;
        adapter = options; initialized = true; layout = readLayout();
        window.VietSubVFX?.init();
        window.VietSubVFX?.setIntensity?.(vfxIntensitySaved);
        window.VietSubIcons?.init?.();
        bindTabs(['link', 'local'], 'source', selectSource);
        bindTabs(['log', 'result'], 'console', selectConsole);
        if ($('settings-general-tab')) {
            bindTabs(settingsTabNames, 'settings', selectSettingsTab);
            selectSettingsTab('general');
        }
        bindWorkspaces(); selectWorkspace('vietsub'); bindInspectors();
        selectSource('link'); selectConsole('log');
        $('rail-toggle-btn')?.addEventListener('click', () => setRailExpanded(!railExpanded, true));
        $('preview-form').addEventListener('submit', event => {
            if (sourceMode === 'local') { event.preventDefault(); event.stopImmediatePropagation(); }
        });
        $('console-toggle-btn').addEventListener('click', () => setCollapsed(!layout.console_collapsed));
        $('settings-open-btn').addEventListener('click', () => setDrawer(true));
        $('settings-close-btn').addEventListener('click', () => setDrawer(false));
        $('settings-backdrop').addEventListener('click', () => setDrawer(false));
        document.addEventListener('keydown', drawerKeys);
        $('setting-sakuga-vfx').addEventListener('change', saveMotion);
        $('setting-vfx-intensity')?.addEventListener('change', saveVfxIntensity);
        for (const card of (document.querySelectorAll?.('[data-vfx-tier]') || [])) {
            card.addEventListener('click', () => {
                const select = $('setting-vfx-intensity');
                const tier = card.dataset?.vfxTier;
                if (!select || !tier || card.disabled) return;
                select.value = tier;
                saveVfxIntensity();
                if (tier !== 'minimal') window.VietSubVFX?.impact?.(card, false);
            });
        }
        $('vfx-showcase-btn')?.addEventListener('click', () => {
            window.VietSubVFX?.showcase?.('combo', $('vfx-showcase-btn'));
        });
        for (const chip of (document.querySelectorAll?.('[data-vfx-demo]') || [])) {
            chip.addEventListener('click', () => {
                window.VietSubVFX?.showcase?.(chip.dataset?.vfxDemo || 'combo', chip);
            });
        }
        $('setting-crop-reset-btn')?.addEventListener('click', resetDefaultCrop);
        bindFloatingTooltips();
        syncVfxTierCards();
        syncDefaultCropBadges($('setting-crop')?.value);
        $('settings-panel').addEventListener('change', event => {
            if (event.target.matches('select, input[type="checkbox"]')) window.VietSubVFX?.smoke(event.target);
        });
        window.matchMedia('(prefers-reduced-motion: reduce)').addEventListener?.('change', motionHelp);
        bindSplitter('sidebar-resizer', 'x'); bindSplitter('console-resizer', 'y');
        const player = $('preview-player');
        $('play-pause-btn').addEventListener('click', togglePlayback);
        $('frame-back-btn').addEventListener('click', () => stepFrame(-1));
        $('frame-forward-btn').addEventListener('click', () => stepFrame(1));
        $('video-seek').addEventListener('input', event => {
            if (!event.target.disabled) { player.currentTime = clamp(Number(event.target.value), 0, player.duration); refreshTransport(); }
        });
        player.tabIndex = 0; player.setAttribute('aria-label', t('workbench.video_preview_dung_space_de'));
        player.addEventListener('keydown', event => {
            if (event.key === ' ') { event.preventDefault(); togglePlayback(); }
            if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') { event.preventDefault(); stepFrame(event.key === 'ArrowLeft' ? -1 : 1); }
        });
        for (const type of ['loadedmetadata', 'loadeddata', 'durationchange', 'timeupdate', 'seeked', 'play', 'pause', 'emptied']) player.addEventListener(type, refreshTransport);
        player.addEventListener('error', () => { mediaFailed = true; refreshTransport(); });
        player.controls = false;
        window.addEventListener('resize', () => { finishSplit(); adapter.endCropDrag(); hideFloatingTip(); applyLayout(); });
        window.addEventListener('blur', () => { finishSplit(); adapter.endCropDrag(); });
        const shell = $('workbench-shell');
        shell.addEventListener?.('transitionend', event => {
            if (event.target !== shell) return;
            if (event.propertyName === 'grid-template-columns' || event.propertyName === 'grid-template-rows') {
                syncAllPills(true);
                scheduleFit();
            }
        });
        if (typeof ResizeObserver !== 'undefined') {
            resizeObserver = new ResizeObserver(scheduleFit); resizeObserver.observe($('preview-viewport'));
            pillResizeObserver = new ResizeObserver(() => syncAllPills(true));
            for (const id of ['workbench-shell', 'workspace-tabs', 'source-pane', 'editor-inspector-tabs', 'uploader-inspector-tabs', 'settings-tabs']) {
                const node = $(id);
                if (node) pillResizeObserver.observe(node);
            }
        }
        setRailExpanded(readRailExpanded(), false);
        refreshTransport(); refreshMetrics(); motionHelp();
    }
    window.VietSubWorkbench = {init, applySettings, previewChanged, downloadChanged, progressChanged,
        resultShown, resultHidden, focusSource, refreshTransport, selectWorkspace, selectInspector, selectSettingsTab, projectReceived, syncProject, clearProject, projectStatus,
        setRunningJobs, setRailExpanded, syncDefaultCropBadges, showFloatingTip, hideFloatingTip,
        workspaceState: () => ({name: workspace, revision: workspaceRevision}),
        helpers: {validLayout, layoutPixels, fitRect, formatTime, frameTime, cropText, projectVideoUrl, positionFloatingTip, parseCropMetrics}};
})();
