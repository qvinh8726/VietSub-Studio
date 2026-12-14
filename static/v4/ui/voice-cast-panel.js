/* VietSub Studio v4.0 — Multi-Voice Cast & Audio v2 Panel.
 * Manages per-speaker voice casting, acoustic diarization tags, side-by-side
 * Source vs Vietnamese voice preview, Voice Clone reference picker, AI auto-cast,
 * save-to-Series-Profile, and Audio v2 switches (Vocal Isolation, Hybrid Gating,
 * Sidechain Ducking, Auto-Shorten long cues).
 */
(() => {
    'use strict';

    const root = typeof window !== 'undefined' ? window : globalThis;
    const modules = root.VietSubV4UIModules || (root.VietSubV4UIModules = {});

    const VOICE_PROVIDERS = Object.freeze([
        {id: 'edge_tts', label: 'Edge TTS'},
        {id: 'capcut_internal', label: 'CapCut Internal'},
        {id: 'local_clone', label: 'Voice Clone (Local)'},
        {id: 'elevenlabs', label: 'ElevenLabs'},
        {id: 'azure_speech', label: 'Azure AI Speech'},
    ]);

    const PROVIDER_VOICES = Object.freeze({
        edge_tts: [
            {id: 'vi-VN-NamMinhNeural', label: 'Nam Minh (Nam chuẩn)'},
            {id: 'vi-VN-HoaiMyNeural', label: 'Hoài My (Nữ chuẩn)'},
        ],
        capcut_internal: [
            {id: 'BV074_streaming', label: 'Nam thanh niên (CapCut)'},
            {id: 'BV075_streaming', label: 'Nữ dịu dàng (CapCut)'},
            {id: 'BV421_streaming', label: 'Chibi / Vui nhộn (CapCut)'},
        ],
        local_clone: [
            {id: 'duoc_lao_clone', label: 'Mẫu Clone · Lão giả'},
            {id: 'tieu_viem_clone', label: 'Mẫu Clone · Nam chính'},
            {id: 'custom_clone_01', label: 'Mẫu Clone tùy chỉnh'},
        ],
        elevenlabs: [
            {id: 'JBFqnCBsd6RMkjVDRZzb', label: 'George · Trầm ấm'},
            {id: 'EXAVITQu4vr4xnSDxMaL', label: 'Sarah · Tự nhiên'},
        ],
        azure_speech: [
            {id: 'vi-VN-NamMinhNeural', label: 'Azure Nam Minh'},
            {id: 'vi-VN-HoaiMyNeural', label: 'Azure Hoài My'},
        ],
    });

    const ACOUSTIC_TAGS = Object.freeze(['Nam trầm', 'Nam trẻ', 'Nữ', 'Chibi', 'Lão giả', 'Trung tính']);

    function getUtils() { return modules.utils; }

    /** Infer a human-friendly acoustic diarization tag from speaker cast & character metadata. */
    function inferAcousticTag(speakerId, characterName, castEntry, seriesProfile) {
        const charInfo = seriesProfile?.continuity_memory?.characters?.find(
            c => c.speaker_id === speakerId || (characterName && c.name === characterName)
        );
        const pitch = Number(castEntry?.pitch ?? 0);
        const nameLower = String(characterName || '').toLowerCase();
        if (pitch >= 4 || /chibi|bé|tiểu bảo|nhóc/.test(nameLower)) return 'Chibi';
        if (charInfo?.gender === 'female' || /nhi|nữ|cô|tỷ|muội|hoài my|hoaimy/.test(nameLower + ' ' + (castEntry?.voice_id || '').toLowerCase())) {
            return 'Nữ';
        }
        if (pitch <= -1.5 || /lão|sư phụ|trưởng lão|đế/.test(nameLower)) return 'Nam trầm';
        if (charInfo?.gender === 'male') return 'Nam trẻ';
        return pitch < 0 ? 'Nam trầm' : 'Trung tính';
    }

    /** Extract normalized speaker rows from ProjectV4 cues + voice_cast. */
    function buildSpeakerRows(project, seriesProfile = null) {
        if (!project) return [];
        const map = new Map();
        const cues = Array.isArray(project.cues) ? project.cues : [];
        const cast = project.voice_cast || {};

        for (const cue of cues) {
            const spkId = cue.speaker_id || 'SPK_01';
            if (!map.has(spkId)) {
                map.set(spkId, {
                    speakerId: spkId,
                    characterName: cue.character_name || '',
                    cueCount: 0,
                    firstCue: cue,
                    sampleText: cue.translated_text || cue.raw_text || '',
                });
            }
            const entry = map.get(spkId);
            entry.cueCount += 1;
            if (!entry.characterName && cue.character_name) entry.characterName = cue.character_name;
            if (!entry.sampleText && (cue.translated_text || cue.raw_text)) {
                entry.sampleText = cue.translated_text || cue.raw_text;
            }
        }

        for (const spkId of Object.keys(cast)) {
            if (!map.has(spkId)) {
                map.set(spkId, {
                    speakerId: spkId,
                    characterName: '',
                    cueCount: 0,
                    firstCue: null,
                    sampleText: '(Chưa gán câu thoại)',
                });
            }
        }

        const rows = [];
        for (const row of map.values()) {
            const existingCast = cast[row.speakerId] || {
                voice_id: 'vi-VN-NamMinhNeural',
                provider: 'edge_tts',
                pitch: 0.0,
                rate: 1.0,
                volume_db: 0.0,
                clone_ref_audio_path: '',
            };
            const charFromSeries = seriesProfile?.continuity_memory?.characters?.find(c => c.speaker_id === row.speakerId);
            const charName = row.characterName || charFromSeries?.name || row.speakerId;
            rows.push({
                ...row,
                characterName: charName,
                cast: {...existingCast},
                acousticTag: inferAcousticTag(row.speakerId, charName, existingCast, seriesProfile),
            });
        }
        return rows.sort((a, b) => a.speakerId.localeCompare(b.speakerId));
    }

    /** Suggest voice cast defaults automatically after AI Diarization. */
    function autoAssignVoicesForRows(rows, existingCast = {}) {
        const nextCast = {...getUtils().deepClone(existingCast)};
        const defaults = [
            {provider: 'edge_tts', voice_id: 'vi-VN-NamMinhNeural', pitch: 0.0, rate: 1.05, volume_db: 0.0},
            {provider: 'edge_tts', voice_id: 'vi-VN-NamMinhNeural', pitch: -2.0, rate: 0.95, volume_db: 0.5},
            {provider: 'edge_tts', voice_id: 'vi-VN-HoaiMyNeural', pitch: 1.0, rate: 1.0, volume_db: 0.0},
            {provider: 'capcut_internal', voice_id: 'BV421_streaming', pitch: 3.0, rate: 1.1, volume_db: 0.0},
        ];
        rows.forEach((row, idx) => {
            if (nextCast[row.speakerId]?.voice_id) return;
            const preset = row.acousticTag === 'Nữ'
                ? defaults[2]
                : row.acousticTag === 'Chibi'
                    ? defaults[3]
                    : row.acousticTag === 'Nam trầm'
                        ? defaults[1]
                        : defaults[idx % defaults.length];
            nextCast[row.speakerId] = {
                voice_id: preset.voice_id,
                provider: preset.provider,
                pitch: preset.pitch,
                rate: preset.rate,
                volume_db: preset.volume_db,
                clone_ref_audio_path: '',
            };
        });
        return nextCast;
    }

    class VoiceCastPanel {
        constructor(container, options = {}) {
            this.container = container;
            this.api = options.api || null;
            this.bus = options.bus || null;
            this.onProjectUpdate = options.onProjectUpdate || null;
            this.onSaveToSeries = options.onSaveToSeries || null;
            this.onSeek = options.onSeek || null;
            this.onNotify = options.onNotify || null;

            this.project = null;
            this.seriesProfile = null;
            this.autoShortenEnabled = true;
            this._acousticOverrides = new Map();
            this._audioEl = null;
            this._audioUrl = '';
            this._saveTimer = null;

            this._buildShell();
        }

        _buildShell() {
            const {el} = getUtils();
            this.rootEl = el('section', {className: 'v4-panel v4-voice-panel', attrs: {'aria-label': 'Bảng phân vai giọng đọc và cấu hình âm thanh v2'}});
            this.headerBar = el('div', {className: 'v4-panel-toolbar'});
            this.audioSwitchesEl = el('div', {className: 'v4-audio-switches'});
            this.listEl = el('div', {className: 'v4-voice-list'});

            this.rootEl.appendChild(this.headerBar);
            this.rootEl.appendChild(this.audioSwitchesEl);
            this.rootEl.appendChild(this.listEl);

            if (this.container) {
                getUtils().clearNode(this.container);
                this.container.appendChild(this.rootEl);
            }
        }

        setProject(project, seriesProfile = null) {
            this.project = project ? getUtils().deepClone(project) : null;
            this.seriesProfile = seriesProfile ? getUtils().deepClone(seriesProfile) : null;
            this.render();
        }

        render() {
            const u = getUtils();
            const {el} = u;
            u.clearNode(this.headerBar);
            u.clearNode(this.audioSwitchesEl);
            u.clearNode(this.listEl);

            if (!this.project) {
                this.listEl.appendChild(el('p', {className: 'v4-empty-hint', text: 'Chọn hoặc tạo một project để phân vai giọng đọc.'}));
                return;
            }

            // 1. Top action toolbar (Sakuga VFX v2 primary & secondary buttons)
            const lab = modules.sakugaMotionLab;
            const autoCastBtn = lab
                ? lab.createSakugaButton({
                    text: '✦ AI Tự phân vai',
                    variant: 'primary',
                    onClick: async btn => {
                        await this.runAutoCast();
                        if (typeof btn.done === 'function') btn.done(1.6);
                    },
                })
                : el('button', {
                    type: 'button', className: 'v4-btn-primary v4-btn-sm', text: '✦ AI Tự phân vai',
                    on: {click: () => this.runAutoCast()},
                });
            const saveSeriesBtn = lab
                ? lab.createSakugaButton({
                    text: 'Lưu vào Hồ sơ Series',
                    variant: 'secondary',
                    onClick: async btn => {
                        await this._handleSaveToSeries();
                        if (typeof btn.done === 'function') btn.done(1.4);
                    },
                })
                : el('button', {
                    type: 'button', className: 'v4-btn-secondary v4-btn-sm', text: 'Lưu vào Hồ sơ Series',
                    on: {click: () => this._handleSaveToSeries()},
                });

            this.headerBar.appendChild(el('div', {className: 'v4-toolbar-group'}, [
                autoCastBtn,
                saveSeriesBtn,
            ]));
            this.headerBar.appendChild(el('div', {className: 'v4-toolbar-group'}, [
                el('button', {
                    type: 'button', className: 'v4-btn-ghost v4-btn-xs', text: '+ Thêm nhân vật',
                    on: {click: () => this._addSpeakerSlot()},
                }),
                el('button', {
                    type: 'button', className: 'v4-btn-ghost v4-btn-xs', text: 'Tạo TTS toàn bộ',
                    on: {click: () => this._runSynthesizeAll()},
                }),
            ]));

            // 2. Audio v2 switches (43-frame painted <sakuga-toggle> controls) + Overdrive Dial
            const cfg = this.project.audio_config;
            const makeSwitch = (label, hint, checked, onChange) => {
                if (lab && typeof lab.createSakugaSwitchCard === 'function') {
                    return lab.createSakugaSwitchCard({label, hint, checked, onChange}).card;
                }
                const input = el('input', {
                    type: 'checkbox', checked, attrs: {role: 'switch'},
                    on: {change: () => onChange(input.checked)},
                });
                return el('label', {className: 'v4-switch-card'}, [
                    input,
                    el('span', {className: 'v4-switch-copy'}, [
                        el('strong', {text: label}),
                        el('small', {text: hint}),
                    ]),
                ]);
            };

            this.audioSwitchesEl.appendChild(makeSwitch(
                'AI Tách giọng gốc',
                `Model ${cfg.model_name}`,
                Boolean(cfg.vocal_isolation_enabled),
                val => {
                    cfg.vocal_isolation_enabled = val;
                    cfg.audio_mode = val ? 'instrumental' : 'original';
                    this._schedulePersistVoiceCast();
                }
            ));
            this.audioSwitchesEl.appendChild(makeSwitch(
                'Giữ SFX/Tiếng cười gốc',
                `Hybrid Gating · Crossfade ${cfg.gating_crossfade_ms}ms`,
                Boolean(cfg.hybrid_gating_enabled),
                val => {
                    cfg.hybrid_gating_enabled = val;
                    this._schedulePersistVoiceCast();
                }
            ));
            this.audioSwitchesEl.appendChild(makeSwitch(
                'Sidechain Ducking',
                cfg.ducking_db < 0 ? `Hạ nền ${cfg.ducking_db} dB khi đọc` : 'Đang tắt (0 dB)',
                Number(cfg.ducking_db) < 0,
                val => {
                    cfg.ducking_db = val ? -12.0 : 0.0;
                    this._schedulePersistVoiceCast();
                    this.render();
                }
            ));
            this.audioSwitchesEl.appendChild(makeSwitch(
                'Auto-Rút gọn câu dài',
                `Tự nén câu vượt ${Number(cfg.max_tts_speed).toFixed(2)}x`,
                this.autoShortenEnabled,
                val => {
                    this.autoShortenEnabled = val;
                    this.onNotify?.(val ? 'Đã bật tự động rút gọn câu dài khi TTS quá nhanh.' : 'Đã tắt tự động rút gọn câu dài.', 'info');
                }
            ));

            // Overdrive Tachometer Dial (<sakuga-dial>) for Max TTS Speed Ceiling (1.0x -> 2.0x MAX)
            const speedCeiling = u.clamp(Number(cfg.max_tts_speed ?? 1.35), 1.0, 2.0);
            const dialNorm = Math.round((speedCeiling - 1.0) * 2 * 100) / 100;
            const speedBadge = el('span', {
                className: 'sk-dial-badge',
                text: speedCeiling >= 1.95 ? `OVERDRIVE ${speedCeiling.toFixed(2)}x` : `Trần TTS: ${speedCeiling.toFixed(2)}x`,
            });
            const overdriveDial = el('sakuga-dial', {
                attrs: {
                    value: String(dialNorm),
                    'data-display-min': '1.0',
                    'data-display-max': '2.0',
                    'data-display-unit': 'x',
                },
                on: {
                    change: e => {
                        const raw = Number(e?.detail?.value ?? overdriveDial.value ?? dialNorm);
                        const nextSpeed = Math.round((1.0 + u.clamp(raw, 0, 2) * 0.5) * 100) / 100;
                        cfg.max_tts_speed = nextSpeed;
                        speedBadge.textContent = nextSpeed >= 1.95
                            ? `OVERDRIVE ${nextSpeed.toFixed(2)}x MAX!`
                            : `Trần TTS: ${nextSpeed.toFixed(2)}x`;
                        this._schedulePersistVoiceCast();
                    },
                },
            });
            const dialHelpTip = el('sakuga-tooltip', {
                attrs: {
                    label: 'Giải thích Trần tốc độ TTS',
                    text: 'Kéo kim tua máy từ 1.0x tới 2.0x MAX để đặt giới hạn tua nhanh tự động trước khi AI rút gọn lời dịch.',
                },
            });
            this.audioSwitchesEl.appendChild(el('div', {className: 'sk-dial-card'}, [
                el('div', {className: 'sk-dial-copy'}, [
                    el('div', {className: 'sk-dial-head'}, [
                        el('strong', {text: 'Trần Tốc Độ TTS (Overdrive Dial)'}),
                        dialHelpTip,
                    ]),
                    el('small', {text: 'Vượt ngưỡng sẽ tự nén câu hoặc cảnh báo QC (đỏ ở 2.0x MAX).'}),
                    speedBadge,
                ]),
                overdriveDial,
            ]));

            // 3. Speaker Rows
            const rows = buildSpeakerRows(this.project, this.seriesProfile);
            if (!rows.length) {
                this.listEl.appendChild(el('p', {className: 'v4-empty-hint', text: 'Chưa phát hiện nhân vật nào. Bấm "AI Tự phân vai" để phân tách người nói.'}));
                return;
            }

            for (const row of rows) {
                this.listEl.appendChild(this._renderSpeakerCard(row));
            }
        }

        _renderSpeakerCard(row) {
            const u = getUtils();
            const {el} = u;
            const color = u.getSpeakerColor(row.speakerId);
            const cast = this.project.voice_cast[row.speakerId] || (this.project.voice_cast[row.speakerId] = {...row.cast});
            const acousticTag = this._acousticOverrides.get(row.speakerId) || row.acousticTag;

            const charNameInput = el('input', {
                type: 'text', className: 'v4-input v4-input-compact', value: row.characterName,
                placeholder: 'Tên nhân vật...', attrs: {'aria-label': `Tên nhân vật cho ${row.speakerId}`},
                on: {change: () => this._renameCharacter(row.speakerId, charNameInput.value.trim())},
            });

            const tagSelect = el('select', {
                className: 'v4-tag-select', attrs: {'aria-label': `Tag âm học của ${row.speakerId}`},
                on: {change: () => { this._acousticOverrides.set(row.speakerId, tagSelect.value); }},
            }, ACOUSTIC_TAGS.map(tag => el('option', {value: tag, text: tag, selected: tag === acousticTag})));

            const lab = modules.sakugaMotionLab;
            const providerNode = lab
                ? lab.createSakugaSelect({
                    options: VOICE_PROVIDERS.map(p => ({value: p.id, label: p.label})),
                    value: cast.provider,
                    placeholder: 'Chọn Provider',
                    ariaLabel: `Provider cho ${row.speakerId}`,
                    onChange: val => {
                        cast.provider = val;
                        const firstVoice = (PROVIDER_VOICES[cast.provider] || [])[0];
                        if (firstVoice) cast.voice_id = firstVoice.id;
                        this._schedulePersistVoiceCast();
                        this.render();
                    },
                }).wrap
                : el('select', {
                    className: 'v4-select v4-input-compact', attrs: {'aria-label': `Provider cho ${row.speakerId}`},
                    on: {change: e => {
                        cast.provider = e.target.value;
                        const firstVoice = (PROVIDER_VOICES[cast.provider] || [])[0];
                        if (firstVoice) cast.voice_id = firstVoice.id;
                        this._schedulePersistVoiceCast();
                        this.render();
                    }},
                }, VOICE_PROVIDERS.map(p => el('option', {value: p.id, text: p.label, selected: p.id === cast.provider})));

            const knownVoices = PROVIDER_VOICES[cast.provider] || [];
            const hasCustomVoice = cast.voice_id && !knownVoices.some(v => v.id === cast.voice_id);
            const voiceItems = [
                ...knownVoices.map(v => ({value: v.id, label: v.label})),
                ...(hasCustomVoice ? [{value: cast.voice_id, label: `${cast.voice_id} (Tùy chỉnh)`}] : []),
            ];
            const voiceNode = lab
                ? lab.createSakugaSelect({
                    options: voiceItems,
                    value: cast.voice_id,
                    placeholder: 'Chọn giọng đọc',
                    ariaLabel: `Giọng đọc cho ${row.speakerId}`,
                    onChange: val => { cast.voice_id = val; this._schedulePersistVoiceCast(); },
                }).wrap
                : el('select', {
                    className: 'v4-select v4-input-compact', attrs: {'aria-label': `Giọng đọc cho ${row.speakerId}`},
                    on: {change: e => { cast.voice_id = e.target.value; this._schedulePersistVoiceCast(); }},
                }, voiceItems.map(v => el('option', {value: v.value, text: v.label, selected: v.value === cast.voice_id})));

            const makeSlider = (label, min, max, step, value, unit, onInput) => {
                if (lab && typeof lab.createSakugaSlider === 'function') {
                    return lab.createSakugaSlider({label, min, max, step, value, unit, onInput}).wrap;
                }
                const readout = el('span', {className: 'v4-slider-val', text: `${value}${unit}`});
                const slider = el('input', {
                    type: 'range', className: 'v4-range', min, max, step, value,
                    attrs: {'aria-label': `${label} cho ${row.speakerId}`},
                    on: {input: () => {
                        const num = Number(slider.value);
                        readout.textContent = `${num}${unit}`;
                        onInput(num);
                    }},
                });
                return el('label', {className: 'v4-slider-field'}, [
                    el('div', {className: 'v4-slider-head'}, [el('span', {text: label}), readout]),
                    slider,
                ]);
            };

            const cloneInput = el('input', {
                type: 'text', className: 'v4-input v4-input-compact v4-mono', value: cast.clone_ref_audio_path || '',
                placeholder: 'Đường dẫn mẫu giọng (.wav/.mp3/.flac)...',
                attrs: {'aria-label': `File giọng mẫu Voice Clone cho ${row.speakerId}`},
                on: {change: () => { cast.clone_ref_audio_path = cloneInput.value.trim(); this._schedulePersistVoiceCast(); }},
            });

            const pickCloneBtn = el('button', {
                type: 'button', className: 'v4-btn-ghost v4-btn-xs', text: 'Chọn file mẫu',
                on: {click: async () => {
                    const picked = await u.pickLocalFile({accept: '.wav,.mp3,.flac,audio/*', readAsText: false, nativeMethod: 'choose_clone_ref_audio'});
                    if (picked && picked.path) {
                        cast.clone_ref_audio_path = picked.path;
                        cast.provider = 'local_clone';
                        cloneInput.value = picked.path;
                        this._schedulePersistVoiceCast();
                        this.render();
                    }
                }},
            });

            const sampleBtnRow = el('div', {className: 'v4-voice-preview-pair'}, [
                el('button', {
                    type: 'button', className: 'v4-btn-ghost v4-btn-xs', text: '🔊 Nghe giọng gốc',
                    title: 'Phát đoạn cắt giọng gốc tại câu thoại đầu tiên của nhân vật này',
                    on: {click: () => this._previewVoice(row, 'source')},
                }),
                el('button', {
                    type: 'button', className: 'v4-btn-secondary v4-btn-xs', text: '▶ Nghe thử giọng Việt',
                    title: 'Nghe thử giọng Việt với thông số Pitch / Rate / Volume hiện tại',
                    on: {click: () => this._previewVoice(row, 'tts')},
                }),
            ]);

            const badge = el('span', {className: 'v4-speaker-pill', text: row.speakerId, style: {borderColor: color.stroke, color: color.badge}});

            const cloneDz = cast.provider === 'local_clone'
                ? (() => {
                    const dz = el('sakuga-dropzone', {
                        attrs: {label: 'Thả giọng mẫu Voice Clone (.wav/.mp3)', accept: '.wav,.mp3,.flac,audio/*'},
                    });
                    if (lab && typeof lab.configureSakugaDropzone === 'function') {
                        lab.configureSakugaDropzone(dz, {
                            subText: 'Kéo thả file giọng mẫu hoặc bấm chọn',
                            demoName: `${row.speakerId.toLowerCase()}_ref.wav`,
                            onFile: (_f, name) => {
                                cast.clone_ref_audio_path = name;
                                cloneInput.value = name;
                                this._schedulePersistVoiceCast();
                                this.onNotify?.(`Đã gắn giọng mẫu Voice Clone: ${name}`, 'ok');
                            },
                        });
                    }
                    return el('div', {className: 'sk-center-stage'}, [dz]);
                })()
                : null;

            return el('article', {className: 'v4-voice-card', dataset: {speakerId: row.speakerId}}, [
                el('div', {className: 'v4-voice-card-head'}, [
                    el('div', {className: 'v4-voice-identity'}, [
                        badge,
                        charNameInput,
                        tagSelect,
                        el('span', {className: 'v4-cue-count-pill', text: `${row.cueCount} câu`}),
                    ]),
                    sampleBtnRow,
                ]),
                el('p', {className: 'v4-voice-sample', text: `“${row.sampleText}”`}),
                el('div', {className: 'v4-voice-controls-grid'}, [
                    el('div', {className: 'v4-field'}, [el('span', {text: 'Provider'}), providerNode]),
                    el('div', {className: 'v4-field'}, [el('span', {text: 'Giọng đọc'}), voiceNode]),
                ]),
                el('div', {className: 'v4-voice-sliders-grid'}, [
                    makeSlider('Cao độ (Pitch)', -12, 12, 0.5, Number(cast.pitch ?? 0), ' st', val => { cast.pitch = val; this._schedulePersistVoiceCast(); }),
                    makeSlider('Tốc độ (Rate)', 0.5, 2.0, 0.05, Number(cast.rate ?? 1), 'x', val => { cast.rate = val; this._schedulePersistVoiceCast(); }),
                    makeSlider('Âm lượng (dB)', -20, 12, 0.5, Number(cast.volume_db ?? 0), ' dB', val => { cast.volume_db = val; this._schedulePersistVoiceCast(); }),
                ]),
                el('div', {className: 'v4-clone-row'}, [
                    cloneInput,
                    pickCloneBtn,
                ]),
                cloneDz,
            ]);
        }

        async _previewVoice(row, mode) {
            if (!this.project) return;
            this.stopAudio();
            const firstCue = row.firstCue;
            const cueId = firstCue?.id || 'cue_0001';
            if (mode === 'source' && firstCue && typeof this.onSeek === 'function') {
                this.onSeek(firstCue.start_ms);
            }
            const cast = this.project.voice_cast[row.speakerId] || row.cast;
            try {
                let res;
                if (mode === 'source' && this.api?.previewSourceAudio) {
                    res = await this.api.previewSourceAudio(this.project.project_id, cueId, {text: row.sampleText});
                } else if (this.api?.previewCueTts) {
                    res = await this.api.previewCueTts(this.project.project_id, cueId, {
                        text: row.sampleText,
                        speaker_id: row.speakerId,
                        ...cast,
                    });
                } else {
                    const blob = getUtils().createProxySpeechWavBlob(row.sampleText, {...cast, mode});
                    res = {url: typeof URL !== 'undefined' ? URL.createObjectURL(blob) : ''};
                }
                if (res && res.url && typeof Audio !== 'undefined') {
                    this._audioUrl = res.url;
                    this._audioEl = new Audio(res.url);
                    await this._audioEl.play().catch(() => {});
                    this.onNotify?.(
                        mode === 'source'
                            ? `Đang phát giọng gốc của ${row.characterName} (${row.speakerId})`
                            : `Đang phát thử giọng Việt của ${row.characterName} (${cast.voice_id})`,
                        'info'
                    );
                }
            } catch (err) {
                this.onNotify?.(err?.message || 'Không phát được âm thanh thử.', 'error');
            }
        }

        stopAudio() {
            if (this._audioEl) {
                try { this._audioEl.pause(); } catch (_) { /* ignore */ }
                this._audioEl = null;
            }
            if (this._audioUrl && typeof URL !== 'undefined') {
                try { URL.revokeObjectURL(this._audioUrl); } catch (_) { /* ignore */ }
                this._audioUrl = '';
            }
        }

        _renameCharacter(speakerId, newName) {
            if (!this.project) return;
            for (const cue of this.project.cues || []) {
                if ((cue.speaker_id || 'SPK_01') === speakerId) {
                    cue.character_name = newName || null;
                }
            }
            this.onProjectUpdate?.(this.project, {saveCues: true});
        }

        _addSpeakerSlot() {
            if (!this.project) return;
            const existing = Object.keys(this.project.voice_cast || {});
            let num = existing.length + 1;
            let spkId = `SPK_${String(num).padStart(2, '0')}`;
            while (this.project.voice_cast[spkId]) {
                num += 1;
                spkId = `SPK_${String(num).padStart(2, '0')}`;
            }
            this.project.voice_cast[spkId] = {
                voice_id: 'vi-VN-HoaiMyNeural',
                provider: 'edge_tts',
                pitch: 0.0,
                rate: 1.0,
                volume_db: 0.0,
                clone_ref_audio_path: '',
            };
            this._schedulePersistVoiceCast();
            this.render();
        }

        async runAutoCast() {
            if (!this.project || !this.api) return;
            try {
                const res = await this.api.runDiarize(this.project.project_id);
                if (res && Array.isArray(res.cues)) {
                    this.project.cues = res.cues;
                }
                const rows = buildSpeakerRows(this.project, this.seriesProfile);
                this.project.voice_cast = autoAssignVoicesForRows(rows, this.project.voice_cast);
                await this.api.putVoiceCast(this.project.project_id, {
                    voice_cast: this.project.voice_cast,
                    audio_config: this.project.audio_config,
                });
                this.onProjectUpdate?.(this.project, {persisted: true});
                this.render();
                this.onNotify?.(`AI đã tự phân vai thành công cho ${rows.length} nhân vật.`, 'ok');
            } catch (err) {
                this.onNotify?.(err?.message || 'AI Tự phân vai thất bại.', 'error');
            }
        }

        async _runSynthesizeAll() {
            if (!this.project || !this.api) return;
            try {
                const res = await this.api.runSynthesizeTts(this.project.project_id);
                if (res && Array.isArray(res.cues)) {
                    this.project.cues = res.cues;
                    this.onProjectUpdate?.(this.project, {persisted: true});
                    this.onNotify?.(`Đã tổng hợp TTS cho ${res.cues.length} câu thoại.`, 'ok');
                }
            } catch (err) {
                this.onNotify?.(err?.message || 'Tạo TTS thất bại.', 'error');
            }
        }

        async _handleSaveToSeries() {
            if (!this.project) return;
            if (typeof this.onSaveToSeries === 'function') {
                await this.onSaveToSeries({
                    voice_cast: getUtils().deepClone(this.project.voice_cast),
                    audio_config: getUtils().deepClone(this.project.audio_config),
                });
            }
        }

        _schedulePersistVoiceCast() {
            if (this._saveTimer) clearTimeout(this._saveTimer);
            this._saveTimer = setTimeout(async () => {
                this._saveTimer = null;
                if (!this.project) return;
                if (this.api?.putVoiceCast) {
                    try {
                        await this.api.putVoiceCast(this.project.project_id, {
                            voice_cast: this.project.voice_cast,
                            audio_config: this.project.audio_config,
                        });
                    } catch (err) {
                        this.onNotify?.(err?.message || 'Lưu phân vai thất bại.', 'error');
                    }
                }
                this.onProjectUpdate?.(this.project, {persisted: true});
            }, 220);
        }

        destroy() {
            if (this._saveTimer) clearTimeout(this._saveTimer);
            this.stopAudio();
        }
    }

    modules.voiceCastPanel = Object.freeze({
        VOICE_PROVIDERS,
        PROVIDER_VOICES,
        ACOUSTIC_TAGS,
        inferAcousticTag,
        buildSpeakerRows,
        autoAssignVoicesForRows,
        VoiceCastPanel,
    });
})();
