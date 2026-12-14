/* VietSub Studio v4.0 — Pre-Publish Quality Control (QC) Inspector Panel.
 * Features:
 *  - Score badge ("96/100 — Sẵn sàng đăng" / "72/100 — Cần xử lý") + "-14.0 LUFS" readout
 *  - Grouped issues by Error / Warning / Info
 *  - Click any issue -> emit `qc:jump` with exact `timestamp_ms` and `cue_id`
 *    to seek Video Preview & highlight cue on Mini Waveform Timeline
 *  - 1-click "AI Tự sửa lỗi QC" calling POST /api/v4/projects/{id}/qc/autofix
 */
(() => {
    'use strict';

    const root = typeof window !== 'undefined' ? window : globalThis;
    const modules = root.VietSubV4UIModules || (root.VietSubV4UIModules = {});

    function getUtils() { return modules.utils; }

    /** Compute overall QC score badge copy, tone, LUFS readout and fixable count. */
    function classifyQcBadge(report) {
        const score = Math.round(Number(report?.score ?? 100));
        const passed = report?.passed !== false;
        const issues = Array.isArray(report?.issues) ? report.issues : [];
        const autoFixableCount = issues.filter(i => i && i.auto_fixable).length;
        const lufs = report?.measured_lufs;
        const lufsText = typeof lufs === 'number' && Number.isFinite(lufs)
            ? `${lufs.toFixed(1)} LUFS`
            : '— LUFS';

        let tone = 'ok';
        let statusLabel = 'Sẵn sàng đăng';
        if (!passed || score < 60) {
            tone = 'err';
            statusLabel = 'Cần xử lý';
        } else if (score < 85 || issues.some(i => i.severity === 'warning' || i.severity === 'error' || i.severity === 'critical')) {
            tone = 'warn';
            statusLabel = 'Cần xử lý';
        }

        return {
            score,
            scoreText: `${score}/100 — ${statusLabel}`,
            statusLabel,
            tone,
            lufsText,
            autoFixableCount,
            issueCount: issues.length,
        };
    }

    /** Group QC issues into `errors` (critical + error), `warnings`, and `infos`, sorted by timestamp. */
    function groupQcIssues(issues) {
        const list = Array.isArray(issues) ? issues : [];
        const sortByTime = (a, b) => (Number(a.timestamp_ms ?? 0) - Number(b.timestamp_ms ?? 0));
        const errors = list.filter(i => i && (i.severity === 'critical' || i.severity === 'error')).sort(sortByTime);
        const warnings = list.filter(i => i && i.severity === 'warning').sort(sortByTime);
        const infos = list.filter(i => i && i.severity === 'info').sort(sortByTime);
        return {errors, warnings, infos};
    }

    /** Resolve canonical jump target `{ issueId, cueId, timestampMs, severity, code }` for a clicked QC issue. */
    function buildQcJumpEvent(issue, cues = []) {
        if (!issue || typeof issue !== 'object') return null;
        let timestampMs = typeof issue.timestamp_ms === 'number' && Number.isFinite(issue.timestamp_ms)
            ? Math.max(0, Math.round(issue.timestamp_ms))
            : null;
        const cueId = issue.cue_id || null;
        if (timestampMs === null && cueId && Array.isArray(cues)) {
            const matched = cues.find(c => c && c.id === cueId);
            if (matched && typeof matched.start_ms === 'number') {
                timestampMs = Math.max(0, Math.round(matched.start_ms));
            }
        }
        return {
            issueId: issue.id || '',
            cueId,
            timestampMs: timestampMs ?? 0,
            severity: issue.severity || 'info',
            code: issue.code || '',
            message: issue.message || '',
        };
    }

    class QcPanel {
        constructor(container, options = {}) {
            this.container = container;
            this.api = options.api || null;
            this.bus = options.bus || null;
            this.onJump = options.onJump || null;
            this.onProjectUpdated = options.onProjectUpdated || null;
            this.onNotify = options.onNotify || null;
            this.onAiCommand = options.onAiCommand || null;

            this.project = null;
            this.busy = false;
            this.severityFilter = 'all'; // 'all' | 'errors' | 'warnings'
            this._buildShell();
        }

        _buildShell() {
            const {el} = getUtils();
            this.rootEl = el('section', {className: 'v4-panel v4-qc-panel', attrs: {'aria-label': 'Bảng kiểm duyệt QC trước khi xuất bản'}});
            this.summaryCard = el('div', {className: 'v4-qc-summary'});
            this.actionsBar = el('div', {className: 'v4-panel-toolbar'});
            this.issuesListEl = el('div', {className: 'v4-qc-issues-list'});

            this.rootEl.appendChild(this.summaryCard);
            this.rootEl.appendChild(this.actionsBar);
            this.rootEl.appendChild(this.issuesListEl);

            if (this.container) {
                getUtils().clearNode(this.container);
                this.container.appendChild(this.rootEl);
            }
        }

        setProject(project) {
            this.project = project ? getUtils().deepClone(project) : null;
            this.render();
        }

        render() {
            const u = getUtils();
            const {el} = u;
            u.clearNode(this.summaryCard);
            u.clearNode(this.actionsBar);
            u.clearNode(this.issuesListEl);

            if (!this.project) {
                this.issuesListEl.appendChild(el('p', {className: 'v4-empty-hint', text: 'Chọn một project để kiểm tra QC trước khi xuất bản.'}));
                return;
            }

            const report = this.project.qc_report || {score: 100, passed: true, measured_lufs: -14.0, issues: []};
            const badge = classifyQcBadge(report);
            const grouped = groupQcIssues(report.issues);
            const lab = modules.sakugaMotionLab;

            // Score Badge + Combo-Slash 5-Star Rating (<sakuga-star-rating>) + LUFS Tooltip
            const starsCount = badge.score >= 90 ? 5 : badge.score >= 80 ? 4 : badge.score >= 65 ? 3 : badge.score >= 45 ? 2 : 1;
            const starRatingEl = el('sakuga-star-rating', {
                attrs: {value: String(starsCount)},
                on: {
                    change: e => {
                        const v = Number(e?.detail?.value ?? starRatingEl.value ?? starsCount);
                        this.onNotify?.(`Chấm chất lượng QC: ${v}/5 sao.`, v === 5 ? 'ok' : 'info');
                    },
                },
            });
            if (starsCount > 0 && lab && typeof lab.whenUpgraded === 'function') {
                lab.whenUpgraded(starRatingEl, sr => {
                    sr._val = starsCount;
                    if (typeof sr.sync === 'function') sr.sync();
                });
            }
            const lufsTip = el('sakuga-tooltip', {
                attrs: {
                    label: 'Giải thích EBU R128 -14 LUFS',
                    text: 'Chuẩn âm lượng phát hành YouTube / TikTok / Reels (-14.0 LUFS, True Peak <= -1.0 dBTP).',
                },
            });

            this.summaryCard.appendChild(el('div', {className: `v4-qc-hero v4-qc-${badge.tone}`}, [
                el('div', {className: 'v4-qc-score-block'}, [
                    el('span', {className: 'v4-qc-kicker', text: 'ĐIỂM KIỂM DUYỆT QC'}),
                    el('strong', {className: 'v4-qc-score-title', text: badge.scoreText}),
                ]),
                el('div', {className: 'v4-qc-metrics'}, [
                    el('div', {className: 'sk-inline-wrap'}, [
                        el('span', {className: 'v4-lufs-pill', text: badge.lufsText, title: 'Âm lượng chuẩn EBU R128 (mục tiêu -14.0 LUFS)'}),
                        lufsTip,
                    ]),
                    el('span', {className: 'v4-qc-counts', text: `${grouped.errors.length} lỗi · ${grouped.warnings.length} cảnh báo`}),
                ]),
            ]));
            this.summaryCard.appendChild(el('div', {className: 'sk-star-row'}, [
                el('span', {className: 'v4-muted', text: starsCount === 5 ? 'Đạt chuẩn 5 sao (Z-Slash + Cross-Nova!)' : 'Đánh giá QC trực quan:'}),
                starRatingEl,
            ]));

            // Actions (Sakuga buttons + Ground-Slam Auto-Fix Dialog + Flash-Step Filter Bar)
            const analyzeBtn = lab
                ? lab.createSakugaButton({
                    text: '↻ Quét QC lại',
                    variant: 'secondary',
                    disabled: this.busy,
                    onClick: async btn => {
                        await this.runAnalyze();
                        if (typeof btn.done === 'function') btn.done(1.4);
                    },
                })
                : el('button', {
                    type: 'button', className: 'v4-btn-secondary v4-btn-sm', text: '↻ Quét QC lại',
                    disabled: this.busy,
                    on: {click: () => this.runAnalyze()},
                });

            const autoFixDialog = el('sakuga-dialog', {
                attrs: {heading: 'Xác nhận AI Tự sửa lỗi QC?'},
            });
            if (lab && typeof lab.configureSakugaDialog === 'function') {
                lab.configureSakugaDialog(autoFixDialog, {
                    triggerText: badge.autoFixableCount > 0 ? `✦ AI Tự sửa (${badge.autoFixableCount})` : '✦ AI Tự sửa QC',
                    bodyText: `AI sẽ tự động rút gọn câu vượt tốc độ TTS, chuẩn hóa ngắt dòng và cân lại -14 LUFS cho ${badge.autoFixableCount} mục.`,
                    cancelText: 'Hủy',
                    confirmText: 'Chạy AI Tự sửa',
                    onConfirm: () => this.runAutoFix(null),
                });
            }

            const filterSeg = el('sakuga-segmented', {
                attrs: {options: 'Tất cả,Lỗi,Cảnh báo'},
                on: {
                    change: e => {
                        const idx = Number(e?.detail?.index ?? 0);
                        this.severityFilter = idx === 1 ? 'errors' : idx === 2 ? 'warnings' : 'all';
                        this._renderFilteredGroups(grouped);
                    },
                },
            });

            this.actionsBar.appendChild(analyzeBtn);
            this.actionsBar.appendChild(el('div', {className: 'sk-segmented-wrap'}, [filterSeg]));
            if (badge.autoFixableCount > 0) {
                this.actionsBar.appendChild(el('div', {className: 'sk-dialog-slot'}, [autoFixDialog]));
            }

            // AI Quick Command Composer Bar (<sakuga-composer>) right inside QC Panel
            const aiComposer = el('sakuga-composer', {
                attrs: {placeholder: 'Lệnh AI nhanh QC (vd: quét qc, tự sửa lỗi, phân vai)...'},
                on: {
                    send: e => {
                        const cmd = String(e?.detail?.text || '').trim();
                        if (!cmd) return;
                        if (typeof this.onAiCommand === 'function') {
                            this.onAiCommand(cmd);
                        } else if (/sửa|fix/i.test(cmd)) {
                            this.runAutoFix(null);
                        } else {
                            this.runAnalyze();
                        }
                    },
                },
            });
            this.issuesListEl.appendChild(el('div', {className: 'sk-module-card'}, [
                el('div', {className: 'sk-module-head'}, [
                    el('strong', {text: 'Thanh Lệnh AI Nhanh (Beam-Launch Composer)'}),
                    el('small', {text: 'Nhấn Enter phóng chùm tia kích hoạt AI Agent'}),
                ]),
                aiComposer,
            ]));

            // Wind-Smear Swipe Deck for fast QC issue triage (Right = Jump / Fix, Left = Skip)
            if (report.issues && report.issues.length > 0 && lab && typeof lab.createCustomSwipeDeck === 'function') {
                const deckCards = report.issues.map((issue, idx) => ({
                    num: `QC #${String(idx + 1).padStart(2, '0')} · ${String(issue.severity || 'info').toUpperCase()}`,
                    tag: issue.code || 'QC_ISSUE',
                    note: issue.message || '',
                    data: issue,
                }));
                const qcDeck = lab.createCustomSwipeDeck({
                    cards: deckCards,
                    leftLabel: '← Bỏ qua lỗi',
                    rightLabel: 'Nhảy tới & Sửa →',
                    onSwipe: ({dir, item}) => {
                        if (!item || !item.data) return;
                        if (dir > 0) {
                            this.triggerJump(item.data);
                            if (item.data.auto_fixable) this.runAutoFix([item.data.id]);
                        } else {
                            this.onNotify?.(`Đã bỏ qua nhanh lỗi ${item.data.code}.`, 'info');
                        }
                    },
                });
                this.issuesListEl.appendChild(el('div', {className: 'sk-module-card'}, [
                    el('div', {className: 'sk-module-head'}, [
                        el('strong', {text: 'Duyệt Nhanh Lỗi QC (Swipe Deck)'}),
                        el('small', {text: 'Quẹt phải: nhảy tới giây lỗi / tự sửa · Quẹt trái: bỏ qua'}),
                    ]),
                    el('div', {className: 'sk-center-stage'}, [qcDeck]),
                ]));
            }

            this._groupsHost = el('div', {className: 'v4-form-stack'});
            this.issuesListEl.appendChild(this._groupsHost);
            this._renderFilteredGroups(grouped);
        }

        _renderFilteredGroups(grouped) {
            const u = getUtils();
            const {el} = u;
            if (!this._groupsHost) return;
            u.clearNode(this._groupsHost);

            const total = grouped.errors.length + grouped.warnings.length + grouped.infos.length;
            if (total === 0) {
                this._groupsHost.appendChild(el('div', {className: 'v4-qc-clean-box'}, [
                    el('strong', {text: 'Không phát hiện lỗi nào!'}),
                    el('p', {text: 'Video, phụ đề và âm lượng đã đạt chuẩn sẵn sàng đăng tải.'}),
                ]));
                return;
            }

            const renderGroup = (title, items, tone) => {
                if (!items.length) return;
                const groupEl = el('div', {className: 'v4-qc-group'});
                groupEl.appendChild(el('h4', {className: `v4-qc-group-title v4-qc-title-${tone}`, text: `${title} (${items.length})`}));

                for (const issue of items) {
                    const tc = typeof issue.timestamp_ms === 'number' ? u.msToTimecode(issue.timestamp_ms, {compact: true}) : '--:--';
                    const rowBtn = el('button', {
                        type: 'button',
                        className: `v4-qc-issue-item v4-qc-item-${tone}`,
                        dataset: {issueId: issue.id, cueId: issue.cue_id || ''},
                        on: {click: () => this.triggerJump(issue)},
                    }, [
                        el('div', {className: 'v4-qc-issue-head'}, [
                            el('span', {className: 'v4-qc-time-chip', text: tc}),
                            el('code', {className: 'v4-qc-code', text: issue.code}),
                            issue.cue_id ? el('span', {className: 'v4-mini-badge', text: issue.cue_id}) : null,
                        ]),
                        el('p', {className: 'v4-qc-issue-msg', text: issue.message}),
                    ]);

                    const wrap = el('div', {className: 'v4-qc-issue-wrap'}, [rowBtn]);
                    if (issue.auto_fixable) {
                        wrap.appendChild(el('button', {
                            type: 'button', className: 'v4-btn-ghost v4-btn-xs v4-qc-fix-one',
                            text: 'Sửa nhanh',
                            disabled: this.busy,
                            on: {click: e => { e.stopPropagation(); this.runAutoFix([issue.id]); }},
                        }));
                    }
                    groupEl.appendChild(wrap);
                }
                this._groupsHost.appendChild(groupEl);
            };

            if (this.severityFilter === 'all' || this.severityFilter === 'errors') {
                renderGroup('Lỗi cần xử lý (Error)', grouped.errors, 'err');
            }
            if (this.severityFilter === 'all' || this.severityFilter === 'warnings') {
                renderGroup('Cảnh báo (Warning)', grouped.warnings, 'warn');
            }
            if (this.severityFilter === 'all') {
                renderGroup('Lưu ý (Info)', grouped.infos, 'info');
            }
        }

        triggerJump(issue) {
            const payload = buildQcJumpEvent(issue, this.project?.cues || []);
            if (!payload) return null;
            if (typeof this.onJump === 'function') this.onJump(payload);
            if (this.bus) this.bus.emit('qc:jump', payload);
            return payload;
        }

        async runAnalyze() {
            if (!this.project || !this.api || this.busy) return;
            this.busy = true;
            this.render();
            try {
                const res = await this.api.analyzeQc(this.project.project_id);
                if (res && res.qc_report) {
                    this.project.qc_report = res.qc_report;
                    this.onProjectUpdated?.(this.project);
                    this.onNotify?.(`Hoàn tất QC: ${Math.round(res.qc_report.score)}/100 điểm.`, res.qc_report.passed ? 'ok' : 'warn');
                }
            } catch (err) {
                this.onNotify?.(err?.message || 'Quét QC thất bại.', 'error');
            } finally {
                this.busy = false;
                this.render();
            }
        }

        async runAutoFix(issueIds = null) {
            if (!this.project || !this.api || this.busy) return;
            this.busy = true;
            this.render();
            try {
                const res = await this.api.autoFixQc(this.project.project_id, issueIds);
                if (res && res.project) {
                    this.project = res.project;
                    this.onProjectUpdated?.(this.project);
                    const fixedCount = Array.isArray(res.fixed_issue_ids) ? res.fixed_issue_ids.length : 0;
                    this.onNotify?.(
                        fixedCount > 0
                            ? `AI đã tự sửa ${fixedCount} lỗi QC — điểm mới: ${Math.round(this.project.qc_report.score)}/100.`
                            : 'Không có lỗi nào cần AI tự sửa.',
                        'ok'
                    );
                }
            } catch (err) {
                this.onNotify?.(err?.message || 'AI Tự sửa lỗi QC thất bại.', 'error');
            } finally {
                this.busy = false;
                this.render();
            }
        }

        destroy() {
            // No detached timers/listeners outside container
        }
    }

    modules.qcPanel = Object.freeze({
        classifyQcBadge,
        groupQcIssues,
        buildQcJumpEvent,
        QcPanel,
    });
})();
