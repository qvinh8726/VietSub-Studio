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

            this.project = null;
            this.busy = false;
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

            // Score Badge + LUFS pill
            this.summaryCard.appendChild(el('div', {className: `v4-qc-hero v4-qc-${badge.tone}`}, [
                el('div', {className: 'v4-qc-score-block'}, [
                    el('span', {className: 'v4-qc-kicker', text: 'ĐIỂM KIỂM DUYỆT QC'}),
                    el('strong', {className: 'v4-qc-score-title', text: badge.scoreText}),
                ]),
                el('div', {className: 'v4-qc-metrics'}, [
                    el('span', {className: 'v4-lufs-pill', text: badge.lufsText, title: 'Âm lượng chuẩn EBU R128 (mục tiêu -14.0 LUFS)'}),
                    el('span', {className: 'v4-qc-counts', text: `${grouped.errors.length} lỗi · ${grouped.warnings.length} cảnh báo`}),
                ]),
            ]));

            // Actions
            const analyzeBtn = el('button', {
                type: 'button', className: 'v4-btn-secondary v4-btn-sm', text: '↻ Quét QC lại',
                disabled: this.busy,
                on: {click: () => this.runAnalyze()},
            });
            const autoFixBtn = el('button', {
                type: 'button', className: 'v4-btn-primary v4-btn-sm',
                text: badge.autoFixableCount > 0 ? `✦ AI Tự sửa lỗi QC (${badge.autoFixableCount})` : '✦ AI Tự sửa lỗi QC',
                disabled: this.busy || badge.autoFixableCount === 0,
                on: {click: () => this.runAutoFix(null)},
            });
            this.actionsBar.appendChild(analyzeBtn);
            this.actionsBar.appendChild(autoFixBtn);

            if (!report.issues || report.issues.length === 0) {
                this.issuesListEl.appendChild(el('div', {className: 'v4-qc-clean-box'}, [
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
                this.issuesListEl.appendChild(groupEl);
            };

            renderGroup('Lỗi cần xử lý (Error)', grouped.errors, 'err');
            renderGroup('Cảnh báo (Warning)', grouped.warnings, 'warn');
            renderGroup('Lưu ý (Info)', grouped.infos, 'info');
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
