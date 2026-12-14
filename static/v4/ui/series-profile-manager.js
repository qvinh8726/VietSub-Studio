/* VietSub Studio v4.0 — Series Profile Manager, Style Preset Editor & Continuity Memory Drawer.
 * Provides:
 *  - Header Series Selector + 1-click "Áp dụng Hồ sơ"
 *  - Slide-over Modal/Drawer for Series CRUD + Duplicate
 *  - 5 Style Presets + Live Subtitle Preview + strictly validated JSON Import/Export
 *  - Glossary Editor with CSV/JSON Import & Export
 *  - Continuity Memory editor (Characters, A -> B Pronoun Matrix, Rolling 10-Episode Summaries)
 */
(() => {
    'use strict';

    const root = typeof window !== 'undefined' ? window : globalThis;
    const modules = root.VietSubV4UIModules || (root.VietSubV4UIModules = {});

    const FONT_CHOICES = Object.freeze(['Anton', 'Be Vietnam Pro', 'Noto Sans SC', 'JetBrains Mono']);
    const POP_IN_LABELS = Object.freeze({
        none: 'Tĩnh (Không hiệu ứng)',
        fade: 'Mờ dần (Fade)',
        word_pop: 'Nảy từng từ (Word Pop)',
        karaoke_highlight: 'Karaoke Highlight',
        bounce: 'Bật nảy (Bounce)',
    });
    const CASE_LABELS = Object.freeze({
        original: 'Giữ nguyên',
        upper: 'VIẾT HOA TOÀN BỘ',
        lower: 'viết thường toàn bộ',
        sentence: 'Viết hoa đầu câu',
        title: 'Viết Hoa Từng Từ',
    });
    const BORDER_LABELS = Object.freeze({
        outline: 'Viền chữ nổi',
        box: 'Hộp nền mờ',
        auto: 'Tự động',
    });

    function getUtils() { return modules.utils; }
    function getContracts() { return root.VietSubV4Contracts || globalThis.VietSubV4Contracts; }
    function getZoneOverlayMod() { return modules.zoneOverlay; }

    /**
     * Strictly parse and validate an imported Style Preset JSON string against StylePresetFileV4.
     * Returns `{ ok: boolean, preset: StylePresetFileV4 | null, errors: Array<{field, message}> }`.
     */
    function parseAndValidateStylePresetJson(jsonText) {
        const c = getContracts();
        let parsed;
        try {
            parsed = typeof jsonText === 'string' ? JSON.parse(jsonText) : jsonText;
        } catch (err) {
            return {ok: false, preset: null, errors: [{field: 'json', message: `JSON không hợp lệ: ${err.message}`}]};
        }
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
            return {ok: false, preset: null, errors: [{field: 'style_preset', message: 'Dữ liệu phải là một JSON object'}]};
        }
        if (c && typeof c.validateStylePresetFileV4 === 'function') {
            const check = c.validateStylePresetFileV4(parsed);
            if (!check.ok) return {ok: false, preset: null, errors: check.errors};
        }
        return {ok: true, preset: parsed, errors: []};
    }

    /** Export a SubtitleStylePreset + optional BlurZones into a valid StylePresetFileV4 JSON string. */
    function serializeStylePresetJson(style, {presetId, name, description = '', author = 'VietSub Studio', blurZones = []} = {}) {
        const c = getContracts();
        const u = getUtils();
        const id = presetId || style?.preset_id || u.generateId('preset');
        const label = name || style?.name || 'Custom Style';
        const payload = c
            ? c.createDefaultStylePresetFileV4(id, label, {
                description,
                author,
                style: {...c.createDefaultSubtitleStylePreset(), ...u.deepClone(style), preset_id: id, name: label},
                blur_zone_template: u.deepClone(blurZones || []),
                exported_at: new Date().toISOString(),
            })
            : {
                format: 'vietsub-style-preset',
                version: '4.0',
                preset_id: id,
                name: label,
                description,
                author,
                tags: [],
                preview_sample_text: 'Ba mươi năm Hà Đông, ba mươi năm Hà Tây!',
                style: u.deepClone(style),
                blur_zone_template: u.deepClone(blurZones || []),
                exported_at: new Date().toISOString(),
            };
        if (c && typeof c.validateStylePresetFileV4 === 'function') {
            const check = c.validateStylePresetFileV4(payload);
            if (!check.ok) {
                throw new Error(`Style Preset không hợp lệ: ${check.errors.map(e => `${e.field}: ${e.message}`).join('; ')}`);
            }
        }
        return JSON.stringify(payload, null, 2);
    }

    /** Duplicate a SeriesProfileV4 cleanly with a fresh valid `profile_id`. */
    function duplicateSeriesProfile(profile) {
        const u = getUtils();
        const cloned = u.deepClone(profile);
        cloned.profile_id = u.generateId('series');
        cloned.series_name = `${profile.series_name || 'Series'} (Bản sao)`;
        cloned.created_at = new Date().toISOString();
        cloned.updated_at = cloned.created_at;
        return cloned;
    }

    /** Parse Glossary JSON text (accepts array of terms or `{ glossary: [...] }`). */
    function parseJsonGlossary(jsonText) {
        const raw = typeof jsonText === 'string' ? JSON.parse(jsonText) : jsonText;
        const arr = Array.isArray(raw) ? raw : Array.isArray(raw?.glossary) ? raw.glossary : Array.isArray(raw?.entries) ? raw.entries : [];
        const seen = new Set();
        const out = [];
        for (const item of arr) {
            if (!item || typeof item !== 'object') continue;
            const source = String(item.source || '').trim().slice(0, 120);
            const target = String(item.target || '').trim().slice(0, 120);
            if (!source || !target) continue;
            const key = source.toLowerCase();
            if (seen.has(key)) continue;
            seen.add(key);
            const cat = String(item.category || 'term').replace(/[^A-Za-z0-9_.:-]/g, '_').slice(0, 40) || 'term';
            out.push({source, target, category: cat, note: String(item.note || '').slice(0, 240)});
        }
        return out;
    }

    class SeriesProfileManager {
        constructor({headerContainer = null, drawerHost = null, api = null, onProfileApplied = null, onStylePreview = null, onProfilesChanged = null, onNotify = null} = {}) {
            this.headerContainer = headerContainer;
            this.drawerHost = drawerHost || (typeof document !== 'undefined' ? document.body : null);
            this.api = api;
            this.onProfileApplied = onProfileApplied;
            this.onStylePreview = onStylePreview;
            this.onProfilesChanged = onProfilesChanged;
            this.onNotify = onNotify;

            this.profiles = [];
            this.stylePresets = getUtils().getBuiltinStylePresets();
            this.currentProject = null;
            this.selectedProfileId = '';
            this.draftProfile = null;
            this.activeTab = 'overview'; // 'overview' | 'style' | 'glossary' | 'continuity'
            this.isOpen = false;
            this._glossaryQuery = '';

            this._buildHeaderBar();
            this._buildDrawer();
        }

        _buildHeaderBar() {
            const {el} = getUtils();
            this.selectorEl = el('select', {
                className: 'v4-select v4-series-select',
                attrs: {'aria-label': 'Chọn Hồ sơ Series'},
                on: {change: () => { this.selectedProfileId = this.selectorEl.value; }},
            });
            this.applyBtn = el('button', {
                type: 'button', className: 'v4-btn-secondary v4-btn-sm', text: 'Áp dụng',
                title: 'Nạp 1-click toàn bộ vùng OCR, Blur, Style, Glossary và Voice Cast từ Hồ sơ Series',
                on: {click: () => this.applySelectedProfile()},
            });
            this.manageBtn = el('button', {
                type: 'button', className: 'v4-btn-ghost v4-btn-sm', text: '⚙ Quản lý',
                title: 'Quản lý Hồ sơ Series, Style Preset, Từ điển & Continuity Memory',
                on: {click: () => this.openDrawer()},
            });
            this.katanaSeriesSlot = el('div', {className: 'sk-select-wrap'});

            this.headerEl = el('div', {className: 'v4-series-bar'}, [
                el('span', {className: 'v4-series-label', text: 'Hồ sơ Series:'}),
                this.katanaSeriesSlot,
                this.applyBtn,
                this.manageBtn,
            ]);

            if (this.headerContainer) {
                getUtils().clearNode(this.headerContainer);
                this.headerContainer.appendChild(this.headerEl);
            }
        }

        _buildDrawer() {
            const {el} = getUtils();
            this.backdropEl = el('div', {className: 'v4-drawer-backdrop', hidden: true, on: {click: () => this.closeDrawer()}});
            this.drawerEl = el('aside', {
                className: 'v4-drawer v4-series-drawer', hidden: true, role: 'dialog',
                attrs: {'aria-modal': 'true', 'aria-label': 'Quản lý Hồ sơ Series & Style Preset'},
            });
            this.drawerHeadEl = el('div', {className: 'v4-drawer-head'});
            this.drawerSubBarEl = el('div', {className: 'v4-series-crud-bar'});
            this.drawerTabsEl = el('div', {className: 'v4-drawer-tabs', role: 'tablist'});
            this.drawerBodyEl = el('div', {className: 'v4-drawer-body'});
            this.drawerFootEl = el('div', {className: 'v4-drawer-foot'});

            this.drawerEl.appendChild(this.drawerHeadEl);
            this.drawerEl.appendChild(this.drawerSubBarEl);
            this.drawerEl.appendChild(this.drawerTabsEl);
            this.drawerEl.appendChild(this.drawerBodyEl);
            this.drawerEl.appendChild(this.drawerFootEl);

            if (this.drawerHost) {
                this.drawerHost.appendChild(this.backdropEl);
                this.drawerHost.appendChild(this.drawerEl);
            }
        }

        setState({profiles, stylePresets, project} = {}) {
            const u = getUtils();
            if (Array.isArray(profiles)) {
                this.profiles = u.deepClone(profiles);
            }
            if (Array.isArray(stylePresets)) {
                const merged = new Map();
                for (const p of u.getBuiltinStylePresets()) merged.set(p.preset_id, p);
                for (const p of stylePresets) merged.set(p.preset_id, u.deepClone(p));
                this.stylePresets = [...merged.values()];
            }
            if (project !== undefined) {
                this.currentProject = project ? u.deepClone(project) : null;
                if (this.currentProject?.series_profile_id) {
                    this.selectedProfileId = this.currentProject.series_profile_id;
                }
            }
            if (!this.selectedProfileId && this.profiles.length) {
                this.selectedProfileId = this.profiles[0].profile_id;
            }
            this._renderHeaderSelector();
            if (this.isOpen) {
                this._loadDraft(this.draftProfile?.profile_id || this.selectedProfileId);
                this._renderDrawer();
            }
        }

        getSelectedProfile() {
            return this.profiles.find(p => p.profile_id === this.selectedProfileId) || null;
        }

        _renderHeaderSelector() {
            const u = getUtils();
            const {el} = u;
            const lab = modules.sakugaMotionLab;
            u.clearNode(this.selectorEl);
            if (this.katanaSeriesSlot) u.clearNode(this.katanaSeriesSlot);
            if (!this.profiles.length) {
                this.selectorEl.appendChild(el('option', {value: '', text: '— Chưa có Hồ sơ Series —'}));
                if (this.katanaSeriesSlot) this.katanaSeriesSlot.appendChild(this.selectorEl);
                this.applyBtn.disabled = true;
                return;
            }
            for (const prof of this.profiles) {
                this.selectorEl.appendChild(el('option', {
                    value: prof.profile_id,
                    text: `${prof.series_name} (${prof.glossary?.length || 0} thuật ngữ)`,
                    selected: prof.profile_id === this.selectedProfileId,
                }));
            }
            if (this.katanaSeriesSlot && lab && typeof lab.createSakugaSelect === 'function') {
                const katana = lab.createSakugaSelect({
                    options: this.profiles.map(p => ({
                        value: p.profile_id,
                        label: `${p.series_name} (${p.glossary?.length || 0} thuật ngữ)`,
                    })),
                    value: this.selectedProfileId,
                    placeholder: 'Chọn Hồ sơ Series',
                    ariaLabel: 'Chọn Hồ sơ Series',
                    onChange: val => {
                        this.selectedProfileId = val;
                        this.selectorEl.value = val;
                    },
                });
                this.katanaSeriesSlot.appendChild(katana.selectEl);
            } else if (this.katanaSeriesSlot) {
                this.katanaSeriesSlot.appendChild(this.selectorEl);
            }
            this.applyBtn.disabled = !this.currentProject;
        }

        async applySelectedProfile() {
            if (!this.api || !this.currentProject || !this.selectedProfileId) return;
            try {
                const res = await this.api.applySeriesProfile(this.selectedProfileId, this.currentProject.project_id);
                if (res && res.project) {
                    this.currentProject = res.project;
                    this.onProfileApplied?.(res.project, this.getSelectedProfile());
                    this.onNotify?.(`Đã áp dụng Hồ sơ "${this.getSelectedProfile()?.series_name || this.selectedProfileId}" thành công.`, 'ok');
                }
            } catch (err) {
                this.onNotify?.(err?.message || 'Áp dụng Hồ sơ thất bại.', 'error');
            }
        }

        openDrawer(initialTab = null) {
            if (initialTab) this.activeTab = initialTab;
            this.isOpen = true;
            this._loadDraft(this.selectedProfileId || this.profiles[0]?.profile_id);
            this.backdropEl.hidden = false;
            this.drawerEl.hidden = false;
            this._renderDrawer();
        }

        closeDrawer() {
            this.isOpen = false;
            this.backdropEl.hidden = true;
            this.drawerEl.hidden = true;
        }

        _loadDraft(profileId) {
            const u = getUtils();
            const c = getContracts();
            const found = this.profiles.find(p => p.profile_id === profileId);
            if (found) {
                this.draftProfile = u.deepClone(found);
            } else if (this.profiles.length) {
                this.draftProfile = u.deepClone(this.profiles[0]);
            } else {
                this.draftProfile = c
                    ? c.createDefaultSeriesProfileV4(u.generateId('series'), 'Series Mới')
                    : {
                        profile_id: u.generateId('series'), series_name: 'Series Mới', version: '4.0',
                        output_name_template: '{series}_Tap{ep}_{title}.mp4',
                        ocr_zones: [], blur_zones: [], subtitle_style_preset: u.getBuiltinStylePresets()[0].style,
                        glossary: [], voice_cast: {}, audio_config: {},
                        continuity_memory: {characters: [], pronoun_matrix: [], episode_summaries: []},
                        style_note: '', created_at: '', updated_at: '',
                    };
            }
        }

        _renderDrawer() {
            const u = getUtils();
            const {el} = u;
            u.clearNode(this.drawerHeadEl);
            u.clearNode(this.drawerSubBarEl);
            u.clearNode(this.drawerTabsEl);
            u.clearNode(this.drawerBodyEl);
            u.clearNode(this.drawerFootEl);

            this.drawerHeadEl.appendChild(el('div', {className: 'v4-drawer-title-wrap'}, [
                el('h2', {text: 'Quản lý Hồ sơ Series & Style Preset'}),
                el('span', {className: 'v4-muted', text: 'series_profile.json · Đồng bộ xuyên tập'}),
            ]));
            this.drawerHeadEl.appendChild(el('button', {
                type: 'button', className: 'v4-icon-close', text: '×',
                attrs: {'aria-label': 'Đóng hộp thoại'}, on: {click: () => this.closeDrawer()},
            }));

            // CRUD selector bar
            const profileSelect = el('select', {
                className: 'v4-select',
                attrs: {'aria-label': 'Chọn hồ sơ để chỉnh sửa'},
                on: {change: () => {
                    this.selectedProfileId = profileSelect.value;
                    this._loadDraft(this.selectedProfileId);
                    this._renderHeaderSelector();
                    this._renderDrawer();
                }},
            }, this.profiles.map(p => el('option', {
                value: p.profile_id, text: p.series_name, selected: p.profile_id === this.draftProfile?.profile_id,
            })));

            this.drawerSubBarEl.appendChild(profileSelect);
            this.drawerSubBarEl.appendChild(el('button', {
                type: 'button', className: 'v4-btn-ghost v4-btn-xs', text: '+ Tạo mới',
                on: {click: () => this._createNewProfile()},
            }));
            this.drawerSubBarEl.appendChild(el('button', {
                type: 'button', className: 'v4-btn-ghost v4-btn-xs', text: 'Nhân bản',
                on: {click: () => this._duplicateCurrentProfile()},
            }));
            this.drawerSubBarEl.appendChild(el('button', {
                type: 'button', className: 'v4-btn-danger v4-btn-xs', text: 'Xóa',
                disabled: this.profiles.length <= 1,
                on: {click: () => this._deleteCurrentProfile()},
            }));

            // Tabs
            const tabs = [
                {id: 'overview', label: 'Tổng quan & Vùng'},
                {id: 'style', label: 'Style Preset'},
                {id: 'glossary', label: `Thuật ngữ (${this.draftProfile?.glossary?.length || 0})`},
                {id: 'continuity', label: 'Trí nhớ xuyên tập'},
            ];
            for (const tab of tabs) {
                this.drawerTabsEl.appendChild(el('button', {
                    type: 'button',
                    className: `v4-tab-btn${this.activeTab === tab.id ? ' is-active' : ''}`,
                    role: 'tab',
                    text: tab.label,
                    attrs: {'aria-selected': String(this.activeTab === tab.id)},
                    on: {click: () => { this.activeTab = tab.id; this._renderDrawer(); }},
                }));
            }

            if (this.activeTab === 'overview') this._renderOverviewTab();
            else if (this.activeTab === 'style') this._renderStyleTab();
            else if (this.activeTab === 'glossary') this._renderGlossaryTab();
            else this._renderContinuityTab();

            // Footer
            this.drawerFootEl.appendChild(el('button', {
                type: 'button', className: 'v4-btn-ghost v4-btn-sm', text: 'Đóng',
                on: {click: () => this.closeDrawer()},
            }));
            this.drawerFootEl.appendChild(el('div', {className: 'v4-toolbar-group'}, [
                el('button', {
                    type: 'button', className: 'v4-btn-secondary v4-btn-sm', text: 'Lưu & Áp dụng cho Tập hiện tại',
                    disabled: !this.currentProject,
                    on: {click: async () => {
                        const saved = await this._saveCurrentProfile();
                        if (saved) {
                            this.selectedProfileId = saved.profile_id;
                            await this.applySelectedProfile();
                        }
                    }},
                }),
                el('button', {
                    type: 'button', className: 'v4-btn-primary v4-btn-sm', text: 'Lưu Hồ sơ Series',
                    on: {click: () => this._saveCurrentProfile()},
                }),
            ]));
        }

        _renderOverviewTab() {
            const u = getUtils();
            const {el} = u;
            const d = this.draftProfile;

            const nameInput = el('input', {
                type: 'text', className: 'v4-input', value: d.series_name || '',
                on: {input: () => { d.series_name = nameInput.value; }},
            });
            const tplInput = el('input', {
                type: 'text', className: 'v4-input v4-mono', value: d.output_name_template || '{series}_Tap{ep}_{title}.mp4',
                on: {input: () => { d.output_name_template = tplInput.value; updatePreview(); }},
            });
            const tplPreview = el('div', {className: 'v4-mono-preview'});
            const updatePreview = () => {
                const res = u.formatOutputFilename(d.output_name_template, {
                    series: d.series_name || 'Series', ep: this.currentProject?.episode_number || 1,
                    title: 'TapMoi', preset: d.subtitle_style_preset?.preset_id || 'default',
                });
                tplPreview.textContent = `Xem trước tên file: ${res.filename}`;
            };
            updatePreview();

            const noteInput = el('textarea', {
                className: 'v4-textarea', rows: 3, value: d.style_note || '',
                placeholder: 'Ghi chú văn phong dịch thuật (tiên hiệp, hiện đại, hài hước...)',
                on: {input: () => { d.style_note = noteInput.value; }},
            });

            this.drawerBodyEl.appendChild(el('div', {className: 'v4-form-stack'}, [
                el('label', {className: 'v4-field'}, [el('span', {text: 'Tên Series'}), nameInput]),
                el('label', {className: 'v4-field'}, [
                    el('span', {text: 'Mẫu tên file mặc định (hợp lệ cho series_profile.json: {series}, {ep}, {title})'}),
                    tplInput,
                    tplPreview,
                ]),
                el('label', {className: 'v4-field'}, [el('span', {text: 'Ghi chú văn phong AI'}), noteInput]),
                el('div', {className: 'v4-info-card'}, [
                    el('strong', {text: 'Dữ liệu gắn trong Hồ sơ này'}),
                    el('p', {text: `${d.ocr_zones?.length || 0} vùng OCR · ${d.blur_zones?.length || 0} vùng Blur · ${Object.keys(d.voice_cast || {}).length} giọng nhân vật · Style "${d.subtitle_style_preset?.name || 'Mặc định'}"`}),
                    el('button', {
                        type: 'button', className: 'v4-btn-secondary v4-btn-xs',
                        text: '↙ Lấy Vùng OCR/Blur & Phân vai từ Tập hiện tại',
                        disabled: !this.currentProject,
                        on: {click: () => {
                            if (!this.currentProject) return;
                            d.ocr_zones = u.deepClone(this.currentProject.ocr_zones || []);
                            d.blur_zones = u.deepClone(this.currentProject.blur_zones || []);
                            d.voice_cast = u.deepClone(this.currentProject.voice_cast || {});
                            d.audio_config = u.deepClone(this.currentProject.audio_config || d.audio_config);
                            this.onNotify?.('Đã đồng bộ Vùng OCR/Blur & Voice Cast từ tập hiện tại vào bản nháp.', 'ok');
                            this._renderDrawer();
                        }},
                    }),
                ]),
            ]));
        }

        _renderStyleTab() {
            const u = getUtils();
            const {el} = u;
            const style = this.draftProfile.subtitle_style_preset;

            const previewStage = el('div', {className: 'v4-style-preview-stage'});
            const refreshPreview = () => {
                u.clearNode(previewStage);
                const zo = getZoneOverlayMod();
                const sample = 'Ba mươi năm Hà Đông, ba mươi năm Hà Tây!';
                const kw = [{word: 'Hà Đông', style_tag: 'emphasis', color: style.highlight_color, start_char: 13, end_char: 20}];
                if (zo && typeof zo.renderSafeSubtitleNode === 'function') {
                    previewStage.appendChild(zo.renderSafeSubtitleNode(sample, style, kw));
                } else {
                    previewStage.appendChild(el('span', {text: sample}));
                }
                this.onStylePreview?.(u.deepClone(style));
            };
            refreshPreview();

            // 5 Preset cards
            const presetGrid = el('div', {className: 'v4-preset-grid'}, this.stylePresets.map(preset => {
                const active = preset.preset_id === style.preset_id;
                return el('button', {
                    type: 'button',
                    className: `v4-preset-card${active ? ' is-active' : ''}`,
                    on: {click: () => {
                        this.draftProfile.subtitle_style_preset = u.deepClone(preset.style);
                        if (Array.isArray(preset.blur_zone_template) && preset.blur_zone_template.length && !this.draftProfile.blur_zones.length) {
                            this.draftProfile.blur_zones = u.deepClone(preset.blur_zone_template);
                        }
                        this._renderDrawer();
                        this.onStylePreview?.(u.deepClone(this.draftProfile.subtitle_style_preset));
                    }},
                }, [
                    el('strong', {text: preset.name}),
                    el('small', {text: preset.description || `${preset.style.font} ${preset.style.size}px`}),
                    el('div', {className: 'v4-preset-swatches'}, [
                        el('i', {style: {backgroundColor: preset.style.primary_color}}),
                        el('i', {style: {backgroundColor: preset.style.highlight_color}}),
                        el('i', {style: {backgroundColor: preset.style.outline_color}}),
                    ]),
                ]);
            }));

            const fontSelect = el('select', {
                className: 'v4-select',
                on: {change: () => { style.font = fontSelect.value; refreshPreview(); }},
            }, FONT_CHOICES.map(f => el('option', {value: f, text: f, selected: f === style.font})));

            const sizeInput = el('input', {
                type: 'number', className: 'v4-input v4-mono', min: 12, max: 160, step: 1, value: style.size,
                on: {input: () => { style.size = Math.round(u.clamp(sizeInput.value, 8, 300)); refreshPreview(); }},
            });

            const colorField = (label, key) => {
                const inp = el('input', {
                    type: 'color', className: 'v4-color-input', value: style[key] || '#ffffff',
                    on: {input: () => { style[key] = inp.value; refreshPreview(); }},
                });
                return el('label', {className: 'v4-color-field'}, [el('span', {text: label}), inp]);
            };

            const outlineInput = el('input', {
                type: 'range', className: 'v4-range', min: 0, max: 12, step: 0.5, value: style.outline,
                on: {input: () => { style.outline = Number(outlineInput.value); refreshPreview(); }},
            });
            const shadowInput = el('input', {
                type: 'range', className: 'v4-range', min: 0, max: 10, step: 0.5, value: style.shadow,
                on: {input: () => { style.shadow = Number(shadowInput.value); refreshPreview(); }},
            });
            const animSelect = el('select', {
                className: 'v4-select',
                on: {change: () => { style.pop_in_animation = animSelect.value; refreshPreview(); }},
            }, Object.entries(POP_IN_LABELS).map(([k, v]) => el('option', {value: k, text: v, selected: k === style.pop_in_animation})));

            const borderSelect = el('select', {
                className: 'v4-select',
                on: {change: () => { style.border_style = borderSelect.value; refreshPreview(); }},
            }, Object.entries(BORDER_LABELS).map(([k, v]) => el('option', {value: k, text: v, selected: k === style.border_style})));

            const caseSelect = el('select', {
                className: 'v4-select',
                on: {change: () => { style.case_mode = caseSelect.value; refreshPreview(); }},
            }, Object.entries(CASE_LABELS).map(([k, v]) => el('option', {value: k, text: v, selected: k === style.case_mode})));

            const alignSelect = el('select', {
                className: 'v4-select',
                on: {change: () => { style.alignment = Number(alignSelect.value); refreshPreview(); }},
            }, [
                el('option', {value: '2', text: 'Dưới - Giữa (2)', selected: Number(style.alignment) === 2}),
                el('option', {value: '5', text: 'Giữa khung (5)', selected: Number(style.alignment) === 5}),
                el('option', {value: '8', text: 'Trên - Giữa (8)', selected: Number(style.alignment) === 8}),
            ]);

            const ioRow = el('div', {className: 'v4-toolbar-group'}, [
                el('button', {
                    type: 'button', className: 'v4-btn-ghost v4-btn-xs', text: '📥 Nhập Preset JSON',
                    on: {click: () => this._importStyleJson()},
                }),
                el('button', {
                    type: 'button', className: 'v4-btn-ghost v4-btn-xs', text: '📤 Xuất Preset JSON',
                    on: {click: () => this._exportStyleJson()},
                }),
            ]);

            const lab = modules.sakugaMotionLab;
            const styleDz = el('sakuga-dropzone', {
                attrs: {label: 'Thả Style Preset (.json) để nhập ngay', accept: 'application/json,.json'},
            });
            if (lab && typeof lab.configureSakugaDropzone === 'function') {
                lab.configureSakugaDropzone(styleDz, {
                    subText: 'Kéo thả file style_preset.json (chuẩn v4)',
                    demoName: 'donghua_gold.json',
                    onFile: async (file, name) => {
                        if (!file || typeof file.text !== 'function') {
                            this.onNotify?.(`Đã thử thả mẫu preset "${name}".`, 'info');
                            return;
                        }
                        const text = await file.text();
                        const parsed = parseAndValidateStylePresetJson(text);
                        if (!parsed.ok) {
                            this.onNotify?.(parsed.errors[0]?.message || 'File Style Preset JSON không hợp lệ.', 'error');
                            return;
                        }
                        this.draftProfile.subtitle_style_preset = u.deepClone(parsed.preset.style);
                        this._renderDrawer();
                        this.onNotify?.(`Đã nhập Style Preset "${parsed.preset.name}" qua Crater Dropzone!`, 'ok');
                    },
                });
            }

            this.drawerBodyEl.appendChild(el('div', {className: 'v4-form-stack'}, [
                el('div', {className: 'v4-row-between'}, [
                    el('strong', {text: 'Chọn nhanh Style Preset (5 mẫu có sẵn)'}),
                    ioRow,
                ]),
                presetGrid,
                el('div', {className: 'sk-center-stage'}, [styleDz]),
                el('div', {className: 'v4-field'}, [el('span', {text: 'Xem trước phụ đề trực tiếp'}), previewStage]),
                el('div', {className: 'v4-grid-2'}, [
                    el('label', {className: 'v4-field'}, [el('span', {text: 'Font chữ'}), fontSelect]),
                    el('label', {className: 'v4-field'}, [el('span', {text: 'Cỡ chữ (px)'}), sizeInput]),
                    el('label', {className: 'v4-field'}, [el('span', {text: 'Hiệu ứng Pop-in'}), animSelect]),
                    el('label', {className: 'v4-field'}, [el('span', {text: 'Kiểu viền / nền'}), borderSelect]),
                    el('label', {className: 'v4-field'}, [el('span', {text: 'Kiểu chữ'}), caseSelect]),
                    el('label', {className: 'v4-field'}, [el('span', {text: 'Vị trí căn lề'}), alignSelect]),
                ]),
                el('div', {className: 'v4-colors-row'}, [
                    colorField('Màu chữ', 'primary_color'),
                    colorField('Nhấn từ khóa', 'highlight_color'),
                    colorField('Màu viền', 'outline_color'),
                    colorField('Màu bóng', 'shadow_color'),
                    colorField('Màu nền hộp', 'back_color'),
                ]),
                el('div', {className: 'v4-grid-2'}, [
                    el('label', {className: 'v4-field'}, [el('span', {text: `Độ dày viền (${style.outline})`}), outlineInput]),
                    el('label', {className: 'v4-field'}, [el('span', {text: `Độ đổ bóng (${style.shadow})`}), shadowInput]),
                ]),
            ]));
        }

        _renderGlossaryTab() {
            const u = getUtils();
            const {el} = u;
            const d = this.draftProfile;
            if (!Array.isArray(d.glossary)) d.glossary = [];

            const searchInput = el('input', {
                type: 'search', className: 'v4-input', placeholder: 'Tìm thuật ngữ gốc hoặc bản dịch...',
                value: this._glossaryQuery,
                on: {input: () => { this._glossaryQuery = searchInput.value; this._renderDrawer(); }},
            });

            const addSource = el('input', {type: 'text', className: 'v4-input', placeholder: 'Từ gốc (VD: 萧炎)'});
            const addTarget = el('input', {type: 'text', className: 'v4-input', placeholder: 'Bản dịch (VD: Tiêu Viêm)'});
            const addCat = el('select', {className: 'v4-select'}, [
                el('option', {value: 'character', text: 'Nhân vật'}),
                el('option', {value: 'term', text: 'Thuật ngữ'}),
                el('option', {value: 'place', text: 'Địa danh'}),
                el('option', {value: 'skill', text: 'Chiêu thức'}),
            ]);
            const addNote = el('input', {type: 'text', className: 'v4-input', placeholder: 'Ghi chú ngữ cảnh...'});

            const addRow = el('div', {className: 'v4-glossary-add-grid'}, [
                addSource, addTarget, addCat, addNote,
                el('button', {
                    type: 'button', className: 'v4-btn-primary v4-btn-xs', text: '+ Thêm',
                    on: {click: () => {
                        const s = addSource.value.trim();
                        const t = addTarget.value.trim();
                        if (!s || !t) { this.onNotify?.('Nhập đủ từ gốc và bản dịch.', 'warn'); return; }
                        if (d.glossary.some(g => g.source.toLowerCase() === s.toLowerCase())) {
                            this.onNotify?.(`Thuật ngữ "${s}" đã tồn tại.`, 'warn');
                            return;
                        }
                        d.glossary.push({source: s, target: t, category: addCat.value, note: addNote.value.trim()});
                        this._renderDrawer();
                    }},
                }),
            ]);

            const q = this._glossaryQuery.trim().toLowerCase();
            const filtered = d.glossary
                .map((term, origIndex) => ({term, origIndex}))
                .filter(({term}) => !q || term.source.toLowerCase().includes(q) || term.target.toLowerCase().includes(q) || (term.note || '').toLowerCase().includes(q));

            const list = el('div', {className: 'v4-glossary-list'}, filtered.length ? filtered.map(({term, origIndex}) => {
                const sInp = el('input', {type: 'text', className: 'v4-input v4-input-compact', value: term.source, on: {change: () => { term.source = sInp.value.trim(); }}});
                const tInp = el('input', {type: 'text', className: 'v4-input v4-input-compact', value: term.target, on: {change: () => { term.target = tInp.value.trim(); }}});
                const nInp = el('input', {type: 'text', className: 'v4-input v4-input-compact', value: term.note || '', on: {change: () => { term.note = nInp.value.trim(); }}});
                return el('div', {className: 'v4-glossary-row'}, [
                    sInp, tInp,
                    el('span', {className: 'v4-mini-badge', text: term.category || 'term'}),
                    nInp,
                    el('button', {
                        type: 'button', className: 'v4-btn-danger v4-btn-xs', text: '×',
                        attrs: {'aria-label': `Xóa thuật ngữ ${term.source}`},
                        on: {click: () => { d.glossary.splice(origIndex, 1); this._renderDrawer(); }},
                    }),
                ]);
            }) : [el('p', {className: 'v4-empty-hint', text: 'Không có thuật ngữ phù hợp.'})]);

            const lab = modules.sakugaMotionLab;
            const glossaryDz = el('sakuga-dropzone', {
                attrs: {label: 'Thả từ điển Glossary (.csv / .json)', accept: '.csv,.json,text/csv,application/json'},
            });
            if (lab && typeof lab.configureSakugaDropzone === 'function') {
                lab.configureSakugaDropzone(glossaryDz, {
                    subText: 'Kéo thả file CSV / JSON từ điển nhân vật',
                    demoName: 'glossary_series.csv',
                    onFile: async (file, name) => {
                        if (!file || typeof file.text !== 'function') {
                            this.onNotify?.(`Đã thử thả mẫu từ điển "${name}".`, 'info');
                            return;
                        }
                        try {
                            const txt = await file.text();
                            const imported = String(name || '').toLowerCase().endsWith('.json')
                                ? parseJsonGlossary(txt)
                                : u.parseCsvGlossary(txt);
                            const existingKeys = new Set(d.glossary.map(g => g.source.toLowerCase()));
                            let added = 0;
                            for (const item of imported) {
                                if (!existingKeys.has(item.source.toLowerCase())) {
                                    d.glossary.push(item);
                                    existingKeys.add(item.source.toLowerCase());
                                    added += 1;
                                }
                            }
                            this._renderDrawer();
                            this.onNotify?.(`Đã nhập ${added} thuật ngữ từ "${name}" qua Crater Dropzone.`, 'ok');
                        } catch (err) {
                            this.onNotify?.(err?.message || 'Không đọc được file từ điển.', 'error');
                        }
                    },
                });
            }

            this.drawerBodyEl.appendChild(el('div', {className: 'v4-form-stack'}, [
                el('div', {className: 'v4-row-between'}, [
                    searchInput,
                    el('div', {className: 'v4-toolbar-group'}, [
                        el('button', {type: 'button', className: 'v4-btn-ghost v4-btn-xs', text: 'Nhập CSV/JSON', on: {click: () => this._importGlossary()}}),
                        el('button', {type: 'button', className: 'v4-btn-ghost v4-btn-xs', text: 'Xuất CSV', on: {click: () => this._exportGlossary('csv')}}),
                        el('button', {type: 'button', className: 'v4-btn-ghost v4-btn-xs', text: 'Xuất JSON', on: {click: () => this._exportGlossary('json')}}),
                    ]),
                ]),
                el('div', {className: 'sk-center-stage'}, [glossaryDz]),
                addRow,
                list,
            ]));
        }

        _renderContinuityTab() {
            const u = getUtils();
            const {el} = u;
            const mem = this.draftProfile.continuity_memory || (this.draftProfile.continuity_memory = {characters: [], pronoun_matrix: [], episode_summaries: []});

            // 1. Characters
            const charList = el('div', {className: 'v4-sub-list'}, (mem.characters || []).map((ch, idx) => {
                const nameInp = el('input', {type: 'text', className: 'v4-input v4-input-compact', value: ch.name, on: {change: () => { ch.name = nameInp.value.trim(); }}});
                const aliasInp = el('input', {
                    type: 'text', className: 'v4-input v4-input-compact',
                    value: (ch.aliases || []).join(', '), placeholder: 'Biệt danh (cách bằng dấu phẩy)',
                    on: {change: () => { ch.aliases = aliasInp.value.split(',').map(s => s.trim()).filter(Boolean); }},
                });
                const genderSel = el('select', {className: 'v4-select v4-input-compact', on: {change: () => { ch.gender = genderSel.value; }}}, [
                    el('option', {value: 'male', text: 'Nam', selected: ch.gender === 'male'}),
                    el('option', {value: 'female', text: 'Nữ', selected: ch.gender === 'female'}),
                    el('option', {value: 'unknown', text: 'Chưa rõ', selected: ch.gender === 'unknown'}),
                ]);
                const spkInp = el('input', {type: 'text', className: 'v4-input v4-input-compact v4-mono', value: ch.speaker_id || '', placeholder: 'SPK_01', on: {change: () => { ch.speaker_id = spkInp.value.trim() || null; }}});
                const roleInp = el('input', {type: 'text', className: 'v4-input v4-input-compact', value: ch.role_note || '', placeholder: 'Mô tả vai trò...', on: {change: () => { ch.role_note = roleInp.value.trim(); }}});
                return el('div', {className: 'v4-continuity-row'}, [
                    nameInp, aliasInp, genderSel, spkInp, roleInp,
                    el('button', {type: 'button', className: 'v4-btn-danger v4-btn-xs', text: '×', on: {click: () => { mem.characters.splice(idx, 1); this._renderDrawer(); }}}),
                ]);
            }));

            // 2. Pronoun Matrix (A -> B)
            const pronounList = el('div', {className: 'v4-sub-list'}, (mem.pronoun_matrix || []).map((rule, idx) => {
                const spk = el('input', {type: 'text', className: 'v4-input v4-input-compact', value: rule.speaker, placeholder: 'Người nói (A)', on: {change: () => { rule.speaker = spk.value.trim(); }}});
                const lst = el('input', {type: 'text', className: 'v4-input v4-input-compact', value: rule.listener, placeholder: 'Người nghe (B)', on: {change: () => { rule.listener = lst.value.trim(); }}});
                const selfP = el('input', {type: 'text', className: 'v4-input v4-input-compact', value: rule.self_pronoun, placeholder: 'Tự xưng', on: {change: () => { rule.self_pronoun = selfP.value.trim(); }}});
                const addrP = el('input', {type: 'text', className: 'v4-input v4-input-compact', value: rule.address_pronoun, placeholder: 'Gọi B là', on: {change: () => { rule.address_pronoun = addrP.value.trim(); }}});
                const tone = el('input', {type: 'text', className: 'v4-input v4-input-compact', value: rule.tone_note || '', placeholder: 'Sắc thái', on: {change: () => { rule.tone_note = tone.value.trim(); }}});
                return el('div', {className: 'v4-pronoun-row'}, [
                    spk, el('span', {className: 'v4-arrow-sep', text: '→'}), lst, selfP, addrP, tone,
                    el('button', {type: 'button', className: 'v4-btn-danger v4-btn-xs', text: '×', on: {click: () => { mem.pronoun_matrix.splice(idx, 1); this._renderDrawer(); }}}),
                ]);
            }));

            // 3. Episode Summaries (max 10 rolling window)
            const epList = el('div', {className: 'v4-sub-list'}, (mem.episode_summaries || []).map((ep, idx) => {
                const titleInp = el('input', {type: 'text', className: 'v4-input v4-input-compact', value: ep.title || '', on: {change: () => { ep.title = titleInp.value.trim(); }}});
                const sumInp = el('textarea', {className: 'v4-textarea', rows: 2, value: ep.summary || '', on: {change: () => { ep.summary = sumInp.value.trim(); }}});
                return el('div', {className: 'v4-ep-summary-card'}, [
                    el('div', {className: 'v4-row-between'}, [
                        el('strong', {text: `Tập ${ep.episode_number}`}),
                        titleInp,
                        el('button', {type: 'button', className: 'v4-btn-danger v4-btn-xs', text: '×', on: {click: () => { mem.episode_summaries.splice(idx, 1); this._renderDrawer(); }}}),
                    ]),
                    sumInp,
                ]);
            }));

            this.drawerBodyEl.appendChild(el('div', {className: 'v4-form-stack'}, [
                el('div', {className: 'v4-row-between'}, [
                    el('strong', {text: `Nhân vật đã nhớ (${mem.characters.length})`}),
                    el('button', {
                        type: 'button', className: 'v4-btn-ghost v4-btn-xs', text: '+ Thêm nhân vật',
                        on: {click: () => {
                            mem.characters.push({character_id: u.generateId('char'), name: 'Nhân vật mới', aliases: [], gender: 'unknown', speaker_id: null, role_note: ''});
                            this._renderDrawer();
                        }},
                    }),
                ]),
                charList,
                el('div', {className: 'v4-row-between'}, [
                    el('strong', {text: `Ma trận xưng hô A → B (${mem.pronoun_matrix.length})`}),
                    el('button', {
                        type: 'button', className: 'v4-btn-ghost v4-btn-xs', text: '+ Thêm quy tắc xưng hô',
                        on: {click: () => {
                            mem.pronoun_matrix.push({speaker: 'Nhân vật A', listener: 'Nhân vật B', self_pronoun: 'ta', address_pronoun: 'ngươi', tone_note: ''});
                            this._renderDrawer();
                        }},
                    }),
                ]),
                pronounList,
                el('div', {className: 'v4-row-between'}, [
                    el('strong', {text: `Tóm tắt các tập gần nhất (${mem.episode_summaries.length}/10 tập)`}),
                    el('button', {
                        type: 'button', className: 'v4-btn-secondary v4-btn-xs', text: '↻ Đồng bộ từ tập hiện tại',
                        disabled: !this.currentProject || !this.api,
                        on: {click: () => this._syncContinuityFromCurrentProject()},
                    }),
                ]),
                epList,
            ]));
        }

        async _createNewProfile() {
            const c = getContracts();
            const u = getUtils();
            const created = c
                ? c.createDefaultSeriesProfileV4(u.generateId('series'), `Series Mới ${this.profiles.length + 1}`)
                : {profile_id: u.generateId('series'), series_name: `Series Mới ${this.profiles.length + 1}`, version: '4.0', output_name_template: '{series}_Tap{ep}_{title}.mp4', ocr_zones: [], blur_zones: [], subtitle_style_preset: u.getBuiltinStylePresets()[0].style, glossary: [], voice_cast: {}, audio_config: {}, continuity_memory: {characters: [], pronoun_matrix: [], episode_summaries: []}, style_note: '', created_at: '', updated_at: ''};
            if (this.api?.createSeriesProfile) {
                try {
                    const res = await this.api.createSeriesProfile(created);
                    const saved = res.series_profile || created;
                    this.profiles.push(saved);
                    this.selectedProfileId = saved.profile_id;
                    this.draftProfile = u.deepClone(saved);
                    this._renderHeaderSelector();
                    this._renderDrawer();
                    this.onProfilesChanged?.(this.profiles);
                    this.onNotify?.(`Đã tạo Hồ sơ "${saved.series_name}".`, 'ok');
                } catch (err) {
                    this.onNotify?.(err?.message || 'Không tạo được Hồ sơ.', 'error');
                }
            }
        }

        async _duplicateCurrentProfile() {
            if (!this.draftProfile) return;
            const copy = duplicateSeriesProfile(this.draftProfile);
            if (this.api?.createSeriesProfile) {
                try {
                    const res = await this.api.createSeriesProfile(copy);
                    const saved = res.series_profile || copy;
                    this.profiles.push(saved);
                    this.selectedProfileId = saved.profile_id;
                    this.draftProfile = getUtils().deepClone(saved);
                    this._renderHeaderSelector();
                    this._renderDrawer();
                    this.onProfilesChanged?.(this.profiles);
                    this.onNotify?.(`Đã nhân bản thành "${saved.series_name}".`, 'ok');
                } catch (err) {
                    this.onNotify?.(err?.message || 'Nhân bản Hồ sơ thất bại.', 'error');
                }
            }
        }

        async _deleteCurrentProfile() {
            if (!this.draftProfile || this.profiles.length <= 1) return;
            const id = this.draftProfile.profile_id;
            if (this.api?.deleteSeriesProfile) {
                try {
                    await this.api.deleteSeriesProfile(id);
                    this.profiles = this.profiles.filter(p => p.profile_id !== id);
                    this.selectedProfileId = this.profiles[0]?.profile_id || '';
                    this._loadDraft(this.selectedProfileId);
                    this._renderHeaderSelector();
                    this._renderDrawer();
                    this.onProfilesChanged?.(this.profiles);
                    this.onNotify?.('Đã xóa Hồ sơ Series.', 'info');
                } catch (err) {
                    this.onNotify?.(err?.message || 'Xóa Hồ sơ thất bại.', 'error');
                }
            }
        }

        async _saveCurrentProfile() {
            if (!this.draftProfile) return null;
            const c = getContracts();
            const d = this.draftProfile;
            // Keep rolling max-10 summary invariant
            if (d.continuity_memory && Array.isArray(d.continuity_memory.episode_summaries) && d.continuity_memory.episode_summaries.length > 10) {
                d.continuity_memory.episode_summaries = d.continuity_memory.episode_summaries.slice(-10);
            }
            if (c && typeof c.validateSeriesProfileV4 === 'function') {
                const check = c.validateSeriesProfileV4(d);
                if (!check.ok) {
                    this.onNotify?.(`Lỗi kiểm tra Hồ sơ: ${check.errors[0].field} — ${check.errors[0].message}`, 'error');
                    return null;
                }
            }
            if (!this.api) return d;
            try {
                const exists = this.profiles.some(p => p.profile_id === d.profile_id);
                const res = exists
                    ? await this.api.updateSeriesProfile(d.profile_id, d)
                    : await this.api.createSeriesProfile(d);
                const saved = res.series_profile || d;
                const idx = this.profiles.findIndex(p => p.profile_id === saved.profile_id);
                if (idx >= 0) this.profiles[idx] = saved; else this.profiles.push(saved);
                this.draftProfile = getUtils().deepClone(saved);
                this._renderHeaderSelector();
                this.onProfilesChanged?.(this.profiles);
                this.onNotify?.(`Đã lưu Hồ sơ "${saved.series_name}".`, 'ok');
                return saved;
            } catch (err) {
                this.onNotify?.(err?.message || 'Lưu Hồ sơ thất bại.', 'error');
                return null;
            }
        }

        async _syncContinuityFromCurrentProject() {
            if (!this.api || !this.draftProfile || !this.currentProject) return;
            try {
                const res = await this.api.syncSeriesContinuity(this.draftProfile.profile_id, this.currentProject.project_id);
                if (res && res.series_profile) {
                    this.draftProfile = getUtils().deepClone(res.series_profile);
                    const idx = this.profiles.findIndex(p => p.profile_id === res.series_profile.profile_id);
                    if (idx >= 0) this.profiles[idx] = res.series_profile;
                    this._renderDrawer();
                    this.onProfilesChanged?.(this.profiles);
                    this.onNotify?.('Đã đồng bộ Trí nhớ xuyên tập từ tập hiện tại.', 'ok');
                }
            } catch (err) {
                this.onNotify?.(err?.message || 'Đồng bộ trí nhớ thất bại.', 'error');
            }
        }

        async _exportStyleJson() {
            if (!this.draftProfile) return;
            const u = getUtils();
            const style = this.draftProfile.subtitle_style_preset;
            try {
                const jsonText = serializeStylePresetJson(style, {
                    presetId: style.preset_id,
                    name: style.name,
                    blurZones: this.draftProfile.blur_zones || [],
                });
                const safeName = `${u.slugifyId(style.name, 'style_preset')}.style_preset.json`;
                const out = await u.saveTextFile(safeName, jsonText, 'application/json', 'save_style_preset_file');
                if (out.saved) this.onNotify?.(`Đã xuất Style Preset: ${out.path || safeName}`, 'ok');
            } catch (err) {
                this.onNotify?.(err?.message || 'Xuất Style Preset thất bại.', 'error');
            }
        }

        async _importStyleJson() {
            const u = getUtils();
            const picked = await u.pickLocalFile({accept: '.json,application/json', readAsText: true, nativeMethod: 'choose_style_preset_file'});
            if (!picked || !picked.content) return;
            const res = parseAndValidateStylePresetJson(picked.content);
            if (!res.ok) {
                this.onNotify?.(`File Preset không hợp lệ: ${res.errors[0].field} (${res.errors[0].message})`, 'error');
                return;
            }
            const preset = res.preset;
            if (this.api?.importStylePreset) {
                try { await this.api.importStylePreset(preset); } catch (_) { /* keep local */ }
            }
            const existingIdx = this.stylePresets.findIndex(p => p.preset_id === preset.preset_id);
            if (existingIdx >= 0) this.stylePresets[existingIdx] = preset; else this.stylePresets.push(preset);
            this.draftProfile.subtitle_style_preset = u.deepClone(preset.style);
            this._renderDrawer();
            this.onStylePreview?.(u.deepClone(preset.style));
            this.onNotify?.(`Đã nhập Style Preset "${preset.name}".`, 'ok');
        }

        async _importGlossary() {
            const u = getUtils();
            const picked = await u.pickLocalFile({accept: '.csv,.json,text/csv,application/json', readAsText: true});
            if (!picked || !picked.content) return;
            try {
                const isJson = picked.name?.toLowerCase().endsWith('.json') || picked.content.trim().startsWith('[') || picked.content.trim().startsWith('{');
                const terms = isJson ? parseJsonGlossary(picked.content) : u.parseCsvGlossary(picked.content);
                if (!terms.length) {
                    this.onNotify?.('Không tìm thấy thuật ngữ hợp lệ trong file.', 'warn');
                    return;
                }
                const existing = new Set((this.draftProfile.glossary || []).map(g => g.source.toLowerCase()));
                let added = 0;
                for (const t of terms) {
                    if (!existing.has(t.source.toLowerCase())) {
                        this.draftProfile.glossary.push(t);
                        existing.add(t.source.toLowerCase());
                        added += 1;
                    }
                }
                this._renderDrawer();
                this.onNotify?.(`Đã nhập thêm ${added} thuật ngữ vào Glossary.`, 'ok');
            } catch (err) {
                this.onNotify?.(`Lỗi đọc file Glossary: ${err?.message || ''}`, 'error');
            }
        }

        async _exportGlossary(fmt) {
            const u = getUtils();
            const terms = this.draftProfile?.glossary || [];
            const slug = u.slugifyId(this.draftProfile?.series_name, 'glossary');
            if (fmt === 'csv') {
                const csv = u.serializeCsvGlossary(terms);
                await u.saveTextFile(`${slug}_glossary.csv`, csv, 'text/csv');
            } else {
                const json = JSON.stringify({series_name: this.draftProfile?.series_name || '', glossary: terms}, null, 2);
                await u.saveTextFile(`${slug}_glossary.json`, json, 'application/json');
            }
            this.onNotify?.(`Đã xuất ${terms.length} thuật ngữ (${fmt.toUpperCase()}).`, 'ok');
        }

        destroy() {
            if (this.backdropEl) this.backdropEl.remove();
            if (this.drawerEl) this.drawerEl.remove();
        }
    }

    modules.seriesProfileManager = Object.freeze({
        FONT_CHOICES,
        POP_IN_LABELS,
        CASE_LABELS,
        BORDER_LABELS,
        parseAndValidateStylePresetJson,
        serializeStylePresetJson,
        duplicateSeriesProfile,
        parseJsonGlossary,
        SeriesProfileManager,
    });
})();
