/* VietSub Studio v4.0 — Unified Studio UI Entry Point (`window.VietSubV4UI.mount`).
 * Orchestrates all v4 modules (WaveformTimeline, VoiceCastPanel, ZoneOverlay,
 * SeriesProfileManager, BatchRenderQueue, QcPanel) over V4ApiClient + SSE Event Bus.
 * Zero external dependencies, strict CSP ('self'), zero innerHTML, cleanly mountable inside v3 or demo.html.
 */
(() => {
    'use strict';

    const root = typeof window !== 'undefined' ? window : globalThis;
    const modules = root.VietSubV4UIModules || (root.VietSubV4UIModules = {});

    function getUtils() { return modules.utils; }
    function getContracts() { return root.VietSubV4Contracts || globalThis.VietSubV4Contracts; }

    function findCueAtMs(cues, ms) {
        if (!Array.isArray(cues)) return null;
        return cues.find(c => ms >= c.start_ms && ms <= c.end_ms) || null;
    }

    function mount(container, options = {}) {
        if (!container) throw new Error('VietSubV4UI.mount: container element is required.');
        const u = getUtils();
        const {el} = u;
        const {V4ApiClient} = modules.api;
        const {WaveformTimeline} = modules.waveformTimeline;
        const {VoiceCastPanel} = modules.voiceCastPanel;
        const {ZoneOverlay} = modules.zoneOverlay;
        const {SeriesProfileManager} = modules.seriesProfileManager;
        const {BatchRenderQueue} = modules.batchRenderQueue;
        const {QcPanel} = modules.qcPanel;
        const labMod = modules.sakugaMotionLab || null;

        const bus = u.createEventBus();
        const state = {
            projects: [],
            seriesProfiles: [],
            stylePresets: u.getBuiltinStylePresets(),
            activeProject: null,
            selectedZone: null,
            selectedZoneKind: null,
            activeInspectorTab: 'voice', // 'voice' | 'qc' | 'zones' | 'lab'
            playheadMs: 0,
            isPlaying: false,
            aspect: '16:9',
            safeZoneMode: 'off',
            activeZoneTool: 'select',
            maskFiltergraph: '',
            connectionState: 'connecting',
            connectionDetail: '',
        };

        let playbackRaf = null;
        let lastPlayTs = 0;
        let localVideoUrl = '';
        let toastTimer = null;
        let agentIdleTimer = null;
        let motionLab = null;

        const sakugaToastEl = el('sakuga-toast', {attrs: {duration: '2.8'}});
        const sakugaToastHost = el('div', {className: 'v4-sakuga-toast-host'}, [sakugaToastEl]);

        const notify = (message, tone = 'info') => {
            const text = String(message || '');
            if (toastEl) {
                toastEl.textContent = text;
                toastEl.dataset.tone = tone;
                toastEl.classList.add('is-visible');
                if (toastTimer) clearTimeout(toastTimer);
                toastTimer = setTimeout(() => toastEl.classList.remove('is-visible'), 3600);
            }
            if (sakugaToastEl && typeof sakugaToastEl.show === 'function' && text) {
                sakugaToastEl.show(text);
            }
            if (motionLab && text) {
                motionLab.pushNotification(text);
            }
            if (typeof options.onEvent === 'function') options.onEvent('toast', {message: text, tone});
        };

        const api = new V4ApiClient({
            baseUrl: options.apiBaseUrl ?? '',
            token: options.apiToken ?? '',
            fetchImpl: options.fetchImpl || null,
            offlineFallback: options.offlineFallback !== false,
            forceOffline: Boolean(options.forceOffline),
            onEvent: evt => handleIncomingEvent(evt),
            onConnectionChange: (connState, detail) => {
                state.connectionState = connState;
                state.connectionDetail = detail || '';
                updateConnectionBadge();
            },
        });

        // --- Root DOM Skeleton ---
        const shellRoot = el('div', {className: 'v4-studio-root'});
        const tabsMount = el('div', {className: 'v4-shell-tabs-slot'});
        const headerBar = el('header', {className: 'v4-shell-header'});
        const projectTitleEl = el('strong', {className: 'v4-project-title', text: 'Đang tải dự án...'});
        const seriesHeaderMount = el('div', {className: 'v4-shell-series-slot'});
        const connPill = el('span', {className: 'v4-conn-pill', text: 'SSE: Đang kết nối...'});
        const agentStatusEl = el('sakuga-agent-status', {
            className: 'sk-agent-header',
            attrs: {state: 'idle', title: 'Trạng thái AI Agent Studio v4 (đồng bộ trực tiếp SSE /api/v4/events)'},
        });

        const setAgentState = nextState => {
            if (agentStatusEl && typeof agentStatusEl.setState === 'function') {
                agentStatusEl.setState(nextState);
            } else if (agentStatusEl) {
                agentStatusEl.setAttribute('state', nextState);
            }
            if (motionLab) motionLab.syncAgentState(nextState);
        };

        const saveBtn = labMod
            ? labMod.createSakugaButton({
                text: 'Lưu Project',
                variant: 'secondary',
                onClick: async btn => {
                    await saveActiveProject();
                    if (typeof btn.done === 'function') btn.done(1.5);
                },
            })
            : el('button', {
                type: 'button', className: 'v4-btn-secondary v4-btn-sm', text: 'Lưu Project',
                on: {click: () => saveActiveProject()},
            });

        const renderHoldBtn = el('sakuga-hold-button', {
            className: 'sk-hold-compact',
            attrs: {label: 'Giữ để Render v4', 'done-label': 'Đang Render!'},
            on: {confirm: () => renderActiveProject()},
        });

        const headerPopover = el('sakuga-popover', {attrs: {label: 'Thao tác'}});
        if (labMod && typeof labMod.configureSakugaPopover === 'function') {
            labMod.configureSakugaPopover(headerPopover, [
                {id: 'open_motion_lab', label: 'Mở Sakuga Lab'},
                {id: 'open_batch', label: 'Hàng đợi Batch'},
                {id: 'open_cmd', label: 'Bảng lệnh Ctrl+K'},
            ], actionId => executeCommand(actionId));
        }

        headerBar.appendChild(el('div', {className: 'v4-header-left'}, [
            el('span', {className: 'v4-brand-chip', text: 'v4.1 STUDIO'}),
            projectTitleEl,
            agentStatusEl,
            connPill,
        ]));
        headerBar.appendChild(el('div', {className: 'v4-header-right'}, [
            seriesHeaderMount,
            headerPopover,
            saveBtn,
            renderHoldBtn,
        ]));

        // Main Workspace Grid: Left (Preview + Timeline) | Right (Inspector Tabs)
        const mainGrid = el('div', {className: 'v4-main-grid'});
        const stageColumn = el('div', {className: 'v4-stage-column'});
        const inspectorColumn = el('aside', {className: 'v4-inspector-column', attrs: {'aria-label': 'Bảng công cụ v4'}});

        // Video Preview Card + Zone Toolbar
        const previewCard = el('section', {className: 'v4-card v4-preview-card', attrs: {'aria-label': 'Khung xem trước video và lớp phủ vùng'}});
        const zoneToolbar = el('div', {className: 'v4-zone-toolbar'});
        const stageViewport = el('div', {className: 'v4-video-viewport', dataset: {aspect: '16:9'}});
        const stageBg = el('div', {className: 'v4-video-synthetic-bg'}, [
            el('span', {className: 'v4-synthetic-watermark', text: 'VietSub Studio v4.0 · Multi-Zone Live Stage'}),
            el('small', {className: 'v4-synthetic-sub', text: 'Kéo vẽ vùng OCR / Blur trực tiếp trên khung hoặc nạp file video MP4 để xem đồng bộ'}),
        ]);
        const videoEl = options.videoElement || el('video', {className: 'v4-preview-video', hidden: true, attrs: {playsinline: '', preload: 'metadata'}});
        const overlayHost = el('div', {className: 'v4-overlay-host'});

        stageViewport.appendChild(stageBg);
        if (!options.videoElement) stageViewport.appendChild(videoEl);
        stageViewport.appendChild(overlayHost);

        // Transport bar
        const playPauseBtn = el('button', {
            type: 'button', className: 'v4-btn-secondary v4-btn-xs', text: '▶ Phát',
            on: {click: () => togglePlay()},
        });
        const transportTimeEl = el('span', {className: 'v4-mono-badge', text: '00:00:00.000'});
        const loadVideoBtn = el('button', {
            type: 'button', className: 'v4-btn-ghost v4-btn-xs', text: '📁 Nạp video xem thử',
            on: {click: () => pickPreviewVideo()},
        });
        const transportBar = el('div', {className: 'v4-transport-bar'}, [
            el('div', {className: 'v4-toolbar-group'}, [playPauseBtn, transportTimeEl]),
            el('div', {className: 'v4-toolbar-group'}, [loadVideoBtn]),
        ]);

        previewCard.appendChild(zoneToolbar);
        previewCard.appendChild(el('div', {className: 'v4-viewport-frame'}, [stageViewport]));
        previewCard.appendChild(transportBar);

        const timelineMount = el('div', {className: 'v4-timeline-slot'});
        stageColumn.appendChild(previewCard);
        stageColumn.appendChild(timelineMount);

        // Inspector Tabs (4 tabs: Voice Cast, QC, Zones & Style, Sakuga Motion Lab)
        const inspectorTabsBar = el('div', {className: 'v4-inspector-tabs', role: 'tablist'});
        const inspectorPanels = el('div', {className: 'v4-inspector-body'});
        const voicePanelHost = el('div', {className: 'v4-inspector-pane'});
        const qcPanelHost = el('div', {className: 'v4-inspector-pane', hidden: true});
        const zonePanelHost = el('div', {className: 'v4-inspector-pane', hidden: true});
        const labPanelHost = el('div', {className: 'v4-inspector-pane', hidden: true});
        inspectorPanels.appendChild(voicePanelHost);
        inspectorPanels.appendChild(qcPanelHost);
        inspectorPanels.appendChild(zonePanelHost);
        inspectorPanels.appendChild(labPanelHost);
        inspectorColumn.appendChild(inspectorTabsBar);
        inspectorColumn.appendChild(inspectorPanels);

        mainGrid.appendChild(stageColumn);
        mainGrid.appendChild(inspectorColumn);

        const toastEl = el('div', {className: 'v4-toast', role: 'status', attrs: {'aria-live': 'polite'}});
        shellRoot.appendChild(tabsMount);
        shellRoot.appendChild(headerBar);
        shellRoot.appendChild(mainGrid);
        shellRoot.appendChild(toastEl);
        shellRoot.appendChild(sakugaToastHost);

        u.clearNode(container);
        container.appendChild(shellRoot);

        // --- Instantiate Sub-Modules ---
        const zoneOverlay = new ZoneOverlay(overlayHost, {
            onZonesChange: async ({ocr_zones, blur_zones}) => {
                if (!state.activeProject) return;
                state.activeProject.ocr_zones = ocr_zones;
                state.activeProject.blur_zones = blur_zones;
                timeline.setProject(state.activeProject);
                renderZoneInspector();
                try {
                    await api.putZones(state.activeProject.project_id, {ocr_zones, blur_zones});
                    notify('Đã lưu cấu hình vùng OCR / Blur.', 'ok');
                } catch (err) {
                    notify(err?.message || 'Lưu vùng thất bại.', 'error');
                }
            },
            onSelectZone: (zone, kind) => {
                state.selectedZone = zone;
                state.selectedZoneKind = kind;
                renderZoneInspector();
            },
        });

        const timeline = new WaveformTimeline(timelineMount, {
            api,
            bus,
            onSeek: ms => seekTo(ms, {fromTimeline: true}),
            onSelectCue: cue => {
                if (cue) zoneOverlay.setActiveCue(cue);
            },
            onCuesChange: async (cues, meta = {}) => {
                if (!state.activeProject) return;
                state.activeProject.cues = u.deepClone(cues);
                zoneOverlay.setActiveCue(findCueAtMs(state.activeProject.cues, state.playheadMs) || state.activeProject.cues[0]);
                voicePanel.setProject(state.activeProject, getCurrentSeriesProfile());
                if (!meta.persisted) {
                    try {
                        await api.patchCues(state.activeProject.project_id, state.activeProject.cues);
                        if (meta.message) notify(meta.message, 'ok');
                    } catch (err) {
                        notify(err?.message || 'Lưu phụ đề thất bại.', 'error');
                    }
                }
            },
            onResynthesizeCue: async cue => {
                if (!state.activeProject) return;
                try {
                    const res = await api.runSynthesizeTts(state.activeProject.project_id);
                    if (res?.cues) {
                        state.activeProject.cues = res.cues;
                        syncAllPanels();
                    }
                    const refreshed = state.activeProject.cues.find(c => c.id === cue.id) || cue;
                    await timeline.previewCue(refreshed);
                } catch (err) {
                    notify(err?.message || 'Tạo lại giọng thất bại.', 'error');
                }
            },
            onNotify: notify,
        });

        const voicePanel = new VoiceCastPanel(voicePanelHost, {
            api,
            bus,
            onProjectUpdate: async (updatedProj, opts = {}) => {
                state.activeProject = u.deepClone(updatedProj);
                timeline.setProject(state.activeProject);
                if (opts.saveCues) {
                    try { await api.patchCues(state.activeProject.project_id, state.activeProject.cues); } catch (_) { /* ignore */ }
                }
            },
            onSaveToSeries: async ({voice_cast, audio_config}) => {
                const prof = getCurrentSeriesProfile();
                if (!prof) {
                    notify('Hãy chọn hoặc tạo một Hồ sơ Series trước.', 'warn');
                    seriesManager.openDrawer('overview');
                    return;
                }
                const updated = u.deepClone(prof);
                updated.voice_cast = u.deepClone(voice_cast);
                updated.audio_config = u.deepClone(audio_config);
                try {
                    const res = await api.updateSeriesProfile(updated.profile_id, updated);
                    const saved = res.series_profile || updated;
                    state.seriesProfiles = state.seriesProfiles.map(p => p.profile_id === saved.profile_id ? saved : p);
                    seriesManager.setState({profiles: state.seriesProfiles});
                    notify(`Đã lưu phân vai vào Hồ sơ "${saved.series_name}".`, 'ok');
                } catch (err) {
                    notify(err?.message || 'Lưu vào Hồ sơ Series thất bại.', 'error');
                }
            },
            onSeek: ms => seekTo(ms),
            onNotify: notify,
        });

        const qcPanel = new QcPanel(qcPanelHost, {
            api,
            bus,
            onJump: payload => {
                seekTo(payload.timestampMs);
                timeline.highlightCue(payload.cueId, payload.timestampMs);
                const cue = state.activeProject?.cues?.find(c => c.id === payload.cueId);
                if (cue) zoneOverlay.setActiveCue(cue);
                notify(`Nhảy tới ${u.msToTimecode(payload.timestampMs, {compact: true})} · ${payload.code}`, 'info');
                if (typeof options.onEvent === 'function') options.onEvent('qc:jump', payload);
            },
            onProjectUpdated: updatedProj => {
                state.activeProject = u.deepClone(updatedProj);
                syncAllPanels();
                refreshProjectListSummary();
            },
            onAiCommand: cmd => executeCommand(cmd),
            onNotify: notify,
        });

        if (labMod && typeof labMod.SakugaMotionLab === 'function') {
            motionLab = new labMod.SakugaMotionLab(labPanelHost, {
                onCommand: cmd => executeCommand(cmd),
                onRefreshData: async () => {
                    setAgentState('thinking');
                    await bootstrap();
                    setAgentState('done');
                },
                onApplyPreset: preset => applyStylePreset(preset),
                onOpenCommandPalette: () => root.SakugaV2Enhancer?.openCommandPalette?.(),
                onRenderActive: () => renderActiveProject(),
                onMaxSpeedChange: speed => {
                    if (state.activeProject?.audio_config) {
                        state.activeProject.audio_config.max_tts_speed = speed;
                    }
                },
                onExportQualityChange: quality => {
                    notify(`Đã chọn chất lượng xuất Studio: ${quality}`, 'info');
                },
                onNotify: notify,
            });
        }

        const seriesManager = new SeriesProfileManager({
            headerContainer: seriesHeaderMount,
            drawerHost: shellRoot,
            api,
            onProfileApplied: updatedProj => {
                state.activeProject = u.deepClone(updatedProj);
                syncAllPanels();
                refreshProjectListSummary();
            },
            onStylePreview: style => {
                if (state.activeProject) {
                    state.activeProject.subtitle_style_preset = u.deepClone(style);
                    zoneOverlay.setStylePreset(style);
                }
            },
            onProfilesChanged: nextProfiles => {
                state.seriesProfiles = u.deepClone(nextProfiles);
                batchQueue.setState({seriesProfiles: state.seriesProfiles});
            },
            onNotify: notify,
        });

        const batchQueue = new BatchRenderQueue({
            tabsContainer: tabsMount,
            drawerHost: shellRoot,
            api,
            onSelectTab: pid => loadProject(pid),
            onCreateTab: () => createNewTab(),
            onCloseTab: pid => closeTab(pid),
            onProjectFinished: async pid => {
                await refreshProjectListSummary();
                if (state.activeProject?.project_id === pid) {
                    await loadProject(pid);
                }
            },
            onNotify: notify,
        });

        // --- Helper Functions ---
        function getCurrentSeriesProfile() {
            const id = state.activeProject?.series_profile_id || seriesManager.selectedProfileId;
            return state.seriesProfiles.find(p => p.profile_id === id) || null;
        }

        function updateConnectionBadge() {
            const labelMap = {
                connected: 'SSE: Trực tiếp',
                connecting: 'SSE: Đang kết nối...',
                reconnecting: 'SSE: Thử kết nối lại...',
                'offline-sandbox': 'Sandbox ngoại tuyến',
                offline: 'Mất kết nối máy chủ',
                disconnected: 'SSE: Đã ngắt',
            };
            connPill.textContent = labelMap[state.connectionState] || state.connectionState;
            connPill.dataset.state = state.connectionState;
            connPill.title = state.connectionDetail || '';
        }

        function handleIncomingEvent(evt) {
            if (!evt) return;
            const evType = String(evt.event_type || '');
            const stage = String(evt.stage || '').toLowerCase();
            const isMetaEvent = !evType
                || evType === 'v4.connected'
                || evType === 'v4.heartbeat'
                || evType.startsWith('v4.project.')
                || evType.startsWith('v4.series.')
                || evType.startsWith('v4.style.');

            if (!isMetaEvent) {
                if (agentIdleTimer) {
                    clearTimeout(agentIdleTimer);
                    agentIdleTimer = null;
                }
                if (evType === 'v4.render.completed' || evType === 'v4.qc.completed' || evType.endsWith('.completed')) {
                    setAgentState('done');
                    agentIdleTimer = setTimeout(() => {
                        agentIdleTimer = null;
                        setAgentState('idle');
                    }, 4200);
                } else if (evType === 'v4.error' || evType.endsWith('.cancelled') || evType.endsWith('.failed')) {
                    setAgentState('idle');
                } else if (stage === 'render' || stage === 'tts' || stage === 'mix' || evType.includes('progress')) {
                    setAgentState('streaming');
                } else if (stage === 'ocr' || stage === 'diarize' || stage === 'isolate' || stage === 'mask' || stage === 'autofix') {
                    setAgentState('tool');
                } else if (evType.endsWith('.started') || stage === 'qc') {
                    setAgentState('thinking');
                }
            }
            batchQueue.handleSseEvent(evt);
            bus.emit('sse:event', evt);
            if (typeof options.onEvent === 'function') options.onEvent('sse', evt);
        }

        function setInspectorTab(tabId) {
            state.activeInspectorTab = tabId;
            voicePanelHost.hidden = tabId !== 'voice';
            qcPanelHost.hidden = tabId !== 'qc';
            zonePanelHost.hidden = tabId !== 'zones';
            labPanelHost.hidden = tabId !== 'lab';
            renderInspectorTabs();
            if (tabId === 'zones') renderZoneInspector();
        }

        async function applyStylePreset(preset) {
            if (!state.activeProject || !preset) return;
            state.activeProject.subtitle_style_preset = u.deepClone(preset.style || preset);
            zoneOverlay.setStylePreset(state.activeProject.subtitle_style_preset);
            renderZoneInspector();
            try {
                await api.putStyle(state.activeProject.project_id, state.activeProject.subtitle_style_preset);
                notify(`Đã áp dụng Style "${preset.name || state.activeProject.subtitle_style_preset.name}".`, 'ok');
            } catch (err) {
                notify(err?.message || 'Lưu style thất bại.', 'error');
            }
        }

        async function executeCommand(rawCmd) {
            const cmd = String(rawCmd || '').trim().toLowerCase();
            if (!cmd) return;
            setAgentState('thinking');
            if (cmd === 'open_cmd') {
                setAgentState('idle');
                root.SakugaV2Enhancer?.openCommandPalette?.();
                return;
            }
            if (cmd === 'open_motion_lab' || /motion|lab|sakuga|sfx/.test(cmd)) {
                setInspectorTab('lab');
                setAgentState('done');
                notify('Đã mở Sakuga Motion Lab (31 VFX + 38 Katakana SFX).', 'ok');
                return;
            }
            if (cmd === 'open_batch' || /batch|hàng đợi/.test(cmd)) {
                batchQueue.openDrawer();
                setAgentState('done');
                return;
            }
            if (cmd === 'cycle_safe_zone' || /safe|9:16|16:9/.test(cmd)) {
                const order = ['off', '16:9', '9:16'];
                const next = /9:16/.test(cmd) ? '9:16' : /16:9/.test(cmd) ? '16:9' : order[(order.indexOf(state.safeZoneMode) + 1) % order.length];
                state.safeZoneMode = next;
                state.aspect = next === '9:16' ? '9:16' : '16:9';
                stageViewport.dataset.aspect = state.aspect;
                zoneOverlay.setSafeZoneMode(next);
                renderZoneToolbar();
                setAgentState('done');
                notify(`Đã chuyển Safe Zone: ${next === 'off' ? 'Tắt' : next}.`, 'ok');
                return;
            }
            if (cmd === 'auto_cast' || /phân vai|cast|diarize/.test(cmd)) {
                setInspectorTab('voice');
                setAgentState('tool');
                await voicePanel.runAutoCast();
                setAgentState('done');
                return;
            }
            if (cmd === 'qc_autofix' || /tự sửa|autofix|fix/.test(cmd)) {
                setInspectorTab('qc');
                setAgentState('tool');
                await qcPanel.runAutoFix(null);
                setAgentState('done');
                return;
            }
            if (cmd === 'qc_scan' || /quét qc|qc/.test(cmd)) {
                setInspectorTab('qc');
                setAgentState('tool');
                await qcPanel.runAnalyze();
                setAgentState('done');
                return;
            }
            if (/tạo tab|new tab/.test(cmd)) {
                setAgentState('tool');
                await createNewTab();
                setAgentState('done');
                return;
            }
            if (/render|xuất/.test(cmd)) {
                setAgentState('streaming');
                await renderActiveProject();
                setAgentState('done');
                return;
            }
            if (/lưu|save/.test(cmd)) {
                setAgentState('tool');
                await saveActiveProject();
                setAgentState('done');
                return;
            }
            setAgentState('tool');
            await qcPanel.runAnalyze();
            setAgentState('done');
        }

        function renderZoneToolbar() {
            u.clearNode(zoneToolbar);
            const tools = [
                {id: 'select', label: '↖ Chọn / Kéo'},
                {id: 'ocr', label: '+ Crop OCR', cls: 'v4-tool-ocr'},
                {id: 'blur_dynamic', label: '+ Blur Dynamic', cls: 'v4-tool-blur-dyn'},
                {id: 'blur_static', label: '+ Blur Static', cls: 'v4-tool-blur-sta'},
            ];
            const left = el('div', {className: 'v4-toolbar-group'}, tools.map(t => el('button', {
                type: 'button',
                className: `v4-chip-btn ${t.cls || ''}${state.activeZoneTool === t.id ? ' is-active' : ''}`,
                text: t.label,
                on: {click: () => {
                    state.activeZoneTool = t.id;
                    zoneOverlay.setTool(t.id);
                    renderZoneToolbar();
                }},
            })));

            const safeModes = ['off', '16:9', '9:16'];
            const safeIdx = Math.max(0, safeModes.indexOf(state.safeZoneMode));
            const safeSeg = el('sakuga-segmented', {
                attrs: {options: 'Tắt,16:9,9:16', value: String(safeIdx)},
                on: {
                    change: e => {
                        const idx = Number(e?.detail?.index ?? 0);
                        const sm = safeModes[idx] || 'off';
                        state.safeZoneMode = sm;
                        state.aspect = sm === '9:16' ? '9:16' : '16:9';
                        stageViewport.dataset.aspect = state.aspect;
                        zoneOverlay.setSafeZoneMode(sm);
                    },
                },
            });
            if (safeIdx > 0 && labMod && typeof labMod.whenUpgraded === 'function') {
                labMod.whenUpgraded(safeSeg, seg => {
                    if (typeof seg.select === 'function') seg.select(safeIdx, false);
                });
            }
            const safeTip = el('sakuga-tooltip', {
                attrs: {
                    label: 'Hướng dẫn Safe Zone & Dynamic Blur',
                    text: 'Bật lưới an toàn 9:16 (TikTok/Shorts) hoặc 16:9 (YouTube) để phụ đề không bị che bởi nút giao diện.',
                },
            });
            const right = el('div', {className: 'v4-toolbar-group'}, [
                el('span', {className: 'v4-muted', text: 'Safe Zone:'}),
                el('div', {className: 'sk-segmented-wrap'}, [safeSeg]),
                safeTip,
            ]);

            zoneToolbar.appendChild(left);
            zoneToolbar.appendChild(right);
        }

        function renderInspectorTabs() {
            u.clearNode(inspectorTabsBar);
            const issueCount = state.activeProject?.qc_report?.issues?.length || 0;
            const tabs = [
                {id: 'voice', label: 'Phân vai & Audio'},
                {id: 'qc', label: issueCount > 0 ? `Kiểm duyệt QC (${issueCount})` : 'Kiểm duyệt QC'},
                {id: 'zones', label: 'Vùng & Style'},
                {id: 'lab', label: 'Sakuga Lab'},
            ];

            // Stretching <sakuga-tabs> bar synced with Studio Inspector
            const activeIndex = Math.max(0, tabs.findIndex(t => t.id === state.activeInspectorTab));
            const sakugaTabsEl = el('sakuga-tabs', {
                attrs: {label: 'Chuyển phân hệ Studio v4', selected: String(activeIndex)},
                on: {
                    change: e => {
                        const idx = Number(e?.detail?.index ?? 0);
                        const picked = tabs[idx];
                        if (picked && picked.id !== state.activeInspectorTab) {
                            setInspectorTab(picked.id);
                        }
                    },
                },
            }, tabs.map(t => el('option', {value: t.id, text: t.label, selected: t.id === state.activeInspectorTab})));

            inspectorTabsBar.appendChild(el('div', {className: 'sk-tabs-wrap'}, [sakugaTabsEl]));
        }

        function renderZoneInspector() {
            u.clearNode(zonePanelHost);
            if (!state.activeProject) {
                zonePanelHost.appendChild(el('p', {className: 'v4-empty-hint', text: 'Chưa có project đang mở.'}));
                return;
            }
            const proj = state.activeProject;
            const wrap = el('div', {className: 'v4-panel v4-form-stack'});

            // Active Style summary + quick preset chips
            wrap.appendChild(el('div', {className: 'v4-info-card'}, [
                el('div', {className: 'v4-row-between'}, [
                    el('strong', {text: `Style: ${proj.subtitle_style_preset?.name || 'Mặc định'}`}),
                    el('button', {
                        type: 'button', className: 'v4-btn-ghost v4-btn-xs', text: 'Chỉnh Style & Import/Export',
                        on: {click: () => seriesManager.openDrawer('style')},
                    }),
                ]),
                el('div', {className: 'v4-quick-preset-row'}, state.stylePresets.slice(0, 5).map(preset => el('button', {
                    type: 'button',
                    className: `v4-chip-btn${preset.preset_id === proj.subtitle_style_preset?.preset_id ? ' is-active' : ''}`,
                    text: preset.name,
                    on: async () => {
                        proj.subtitle_style_preset = u.deepClone(preset.style);
                        zoneOverlay.setStylePreset(proj.subtitle_style_preset);
                        renderZoneInspector();
                        try {
                            await api.putStyle(proj.project_id, proj.subtitle_style_preset);
                            notify(`Đã áp dụng Style "${preset.name}".`, 'ok');
                        } catch (err) {
                            notify(err?.message || 'Lưu style thất bại.', 'error');
                        }
                    },
                }))),
            ]));

            // Wind-Smear Swipe Deck for 5 Style Presets (Swipe Right = Apply immediately!)
            if (labMod && typeof labMod.createCustomSwipeDeck === 'function') {
                const presetCards = state.stylePresets.slice(0, 5).map((preset, idx) => ({
                    num: `Preset 0${idx + 1} · ${preset.style?.font || 'Anton'}`,
                    tag: preset.name,
                    note: preset.description || preset.preview_sample_text || 'Quẹt phải để áp dụng ngay',
                    data: preset,
                }));
                const styleDeck = labMod.createCustomSwipeDeck({
                    cards: presetCards,
                    leftLabel: '← Mẫu kế tiếp',
                    rightLabel: 'Áp dụng Style →',
                    onSwipe: ({dir, item}) => {
                        if (dir > 0 && item?.data) {
                            applyStylePreset(item.data);
                        }
                    },
                });
                wrap.appendChild(el('div', {className: 'sk-module-card'}, [
                    el('div', {className: 'sk-module-head'}, [
                        el('strong', {text: 'Duyệt 5 Style Preset (Wind-Smear Swipe Deck)'}),
                        el('small', {text: 'Quẹt phải áp dụng ngay · Quẹt trái xem mẫu sau'}),
                    ]),
                    el('div', {className: 'sk-center-stage'}, [styleDeck]),
                ]));
            }

            // Selected Zone details
            const z = state.selectedZone;
            const kind = state.selectedZoneKind;
            if (z && kind) {
                const labelInp = el('input', {
                    type: 'text', className: 'v4-input v4-input-compact', value: z.label || '',
                    on: {change: () => { z.label = labelInp.value.trim(); persistZones(); }},
                });
                const enabledToggle = el('sakuga-toggle', {
                    attrs: {label: 'Bật vùng', ...(z.enabled ? {checked: ''} : {})},
                    on: {change: () => { z.enabled = Boolean(enabledToggle.checked); persistZones(); }},
                });

                const fields = [
                    el('div', {className: 'v4-row-between'}, [
                        el('strong', {text: kind === 'ocr' ? `Vùng OCR (${z.id})` : `Vùng Blur (${z.id})`}),
                        el('div', {className: 'sk-inline-wrap'}, [el('span', {className: 'v4-muted', text: 'Bật vùng'}), el('div', {className: 'sk-toggle-slot'}, [enabledToggle])]),
                    ]),
                    el('label', {className: 'v4-field'}, [el('span', {text: 'Nhãn hiển thị'}), labelInp]),
                    el('div', {className: 'v4-mono-preview', text: `X: ${(z.x * 100).toFixed(1)}% · Y: ${(z.y * 100).toFixed(1)}% · W: ${(z.w * 100).toFixed(1)}% · H: ${(z.h * 100).toFixed(1)}%`}),
                ];

                if (kind === 'ocr') {
                    const langNode = labMod
                        ? labMod.createSakugaSelect({
                            options: ['ch', 'en', 'ja', 'ko', 'vi'].map(l => ({value: l, label: l.toUpperCase()})),
                            value: z.lang,
                            placeholder: 'Ngôn ngữ OCR',
                            onChange: val => { z.lang = val; persistZones(); },
                        }).wrap
                        : el('select', {
                            className: 'v4-select v4-input-compact',
                            on: {change: e => { z.lang = e.target.value; persistZones(); }},
                        }, ['ch', 'en', 'ja', 'ko', 'vi'].map(l => el('option', {value: l, text: l.toUpperCase(), selected: z.lang === l})));
                    fields.push(el('div', {className: 'v4-field'}, [el('span', {text: 'Ngôn ngữ OCR'}), langNode]));
                } else {
                    const modeNode = labMod
                        ? labMod.createSakugaSelect({
                            options: [
                                {value: 'dynamic', label: 'Dynamic (Theo từng cue)'},
                                {value: 'static', label: 'Static (Che cố định)'},
                            ],
                            value: z.mode,
                            onChange: val => { z.mode = val; persistZones(); },
                        }).wrap
                        : el('select', {className: 'v4-select v4-input-compact'});
                    const typeNode = labMod
                        ? labMod.createSakugaSelect({
                            options: ['gaussian', 'boxblur', 'delogo', 'solid_bar'].map(m => ({value: m, label: m})),
                            value: z.mask_type,
                            onChange: val => { z.mask_type = val; persistZones(); },
                        }).wrap
                        : el('select', {className: 'v4-select v4-input-compact'});
                    const sigmaSlider = labMod
                        ? labMod.createSakugaSlider({
                            label: 'Blur Sigma', min: 1, max: 40, step: 1, value: Number(z.blur_sigma ?? 14), unit: ' px',
                            onInput: val => { z.blur_sigma = u.clamp(val, 0.1, 100); persistZones(); },
                        }).wrap
                        : el('input', {type: 'number', value: z.blur_sigma});
                    const hystSlider = labMod
                        ? labMod.createSakugaSlider({
                            label: 'Hysteresis', min: 0, max: 1500, step: 50, value: Number(z.hysteresis_ms ?? 250), unit: ' ms',
                            onInput: val => { z.hysteresis_ms = Math.round(u.clamp(val, 0, 10000)); persistZones(); },
                        }).wrap
                        : el('input', {type: 'number', value: z.hysteresis_ms});
                    const padStepper = el('sakuga-stepper', {
                        attrs: {min: '0', max: '40', value: String(Math.round(Number(z.padding_px ?? 10)))},
                        on: {change: () => { z.padding_px = Number(padStepper.value); persistZones(); }},
                    });
                    fields.push(el('div', {className: 'v4-grid-2'}, [
                        el('div', {className: 'v4-field'}, [el('span', {text: 'Chế độ Blur'}), modeNode]),
                        el('div', {className: 'v4-field'}, [el('span', {text: 'Thuật toán Mask'}), typeNode]),
                        sigmaSlider,
                        hystSlider,
                    ]));
                    fields.push(el('div', {className: 'sk-inline-wrap'}, [
                        el('span', {className: 'v4-muted', text: 'Đệm vùng che (px):'}),
                        padStepper,
                    ]));
                }
                wrap.appendChild(el('div', {className: 'v4-info-card'}, fields));
            } else {
                wrap.appendChild(el('p', {className: 'v4-empty-hint', text: 'Nhấp vào một hộp OCR (đỏ) hoặc Blur (xanh/tím) trên khung video để chỉnh thông số chi tiết.'}));
            }

            // Mask Filtergraph Preview + Impact Copy Pill
            const fgCopy = state.maskFiltergraph
                ? el('sakuga-copy', {
                    attrs: {value: state.maskFiltergraph.slice(0, 120)},
                    on: {copy: () => notify('Đã sao chép chuỗi FFmpeg Mask Filtergraph!', 'ok')},
                })
                : null;
            const previewMaskBtn = labMod
                ? labMod.createSakugaButton({
                    text: 'Xem trước Filtergraph',
                    variant: 'secondary',
                    onClick: async btn => {
                        try {
                            setAgentState('tool');
                            const res = await api.previewMask(proj.project_id);
                            state.maskFiltergraph = `${res.active_zone_count} vùng (${res.dynamic_zone_count} dynamic):\n${res.filtergraph}`;
                            if (typeof btn.done === 'function') btn.done(1.2);
                            setAgentState('done');
                            renderZoneInspector();
                        } catch (err) {
                            setAgentState('idle');
                            notify(err?.message || 'Không tạo được mask preview.', 'error');
                        }
                    },
                })
                : el('button', {type: 'button', className: 'v4-btn-secondary v4-btn-xs', text: 'Xem trước Filtergraph'});
            wrap.appendChild(el('div', {className: 'v4-info-card'}, [
                el('div', {className: 'v4-row-between'}, [
                    el('strong', {text: 'Kiểm tra Mask Filtergraph'}),
                    previewMaskBtn,
                ]),
                fgCopy,
                state.maskFiltergraph ? el('pre', {className: 'v4-code-preview', text: state.maskFiltergraph}) : null,
            ]));

            zonePanelHost.appendChild(wrap);
        }

        async function persistZones() {
            if (!state.activeProject) return;
            zoneOverlay.setData({ocrZones: state.activeProject.ocr_zones, blurZones: state.activeProject.blur_zones});
            timeline.setProject(state.activeProject);
            try {
                await api.putZones(state.activeProject.project_id, {
                    ocr_zones: state.activeProject.ocr_zones,
                    blur_zones: state.activeProject.blur_zones,
                });
            } catch (err) {
                notify(err?.message || 'Cập nhật vùng thất bại.', 'error');
            }
        }

        function syncAllPanels() {
            const proj = state.activeProject;
            projectTitleEl.textContent = proj ? (proj.project_name || proj.project_id) : 'Chưa có project';
            const series = getCurrentSeriesProfile();
            timeline.setProject(proj);
            voicePanel.setProject(proj, series);
            qcPanel.setProject(proj);
            seriesManager.setState({profiles: state.seriesProfiles, stylePresets: state.stylePresets, project: proj});
            batchQueue.setState({projects: state.projects, seriesProfiles: state.seriesProfiles, activeProjectId: proj?.project_id || ''});
            if (motionLab) {
                motionLab.setState({
                    presets: state.stylePresets,
                    seriesProfiles: state.seriesProfiles,
                    maxTtsSpeed: proj?.audio_config?.max_tts_speed ?? 1.35,
                });
            }
            const activeCue = proj ? (findCueAtMs(proj.cues, state.playheadMs) || proj.cues[0] || null) : null;
            zoneOverlay.setData({
                ocrZones: proj?.ocr_zones || [],
                blurZones: proj?.blur_zones || [],
                stylePreset: proj?.subtitle_style_preset || null,
                activeCue,
            });
            renderInspectorTabs();
            if (state.activeInspectorTab === 'zones') renderZoneInspector();
        }

        function seekTo(ms, {fromTimeline = false, fromVideo = false} = {}) {
            const dur = timeline.getDurationMs();
            const safe = Math.max(0, Math.min(dur, Math.round(Number(ms) || 0)));
            state.playheadMs = safe;
            transportTimeEl.textContent = u.msToTimecode(safe);
            if (!fromTimeline) timeline.seekTo(safe, false);
            if (!fromVideo && videoEl && !videoEl.hidden && Number.isFinite(videoEl.duration)) {
                try { videoEl.currentTime = safe / 1000; } catch (_) { /* ignore */ }
            }
            if (state.activeProject) {
                zoneOverlay.setActiveCue(findCueAtMs(state.activeProject.cues, safe));
            }
        }

        function togglePlay() {
            state.isPlaying = !state.isPlaying;
            playPauseBtn.textContent = state.isPlaying ? '⏸ Tạm dừng' : '▶ Phát';
            if (videoEl && !videoEl.hidden) {
                if (state.isPlaying) videoEl.play?.().catch(() => {});
                else videoEl.pause?.();
                return;
            }
            if (state.isPlaying) {
                lastPlayTs = performance.now();
                const step = ts => {
                    if (!state.isPlaying) return;
                    const dt = Math.min(100, ts - lastPlayTs);
                    lastPlayTs = ts;
                    const next = state.playheadMs + dt;
                    if (next >= timeline.getDurationMs()) {
                        state.isPlaying = false;
                        playPauseBtn.textContent = '▶ Phát';
                        seekTo(0);
                        return;
                    }
                    seekTo(next);
                    playbackRaf = requestAnimationFrame(step);
                };
                playbackRaf = requestAnimationFrame(step);
            } else if (playbackRaf) {
                cancelAnimationFrame(playbackRaf);
                playbackRaf = null;
            }
        }

        async function pickPreviewVideo() {
            const picked = await u.pickLocalFile({accept: 'video/*,.mp4,.mkv,.mov', readAsText: false});
            if (!picked || !picked.file || typeof URL === 'undefined') return;
            if (localVideoUrl) URL.revokeObjectURL(localVideoUrl);
            localVideoUrl = URL.createObjectURL(picked.file);
            videoEl.src = localVideoUrl;
            videoEl.hidden = false;
            stageBg.hidden = true;
            notify(`Đã nạp video xem trước: ${picked.name}`, 'ok');
        }

        const onVideoTimeUpdate = () => {
            if (videoEl && !videoEl.hidden) {
                seekTo(Math.round((videoEl.currentTime || 0) * 1000), {fromVideo: true});
            }
        };
        if (videoEl && typeof videoEl.addEventListener === 'function') {
            videoEl.addEventListener('timeupdate', onVideoTimeUpdate);
        }

        async function refreshProjectListSummary() {
            try {
                const res = await api.listProjects();
                state.projects = Array.isArray(res?.projects) ? res.projects : [];
                batchQueue.setState({projects: state.projects, activeProjectId: state.activeProject?.project_id || ''});
            } catch (_) { /* ignore */ }
        }

        async function loadProject(projectId) {
            if (!projectId) return null;
            try {
                const res = await api.getProject(projectId);
                if (res && res.project) {
                    state.activeProject = res.project;
                    state.selectedZone = null;
                    state.selectedZoneKind = null;
                    state.maskFiltergraph = '';
                    syncAllPanels();
                    seekTo(0);
                    return state.activeProject;
                }
            } catch (err) {
                notify(err?.message || `Không tải được project ${projectId}.`, 'error');
            }
            return null;
        }

        async function createNewTab() {
            const c = getContracts();
            const epNum = state.projects.length + 1;
            const pid = u.generateId('proj');
            const prof = getCurrentSeriesProfile();
            const project = c.createDefaultProjectV4(pid, {
                project_name: prof ? `${prof.series_name} - Tập ${epNum}` : `Project Mới ${epNum}`,
                series_profile_id: prof?.profile_id || null,
                episode_number: epNum,
                video_meta: c.createDefaultVideoMeta({width: 1920, height: 1080, fps: 30, duration_ms: 30000, audio_sample_rate: 48000}),
                ocr_zones: prof ? u.deepClone(prof.ocr_zones) : [c.createDefaultOcrZone()],
                blur_zones: prof ? u.deepClone(prof.blur_zones) : [c.createDefaultBlurZone({mode: 'dynamic'})],
                subtitle_style_preset: prof ? u.deepClone(prof.subtitle_style_preset) : u.deepClone(state.stylePresets[0].style),
                voice_cast: prof ? u.deepClone(prof.voice_cast) : {},
                audio_config: prof ? u.deepClone(prof.audio_config) : c.createDefaultAudioConfig(),
                cues: [
                    c.createDefaultCueV4({
                        id: 'cue_0001', index: 1, start_ms: 1000, end_ms: 4200,
                        raw_text: '新的一集开始了！', translated_text: `Tập ${epNum} chính thức bắt đầu!`,
                        formatted_lines: [`Tập ${epNum} chính thức bắt đầu!`],
                        speaker_id: 'SPK_01', character_name: 'Nhân vật chính',
                        tts: c.createDefaultCueTtsState({duration_ms: 2500, speed_ratio: 1.0, status: 'ready'}),
                    }),
                ],
            });
            try {
                const res = await api.createProject({project});
                await refreshProjectListSummary();
                await loadProject(res.project?.project_id || pid);
                notify(`Đã tạo tab mới "${project.project_name}".`, 'ok');
            } catch (err) {
                notify(err?.message || 'Không tạo được tab mới.', 'error');
            }
        }

        async function closeTab(pid) {
            if (state.projects.length <= 1) {
                notify('Cần giữ lại ít nhất 1 tab đang mở.', 'warn');
                return;
            }
            try {
                await api.deleteProject(pid);
                await refreshProjectListSummary();
                if (state.activeProject?.project_id === pid && state.projects.length) {
                    await loadProject(state.projects[0].project_id);
                }
            } catch (err) {
                notify(err?.message || 'Không đóng được tab.', 'error');
            }
        }

        async function saveActiveProject() {
            if (!state.activeProject) return;
            const c = getContracts();
            if (c && typeof c.validateProjectV4 === 'function') {
                const check = c.validateProjectV4(state.activeProject);
                if (!check.ok) {
                    notify(`Lỗi dữ liệu Project: ${check.errors[0].field} (${check.errors[0].message})`, 'error');
                    return;
                }
            }
            try {
                const res = await api.saveProject(state.activeProject.project_id, state.activeProject);
                if (res?.project) state.activeProject = res.project;
                await refreshProjectListSummary();
                notify('Đã lưu project.vss.json thành công.', 'ok');
            } catch (err) {
                notify(err?.message || 'Lưu project thất bại.', 'error');
            }
        }

        async function renderActiveProject() {
            if (!state.activeProject) return;
            const prof = getCurrentSeriesProfile();
            const tpl = prof?.output_name_template || '{series}_Tap{ep}_{title}.mp4';
            const fn = u.formatOutputFilename(tpl, {
                series: prof?.series_name || 'VietSub',
                ep: state.activeProject.episode_number ?? 1,
                title: state.activeProject.project_name || state.activeProject.project_id,
                preset: state.activeProject.subtitle_style_preset?.preset_id || 'default',
            });
            try {
                await api.startRender(state.activeProject.project_id, `C:/Exports/${fn.filename}`);
                await loadProject(state.activeProject.project_id);
                await refreshProjectListSummary();
                notify(`Đã gửi lệnh Render: ${fn.filename}`, 'ok');
            } catch (err) {
                notify(err?.message || 'Render thất bại.', 'error');
            }
        }

        async function bootstrap() {
            renderZoneToolbar();
            renderInspectorTabs();
            try {
                const [projRes, seriesRes, styleRes] = await Promise.all([
                    api.listProjects(),
                    api.listSeriesProfiles(),
                    api.listStylePresets(),
                ]);
                state.projects = projRes?.projects || [];
                state.seriesProfiles = seriesRes?.series_profiles || [];
                const mergedPresets = new Map();
                for (const p of u.getBuiltinStylePresets()) mergedPresets.set(p.preset_id, p);
                for (const p of styleRes?.style_presets || []) mergedPresets.set(p.preset_id, p);
                state.stylePresets = [...mergedPresets.values()];

                seriesManager.setState({profiles: state.seriesProfiles, stylePresets: state.stylePresets});
                batchQueue.setState({projects: state.projects, seriesProfiles: state.seriesProfiles});

                const targetId = options.initialProjectId || state.projects[0]?.project_id;
                if (targetId) {
                    await loadProject(targetId);
                } else {
                    syncAllPanels();
                }

                api.connectEvents({projectId: ''});
                updateConnectionBadge();
            } catch (err) {
                notify(err?.message || 'Không thể khởi tạo VietSub v4 UI.', 'error');
            }
        }

        bootstrap();

        return {
            api,
            bus,
            getState: () => u.deepClone({
                activeProjectId: state.activeProject?.project_id || null,
                projectCount: state.projects.length,
                seriesCount: state.seriesProfiles.length,
                playheadMs: state.playheadMs,
                mode: api.mode,
                connectionState: state.connectionState,
            }),
            loadProject,
            seekTo: ms => seekTo(ms),
            openSeriesDrawer: tab => seriesManager.openDrawer(tab),
            openBatchDrawer: () => batchQueue.openDrawer(),
            openMotionLab: () => setInspectorTab('lab'),
            executeCommand,
            setAgentState,
            refresh: () => bootstrap(),
            setApiConfig: ({baseUrl, token, forceOffline}) => {
                api.disconnectEvents();
                if (baseUrl !== undefined) api.setBaseUrl(baseUrl);
                if (token !== undefined) api.setToken(token);
                if (forceOffline !== undefined) api.setForceOffline(forceOffline);
                return bootstrap();
            },
            destroy() {
                state.isPlaying = false;
                if (playbackRaf) cancelAnimationFrame(playbackRaf);
                if (toastTimer) clearTimeout(toastTimer);
                if (agentIdleTimer) clearTimeout(agentIdleTimer);
                if (localVideoUrl && typeof URL !== 'undefined') URL.revokeObjectURL(localVideoUrl);
                if (videoEl && typeof videoEl.removeEventListener === 'function') {
                    videoEl.removeEventListener('timeupdate', onVideoTimeUpdate);
                }
                api.disconnectEvents();
                timeline.destroy();
                voicePanel.destroy();
                zoneOverlay.destroy();
                seriesManager.destroy();
                batchQueue.destroy();
                qcPanel.destroy();
                if (motionLab) motionLab.destroy();
                bus.clear();
                shellRoot.remove();
            },
        };
    }

    const publicApi = Object.freeze({
        version: '4.1.0',
        mount,
        modules,
    });

    root.VietSubV4UI = publicApi;
    if (typeof globalThis !== 'undefined') globalThis.VietSubV4UI = publicApi;
})();
