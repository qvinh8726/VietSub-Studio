/* VietSub Studio v4.0 — Frozen Frontend Contracts, Defaults & Validators.
 * READ-ONLY for Agents 1–4. See docs/V4_ARCHITECTURE.md and INTEGRATION_RULES.md.
 * Compatible with classic deferred <script>, strict CSP ('self'), and Node.js vm tests.
 */
(() => {
    'use strict';

    const SCHEMA_VERSION = '4.0';
    const STYLE_PRESET_FORMAT = 'vietsub-style-preset';
    const DEFAULT_OUTPUT_NAME_TEMPLATE = '{series}_Tap{ep}_{title}.mp4';
    const MAX_EPISODE_SUMMARIES = 10;
    const MAX_TIMELINE_MS = 86400000;

    const OCR_LANGS = Object.freeze(['ch', 'en', 'ja', 'ko', 'vi']);
    const BLUR_MODES = Object.freeze(['static', 'dynamic', 'time_gated']);
    const MASK_TYPES = Object.freeze(['boxblur', 'gaussian', 'delogo', 'solid_bar']);
    const TTS_STATUSES = Object.freeze(['pending', 'synthesizing', 'ready', 'skipped', 'error']);
    const BORDER_STYLES = Object.freeze(['auto', 'outline', 'box']);
    const POP_IN_ANIMATIONS = Object.freeze(['none', 'fade', 'word_pop', 'karaoke_highlight', 'bounce']);
    const CASE_MODES = Object.freeze(['original', 'upper', 'lower', 'sentence', 'title']);
    const AUDIO_MODES = Object.freeze(['original', 'mute', 'instrumental']);
    const QC_SEVERITIES = Object.freeze(['info', 'warning', 'error', 'critical']);
    const RENDER_STATUSES = Object.freeze(['idle', 'queued', 'running', 'success', 'error', 'cancelled']);
    const GENDERS = Object.freeze(['male', 'female', 'unknown']);
    const EVENT_TYPES = Object.freeze([
        'v4.hello', 'v4.project.updated', 'v4.visual.progress', 'v4.visual.completed',
        'v4.audio.progress', 'v4.audio.completed', 'v4.qc.completed',
        'v4.render.progress', 'v4.render.completed', 'v4.batch.progress', 'v4.batch.completed', 'v4.error',
    ]);

    const ID_RE = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/;
    const HEX_COLOR_RE = /^#[0-9a-fA-F]{6}$/;

    const isObject = value => Boolean(value && typeof value === 'object' && !Array.isArray(value));
    const isFiniteNumber = value => typeof value === 'number' && Number.isFinite(value);
    const isInt = value => typeof value === 'number' && Number.isInteger(value);

    function createDefaultVideoMeta(overrides = {}) {
        return {width: 0, height: 0, fps: 0, duration_ms: 0, audio_sample_rate: 48000, ...overrides};
    }

    function createDefaultOcrZone(overrides = {}) {
        return {id: 'ocr_main', x: 0.05, y: 0.78, w: 0.9, h: 0.16, label: '', lang: 'ch', enabled: true, priority: 0, ...overrides};
    }

    function createDefaultBlurZone(overrides = {}) {
        return {
            id: 'blur_main', x: 0.05, y: 0.78, w: 0.9, h: 0.16, mode: 'static', mask_type: 'boxblur',
            feather_px: 12, padding_px: 8, hysteresis_ms: 250, fade_ms: 120, blur_sigma: 12.0,
            label: '', enabled: true, solid_color: '#111318', solid_opacity: 0.75, ...overrides,
        };
    }

    function createDefaultCueTtsState(overrides = {}) {
        return {
            audio_path: '', duration_ms: 0, speed_ratio: 1.0, lane_index: 0,
            pitch_shift: 0.0, status: 'pending', auto_shortened_count: 0, ...overrides,
        };
    }

    function createDefaultCueV4(overrides = {}) {
        return {
            id: 'cue_0001', index: 1, start_ms: 0, end_ms: 1000, raw_text: '', translated_text: '',
            formatted_lines: [], keywords: [], ocr_bboxes: [], speaker_id: null, character_name: null,
            tts: createDefaultCueTtsState(overrides.tts || {}), qc_flags: [], ...overrides,
        };
    }

    function createDefaultSafeZone(overrides = {}) {
        return {top_pct: 0.08, bottom_pct: 0.14, left_pct: 0.05, right_pct: 0.05, ...overrides};
    }

    function createDefaultSubtitleStylePreset(overrides = {}) {
        return {
            preset_id: 'default', name: 'Default V4', font: 'Anton', size: 48,
            primary_color: '#ffffff', secondary_color: '#ffd54a', outline_color: '#000000',
            shadow_color: '#000000', back_color: '#000000', outline: 3.0, shadow: 1.0,
            border_style: 'outline', alignment: 2, margin_l: 40, margin_r: 40, margin_v: 60,
            highlight_color: '#ffd54a', pop_in_animation: 'word_pop',
            safe_zone: createDefaultSafeZone(overrides.safe_zone || {}),
            case_mode: 'original', max_chars_per_line: 42, max_lines: 2, rounded_box_bg: false, ...overrides,
        };
    }

    function createDefaultAudioConfig(overrides = {}) {
        return {
            vocal_isolation_enabled: false, model_name: 'UVR-MDX-NET-Inst_HQ_3.onnx',
            hybrid_gating_enabled: true, gating_crossfade_ms: 80, ducking_db: -12.0,
            target_lufs: -14.0, max_tts_speed: 1.35, audio_mode: 'original',
            bgm_volume: 0.35, tts_enabled: false, diarization_enabled: false, auto_shorten_enabled: true, ...overrides,
        };
    }

    function createDefaultQcReport(overrides = {}) {
        return {score: 100.0, passed: true, measured_lufs: null, true_peak_dbtp: null, issues: [], checked_at: '', ...overrides};
    }

    function createDefaultRenderState(overrides = {}) {
        return {status: 'idle', progress_pct: 0.0, output_path: '', error: '', phase: '', task_id: '', encoder: '', ...overrides};
    }

    function createDefaultProjectV4(projectId = 'project_v4', overrides = {}) {
        return {
            project_id: projectId, version: SCHEMA_VERSION, series_profile_id: null, episode_number: null,
            source_video_path: '', video_meta: createDefaultVideoMeta(overrides.video_meta || {}),
            ocr_zones: [], blur_zones: [], cues: [], voice_cast: {},
            subtitle_style_preset: createDefaultSubtitleStylePreset(overrides.subtitle_style_preset || {}),
            audio_config: createDefaultAudioConfig(overrides.audio_config || {}),
            qc_report: createDefaultQcReport(overrides.qc_report || {}),
            render_state: createDefaultRenderState(overrides.render_state || {}),
            project_name: '', source_url: '', legacy_v3_manifest_path: '', created_at: '', updated_at: '',
            ...overrides,
        };
    }

    function createDefaultSeriesProfileV4(profileId = 'series_v4', seriesName = 'New Series', overrides = {}) {
        return {
            profile_id: profileId, series_name: seriesName, version: SCHEMA_VERSION,
            output_name_template: DEFAULT_OUTPUT_NAME_TEMPLATE,
            ocr_zones: [], blur_zones: [],
            subtitle_style_preset: createDefaultSubtitleStylePreset(overrides.subtitle_style_preset || {}),
            glossary: [], voice_cast: {},
            audio_config: createDefaultAudioConfig(overrides.audio_config || {}),
            continuity_memory: {characters: [], pronoun_matrix: [], episode_summaries: []},
            style_note: '', created_at: '', updated_at: '', ...overrides,
        };
    }

    function createDefaultStylePresetFileV4(presetId = 'preset_v4', name = 'Default V4 Style', overrides = {}) {
        return {
            format: STYLE_PRESET_FORMAT, version: SCHEMA_VERSION, preset_id: presetId, name,
            description: '', author: '', tags: [], preview_sample_text: 'Xin chào VietSub Studio v4.0!',
            style: createDefaultSubtitleStylePreset({preset_id: presetId, name, ...(overrides.style || {})}),
            blur_zone_template: [], exported_at: '', ...overrides,
        };
    }

    function checkBox(errors, box, path) {
        for (const key of ['x', 'y', 'w', 'h']) {
            if (!isFiniteNumber(box[key])) { errors.push({field: `${path}.${key}`, message: 'must be a finite number'}); return; }
        }
        if (!(box.x >= 0 && box.x < 1 && box.y >= 0 && box.y < 1 && box.w > 0 && box.w <= 1 && box.h > 0 && box.h <= 1)) {
            errors.push({field: path, message: 'x,y must be in [0,1) and w,h in (0,1]'});
        } else if (box.x + box.w > 1.000001 || box.y + box.h > 1.000001) {
            errors.push({field: path, message: 'box must lie inside the frame'});
        }
    }

    function checkZones(errors, zones, path, isBlur) {
        if (!Array.isArray(zones)) { errors.push({field: path, message: 'must be an array'}); return; }
        const seen = new Set();
        zones.forEach((zone, idx) => {
            const zp = `${path}[${idx}]`;
            if (!isObject(zone)) { errors.push({field: zp, message: 'must be an object'}); return; }
            if (typeof zone.id !== 'string' || !ID_RE.test(zone.id)) errors.push({field: `${zp}.id`, message: 'invalid id'});
            else if (seen.has(zone.id)) errors.push({field: `${zp}.id`, message: `duplicate id ${zone.id}`});
            else seen.add(zone.id);
            checkBox(errors, zone, zp);
            if (isBlur) {
                if (!BLUR_MODES.includes(zone.mode)) errors.push({field: `${zp}.mode`, message: 'invalid blur mode'});
                if (!MASK_TYPES.includes(zone.mask_type)) errors.push({field: `${zp}.mask_type`, message: 'invalid mask_type'});
                if (!isInt(zone.feather_px) || zone.feather_px < 0 || zone.feather_px > 200) errors.push({field: `${zp}.feather_px`, message: 'must be 0..200'});
                if (!isInt(zone.padding_px) || zone.padding_px < 0 || zone.padding_px > 200) errors.push({field: `${zp}.padding_px`, message: 'must be 0..200'});
                if (!isInt(zone.hysteresis_ms) || zone.hysteresis_ms < 0 || zone.hysteresis_ms > 10000) errors.push({field: `${zp}.hysteresis_ms`, message: 'must be 0..10000'});
                if (!isInt(zone.fade_ms) || zone.fade_ms < 0 || zone.fade_ms > 5000) errors.push({field: `${zp}.fade_ms`, message: 'must be 0..5000'});
                if (!isFiniteNumber(zone.blur_sigma) || zone.blur_sigma < 0.1 || zone.blur_sigma > 100) errors.push({field: `${zp}.blur_sigma`, message: 'must be 0.1..100'});
                if (typeof zone.solid_color !== 'string' || !HEX_COLOR_RE.test(zone.solid_color)) errors.push({field: `${zp}.solid_color`, message: 'must be #RRGGBB'});
            } else if (!OCR_LANGS.includes(zone.lang)) {
                errors.push({field: `${zp}.lang`, message: 'invalid ocr lang'});
            }
        });
    }

    function checkStyle(errors, style, path) {
        if (!isObject(style)) { errors.push({field: path, message: 'must be an object'}); return; }
        if (typeof style.font !== 'string' || !style.font.trim()) errors.push({field: `${path}.font`, message: 'must be non-empty'});
        if (!isInt(style.size) || style.size < 8 || style.size > 300) errors.push({field: `${path}.size`, message: 'must be 8..300'});
        for (const colorKey of ['primary_color', 'secondary_color', 'outline_color', 'shadow_color', 'back_color', 'highlight_color']) {
            if (typeof style[colorKey] !== 'string' || !HEX_COLOR_RE.test(style[colorKey])) {
                errors.push({field: `${path}.${colorKey}`, message: 'must be #RRGGBB'});
            }
        }
        if (!isInt(style.alignment) || style.alignment < 1 || style.alignment > 9) errors.push({field: `${path}.alignment`, message: 'must be 1..9'});
        if (!POP_IN_ANIMATIONS.includes(style.pop_in_animation)) errors.push({field: `${path}.pop_in_animation`, message: 'invalid animation'});
        if (!isObject(style.safe_zone)) {
            errors.push({field: `${path}.safe_zone`, message: 'must be an object'});
        } else {
            const sz = style.safe_zone;
            for (const k of ['top_pct', 'bottom_pct', 'left_pct', 'right_pct']) {
                if (!isFiniteNumber(sz[k]) || sz[k] < 0 || sz[k] > 0.45) errors.push({field: `${path}.safe_zone.${k}`, message: 'must be 0..0.45'});
            }
            if (sz.top_pct + sz.bottom_pct >= 1 || sz.left_pct + sz.right_pct >= 1) {
                errors.push({field: `${path}.safe_zone`, message: 'safe_zone margins overlap'});
            }
        }
    }

    function checkAudioConfig(errors, cfg, path) {
        if (!isObject(cfg)) { errors.push({field: path, message: 'must be an object'}); return; }
        if (!isFiniteNumber(cfg.target_lufs) || cfg.target_lufs < -40 || cfg.target_lufs > -5) errors.push({field: `${path}.target_lufs`, message: 'must be -40..-5'});
        if (!isFiniteNumber(cfg.max_tts_speed) || cfg.max_tts_speed < 1 || cfg.max_tts_speed > 2) errors.push({field: `${path}.max_tts_speed`, message: 'must be 1.0..2.0'});
        if (!isFiniteNumber(cfg.ducking_db) || cfg.ducking_db < -60 || cfg.ducking_db > 0) errors.push({field: `${path}.ducking_db`, message: 'must be -60..0'});
        if (!isInt(cfg.gating_crossfade_ms) || cfg.gating_crossfade_ms < 0 || cfg.gating_crossfade_ms > 2000) errors.push({field: `${path}.gating_crossfade_ms`, message: 'must be 0..2000'});
        if (!AUDIO_MODES.includes(cfg.audio_mode)) errors.push({field: `${path}.audio_mode`, message: 'invalid audio_mode'});
    }

    function checkCues(errors, cues) {
        if (!Array.isArray(cues)) { errors.push({field: 'cues', message: 'must be an array'}); return; }
        const seenIds = new Set(), seenIdx = new Set();
        cues.forEach((cue, idx) => {
            const cp = `cues[${idx}]`;
            if (!isObject(cue)) { errors.push({field: cp, message: 'must be an object'}); return; }
            if (typeof cue.id !== 'string' || !ID_RE.test(cue.id)) errors.push({field: `${cp}.id`, message: 'invalid id'});
            else if (seenIds.has(cue.id)) errors.push({field: `${cp}.id`, message: 'duplicate cue id'});
            else seenIds.add(cue.id);
            if (!isInt(cue.index) || cue.index < 1) errors.push({field: `${cp}.index`, message: 'must be >= 1'});
            else if (seenIdx.has(cue.index)) errors.push({field: `${cp}.index`, message: 'duplicate cue index'});
            else seenIdx.add(cue.index);
            if (!isInt(cue.start_ms) || cue.start_ms < 0 || !isInt(cue.end_ms) || cue.end_ms <= cue.start_ms || cue.end_ms > MAX_TIMELINE_MS) {
                errors.push({field: cp, message: 'invalid start_ms/end_ms'});
            }
            if (!Array.isArray(cue.ocr_bboxes)) {
                errors.push({field: `${cp}.ocr_bboxes`, message: 'must be an array'});
            } else {
                cue.ocr_bboxes.forEach((box, bIdx) => {
                    if (!Array.isArray(box) || box.length !== 4 || !isInt(box[0]) || !isInt(box[1]) || !isInt(box[2]) || !isInt(box[3]) || box[0] < 0 || box[1] < 0 || box[2] <= 0 || box[3] <= 0) {
                        errors.push({field: `${cp}.ocr_bboxes[${bIdx}]`, message: 'must be [x>=0, y>=0, w>0, h>0]'});
                    }
                });
            }
            if (!isObject(cue.tts) || !TTS_STATUSES.includes(cue.tts.status)) {
                errors.push({field: `${cp}.tts`, message: 'invalid tts state'});
            }
        });
    }

    function validateProjectV4(project) {
        const errors = [];
        if (!isObject(project)) return {ok: false, errors: [{field: 'project', message: 'must be an object'}]};
        if (typeof project.project_id !== 'string' || !ID_RE.test(project.project_id)) errors.push({field: 'project_id', message: 'invalid project_id'});
        if (project.version !== SCHEMA_VERSION) errors.push({field: 'version', message: `must be "${SCHEMA_VERSION}"`});
        if (project.episode_number !== null && (!isInt(project.episode_number) || project.episode_number < 0)) {
            errors.push({field: 'episode_number', message: 'must be null or integer >= 0'});
        }
        checkZones(errors, project.ocr_zones, 'ocr_zones', false);
        checkZones(errors, project.blur_zones, 'blur_zones', true);
        checkCues(errors, project.cues);
        checkStyle(errors, project.subtitle_style_preset, 'subtitle_style_preset');
        checkAudioConfig(errors, project.audio_config, 'audio_config');
        if (!isObject(project.qc_report) || !isFiniteNumber(project.qc_report.score) || project.qc_report.score < 0 || project.qc_report.score > 100) {
            errors.push({field: 'qc_report.score', message: 'must be 0..100'});
        }
        if (!isObject(project.render_state) || !RENDER_STATUSES.includes(project.render_state.status)) {
            errors.push({field: 'render_state.status', message: 'invalid render status'});
        }
        return {ok: errors.length === 0, errors};
    }

    function validateSeriesProfileV4(profile) {
        const errors = [];
        if (!isObject(profile)) return {ok: false, errors: [{field: 'series_profile', message: 'must be an object'}]};
        if (typeof profile.profile_id !== 'string' || !ID_RE.test(profile.profile_id)) errors.push({field: 'profile_id', message: 'invalid profile_id'});
        if (typeof profile.series_name !== 'string' || !profile.series_name.trim()) errors.push({field: 'series_name', message: 'must be non-empty'});
        if (profile.version !== SCHEMA_VERSION) errors.push({field: 'version', message: `must be "${SCHEMA_VERSION}"`});
        checkZones(errors, profile.ocr_zones, 'ocr_zones', false);
        checkZones(errors, profile.blur_zones, 'blur_zones', true);
        checkStyle(errors, profile.subtitle_style_preset, 'subtitle_style_preset');
        checkAudioConfig(errors, profile.audio_config, 'audio_config');
        const mem = profile.continuity_memory;
        if (!isObject(mem) || !Array.isArray(mem.episode_summaries)) {
            errors.push({field: 'continuity_memory', message: 'must contain episode_summaries array'});
        } else if (mem.episode_summaries.length > MAX_EPISODE_SUMMARIES) {
            errors.push({field: 'continuity_memory.episode_summaries', message: `must have at most ${MAX_EPISODE_SUMMARIES} summaries`});
        }
        return {ok: errors.length === 0, errors};
    }

    function validateStylePresetFileV4(preset) {
        const errors = [];
        if (!isObject(preset)) return {ok: false, errors: [{field: 'style_preset', message: 'must be an object'}]};
        if (preset.format !== STYLE_PRESET_FORMAT) errors.push({field: 'format', message: `must be "${STYLE_PRESET_FORMAT}"`});
        if (preset.version !== SCHEMA_VERSION) errors.push({field: 'version', message: `must be "${SCHEMA_VERSION}"`});
        if (typeof preset.preset_id !== 'string' || !ID_RE.test(preset.preset_id)) errors.push({field: 'preset_id', message: 'invalid preset_id'});
        if (typeof preset.name !== 'string' || !preset.name.trim()) errors.push({field: 'name', message: 'must be non-empty'});
        checkStyle(errors, preset.style, 'style');
        checkZones(errors, preset.blur_zone_template || [], 'blur_zone_template', true);
        return {ok: errors.length === 0, errors};
    }

    function migrateV3ManifestToV4Preview(v3Manifest, rawCues = [], translatedCues = []) {
        if (!isObject(v3Manifest)) throw new Error('v3Manifest must be an object');
        if (v3Manifest.version === SCHEMA_VERSION) return v3Manifest;
        const opts = isObject(v3Manifest.editor_options) ? v3Manifest.editor_options : {};
        const assets = isObject(v3Manifest.assets) ? v3Manifest.assets : {};
        const res = isObject(v3Manifest.source_resolution) ? v3Manifest.source_resolution : {};
        const rawCrop = opts.crop_box || v3Manifest.crop_box || v3Manifest.crop_coords || null;
        const box = isObject(rawCrop) ? {
            x: rawCrop.x ?? rawCrop.crop_x, y: rawCrop.y ?? rawCrop.crop_y,
            w: rawCrop.width ?? rawCrop.crop_width, h: rawCrop.height ?? rawCrop.crop_height,
        } : null;
        const ocrZones = box ? [createDefaultOcrZone({id: 'ocr_legacy_main', ...box, label: 'Migrated from v3'})] : [];
        const blurZones = box && opts.mask_mode !== 'none'
            ? [createDefaultBlurZone({
                id: 'blur_legacy_main', ...box, label: 'Migrated from v3',
                mask_type: MASK_TYPES.includes(opts.mask_mode) ? opts.mask_mode : 'boxblur',
                padding_px: isInt(opts.padding_px) ? opts.padding_px : 8,
                blur_sigma: isFiniteNumber(opts.blur_strength) ? opts.blur_strength : 12.0,
            })]
            : [];
        const sourceCues = translatedCues.length ? translatedCues : rawCues;
        const cues = sourceCues.map((cue, idx) => {
            const text = String(cue.text ?? cue.translated_text ?? '');
            const raw = translatedCues.length && rawCues[idx] ? String(rawCues[idx].text ?? rawCues[idx].raw_text ?? '') : '';
            return createDefaultCueV4({
                id: `cue_${String(cue.index || idx + 1).padStart(4, '0')}`,
                index: cue.index || idx + 1,
                start_ms: cue.start_ms,
                end_ms: cue.end_ms,
                raw_text: translatedCues.length ? raw : text,
                translated_text: translatedCues.length ? text : '',
                formatted_lines: translatedCues.length ? text.split(/\r?\n/).map(s => s.trim()).filter(Boolean) : [],
            });
        });
        const voiceCast = typeof opts.tts_voice === 'string' && opts.tts_voice.trim()
            ? {DEFAULT: {voice_id: opts.tts_voice, provider: opts.tts_provider || 'capcut_internal', pitch: opts.pitch_semitones || 0, rate: opts.tts_speed || 1, volume_db: 0, clone_ref_audio_path: ''}}
            : {};
        const posAlign = {bottom: 2, crop: 5, top: 8};
        return createDefaultProjectV4(v3Manifest.project_id || 'legacy_project', {
            project_name: String(v3Manifest.project_name || ''),
            source_video_path: String(assets.video || v3Manifest.video || ''),
            source_url: String(v3Manifest.source?.url || v3Manifest.source_url || ''),
            video_meta: createDefaultVideoMeta({width: res.width || 0, height: res.height || 0}),
            ocr_zones: ocrZones,
            blur_zones: blurZones,
            cues,
            voice_cast: voiceCast,
            subtitle_style_preset: createDefaultSubtitleStylePreset({
                preset_id: 'v3_migrated',
                name: 'Migrated from v3',
                font: opts.font || 'Anton',
                size: isFiniteNumber(opts.font_size) ? Math.round(opts.font_size) : 48,
                primary_color: opts.text_color || '#ffffff',
                outline_color: opts.outline_color || opts.back_color || '#000000',
                highlight_color: opts.subtitle_highlight_color || '#ffd54a',
                alignment: posAlign[opts.subtitle_position] || 2,
                pop_in_animation: opts.subtitle_animation === 'static' ? 'none' : (opts.subtitle_animation || 'word_pop'),
            }),
            audio_config: createDefaultAudioConfig({
                vocal_isolation_enabled: opts.audio_mode === 'instrumental',
                audio_mode: AUDIO_MODES.includes(opts.audio_mode) ? opts.audio_mode : 'original',
                ducking_db: opts.ducking_enabled === false ? 0.0 : -12.0,
                tts_enabled: Boolean(opts.tts_enabled),
            }),
        });
    }

    const api = Object.freeze({
        SCHEMA_VERSION, STYLE_PRESET_FORMAT, DEFAULT_OUTPUT_NAME_TEMPLATE, MAX_EPISODE_SUMMARIES,
        OCR_LANGS, BLUR_MODES, MASK_TYPES, TTS_STATUSES, BORDER_STYLES, POP_IN_ANIMATIONS,
        CASE_MODES, AUDIO_MODES, QC_SEVERITIES, RENDER_STATUSES, GENDERS, EVENT_TYPES,
        createDefaultVideoMeta, createDefaultOcrZone, createDefaultBlurZone, createDefaultCueTtsState,
        createDefaultCueV4, createDefaultSafeZone, createDefaultSubtitleStylePreset, createDefaultAudioConfig,
        createDefaultQcReport, createDefaultRenderState, createDefaultProjectV4,
        createDefaultSeriesProfileV4, createDefaultStylePresetFileV4,
        validateProjectV4, validateSeriesProfileV4, validateStylePresetFileV4,
        migrateV3ManifestToV4Preview,
    });

    if (typeof window !== 'undefined') window.VietSubV4Contracts = api;
    if (typeof globalThis !== 'undefined') globalThis.VietSubV4Contracts = api;
})();
