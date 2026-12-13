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

        const bus = u.createEventBus();
        const state = {
            projects: [],
            seriesProfiles: [],
            stylePresets: u.getBuiltinStylePresets(),
            activeProject: null,
            selectedZone: null,
            selectedZoneKind: null,
            activeInspectorTab: 'voice', // 'voice' | 'qc' | 'zones'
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

        const notify = (message, tone = 'info') => {
            if (!toastEl) return;
            toastEl.textContent = String(message || '');
            toastEl.dataset.tone = tone;
            toastEl.classList.add('is-visible');
            if (toastTimer) clearTimeout(toastTimer);
            toastTimer = setTimeout(() => toastEl.classList.remove('is-visible'), 3600);
            if (typeof options.onEvent === 'function') options.onEvent('toast', {message, tone});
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

        const saveBtn = el('button', {
            type: 'button', className: 'v4-btn-secondary v4-btn-sm', text: 'Lưu Project',
            on: {click: () => saveActiveProject()},
        });
        const renderBtn = el('button', {
            type: 'button', className: 'v4-btn-primary v4-btn-sm', text: 'Render tập này',
            on: {click: () => renderActiveProject()},
        });

        headerBar.appendChild(el('div', {className: 'v4-header-left'}, [
            el('span', {className: 'v4-brand-chip', text: 'v4.0 STUDIO'}),
            projectTitleEl,
            connPill,
        ]));
        headerBar.appendChild(el('div', {className: 'v4-header-right'}, [
            seriesHeaderMount,
            saveBtn,
            renderBtn,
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

        // Inspector Tabs
        const inspectorTabsBar = el('div', {className: 'v4-inspector-tabs', role: 'tablist'});
        const inspectorPanels = el('div', {className: 'v4-inspector-body'});
        const voicePanelHost = el('div', {className: 'v4-inspector-pane'});
        const qcPanelHost = el('div', {className: 'v4-inspector-pane', hidden: true});
        const zonePanelHost = el('div', {className: 'v4-inspector-pane', hidden: true});
        inspectorPanels.appendChild(voicePanelHost);
        inspectorPanels.appendChild(qcPanelHost);
        inspectorPanels.appendChild(zonePanelHost);
        inspectorColumn.appendChild(inspectorTabsBar);
        inspectorColumn.appendChild(inspectorPanels);

        mainGrid.appendChild(stageColumn);
        mainGrid.appendChild(inspectorColumn);

        const toastEl = el('div', {className: 'v4-toast', role: 'status', attrs: {'aria-live': 'polite'}});
        shellRoot.appendChild(tabsMount);
        shellRoot.appendChild(headerBar);
        shellRoot.appendChild(mainGrid);
        shellRoot.appendChild(toastEl);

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
            onNotify: notify,
        });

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
            batchQueue.handleSseEvent(evt);
            bus.emit('sse:event', evt);
            if (typeof options.onEvent === 'function') options.onEvent('sse', evt);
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

            const safeModes = [
                {id: 'off', label: 'Safe Zone: Tắt'},
                {id: '16:9', label: 'Safe 16:9'},
                {id: '9:16', label: 'Safe 9:16'},
            ];
            const right = el('div', {className: 'v4-toolbar-group'}, safeModes.map(sm => el('button', {
                type: 'button',
                className: `v4-chip-btn${state.safeZoneMode === sm.id ? ' is-active' : ''}`,
                text: sm.label,
                on: {click: () => {
                    state.safeZoneMode = sm.id;
                    state.aspect = sm.id === '9:16' ? '9:16' : '16:9';
                    stageViewport.dataset.aspect = state.aspect;
                    zoneOverlay.setSafeZoneMode(sm.id);
                    renderZoneToolbar();
                }},
            })));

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
            ];
            for (const tab of tabs) {
                inspectorTabsBar.appendChild(el('button', {
                    type: 'button',
                    className: `v4-inspector-tab${state.activeInspectorTab === tab.id ? ' is-active' : ''}`,
                    role: 'tab',
                    text: tab.label,
                    attrs: {'aria-selected': String(state.activeInspectorTab === tab.id)},
                    on: {click: () => {
                        state.activeInspectorTab = tab.id;
                        voicePanelHost.hidden = tab.id !== 'voice';
                        qcPanelHost.hidden = tab.id !== 'qc';
                        zonePanelHost.hidden = tab.id !== 'zones';
                        renderInspectorTabs();
                        if (tab.id === 'zones') renderZoneInspector();
                    }},
                }));
            }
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

            // Selected Zone details
            const z = state.selectedZone;
            const kind = state.selectedZoneKind;
            if (z && kind) {
                const labelInp = el('input', {
                    type: 'text', className: 'v4-input v4-input-compact', value: z.label || '',
                    on: {change: () => { z.label = labelInp.value.trim(); persistZones(); }},
                });
                const enabledChk = el('input', {
                    type: 'checkbox', checked: Boolean(z.enabled),
                    on: {change: () => { z.enabled = enabledChk.checked; persistZones(); }},
                });

                const fields = [
                    el('div', {className: 'v4-row-between'}, [
                        el('strong', {text: kind === 'ocr' ? `Vùng OCR (${z.id})` : `Vùng Blur (${z.id})`}),
                        el('label', {className: 'v4-inline-check'}, [enabledChk, 'Bật vùng']),
                    ]),
                    el('label', {className: 'v4-field'}, [el('span', {text: 'Nhãn hiển thị'}), labelInp]),
                    el('div', {className: 'v4-mono-preview', text: `X: ${(z.x * 100).toFixed(1)}% · Y: ${(z.y * 100).toFixed(1)}% · W: ${(z.w * 100).toFixed(1)}% · H: ${(z.h * 100).toFixed(1)}%`}),
                ];

                if (kind === 'ocr') {
                    const langSel = el('select', {
                        className: 'v4-select v4-input-compact',
                        on: {change: () => { z.lang = langSel.value; persistZones(); }},
                    }, ['ch', 'en', 'ja', 'ko', 'vi'].map(l => el('option', {value: l, text: l.toUpperCase(), selected: z.lang === l})));
                    fields.push(el('label', {className: 'v4-field'}, [el('span', {text: 'Ngôn ngữ OCR'}), langSel]));
                } else {
                    const modeSel = el('select', {
                        className: 'v4-select v4-input-compact',
                        on: {change: () => { z.mode = modeSel.value; persistZones(); }},
                    }, [
                        el('option', {value: 'dynamic', text: 'Dynamic (Theo từng cue)', selected: z.mode === 'dynamic'}),
                        el('option', {value: 'static', text: 'Static (Che cố định)', selected: z.mode === 'static'}),
                    ]);
                    const typeSel = el('select', {
                        className: 'v4-select v4-input-compact',
                        on: {change: () => { z.mask_type = typeSel.value; persistZones(); }},
                    }, ['gaussian', 'boxblur', 'delogo', 'solid_bar'].map(m => el('option', {value: m, text: m, selected: z.mask_type === m})));
                    const sigmaInp = el('input', {
                        type: 'number', className: 'v4-input v4-input-compact v4-mono', min: 1, max: 60, step: 1, value: z.blur_sigma,
                        on: {change: () => { z.blur_sigma = u.clamp(sigmaInp.value, 0.1, 100); persistZones(); }},
                    });
                    const hystInp = el('input', {
                        type: 'number', className: 'v4-input v4-input-compact v4-mono', min: 0, max: 3000, step: 50, value: z.hysteresis_ms,
                        on: {change: () => { z.hysteresis_ms = Math.round(u.clamp(hystInp.value, 0, 10000)); persistZones(); }},
                    });
                    fields.push(el('div', {className: 'v4-grid-2'}, [
                        el('label', {className: 'v4-field'}, [el('span', {text: 'Chế độ Blur'}), modeSel]),
                        el('label', {className: 'v4-field'}, [el('span', {text: 'Thuật toán Mask'}), typeSel]),
                        el('label', {className: 'v4-field'}, [el('span', {text: 'Blur Sigma'}), sigmaInp]),
                        el('label', {className: 'v4-field'}, [el('span', {text: 'Hysteresis (ms)'}), hystInp]),
                    ]));
                }
                wrap.appendChild(el('div', {className: 'v4-info-card'}, fields));
            } else {
                wrap.appendChild(el('p', {className: 'v4-empty-hint', text: 'Nhấp vào một hộp OCR (đỏ) hoặc Blur (xanh/tím) trên khung video để chỉnh thông số chi tiết.'}));
            }

            // Mask Filtergraph Preview
            wrap.appendChild(el('div', {className: 'v4-info-card'}, [
                el('div', {className: 'v4-row-between'}, [
                    el('strong', {text: 'Kiểm tra Mask Filtergraph'}),
                    el('button', {
                        type: 'button', className: 'v4-btn-secondary v4-btn-xs', text: 'Xem trước Filtergraph',
                        on: async () => {
                            try {
                                const res = await api.previewMask(proj.project_id);
                                state.maskFiltergraph = `${res.active_zone_count} vùng (${res.dynamic_zone_count} dynamic):\n${res.filtergraph}`;
                                renderZoneInspector();
                            } catch (err) {
                                notify(err?.message || 'Không tạo được mask preview.', 'error');
                            }
                        },
                    }),
                ]),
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
                bus.clear();
                shellRoot.remove();
            },
        };
    }

    const publicApi = Object.freeze({
        version: '4.0.1',
        mount,
        modules,
    });

    root.VietSubV4UI = publicApi;
    if (typeof globalThis !== 'undefined') globalThis.VietSubV4UI = publicApi;
})();
