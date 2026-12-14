/* VietSub Studio v4.0 — Project Tabs Status Bar & Batch Render Queue Drawer.
 * Features:
 *  - Per-tab status pill: "Chờ" / "Đang chạy XX%" / "QC Đạt" / "QC Cảnh báo"
 *  - Batch Render Drawer: checkbox selection, HTML5 Drag & Drop priority reorder
 *  - Filename template input with variable pills ({series}, {ep}, {title}, {date}, {preset})
 *    + live Windows-safe filename preview per tab
 *  - Real-time SSE `/api/v4/events` 5-stage pipeline progress:
 *    Tách vocal -> TTS & Mix -> Mask Blur -> Render GPU -> QC
 *  - Pause / Resume / Cancel / Open Output Folder controls
 */
(() => {
    'use strict';

    const root = typeof window !== 'undefined' ? window : globalThis;
    const modules = root.VietSubV4UIModules || (root.VietSubV4UIModules = {});

    const PIPELINE_STAGES = Object.freeze([
        {id: 'vocal', label: 'Tách vocal'},
        {id: 'tts_mix', label: 'TTS & Mix'},
        {id: 'mask', label: 'Mask Blur'},
        {id: 'render', label: 'Render GPU'},
        {id: 'qc', label: 'QC'},
    ]);

    function getUtils() { return modules.utils; }

    /** Map any SSE V4Event into one of the 5 visual pipeline stages. */
    function mapSseEventToStage(event) {
        if (!event || typeof event !== 'object') return null;
        const type = String(event.event_type || '');
        const stage = String(event.stage || '').toLowerCase();
        if (!type || type === 'v4.connected' || type === 'v4.heartbeat'
            || type.startsWith('v4.project.') || type.startsWith('v4.series.') || type.startsWith('v4.style.')) {
            return null;
        }
        const pct = Math.max(0, Math.min(100, Number(event.progress_pct ?? 0)));

        let stageId = 'render';
        if (stage === 'isolate' || stage === 'vocal') stageId = 'vocal';
        else if (stage === 'diarize' || stage === 'tts' || stage === 'mix' || type.startsWith('v4.audio.')) stageId = 'tts_mix';
        else if (stage === 'ocr' || stage === 'format' || stage === 'mask' || type.startsWith('v4.visual.')) stageId = 'mask';
        else if (stage === 'qc' || stage === 'autofix' || type === 'v4.qc.completed') stageId = 'qc';
        else if (stage === 'render' || type.startsWith('v4.render.')) stageId = 'render';

        const stageIndex = PIPELINE_STAGES.findIndex(s => s.id === stageId);
        return {
            stageId,
            stageIndex: stageIndex >= 0 ? stageIndex : 3,
            stageLabel: PIPELINE_STAGES[stageIndex >= 0 ? stageIndex : 3].label,
            progressPct: pct,
            completed: type === 'v4.render.completed',
            failed: type === 'v4.error',
            message: String(event.message || ''),
        };
    }

    /** Compute status badge model for a Project Tab (`Chờ` / `Đang chạy %` / `QC Đạt` / `QC Cảnh báo`). */
    function resolveTabStatusBadge(projectSummary, liveState = null) {
        const status = liveState?.status || projectSummary?.render_status || projectSummary?.render_state?.status || 'idle';
        const pct = Math.round(Number(liveState?.progressPct ?? projectSummary?.render_state?.progress_pct ?? 0));
        const qcPassed = liveState?.qcPassed !== undefined
            ? liveState.qcPassed
            : (projectSummary?.qc_passed ?? projectSummary?.qc_report?.passed ?? true);
        const qcScore = Number(liveState?.qcScore ?? projectSummary?.qc_score ?? projectSummary?.qc_report?.score ?? 100);

        if (status === 'running') {
            return {kind: 'running', text: `Đang chạy ${pct}%`, pct};
        }
        if (status === 'error') {
            return {kind: 'error', text: 'Lỗi render', pct};
        }
        if (status === 'cancelled') {
            return {kind: 'warn', text: 'Đã hủy', pct};
        }
        if (status === 'success') {
            if (qcPassed && qcScore >= 85) {
                return {kind: 'ok', text: 'QC Đạt', pct: 100};
            }
            return {kind: 'warn', text: 'QC Cảnh báo', pct: 100};
        }
        if (!qcPassed || qcScore < 85) {
            return {kind: 'warn', text: 'QC Cảnh báo', pct: 0};
        }
        return {kind: 'queued', text: 'Chờ', pct: 0};
    }

    /** Immutably reorder an array when dragging item from `fromIdx` to `toIdx`. */
    function reorderQueueItems(items, fromIdx, toIdx) {
        const arr = [...(Array.isArray(items) ? items : [])];
        if (fromIdx < 0 || toIdx < 0 || fromIdx >= arr.length || toIdx >= arr.length || fromIdx === toIdx) {
            return arr;
        }
        const [moved] = arr.splice(fromIdx, 1);
        arr.splice(toIdx, 0, moved);
        return arr;
    }

    /** Compute live preview filename for a project tab given template + series lookup. */
    function computeTabFilenamePreview(template, projectItem, seriesMap = new Map(), dateStr = null) {
        const u = getUtils();
        const prof = projectItem?.series_profile_id ? seriesMap.get(projectItem.series_profile_id) : null;
        const seriesName = prof?.series_name || 'VietSub';
        const epNum = projectItem?.episode_number ?? 1;
        const title = projectItem?.project_name || projectItem?.project_id || 'Episode';
        const presetName = prof?.subtitle_style_preset?.preset_id || projectItem?.subtitle_style_preset?.preset_id || 'default';
        return u.formatOutputFilename(template, {
            series: seriesName,
            ep: String(epNum).padStart(2, '0'),
            title,
            date: dateStr || new Date().toISOString().slice(0, 10),
            preset: presetName,
        });
    }

    class BatchRenderQueue {
        constructor({tabsContainer = null, drawerHost = null, api = null, onSelectTab = null, onCreateTab = null, onCloseTab = null, onProjectFinished = null, onNotify = null} = {}) {
            this.tabsContainer = tabsContainer;
            this.drawerHost = drawerHost || (typeof document !== 'undefined' ? document.body : null);
            this.api = api;
            this.onSelectTab = onSelectTab;
            this.onCreateTab = onCreateTab;
            this.onCloseTab = onCloseTab;
            this.onProjectFinished = onProjectFinished;
            this.onNotify = onNotify;

            this.projects = []; // ProjectSummaryV4[]
            this.seriesMap = new Map();
            this.activeProjectId = '';
            this.template = '{series}_Tap{ep}_{title}.mp4';
            this.outputDir = 'C:/Exports/VietSub_v4';
            this.isOpen = false;

            // Batch queue state
            this.queueOrder = []; // project_id[]
            this.selectedIds = new Set();
            this.liveStates = new Map(); // project_id -> { status, progressPct, stageIndex, stageLabel, message, outputPath, qcPassed, qcScore }
            this.isBatchRunning = false;
            this.isPaused = false;
            this._cancelRequested = false;
            this._dragSourceId = null;

            this._buildTabsBar();
            this._buildDrawer();
        }

        _buildTabsBar() {
            const {el} = getUtils();
            this.tabsStripEl = el('div', {className: 'v4-tabs-strip', role: 'tablist', attrs: {'aria-label': 'Các tab dự án v4'}});
            this.batchTriggerBtn = el('button', {
                type: 'button', className: 'v4-btn-primary v4-btn-sm v4-batch-open-btn', text: '⚡ Render tất cả Tab',
                on: {click: () => this.openDrawer()},
            });
            this.newTabBtn = el('button', {
                type: 'button', className: 'v4-btn-ghost v4-btn-sm', text: '+ Tab mới',
                title: 'Tạo thêm Project Tab mới',
                on: {click: () => this.onCreateTab?.()},
            });
            this.tabsBarEl = el('div', {className: 'v4-tabs-bar'}, [
                this.tabsStripEl,
                el('div', {className: 'v4-tabs-bar-actions'}, [this.newTabBtn, this.batchTriggerBtn]),
            ]);

            if (this.tabsContainer) {
                getUtils().clearNode(this.tabsContainer);
                this.tabsContainer.appendChild(this.tabsBarEl);
            }
        }

        _buildDrawer() {
            const {el} = getUtils();
            this.backdropEl = el('div', {className: 'v4-drawer-backdrop', hidden: true, on: {click: () => this.closeDrawer()}});
            this.drawerEl = el('aside', {
                className: 'v4-drawer v4-batch-drawer', hidden: true, role: 'dialog',
                attrs: {'aria-modal': 'true', 'aria-label': 'Hàng đợi Batch Render toàn bộ Tab'},
            });
            this.drawerHeadEl = el('div', {className: 'v4-drawer-head'});
            this.drawerBodyEl = el('div', {className: 'v4-drawer-body'});
            this.drawerFootEl = el('div', {className: 'v4-drawer-foot'});

            this.drawerEl.appendChild(this.drawerHeadEl);
            this.drawerEl.appendChild(this.drawerBodyEl);
            this.drawerEl.appendChild(this.drawerFootEl);

            if (this.drawerHost) {
                this.drawerHost.appendChild(this.backdropEl);
                this.drawerHost.appendChild(this.drawerEl);
            }
        }

        setState({projects, seriesProfiles, activeProjectId} = {}) {
            if (Array.isArray(seriesProfiles)) {
                this.seriesMap = new Map(seriesProfiles.map(s => [s.profile_id, s]));
            }
            if (Array.isArray(projects)) {
                this.projects = projects.map(p => ({...p}));
                const validIds = new Set(this.projects.map(p => p.project_id));
                this.queueOrder = this.queueOrder.filter(id => validIds.has(id));
                for (const p of this.projects) {
                    if (!this.queueOrder.includes(p.project_id)) {
                        this.queueOrder.push(p.project_id);
                        this.selectedIds.add(p.project_id);
                    }
                }
            }
            if (activeProjectId !== undefined) {
                this.activeProjectId = activeProjectId;
            }
            this.renderTabs();
            if (this.isOpen) this.renderDrawer();
        }

        /** Handle incoming SSE V4Event to update live stage progress & tab badges. */
        handleSseEvent(event) {
            if (!event || !event.project_id) return;
            const mapped = mapSseEventToStage(event);
            if (!mapped) return;
            const prev = this.liveStates.get(event.project_id) || {
                status: 'running', progressPct: 0, stageIndex: 0, stageLabel: 'Tách vocal', message: '', outputPath: '',
            };
            const next = {
                ...prev,
                status: mapped.failed ? 'error' : mapped.completed ? 'success' : 'running',
                progressPct: mapped.completed ? 100 : Math.max(prev.progressPct, mapped.progressPct),
                stageIndex: Math.max(prev.stageIndex, mapped.stageIndex),
                stageLabel: mapped.stageLabel,
                message: mapped.message || prev.message,
                outputPath: event.payload?.output_path || prev.outputPath,
            };
            if (event.event_type === 'v4.qc.completed' && event.payload) {
                if (typeof event.payload.passed === 'boolean') next.qcPassed = event.payload.passed;
                if (typeof event.payload.score === 'number') next.qcScore = event.payload.score;
            }
            this.liveStates.set(event.project_id, next);
            this.renderTabs();
            if (this.isOpen) this.renderDrawer();
        }

        openDrawer() {
            this.isOpen = true;
            this.backdropEl.hidden = false;
            this.drawerEl.hidden = false;
            this.renderDrawer();
        }

        closeDrawer() {
            this.isOpen = false;
            this.backdropEl.hidden = true;
            this.drawerEl.hidden = true;
        }

        renderTabs() {
            const u = getUtils();
            const {el} = u;
            u.clearNode(this.tabsStripEl);

            if (!this.projects.length) {
                this.tabsStripEl.appendChild(el('span', {className: 'v4-tabs-empty', text: 'Chưa có Project Tab — bấm "+ Tab mới"'}));
                return;
            }

            for (const proj of this.projects) {
                const isActive = proj.project_id === this.activeProjectId;
                const badge = resolveTabStatusBadge(proj, this.liveStates.get(proj.project_id));

                const tabBtn = el('button', {
                    type: 'button',
                    className: 'v4-project-tab-select',
                    role: 'tab',
                    attrs: {'aria-selected': String(isActive)},
                    on: {click: () => this.onSelectTab?.(proj.project_id)},
                }, [
                    el('span', {className: 'v4-project-tab-name', text: proj.project_name || proj.project_id}),
                    el('span', {className: `v4-tab-pill v4-pill-${badge.kind}`, text: badge.text}),
                ]);

                const closeBtn = el('button', {
                    type: 'button',
                    className: 'v4-project-tab-close',
                    text: '×',
                    attrs: {'aria-label': `Đóng tab ${proj.project_name || proj.project_id}`},
                    on: {click: e => { e.stopPropagation(); this.onCloseTab?.(proj.project_id); }},
                });

                this.tabsStripEl.appendChild(el('div', {
                    className: `v4-project-tab${isActive ? ' is-active' : ''}`,
                    dataset: {projectId: proj.project_id, status: badge.kind},
                }, [tabBtn, closeBtn]));
            }
        }

        renderDrawer() {
            const u = getUtils();
            const {el} = u;
            u.clearNode(this.drawerHeadEl);
            u.clearNode(this.drawerBodyEl);
            u.clearNode(this.drawerFootEl);

            this.drawerHeadEl.appendChild(el('div', {className: 'v4-drawer-title-wrap'}, [
                el('h2', {text: 'Batch Render Queue — Xuất hàng loạt tất cả Tab'}),
                el('span', {className: 'v4-muted', text: 'Chọn tab, kéo thả thứ tự ưu tiên, theo dõi SSE 5 chặng trực tiếp'}),
            ]));
            this.drawerHeadEl.appendChild(el('button', {
                type: 'button', className: 'v4-icon-close', text: '×',
                attrs: {'aria-label': 'Đóng'}, on: {click: () => this.closeDrawer()},
            }));

            // Output folder + Filename template with variable buttons
            const dirInput = el('input', {
                type: 'text', className: 'v4-input v4-mono', value: this.outputDir,
                on: {input: () => { this.outputDir = dirInput.value.trim(); }},
            });
            const pickDirBtn = el('button', {
                type: 'button', className: 'v4-btn-ghost v4-btn-xs', text: 'Chọn thư mục',
                on: {click: async () => {
                    const bridge = root.pywebview?.api;
                    if (bridge && typeof bridge.select_output_directory === 'function') {
                        const chosen = await bridge.select_output_directory(this.outputDir);
                        if (chosen) { this.outputDir = chosen; dirInput.value = chosen; }
                    } else {
                        this.onNotify?.('Đang ở chế độ trình duyệt — nhập trực tiếp đường dẫn thư mục xuất.', 'info');
                    }
                }},
            });

            const tplInput = el('input', {
                type: 'text', className: 'v4-input v4-mono', value: this.template,
                attrs: {'aria-label': 'Mẫu tên file xuất video'},
                on: {input: () => { this.template = tplInput.value; this._refreshFilenamePreviews(); }},
            });

            const tokenButtons = u.TEMPLATE_TOKENS.map(tok => el('button', {
                type: 'button', className: 'v4-token-pill', text: tok,
                title: `Chèn biến ${tok} vào mẫu tên file`,
                on: {click: () => {
                    const pos = tplInput.selectionStart ?? tplInput.value.length;
                    const before = tplInput.value.slice(0, pos);
                    const after = tplInput.value.slice(tplInput.selectionEnd ?? pos);
                    tplInput.value = `${before}${tok}${after}`;
                    this.template = tplInput.value;
                    tplInput.focus();
                    this._refreshFilenamePreviews();
                }},
            }));

            const configBox = el('div', {className: 'v4-batch-config-box'}, [
                el('div', {className: 'v4-field'}, [
                    el('span', {text: 'Thư mục xuất video'}),
                    el('div', {className: 'v4-input-row'}, [dirInput, pickDirBtn]),
                ]),
                el('div', {className: 'v4-field'}, [
                    el('span', {text: 'Mẫu tên file xuất (tự động lọc ký tự cấm Windows \\ / : * ? " < > |)'}),
                    tplInput,
                    el('div', {className: 'v4-token-row'}, [el('span', {className: 'v4-muted', text: 'Chèn nhanh:'}), ...tokenButtons]),
                ]),
            ]);

            // Queue list with Checkbox + Drag & Drop + Live Preview + 5-Stage Progress
            this._previewNodes = new Map();
            const projMap = new Map(this.projects.map(p => [p.project_id, p]));
            const listEl = el('div', {className: 'v4-batch-list'});

            this.queueOrder.forEach((pid, index) => {
                const proj = projMap.get(pid);
                if (!proj) return;
                const live = this.liveStates.get(pid);
                const badge = resolveTabStatusBadge(proj, live);
                const previewRes = computeTabFilenamePreview(this.template, proj, this.seriesMap);

                const previewEl = el('code', {className: 'v4-batch-filename', text: previewRes.filename});
                this._previewNodes.set(pid, {node: previewEl, proj});

                const checkbox = el('input', {
                    type: 'checkbox', checked: this.selectedIds.has(pid),
                    disabled: this.isBatchRunning,
                    on: {change: () => {
                        if (checkbox.checked) this.selectedIds.add(pid); else this.selectedIds.delete(pid);
                        this._updateStartButtonState();
                    }},
                });

                // 5-stage stepper
                const stageRow = el('div', {className: 'v4-stage-stepper'}, PIPELINE_STAGES.map((st, sIdx) => {
                    let cls = 'v4-stage-step';
                    if (live) {
                        if (live.status === 'success' || sIdx < live.stageIndex) cls += ' is-done';
                        else if (sIdx === live.stageIndex && live.status === 'running') cls += ' is-active';
                    }
                    return el('span', {className: cls, text: st.label});
                }));

                const pct = live?.progressPct ?? (proj.render_status === 'success' ? 100 : 0);
                const progressFill = el('i', {style: {width: `${pct}%`}});

                const itemEl = el('article', {
                    className: 'v4-batch-item',
                    dataset: {projectId: pid, status: badge.kind},
                    attrs: {draggable: this.isBatchRunning ? 'false' : 'true'},
                    on: {
                        dragstart: e => {
                            this._dragSourceId = pid;
                            itemEl.classList.add('is-dragging');
                            if (e.dataTransfer) e.dataTransfer.effectAllowed = 'move';
                        },
                        dragend: () => {
                            this._dragSourceId = null;
                            itemEl.classList.remove('is-dragging');
                        },
                        dragover: e => {
                            e.preventDefault();
                            itemEl.classList.add('is-drag-over');
                        },
                        dragleave: () => itemEl.classList.remove('is-drag-over'),
                        drop: e => {
                            e.preventDefault();
                            itemEl.classList.remove('is-drag-over');
                            if (this._dragSourceId && this._dragSourceId !== pid) {
                                const from = this.queueOrder.indexOf(this._dragSourceId);
                                const to = this.queueOrder.indexOf(pid);
                                this.queueOrder = reorderQueueItems(this.queueOrder, from, to);
                                this.renderDrawer();
                            }
                        },
                    },
                }, [
                    el('div', {className: 'v4-batch-item-head'}, [
                        el('span', {className: 'v4-drag-handle', text: '⋮⋮', title: 'Kéo thả để đổi thứ tự ưu tiên'}),
                        checkbox,
                        el('span', {className: 'v4-batch-order', text: `#${index + 1}`}),
                        el('strong', {className: 'v4-batch-title', text: proj.project_name || pid}),
                        el('span', {className: `v4-tab-pill v4-pill-${badge.kind}`, text: badge.text}),
                        el('div', {className: 'v4-reorder-btns'}, [
                            el('button', {
                                type: 'button', className: 'v4-btn-ghost v4-btn-xs', text: '↑',
                                disabled: index === 0 || this.isBatchRunning,
                                attrs: {'aria-label': 'Đưa lên trên'},
                                on: {click: () => { this.queueOrder = reorderQueueItems(this.queueOrder, index, index - 1); this.renderDrawer(); }},
                            }),
                            el('button', {
                                type: 'button', className: 'v4-btn-ghost v4-btn-xs', text: '↓',
                                disabled: index === this.queueOrder.length - 1 || this.isBatchRunning,
                                attrs: {'aria-label': 'Đưa xuống dưới'},
                                on: {click: () => { this.queueOrder = reorderQueueItems(this.queueOrder, index, index + 1); this.renderDrawer(); }},
                            }),
                        ]),
                    ]),
                    el('div', {className: 'v4-batch-preview-line'}, [
                        el('span', {className: 'v4-muted', text: 'File xuất: '}),
                        previewEl,
                    ]),
                    stageRow,
                    el('div', {className: 'v4-progress-track'}, [progressFill]),
                    live?.message ? el('div', {className: 'v4-batch-msg', text: live.message}) : null,
                ]);

                listEl.appendChild(itemEl);
            });

            const lab = modules.sakugaMotionLab;
            // Crater Dropzone for dropping batch videos into new tabs
            const batchDz = el('sakuga-dropzone', {
                attrs: {label: 'Thả video vào Hàng đợi Batch Render', accept: 'video/*,.mp4,.mkv,.mov'},
            });
            if (lab && typeof lab.configureSakugaDropzone === 'function') {
                lab.configureSakugaDropzone(batchDz, {
                    subText: 'Kéo thả hàng loạt MP4/MKV để mở tab mới',
                    demoName: 'tap_03_batch.mp4',
                    onFile: (_file, name) => {
                        this.onCreateTab?.();
                        this.onNotify?.(`Đã nhận "${name}" vào hàng đợi Batch Render.`, 'ok');
                    },
                });
            }

            // Live Copy Pill for sample output filename
            const firstProj = this.projects[0];
            const sampleFn = firstProj
                ? computeTabFilenamePreview(this.template, firstProj, this.seriesMap).filename
                : 'Series_Tap01_Episode.mp4';
            const fnCopyPill = el('sakuga-copy', {
                attrs: {value: sampleFn},
                on: {copy: () => this.onNotify?.(`Đã sao chép tên file mẫu: ${sampleFn}`, 'ok')},
            });

            // Overall Sakuga Progress bar (storm cloud + pebbles + completion ドン!)
            const avgPct = this.queueOrder.length
                ? this.queueOrder.reduce((sum, pid) => {
                    const st = this.liveStates.get(pid);
                    const p = this.projects.find(x => x.project_id === pid);
                    return sum + (st?.progressPct ?? (p?.render_status === 'success' ? 100 : 0));
                }, 0) / (this.queueOrder.length * 100)
                : 0;
            const batchProg = el('sakuga-progress', {
                attrs: {
                    label: 'Tiến độ Batch Render toàn bộ Tab',
                    'done-label': 'Hoàn tất tất cả Tab!',
                    value: String(Math.max(0, Math.min(1, avgPct))),
                },
            });
            this.batchProgressEl = batchProg;

            // Mecha-Lock Sortable List (<sakuga-sortable>) synced 2-way with queueOrder
            const sortableEl = el('sakuga-sortable');
            if (lab && typeof lab.whenUpgraded === 'function') {
                lab.whenUpgraded(sortableEl, sEl => {
                    const labels = this.queueOrder.map((pid, idx) => {
                        const p = projMap.get(pid);
                        return `#${idx + 1} · ${p?.project_name || pid}`;
                    });
                    if (labels.length) {
                        sEl.items = labels;
                        if (typeof sEl.rebuildRows === 'function') sEl.rebuildRows();
                    }
                    lab.setShadowText(sEl, '.hint', 'Kéo thả đổi thứ tự ưu tiên (Mecha-Lock)');
                    lab.setShadowText(sEl, '.demo-btn', 'Đổi mẫu ⇅');
                });
            }
            sortableEl.addEventListener('reorder', e => {
                const from = Number(e?.detail?.from);
                const to = Number(e?.detail?.to);
                if (Number.isInteger(from) && Number.isInteger(to) && from !== to) {
                    this.queueOrder = reorderQueueItems(this.queueOrder, from, to);
                    this.onNotify?.(`Đã sắp xếp ưu tiên tab #${from + 1} → #${to + 1}.`, 'info');
                }
            });

            this.drawerBodyEl.appendChild(configBox);
            this.drawerBodyEl.appendChild(el('div', {className: 'sk-module-card'}, [
                el('div', {className: 'sk-module-head'}, [
                    el('strong', {text: 'Tiến độ tổng & Sao chép tên file mẫu'}),
                    fnCopyPill,
                ]),
                el('div', {className: 'sk-progress-wrap'}, [batchProg]),
                el('div', {className: 'sk-center-stage'}, [sortableEl]),
                el('div', {className: 'sk-center-stage'}, [batchDz]),
            ]));
            this.drawerBodyEl.appendChild(listEl);

            // Footer controls: Power-Charge Hold Button (<sakuga-hold-button>) + accessible controls
            const holdRenderBtn = el('sakuga-hold-button', {
                className: 'sk-hold-compact',
                attrs: {
                    label: `Giữ để Render ${this.selectedIds.size} Tab`,
                    'done-label': 'Đang chạy Batch!',
                },
                on: {
                    confirm: () => {
                        if (!this.isBatchRunning && this.selectedIds.size > 0) {
                            this.startBatchRender();
                        }
                    },
                },
            });
            this.startBtn = el('button', {
                type: 'button', className: 'v4-btn-primary v4-btn-sm',
                text: this.isBatchRunning ? 'Đang chạy hàng loạt...' : `▶ Render ${this.selectedIds.size} Tab đã chọn`,
                disabled: this.isBatchRunning || this.selectedIds.size === 0,
                on: {click: () => this.startBatchRender()},
            });
            const pauseBtn = el('button', {
                type: 'button', className: 'v4-btn-secondary v4-btn-sm',
                text: this.isPaused ? '▶ Tiếp tục' : '⏸ Tạm dừng',
                disabled: !this.isBatchRunning,
                on: {click: () => this.togglePause()},
            });
            const cancelBtn = el('button', {
                type: 'button', className: 'v4-btn-danger v4-btn-sm',
                text: '■ Hủy',
                disabled: !this.isBatchRunning,
                on: {click: () => this.cancelBatch()},
            });
            const openFolderBtn = el('button', {
                type: 'button', className: 'v4-btn-ghost v4-btn-sm',
                text: '📂 Mở thư mục xuất',
                on: {click: () => this.openOutputFolder()},
            });

            this.drawerFootEl.appendChild(openFolderBtn);
            this.drawerFootEl.appendChild(el('div', {className: 'v4-toolbar-group'}, [pauseBtn, cancelBtn, holdRenderBtn, this.startBtn]));
        }

        _refreshFilenamePreviews() {
            if (!this._previewNodes) return;
            for (const {node, proj} of this._previewNodes.values()) {
                const res = computeTabFilenamePreview(this.template, proj, this.seriesMap);
                node.textContent = res.filename;
            }
        }

        _updateStartButtonState() {
            if (this.startBtn) {
                this.startBtn.disabled = this.isBatchRunning || this.selectedIds.size === 0;
                this.startBtn.textContent = this.isBatchRunning ? 'Đang chạy hàng loạt...' : `▶ Render ${this.selectedIds.size} Tab đã chọn`;
            }
        }

        togglePause() {
            if (!this.isBatchRunning) return;
            this.isPaused = !this.isPaused;
            this.onNotify?.(this.isPaused ? 'Đã tạm dừng hàng đợi sau tab hiện tại.' : 'Tiếp tục chạy hàng đợi Batch Render.', 'info');
            this.renderDrawer();
        }

        cancelBatch() {
            if (!this.isBatchRunning) return;
            this._cancelRequested = true;
            this.isPaused = false;
            this.onNotify?.('Đang hủy hàng đợi Batch Render...', 'warn');
        }

        async openOutputFolder() {
            const folder = this.outputDir || 'C:/Exports';
            try {
                if (typeof fetch === 'function' && this.api && this.api.mode === 'live' && !this.api.baseUrl) {
                    const token = await this.api.resolveToken();
                    const headers = {'Content-Type': 'application/json'};
                    if (token) headers['X-VietSub-Token'] = token;
                    await fetch('/api/open-folder', {method: 'POST', headers, body: JSON.stringify({path: folder})});
                }
            } catch (_) { /* ignore when mock server doesn't have v3 /api/open-folder */ }
            this.onNotify?.(`Thư mục xuất: ${folder}`, 'info');
        }

        async startBatchRender() {
            if (this.isBatchRunning || !this.api) return;
            const targets = this.queueOrder.filter(id => this.selectedIds.has(id));
            if (!targets.length) return;

            this.isBatchRunning = true;
            this.isPaused = false;
            this._cancelRequested = false;
            const projMap = new Map(this.projects.map(p => [p.project_id, p]));
            this.renderDrawer();

            for (const pid of targets) {
                while (this.isPaused && !this._cancelRequested) {
                    await new Promise(r => setTimeout(r, 250));
                }
                if (this._cancelRequested) {
                    this.liveStates.set(pid, {
                        status: 'cancelled', progressPct: 0, stageIndex: 0,
                        stageLabel: 'Đã hủy', message: 'Người dùng đã hủy hàng đợi.',
                    });
                    continue;
                }
                const proj = projMap.get(pid);
                const fnInfo = computeTabFilenamePreview(this.template, proj, this.seriesMap);
                const fullPath = `${this.outputDir.replace(/[\\/]+$/, '')}/${fnInfo.filename}`;

                this.liveStates.set(pid, {
                    status: 'running', progressPct: 10, stageIndex: 0,
                    stageLabel: 'Tách vocal', message: `Đang khởi chạy pipeline cho ${fnInfo.filename}...`,
                    outputPath: fullPath,
                });
                this.renderTabs();
                if (this.isOpen) this.renderDrawer();

                try {
                    // Run full v4 pipeline sequence cleanly against backend/mock
                    await this.api.runIsolateVocals(pid);
                    this._updateLocalStage(pid, 1, 35, 'Đang tổng hợp TTS & Mix -14 LUFS...');
                    await this.api.runSynthesizeTts(pid);
                    await this.api.runAudioMix(pid);
                    this._updateLocalStage(pid, 2, 58, 'Đang tính Dynamic Blur Mask...');
                    await this.api.previewMask(pid);
                    this._updateLocalStage(pid, 3, 78, 'Đang Render GPU...');
                    const renderRes = await this.api.startRender(pid, fullPath);
                    this._updateLocalStage(pid, 4, 92, 'Đang chạy Kiểm duyệt QC...');
                    const qcRes = await this.api.analyzeQc(pid);
                    const report = qcRes?.qc_report || {score: 100, passed: true};
                    this.liveStates.set(pid, {
                        status: renderRes?.render_state?.status === 'error' ? 'error' : 'success',
                        progressPct: 100,
                        stageIndex: 4,
                        stageLabel: 'QC',
                        message: `Hoàn tất: ${fnInfo.filename} (QC ${report.score}/100)`,
                        outputPath: fullPath,
                        qcPassed: report.passed,
                        qcScore: report.score,
                    });
                    this.onProjectFinished?.(pid, report);
                } catch (err) {
                    this.liveStates.set(pid, {
                        status: 'error', progressPct: 0, stageIndex: 3,
                        stageLabel: 'Lỗi', message: err?.message || 'Render thất bại.',
                    });
                }
                this.renderTabs();
                if (this.isOpen) this.renderDrawer();
            }

            this.isBatchRunning = false;
            this.isPaused = false;
            this.renderTabs();
            if (this.isOpen) this.renderDrawer();
            this.onNotify?.(this._cancelRequested ? 'Đã dừng hàng đợi Batch Render.' : `Hoàn tất Batch Render ${targets.length} tab.`, this._cancelRequested ? 'warn' : 'ok');
        }

        _updateLocalStage(pid, stageIndex, pct, message) {
            const cur = this.liveStates.get(pid) || {};
            this.liveStates.set(pid, {
                ...cur,
                status: 'running',
                stageIndex,
                stageLabel: PIPELINE_STAGES[stageIndex]?.label || 'Render GPU',
                progressPct: Math.max(cur.progressPct || 0, pct),
                message,
            });
            this.renderTabs();
            if (this.isOpen) this.renderDrawer();
        }

        destroy() {
            if (this.backdropEl) this.backdropEl.remove();
            if (this.drawerEl) this.drawerEl.remove();
        }
    }

    modules.batchRenderQueue = Object.freeze({
        PIPELINE_STAGES,
        mapSseEventToStage,
        resolveTabStatusBadge,
        reorderQueueItems,
        computeTabFilenamePreview,
        BatchRenderQueue,
    });
})();
