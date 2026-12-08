/* Auto Edit owns only its workspace. No VietSub queue, crop or upload handlers are replaced. */
(() => {
    'use strict';
    // Interface strings come from static/locales (see static/i18n.js).
    const t = (key, params) => window.VietSubI18n?.t(key, params) ?? key;
    const $ = id => document.getElementById(id);
    const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
    const finite = value => typeof value === 'number' && Number.isFinite(value);
    const clone = value => JSON.parse(JSON.stringify(value));
    const defaults = Object.freeze({
        mask_mode: 'boxblur', crop_box: null, blur_strength: 8, padding_px: 8, solid_color: '#111318', solid_opacity: .75,
        subtitle_enabled: true, subtitle_preset: 'capcut', font: 'Anton', font_size: 48,
        text_color: '#ffffff', outline_color: '#000000', outline: 3, shadow: 1, border_style: 'auto',
        case_mode: 'original', back_color: '#000000', subtitle_position: 'crop',
        subtitle_animation: 'static', subtitle_highlight_color: '#ffd54a', subtitle_max_words_per_chunk: 4,
        banner_text: '', banner_position: 'top', watermark_enabled: false, watermark_path: '', watermark_opacity: .7,
        watermark_corner: 'top_right', reframe: 'original', output_height: 1280, encoder: 'auto',
        audio_mode: 'original', audio_format: 'wav', bgm_volume: .35, tts_enabled: false, ducking_enabled: true,
        speed: 1, change_audio_pitch: false, tts_change_pitch: false, pitch_semitones: 0,
        tts_provider: 'capcut_internal', tts_voice: '', tts_speed: 1, tts_pitch: 0, tts_fallback: true,
    });
    const choices = {
        mask_mode: ['none', 'boxblur', 'delogo', 'solid_bar'], subtitle_preset: ['capcut', 'standard', 'anime', 'social'],
        font: ['Anton', 'Be Vietnam Pro', 'Noto Sans SC', 'JetBrains Mono'],
        case_mode: ['original', 'upper', 'lower', 'sentence', 'title'],
        border_style: ['auto', 'outline', 'box'],
        subtitle_position: ['crop', 'bottom', 'top'],
        subtitle_animation: ['static', 'karaoke_highlight', 'word_pop'],
        banner_position: ['top', 'bottom'], watermark_corner: ['top_right', 'top_left', 'bottom_right', 'bottom_left'],
        reframe: ['original', 'vertical'], output_height: [720, 1280, 1920], encoder: ['auto', 'libx264', 'h264_nvenc'],
        audio_mode: ['original', 'mute', 'instrumental'], audio_format: ['wav', 'mp3'], tts_provider: ['capcut_internal', 'edge_tts', 'elevenlabs', 'azure_speech'],
    };
    const ranges = {blur_strength: [1, 40], padding_px: [0, 100], solid_opacity: [0, 1], font_size: [12, 120],
        outline: [0, 10], shadow: [0, 10], subtitle_max_words_per_chunk: [2, 8], watermark_opacity: [0, 1], bgm_volume: [0, 2], tts_speed: [.5, 2], tts_pitch: [-12, 12],
        speed: [.5, 2], pitch_semitones: [-12, 12]};
    const booleans = ['subtitle_enabled', 'watermark_enabled', 'tts_enabled', 'tts_fallback', 'change_audio_pitch', 'ducking_enabled'];
    const colors = ['solid_color', 'text_color', 'outline_color', 'back_color', 'subtitle_highlight_color'];
    const cropFields = ['x', 'y', 'width', 'height'];
    const cropDraftError = t('editor.x_rong_va_y_cao');
    const draftStorageKey = 'vietsub.editor.drafts.v1', maxStoredDrafts = 10, maxDraftStorageLength = 262144;
    const numericKeys = new Set([...Object.keys(ranges), 'output_height']);
    const storedDrafts = new Map();
    const activeStatuses = new Set(['queued', 'running']);
    const statuses = {queued: t('editor.dang_cho'), running: t('editor.dang_xu_ly'), success: t('editor.hoan_tat'), error: t('editor.loi'), cancelled: t('editor.da_huy')};
    const edgeVoices = [{id: 'vi-VN-HoaiMyNeural', name: t('editor.hoai_my_nu'), language: 'vi-VN', provider: 'edge_tts'},
        {id: 'vi-VN-NamMinhNeural', name: t('editor.nam_minh_nam'), language: 'vi-VN', provider: 'edge_tts'}];
    const azureVoices = [{id: 'vi-VN-HoaiMyNeural', name: t('editor.hoai_my_nu'), language: 'vi-VN', provider: 'azure_speech'},
        {id: 'vi-VN-NamMinhNeural', name: t('editor.nam_minh_nam'), language: 'vi-VN', provider: 'azure_speech'}];
    const records = new Map(), voiceCache = {edge_tts: edgeVoices, capcut_internal: [], elevenlabs: [], azure_speech: azureVoices};
    const openTabIds = [];
    let initialized = false, pendingSnapshot = null, current = null, capabilities = null;
    let optionControls = [], controlByKey = {}, capabilitySequence = 0, voiceSequence = 0;
    let pollTimer = 0, pollGeneration = 0, bgPollTimer = 0, bgPollRunning = false, drag = null, observer = null, renderedOutputKey = '';
    let activeInspectorTab = 'frame', pickerOpen = false, pickerSequence = 0, pendingVideoSeek = null, tabsEmptyNode = null;
    let editorGlossaries = [{id: 'default', name: t('editor.mac_dinh')}], editorActiveGlossaryId = 'default', editorGlossariesLoaded = false;
    let hookSequence = 0, applyPresetSequence = 0;

    function validCrop(box) {
        return Boolean(box && typeof box === 'object' && !Array.isArray(box) && cropFields.every(key => finite(box[key])) &&
            box.x >= 0 && box.y >= 0 && box.width > 0 && box.height > 0 && box.x + box.width <= 1.000001 && box.y + box.height <= 1.000001);
    }
    function validateOptions(value) {
        const options = {...defaults}, errors = {};
        if (!value || typeof value !== 'object' || Array.isArray(value)) return {options, errors: {_form: t('editor.cau_hinh_phai_la_mot')}};
        for (const key of Object.keys(defaults)) if (Object.hasOwn(value, key)) options[key] = value[key];
        if (!Object.hasOwn(value, 'text_color') && Object.hasOwn(value, 'primary_color')) options.text_color = value.primary_color;
        if (!Object.hasOwn(value, 'outline') && Object.hasOwn(value, 'outline_width')) options.outline = value.outline_width;
        if (!Object.hasOwn(value, 'outline_color') && Object.hasOwn(value, 'back_color')) options.outline_color = value.back_color;
        // Single source of truth for TTS voice pitch: mirror pitch_semitones and legacy tts_pitch.
        const hasPitch = Object.hasOwn(value, 'pitch_semitones');
        const hasTtsPitch = Object.hasOwn(value, 'tts_pitch');
        if (hasPitch && !hasTtsPitch) options.tts_pitch = options.pitch_semitones;
        else if (hasTtsPitch && !hasPitch) options.pitch_semitones = options.tts_pitch;
        // Optional alias negotiates TTS-only pitch while old API responses remain readable.
        if (Object.hasOwn(value, 'tts_change_pitch')) {
            options.tts_change_pitch = value.tts_change_pitch;
            if (typeof value.tts_change_pitch !== 'boolean') errors.tts_change_pitch = t('editor.gia_tri_bat_tat_khong');
            else if (Object.hasOwn(value, 'change_audio_pitch') && value.change_audio_pitch !== value.tts_change_pitch) {
                errors.tts_change_pitch = t('editor.hai_gia_tri_cao_do');
            } else options.change_audio_pitch = value.tts_change_pitch;
        } else if (Object.hasOwn(value, 'change_audio_pitch')) {
            delete options.tts_change_pitch;
        }
        for (const [key, values] of Object.entries(choices)) if (!values.includes(options[key])) errors[key] = t('editor.lua_chon_khong_hop_le');
        for (const [key, [min, max]] of Object.entries(ranges)) {
            if (!finite(options[key]) || options[key] < min || options[key] > max) errors[key] = t('editor.nhap_so_tu_min_den', {min, max});
        }
        if (!errors.pitch_semitones && !errors.tts_pitch && options.pitch_semitones !== options.tts_pitch) {
            const unifiedPitch = options.pitch_semitones === 0 ? options.tts_pitch : options.pitch_semitones;
            options.pitch_semitones = unifiedPitch;
            options.tts_pitch = unifiedPitch;
        }
        if (!errors.subtitle_max_words_per_chunk && !Number.isInteger(options.subtitle_max_words_per_chunk)) {
            errors.subtitle_max_words_per_chunk = t('editor.nhap_so_nguyen_tu_2');
        }
        for (const key of booleans) if (typeof options[key] !== 'boolean') errors[key] = t('editor.gia_tri_bat_tat_khong');
        for (const key of colors) {
            if (typeof options[key] !== 'string' || !/^#[0-9a-f]{6}$/i.test(options[key])) errors[key] = t('editor.mau_phai_co_dang_rrggbb');
            else options[key] = options[key].toLowerCase();
        }
        if (options.crop_box !== null && !validCrop(options.crop_box)) errors.crop_box = t('editor.vung_che_phai_nam_trong');
        if (validCrop(options.crop_box)) options.crop_box = Object.fromEntries(cropFields.map(key => [key, options.crop_box[key]]));
        for (const [key, max] of [['banner_text', 200], ['watermark_path', 2048], ['tts_voice', 200]]) {
            if (typeof options[key] !== 'string' || options[key].length > max || /[\u0000\r\n]/.test(options[key])) errors[key] = t('editor.van_ban_toi_da_max', {max});
        }
        if (options.watermark_enabled && !options.watermark_path) errors.watermark_path = t('editor.chon_logo_png_cua_project');
        if (options.tts_enabled && (typeof options.tts_voice !== 'string' || !options.tts_voice.trim())) errors.tts_voice = t('editor.chon_giong_doc_truoc_khi');
        return {options, errors};
    }
    // Only local form data is persisted: never source/transcript payloads, task payloads, URLs or preview text.
    function rawNumber(value) { return typeof value === 'string' && value.length <= 128 && !/[\u0000-\u001f\u007f]/.test(value); }
    function cropFromDraft(draft) {
        return Object.fromEntries(cropFields.map(key => [key, draft[key].trim() ? Number(draft[key]) / 100 : NaN]));
    }
    function draftOptions(value) {
        if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
        const tts = Object.hasOwn(value, 'tts_enabled') ? value.tts_enabled : defaults.tts_enabled;
        const watermark = Object.hasOwn(value, 'watermark_enabled') ? value.watermark_enabled : defaults.watermark_enabled;
        if (typeof tts !== 'boolean' || typeof watermark !== 'boolean') return null;
        // Missing a voice/logo is a recoverable inline error, not an unsafe storage value.
        const validation = validateOptions({...value, tts_enabled: false, watermark_enabled: false});
        if (Object.keys(validation.errors).length) return null;
        return {...validation.options, tts_enabled: tts, watermark_enabled: watermark};
    }
    function validatedDraft(value) {
        if (!value || typeof value !== 'object' || Array.isArray(value) || typeof value.job_id !== 'string' ||
            !value.job_id || value.job_id.length > 256 || /[\u0000-\u001f\u007f]/.test(value.job_id) ||
            typeof value.dirty !== 'boolean' || typeof value.recovery_required !== 'boolean' || (!value.dirty && !value.recovery_required) ||
            !Number.isSafeInteger(value.revision) || value.revision < 0 || value.revision >= Number.MAX_SAFE_INTEGER) return null;
        const options = draftOptions(value.options), numericDraft = value.numeric_draft, cropDraft = value.crop_draft;
        if (!options || !numericDraft || typeof numericDraft !== 'object' || Array.isArray(numericDraft) ||
            !Object.entries(numericDraft).every(([key, raw]) => numericKeys.has(key) && rawNumber(raw))) return null;
        if (cropDraft !== null && (!cropDraft || typeof cropDraft !== 'object' || Array.isArray(cropDraft) ||
            Object.keys(cropDraft).length !== cropFields.length || !cropFields.every(key => Object.hasOwn(cropDraft, key) && rawNumber(cropDraft[key])) ||
            !validCrop(options.crop_box))) return null;
        return {job_id: value.job_id, options, numeric_draft: {...numericDraft}, crop_draft: cropDraft ? {...cropDraft} : null,
            dirty: value.dirty, recovery_required: value.recovery_required, revision: value.revision};
    }
    function readDrafts() {
        try {
            const raw = localStorage.getItem(draftStorageKey);
            if (typeof raw !== 'string' || raw.length > maxDraftStorageLength) return;
            const data = JSON.parse(raw);
            if (data?.version !== 1 || !Array.isArray(data.projects) || data.projects.length > maxStoredDrafts) return;
            for (const value of data.projects) {
                const draft = validatedDraft(value);
                if (draft) storedDrafts.set(draft.job_id, draft);
            }
        } catch (_) { /* Storage may be disabled, full, or contain an older/corrupt document. */ }
    }
    function persistDraft(record) {
        const options = {...record.options};
        for (const key of Object.keys(record.numericDraft)) {
            options[key] = defaults[key];
            if (key === 'pitch_semitones') options.tts_pitch = defaults.tts_pitch;
        }
        const draft = record.dirty || record.recoveryRequired ? validatedDraft({job_id: record.jobId, options,
            numeric_draft: record.numericDraft, crop_draft: record.cropDraft, dirty: record.dirty,
            recovery_required: record.recoveryRequired, revision: record.revision}) : null;
        storedDrafts.delete(record.jobId);
        if (draft) storedDrafts.set(record.jobId, draft);
        while (storedDrafts.size > maxStoredDrafts) {
            const key = storedDrafts.keys().next().value;
            storedDrafts.delete(key);
            if (records.has(key)) records.get(key).draftPersisted = false;
        }
        try {
            const raw = JSON.stringify({version: 1, projects: [...storedDrafts.values()]});
            if (raw.length > maxDraftStorageLength) throw new Error('Draft storage limit');
            localStorage.setItem(draftStorageKey, raw);
            record.draftPersisted = !record.dirty || Boolean(draft);
        } catch (_) { record.draftPersisted = false; }
    }
    function restoreDraft(record) {
        const draft = storedDrafts.get(record.jobId);
        if (!draft) return;
        record.options = clone(draft.options); record.numericDraft = {...draft.numeric_draft};
        for (const [key, raw] of Object.entries(record.numericDraft)) {
            const parsed = raw.trim() ? Number(raw) : NaN;
            record.options[key] = parsed;
            if (key === 'pitch_semitones') record.options.tts_pitch = parsed;
        }
        record.cropDraft = draft.crop_draft ? {...draft.crop_draft} : null;
        if (record.cropDraft) {
            const box = cropFromDraft(record.cropDraft);
            if (validCrop(box)) { record.options.crop_box = box; record.cropDraft = null; }
            else record.cropError = cropDraftError;
        }
        record.lastCrop = record.options.crop_box;
        record.dirty = draft.dirty; record.revision = draft.revision; record.draftPersisted = true;
        record.recoveryRequired = draft.recovery_required; record.loadFailed = draft.recovery_required;
    }
    function beforeUnload(event) {
        const drafts = [...records.values()].filter(record => record.dirty || record.recoveryRequired);
        for (const record of drafts) persistDraft(record);
        const unsavedSrt = [...records.values()].some(record => record.srtDirty);
        if (!drafts.length && !unsavedSrt) return;
        event.preventDefault(); event.returnValue = '';
    }
    function formatSrtTimestamp(ms) {
        const safe = Math.max(0, Math.min(86400000, Math.round(finite(ms) ? ms : 0)));
        const hours = Math.floor(safe / 3600000);
        const minutes = Math.floor(safe / 60000) % 60;
        const seconds = Math.floor(safe / 1000) % 60;
        const millis = safe % 1000;
        return `${String(hours).padStart(2, '0')}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')},${String(millis).padStart(3, '0')}`;
    }
    function parseSrtTimestamp(value) {
        if (typeof value !== 'string') return null;
        const match = /^(\d{1,3}):([0-5]\d):([0-5]\d)[,.](\d{3})$/.exec(value.trim());
        if (!match) return null;
        const ms = ((Number(match[1]) * 60 + Number(match[2])) * 60 + Number(match[3])) * 1000 + Number(match[4]);
        return ms <= 86400000 ? ms : null;
    }
    function findActiveCueIndex(cues, ms) {
        if (!Array.isArray(cues) || !cues.length || !finite(ms) || ms < 0) return -1;
        let lo = 0, hi = cues.length - 1, candidate = -1;
        while (lo <= hi) {
            const mid = (lo + hi) >> 1;
            if (cues[mid].start_ms <= ms) { candidate = mid; lo = mid + 1; }
            else hi = mid - 1;
        }
        for (let i = candidate; i >= 0; i--) {
            if (ms >= cues[i].start_ms && ms < cues[i].end_ms) return i;
            if (ms - cues[i].start_ms > 60000) break;
        }
        return -1;
    }
    function sliceWordsBalanced(words, maxWords) {
        const limit = clamp(Number.isInteger(maxWords) ? maxWords : 4, 2, 8);
        if (!words.length) return [];
        const chunks = [];
        let index = 0;
        while (index < words.length) {
            const remaining = words.length - index;
            if (remaining === limit + 1 && limit >= 3) {
                const split = Math.ceil(remaining / 2);
                chunks.push(words.slice(index, index + split));
                chunks.push(words.slice(index + split));
                break;
            }
            chunks.push(words.slice(index, index + limit));
            index += limit;
        }
        return chunks;
    }
    function wordWeight(word) {
        const letters = (word.match(/[0-9A-Za-z\u00C0-\u024F\u1E00-\u1EFF]/g) || []).length;
        const pause = /[.!?…]$/.test(word) ? 3.5 : /[,;:]$/.test(word) ? 1.8 : 0;
        return Math.max(1.5, letters) + pause;
    }
    // CSS object-fit: contain leaves letterboxing. Overlay coordinates are relative to this content rect, never the element box.
    function containRect(width, height, sourceWidth, sourceHeight) {
        if (![width, height, sourceWidth, sourceHeight].every(value => finite(value) && value > 0)) return null;
        const scale = Math.min(width / sourceWidth, height / sourceHeight), w = sourceWidth * scale, h = sourceHeight * scale;
        return {x: (width - w) / 2, y: (height - h) / 2, width: w, height: h};
    }
    function adjustCrop(box, handle, dx, dy) {
        if (!validCrop(box) || !finite(dx) || !finite(dy)) return null;
        const min = .001;
        let {x, y, width, height} = box;
        if (!['nw', 'ne', 'sw', 'se'].includes(handle)) {
            x = clamp(x + dx, 0, 1 - width); y = clamp(y + dy, 0, 1 - height);
        } else {
            const right = x + width, bottom = y + height;
            if (handle.includes('w')) { x = clamp(x + dx, 0, right - min); width = right - x; }
            else width = clamp(width + dx, min, 1 - x);
            if (handle.includes('n')) { y = clamp(y + dy, 0, bottom - min); height = bottom - y; }
            else height = clamp(height + dy, min, 1 - y);
        }
        return Object.fromEntries(Object.entries({x, y, width, height}).map(([key, value]) => [key, Math.round(value * 1e6) / 1e6]));
    }
    function safeOutputUrl(value, jobId, taskId) {
        if (typeof value !== 'string' || !value || typeof taskId !== 'string' || !taskId) return '';
        try {
            const base = new URL(window.location.href), url = new URL(value, base);
            if (url.origin !== base.origin || url.username || url.password || url.hash ||
                url.pathname !== `/api/editor/jobs/${encodeURIComponent(taskId)}/output`) return '';
            return url.pathname + url.search;
        } catch (_) { return ''; }
    }
    function validTask(task, jobId, preview = false) {
        return Boolean(task && typeof task === 'object' && typeof task.id === 'string' && task.id &&
            (task.job_id === jobId || (preview && !task.job_id)) && Object.hasOwn(statuses, task.status) &&
            ['render', 'extract_audio', 'tts', 'tts_preview', 'preview', 'audio_preview', 'capcut_draft', 'asr'].includes(task.action));
    }
    async function request(url, options = {}) {
        const {timeoutMs = 20000, ...rest} = options, method = (rest.method || 'GET').toUpperCase();
        const headers = new Headers(rest.headers || {});
        if (window.VietSubToken) await window.VietSubToken.ready;
        headers.set('X-VietSub-Token', document.querySelector('meta[name="api-token"]')?.content || '');
        const multipart = rest.body instanceof FormData;
        if (method !== 'GET' && !multipart) headers.set('Content-Type', 'application/json');
        const controller = new AbortController(), timer = setTimeout(() => controller.abort(), timeoutMs);
        try {
            const response = await fetch(url, {...rest, method, headers, credentials: 'same-origin', signal: controller.signal});
            let data;
            try { data = await response.json(); } catch (_) { throw new Error(t('editor.auto_edit_nhan_phan_hoi')); }
            if (!response.ok) {
                const error = new Error(typeof data?.error === 'string' ? data.error : `Auto Edit: HTTP ${response.status}`);
                error.status = response.status; throw error;
            }
            if (!data || typeof data !== 'object') throw new Error(t('editor.auto_edit_nhan_du_lieu'));
            return data;
        } catch (error) {
            let failure = error;
            if (error.name === 'AbortError') failure = new Error(t('editor.auto_edit_khong_phan_hoi', {timeoutMs: Math.round(timeoutMs / 1000)}));
            else if (error instanceof TypeError) failure = new Error(t('editor.khong_ket_noi_duoc_auto'));
            if (method !== 'GET' && (!failure.status || failure.status >= 500)) failure.uncertainMutation = true;
            throw failure;
        } finally { clearTimeout(timer); }
    }
    function notify(message, state = '') {
        $('editor-status').textContent = message; $('editor-status').dataset.state = state;
    }
    function edited(record = current) {
        if (!record) return;
        record.dirty = true; record.revision++; persistDraft(record);
    }
    function canEdit() { return Boolean(current?.loaded && current.snapshot.availability?.video === true); }
    function running(record = current) { return activeStatuses.has(record?.task?.status); }
    function coreReady() { return capabilities?.ffmpeg === true && capabilities?.ffprobe === true; }
    function ttsProviderInfo(provider) {
        if (!Array.isArray(capabilities?.tts_providers)) return null;
        return capabilities.tts_providers.find(item => item && item.name === provider) || null;
    }
    function ttsReady() {
        const provider = current?.options.tts_provider || defaults.tts_provider;
        const edge = capabilities?.optional?.edge_tts?.available === true;
        const capcut = capabilities?.capcut_compat === undefined || capabilities.capcut_compat === true;
        if (provider === 'edge_tts') return edge;
        if (provider === 'capcut_internal') return capcut || (current?.options.tts_fallback === true && edge);
        const info = ttsProviderInfo(provider);
        if (info) return info.requires_key !== true || info.configured === true;
        return false;
    }
    function needsSeparator() { return current?.options.audio_mode === 'instrumental' && capabilities?.optional?.audio_separator?.available !== true; }
    function controlLabel(control, fallback) {
        const label = control?.labels?.[0];
        if (!label) return fallback;
        if (typeof label.cloneNode === 'function') {
            const copy = label.cloneNode(true);
            copy.querySelectorAll?.('select, input, textarea, button, small, [role="note"]').forEach(node => node.remove());
            const text = copy.textContent?.replace(/\s+/g, ' ').trim();
            if (text) return text;
        }
        return label.textContent?.trim() || fallback;
    }
    function checkForm() {
        const validation = validateOptions(current?.options || defaults), errors = validation.errors;
        if (errors.pitch_semitones) delete errors.tts_pitch;
        if (current?.cropError) errors.crop_box = current.cropError;
        for (const control of optionControls) {
            const error = errors[control.dataset.editorOption];
            control.setAttribute('aria-invalid', String(Boolean(error)));
            const help = (control.getAttribute('aria-describedby') || '').split(/\s+/).filter(id => id && id !== 'editor-form-error');
            control.setAttribute('aria-describedby', [...help, 'editor-form-error'].join(' '));
        }
        const cropError = errors.crop_box || (current?.options.crop_box === null && current.options.mask_mode !== 'none' ? t('editor.bat_vung_che_hoac_chon') : '');
        if (cropError) errors.crop_box = cropError;
        $('editor-crop-error').textContent = cropError;
        for (const field of cropFields) $(`editor-crop-${field}`).setAttribute('aria-invalid', String(Boolean(cropError)));
        $('editor-form-error').textContent = Object.entries(errors).filter(([key]) => key !== 'crop_box')
            .map(([key, message]) => `${controlLabel(controlByKey[key], key)}: ${message}`).join(' ');
        return {options: validation.options, errors};
    }
    function refreshControls() {
        if (!initialized) return;
        const editable = canEdit(), busy = Boolean(current?.busy || current?.loading), active = running(), invalid = Object.keys(checkForm().errors).length > 0;
        const launch = editable && !busy && !active && !invalid && coreReady() && !current?.recoveryRequired;
        $('editor-options-fieldset').disabled = !editable;
        $('editor-save-btn').disabled = !editable || busy || active || invalid || Boolean(current?.recoveryRequired);
        const encoderReady = current?.options.encoder === 'auto' || capabilities?.encoders?.[current?.options.encoder] === true;
        $('editor-render-btn').disabled = !launch || !encoderReady || current?.snapshot.ready !== true || needsSeparator() || (current?.options.tts_enabled && !ttsReady());
        $('editor-extract-btn').disabled = !launch;
        if ($('editor-asr-btn')) $('editor-asr-btn').disabled = !launch;
        $('editor-tts-generate-btn').disabled = !launch || !ttsReady() || current?.snapshot.availability?.translated_srt !== true;
        $('editor-tts-preview-btn').disabled = !launch || !ttsReady();
        if ($('editor-audio-preview')) $('editor-audio-preview').disabled = !launch || (current?.options.tts_enabled && !ttsReady());
        if ($('editor-draft-btn')) $('editor-draft-btn').disabled = $('editor-render-btn').disabled;
        syncAudioControls();
        $('editor-load-voices-btn').disabled = !editable || busy || Boolean(current?.voicesLoading);
        $('editor-watermark-file').disabled = !editable || busy || active || Boolean(current?.recoveryRequired);
        $('editor-cancel-btn').disabled = !active || busy;
        $('editor-cancel-btn').textContent = current?.busy === 'cancel' ? t('editor.dang_huy') : t('editor.huy_tac_vu');
        $('editor-send-publish-btn').disabled = !current?.videoOutput || busy || active;
        $('editor-crop-enabled').disabled = !editable;
        for (const field of cropFields) $(`editor-crop-${field}`).disabled = !editable || !current?.options.crop_box;
        for (const id of ['editor-crop-reset', 'editor-crop-lower']) $(id).disabled = !editable;
        $('editor-crop-box').setAttribute('aria-disabled', String(!editable));
        $('editor-crop-box').tabIndex = editable && current?.options.crop_box ? 0 : -1;
        $('editor-dirty').textContent = !current ? t('editor.chua_co_project') : current.loading ? t('editor.dang_nap_cau_hinh') : current.loadFailed ? t('editor.chua_xac_nhan_cau_hinh') : current.dirty ?
            t('editor.co_thay_doi_chua_luu', {value: current.draftPersisted ? '' : t('editor.khong_luu_duoc_ban_nhap')}) : t('editor.da_dong_bo_cau_hinh');
        $('editor-dirty').dataset.dirty = String(Boolean(current?.dirty));
        const reason = !current ? t('editor.nhan_project_vietsub_de_bat') : !editable ? t('editor.video_nguon_khong_con_kha') :
            current.recoveryRequired ? t('editor.chua_xac_nhan_phan_hoi') :
            active ? t('editor.tac_vu_dang_dung_cau') :
            invalid ? t('editor.sua_cac_truong_duoc_danh') : !coreReady() ? t('editor.kiem_tra_ffmpeg_ffprobe_trong') :
            !encoderReady ? t('editor.encoder_da_chon_khong_kha') : needsSeparator() ? t('editor.render_giu_nhac_can_runtime') :
            current.options.tts_enabled && !ttsReady() ? t('editor.provider_tts_da_chon_chua') : '';
        $('editor-action-help').textContent = reason;
        $('editor-render-btn').title = reason || t('editor.render_video_bang_cau_hinh');
        $('editor-options-form').setAttribute('aria-busy', String(current?.busy === 'save' || current?.loading === true));
        $('editor-suggest-hooks-btn') && ($('editor-suggest-hooks-btn').disabled = !editable || busy || Boolean(current?.hooksBusy) || current?.snapshot?.availability?.translated_srt !== true,
            $('editor-suggest-hooks-btn').textContent = current?.hooksBusy ? t('editor.dang_goi_y_hook') : t('editor.ai_goi_y_hook'));
        if ($('editor-subtitle-default-style-btn')) $('editor-subtitle-default-style-btn').disabled = !editable || busy || active;
        if ($('editor-subtitle-apply-all-btn')) $('editor-subtitle-apply-all-btn').disabled = !editable || busy || active || invalid || Boolean(current?.recoveryRequired);
        paintSrtStaleAlert();
        refreshSrtControls();
        renderProjectTabs();
    }
    function paintSrtStaleAlert(record = current) {
        const alertBox = $('editor-srt-stale-alert');
        if (!alertBox) return;
        const stale = record?.srtStaleAssets || record?.snapshot?.srt_stale_assets || null;
        const videoStale = Boolean(stale?.edited_video);
        const ttsStale = Boolean(stale?.tts_audio);
        alertBox.hidden = !(videoStale || ttsStale);
        if (alertBox.hidden) return;
        const title = document.createElement('strong');
        title.textContent = t('editor.srt_vua_duoc_chinh_sua');
        const copy = document.createElement('span');
        copy.textContent = videoStale && ttsStale
            ? t('editor.video_da_render_va_giong')
            : videoStale
                ? t('editor.video_da_render_cu_hon')
                : t('editor.giong_doc_tts_cu_hon');
        alertBox.replaceChildren(title, copy);
    }
    function writeForm() {
        if (!current) return;
        for (const control of optionControls) {
            const value = current.options[control.dataset.editorOption];
            if (control.type === 'checkbox') control.checked = value;
            else if (control.dataset.editorOption !== 'tts_voice') control.value = current.numericDraft[control.dataset.editorOption] ?? String(value);
        }
        renderVoices(); writeCropInputs(); refreshControls(); syncOverlay();
    }
    function estimatedDuration(duration, speed) {
        if (!finite(duration) || duration <= 0 || !finite(speed) || speed < .5 || speed > 2) return '—';
        const seconds = duration / speed, minutes = Math.floor(seconds / 60);
        return `${String(minutes).padStart(2, '0')}:${(seconds % 60).toFixed(2).padStart(5, '0')}`;
    }
    function syncAudioControls() {
        const options = current?.options || defaults, video = $('editor-video');
        for (const [id, key] of [['editor-speed-range', 'speed'], ['editor-tts-speed-range', 'tts_speed'], ['editor-pitch-range', 'pitch_semitones'], ['editor-outline-range', 'outline']]) {
            const input = $(id);
            if (input && finite(options[key])) input.value = String(options[key]);
        }
        const output = $('editor-speed-duration');
        if (output) output.textContent = t('editor.thoi_luong_du_kien_estimatedduration', {estimatedDuration: estimatedDuration(video.duration || current?.snapshot.manifest?.source_duration, options.speed)});
        if ($('editor-isolate-vocals')) $('editor-isolate-vocals').checked = options.audio_mode === 'instrumental';
        for (const chip of $('editor-options-form').querySelectorAll('[data-editor-preset]')) if (chip.dataset.editorPreset) chip.setAttribute('aria-pressed', String(options[chip.dataset.editorPreset] === chip.dataset.presetValue));
        const chips = $('editor-options-form').querySelectorAll('[data-pitch-preset]');
        for (const chip of chips) if (chip.dataset.pitchPreset !== undefined) chip.setAttribute('aria-pressed', String(Number(chip.dataset.pitchPreset) === options.pitch_semitones));
        // The source player contains no generated speech. New options always
        // preserve its pitch; only legacy API responses retain tape-style preview.
        const scoped = Object.hasOwn(options, 'tts_change_pitch');
        if (finite(options.speed) && options.speed >= .5 && options.speed <= 2) video.playbackRate = options.speed;
        video.preservesPitch = scoped || !options.change_audio_pitch;
        const help = $('editor-pitch-help');
        if (help) help.textContent = (scoped ? '' : t('editor.cau_hinh_cu_video_nguon')) +
            t('editor.cao_do_va_cac_chip');
    }
    function setAudioOption(key, value) {
        const control = controlByKey[key];
        if (!control || !canEdit()) return;
        control.value = String(value); optionChanged({target: control});
    }
    function writeCropInputs() {
        const box = current?.options.crop_box;
        $('editor-crop-enabled').checked = Boolean(box);
        for (const field of cropFields) $(`editor-crop-${field}`).value = current?.cropDraft?.[field] ?? (box ? String(Number((box[field] * 100).toFixed(3))) : '');
        updateCropSummary();
    }
    function updateCropSummary() {
        const box = current?.options.crop_box;
        if (current) $('editor-crop').textContent = validCrop(box) ? t('editor.x_fixed_y_fixed2_rong', {fixed: box.x.toFixed(4), fixed2: box.y.toFixed(4), fixed3: box.width.toFixed(4), fixed4: box.height.toFixed(4)}) : t('editor.khong_dung_vung_che');
        else if ($('editor-crop')) $('editor-crop').textContent = '';
    }
    function setCrop(box, writeInputs = true) {
        if (!canEdit() || (box !== null && !validCrop(box))) return;
        current.options.crop_box = box ? {...box} : null; current.cropError = ''; current.cropDraft = null;
        if (box) current.lastCrop = {...box};
        edited();
        if (writeInputs) writeCropInputs(); else updateCropSummary();
        syncOverlay(); refreshControls();
    }
    function cropInputChanged() {
        if (!canEdit()) return;
        current.cropDraft = Object.fromEntries(cropFields.map(key => [key, $(`editor-crop-${key}`).value]));
        const box = cropFromDraft(current.cropDraft);
        if (!validCrop(box)) {
            current.cropError = cropDraftError;
            edited(); refreshControls(); return;
        }
        setCrop(box, false);
    }
    function sourceContent() {
        const video = $('editor-video'), surface = $('editor-source-surface');
        const vr = video.getBoundingClientRect(), sr = surface.getBoundingClientRect(), resolution = current?.snapshot.manifest?.source_resolution;
        const fit = containRect(vr.width, vr.height, video.videoWidth || resolution?.width, video.videoHeight || resolution?.height);
        return fit ? {...fit, left: vr.left - sr.left - (surface.clientLeft || 0) + fit.x, top: vr.top - sr.top - (surface.clientTop || 0) + fit.y} : null;
    }
    function syncOverlay() {
        if (!initialized) return;
        const content = drag?.record === current ? drag.content : sourceContent(), box = current?.options.crop_box, layer = $('editor-crop-layer'), rect = $('editor-crop-box');
        layer.hidden = !content || !validCrop(box) || $('editor-video').hidden;
        if (!layer.hidden) {
            for (const [key, value] of Object.entries({left: content.left, top: content.top, width: content.width, height: content.height})) layer.style[key] = `${value}px`;
            for (const [key, value] of Object.entries({left: box.x, top: box.y, width: box.width, height: box.height})) rect.style[key] = `${value * 100}%`;
            rect.setAttribute('aria-label', t('editor.vung_che_x_value_y', {value: (box.x * 100).toFixed(1), value2: (box.y * 100).toFixed(1), value3: (box.width * 100).toFixed(1), value4: (box.height * 100).toFixed(1)}));
            rect.dataset.maskMode = current.options.mask_mode;
        }
        renderLiveSubtitle(content);
        renderLiveBanner(content);
    }
    function renderLiveBanner(cachedContent = null) {
        if (!initialized) return;
        const overlay = $('editor-live-banner'), video = $('editor-video');
        if (!overlay) return;
        const record = current, content = cachedContent || sourceContent();
        const text = (record?.options?.banner_text || '').trim();
        if (!record || !text || video.hidden || !content) {
            overlay.hidden = true;
            return;
        }
        const opts = record.options;
        const resolution = record.snapshot.manifest?.source_resolution;
        const sourceH = video.videoHeight || resolution?.height || 1080;
        const scaledSize = Math.max(11, Math.min(34, Math.round((opts.font_size || 48) * 0.72 * (content.height / sourceH))));
        overlay.hidden = false;
        for (const [key, value] of Object.entries({left: content.left, top: content.top, width: content.width, height: content.height})) overlay.style[key] = `${value}px`;
        overlay.dataset.position = opts.banner_position === 'bottom' ? 'bottom' : 'top';
        const bar = document.createElement('span');
        bar.className = 'editor-live-banner-box';
        bar.style.fontFamily = `'${opts.font || 'Anton'}', sans-serif`;
        bar.style.fontSize = `${scaledSize}px`;
        bar.style.color = opts.subtitle_highlight_color || '#ffd54a';
        bar.textContent = text;
        overlay.replaceChildren(bar);
    }
    function renderHooksList(record = current) {
        const list = $('editor-hooks-list');
        if (!list) return;
        const hooks = Array.isArray(record?.hooks) ? record.hooks : [];
        if (!hooks.length) {
            list.replaceChildren();
            list.hidden = true;
            return;
        }
        const nodes = hooks.map(text => {
            const chip = document.createElement('button');
            chip.type = 'button';
            chip.className = 'hook-chip';
            chip.textContent = text;
            chip.dataset.hookText = text;
            chip.title = t('editor.bam_de_dien_vao_top');
            return chip;
        });
        list.replaceChildren(...nodes);
        list.hidden = false;
    }
    async function suggestHooks() {
        const record = current;
        if (!record || !canEdit() || record.hooksBusy || record.busy) return;
        const sequence = ++hookSequence;
        record.hooksBusy = true;
        refreshControls();
        if ($('editor-hooks-status')) {
            $('editor-hooks-status').textContent = t('editor.dang_tao_3_5_cau');
            $('editor-hooks-status').dataset.state = '';
        }
        try {
            const data = await request(`/api/editor/projects/${encodeURIComponent(record.jobId)}/suggest-hooks`, {
                method: 'POST', body: '{}', timeoutMs: 65000,
            });
            if (sequence !== hookSequence || current !== record) return;
            if (!Array.isArray(data.hooks) || !data.hooks.length) throw new Error(t('editor.ai_chua_tra_ve_danh'));
            record.hooks = data.hooks.filter(item => typeof item === 'string' && item.trim()).slice(0, 5);
            renderHooksList(record);
            if ($('editor-hooks-status')) {
                $('editor-hooks-status').textContent = t('editor.da_goi_y_count_cau', {count: record.hooks.length, value: data.provider || 'AI'});
            }
        } catch (error) {
            if (sequence !== hookSequence || current !== record) return;
            if ($('editor-hooks-status')) {
                $('editor-hooks-status').textContent = error.message;
                $('editor-hooks-status').dataset.state = 'error';
            }
        } finally {
            record.hooksBusy = false;
            if (current === record) refreshControls();
        }
    }
    function applyChannelPreset(detail) {
        if (!detail || !detail.editor_options || !current || !canEdit()) return;
        if (typeof detail.apply_sequence === 'number') {
            if (detail.apply_sequence < applyPresetSequence) return;
            applyPresetSequence = detail.apply_sequence;
        }
        const targetJobId = typeof detail.target_job_id === 'string' ? detail.target_job_id : null;
        if (targetJobId && targetJobId !== current.jobId) {
            notify(t('editor.ho_so_kenh_vua_ap'));
            return;
        }
        const merged = {...detail.editor_options};
        if (targetJobId === '' && merged.watermark_path && merged.watermark_path !== current.options.watermark_path) {
            merged.watermark_path = '';
            merged.watermark_enabled = false;
        }
        const presetLeavesCropUnset = detail.preset_crop_box === null || merged.crop_box === null;
        if (presetLeavesCropUnset && validCrop(current.options.crop_box)) {
            merged.crop_box = {...current.options.crop_box};
        } else if (presetLeavesCropUnset && current.options.crop_box === null && current.dirty) {
            merged.crop_box = null;
            if (merged.mask_mode !== 'none') merged.mask_mode = 'none';
        }
        const validation = validateOptions(merged);
        if (Object.keys(validation.errors).length) {
            notify(t('editor.mot_so_tuy_chon_trong'), 'error');
            return;
        }
        current.options = validation.options;
        current.numericDraft = {};
        current.cropDraft = null;
        current.cropError = '';
        if (current.options.crop_box) current.lastCrop = {...current.options.crop_box};
        edited(current);
        writeForm();
        notify(t('editor.da_ap_dung_cau_hinh', {value: detail.preset_name || ''}));
    }
    function applySubtitleCase(text, mode = 'original') {
        const raw = typeof text === 'string' ? text : '';
        if (!raw || mode === 'original') return raw;
        if (mode === 'upper') return raw.toLocaleUpperCase('vi-VN');
        if (mode === 'lower') return raw.toLocaleLowerCase('vi-VN');
        const letterRe = /\p{L}/u;
        const digitRe = /\p{N}/u;
        if (mode === 'title') {
            let inWord = false, out = '';
            for (const ch of raw) {
                if (letterRe.test(ch)) {
                    out += inWord ? ch : ch.toLocaleUpperCase('vi-VN');
                    inWord = true;
                } else if (digitRe.test(ch) || ch === '_') {
                    out += ch;
                    inWord = true;
                } else {
                    out += ch;
                    inWord = false;
                }
            }
            return out;
        }
        if (mode === 'sentence') {
            const chars = [...raw];
            let capNext = true;
            for (let i = 0; i < chars.length; i++) {
                const ch = chars[i];
                if (capNext) {
                    if (letterRe.test(ch)) { chars[i] = ch.toLocaleUpperCase('vi-VN'); capNext = false; }
                    else if (digitRe.test(ch)) capNext = false;
                }
                if ('.!?\u2026'.includes(ch)) capNext = true;
                else if (ch === '\n') {
                    const rest = chars.slice(i + 1).join('').replace(/^[ \t]+/, '');
                    if (/^[-\u2013\u2014]/.test(rest)) capNext = true;
                }
            }
            return chars.join('');
        }
        return raw;
    }
    function applyDefaultSubtitleStyle() {
        if (!canEdit() || !current) return;
        Object.assign(current.options, {
            subtitle_enabled: true,
            subtitle_preset: 'capcut',
            font: 'Anton',
            font_size: 48,
            text_color: '#ffffff',
            outline_color: '#000000',
            outline: 3,
            shadow: 1,
            border_style: 'outline',
            case_mode: 'original',
            back_color: '#000000',
        });
        delete current.numericDraft.font_size;
        delete current.numericDraft.outline;
        delete current.numericDraft.shadow;
        current.lastLiveSubtitleKey = '';
        edited(current);
        writeForm();
        notify(t('editor.da_dat_kieu_mac_dinh'));
    }
    async function applyStyleToAllMainSubtitles() {
        if (!canEdit() || !current) return;
        current.options.subtitle_enabled = true;
        current.lastLiveSubtitleKey = '';
        edited(current);
        writeForm();
        const count = current.srtCues?.length || 0;
        await save();
        if (current && !current.dirty) notify(t('editor.da_ap_dung_tat_ca_phu_de', {count}));
    }
    function renderLiveSubtitle(cachedContent = null) {
        if (!initialized) return;
        const overlay = $('editor-live-subtitle'), video = $('editor-video');
        if (!overlay) return;
        const record = current, content = cachedContent || sourceContent();
        if (!record || !record.options.subtitle_enabled || video.hidden || !content || !record.srtCues?.length) {
            overlay.hidden = true;
            if (record) record.lastLiveSubtitleKey = '';
            return;
        }
        const nowMs = Math.round((finite(video.currentTime) ? video.currentTime : 0) * 1000);
        const idx = record.activeCueIndex >= 0 && record.srtCues[record.activeCueIndex] &&
            nowMs >= record.srtCues[record.activeCueIndex].start_ms && nowMs < record.srtCues[record.activeCueIndex].end_ms
            ? record.activeCueIndex : findActiveCueIndex(record.srtCues, nowMs);
        if (idx < 0 || !record.srtCues[idx]) {
            overlay.hidden = true;
            record.lastLiveSubtitleKey = '';
            return;
        }
        const cue = record.srtCues[idx], opts = record.options;
        const displayText = applySubtitleCase(cue.text, opts.case_mode || 'original');
        const resolution = record.snapshot.manifest?.source_resolution;
        const sourceH = video.videoHeight || resolution?.height || 1080;
        const scaledSize = Math.max(11, Math.min(44, Math.round((opts.font_size || 48) * (content.height / sourceH))));
        overlay.hidden = false;
        for (const [key, value] of Object.entries({left: content.left, top: content.top, width: content.width, height: content.height})) overlay.style[key] = `${value}px`;
        overlay.dataset.position = opts.subtitle_position === 'top' ? 'top' : 'bottom';
        const bottomRatio = opts.subtitle_position === 'crop' && validCrop(opts.crop_box)
            ? clamp(1 - (opts.crop_box.y + opts.crop_box.height), 0.02, 0.9)
            : 0.04;
        overlay.style.paddingTop = `${Math.round(content.height * 0.03)}px`;
        overlay.style.paddingBottom = `${Math.round(content.height * bottomRatio)}px`;
        const mode = opts.subtitle_animation || 'static';
        const duration = Math.max(1, cue.end_ms - cue.start_ms);
        const ratio = clamp((nowMs - cue.start_ms) / duration, 0, 1);
        const words = displayText.replace(/\s+/g, ' ').trim().split(' ').filter(Boolean);
        let activeWord = -1, chunkIndex = 0;
        if (mode !== 'static' && words.length) {
            const weights = words.map(wordWeight), total = weights.reduce((a, b) => a + b, 0) || 1;
            let acc = 0;
            activeWord = words.length - 1;
            for (let i = 0; i < weights.length; i++) {
                acc += weights[i];
                if (ratio <= acc / total) { activeWord = i; break; }
            }
        }
        let chunks = [words];
        if (mode === 'word_pop' && words.length) {
            chunks = sliceWordsBalanced(words, opts.subtitle_max_words_per_chunk);
            let seen = 0;
            for (let ci = 0; ci < chunks.length; ci++) {
                if (activeWord < seen + chunks[ci].length || ci === chunks.length - 1) {
                    chunkIndex = ci;
                    activeWord = Math.max(0, activeWord - seen);
                    break;
                }
                seen += chunks[ci].length;
            }
        }
        const renderKey = `${idx}|${displayText}|${mode}|${opts.font}|${scaledSize}|${opts.text_color}|${opts.outline_color}|${opts.subtitle_highlight_color}|${opts.back_color}|${opts.subtitle_preset}|${opts.border_style}|${opts.outline}|${opts.shadow}|${chunkIndex}|${activeWord}`;
        if (record.lastLiveSubtitleKey === renderKey) return;
        record.lastLiveSubtitleKey = renderKey;
        const box = document.createElement('span');
        box.className = 'editor-live-subtitle-box';
        box.style.fontFamily = `'${opts.font || 'Anton'}', sans-serif`;
        box.style.fontWeight = (opts.font || 'Anton') === 'Anton' ? '400' : '700';
        box.style.fontSize = `${scaledSize}px`;
        box.style.color = opts.text_color || '#ffffff';
        const isBox = opts.border_style === 'box' || (opts.border_style !== 'outline' && opts.subtitle_preset === 'social');
        const stroke = Math.max(0, Number(opts.outline ?? 3));
        const shadow = Math.max(0, Math.round(opts.shadow ?? 1));
        const outlineColor = opts.outline_color || opts.back_color || '#000000';
        const backColor = opts.back_color || '#000000';
        if (isBox) {
            box.style.backgroundColor = `${backColor}cc`;
            box.style.textShadow = shadow > 0 ? `${shadow}px ${shadow}px ${shadow + 1}px #000` : 'none';
        } else {
            box.style.backgroundColor = 'transparent';
            const r = Math.min(4, Math.max(0, Math.round(stroke)));
            const shadows = [];
            if (r > 0) {
                for (const [dx, dy] of [[-r, 0], [r, 0], [0, -r], [0, r], [-r, -r], [r, -r], [-r, r], [r, r]]) {
                    shadows.push(`${dx}px ${dy}px 0 ${outlineColor}`);
                }
            }
            if (shadow > 0) shadows.push(`${shadow}px ${shadow}px ${shadow + 2}px ${backColor}`);
            box.style.textShadow = shadows.join(', ') || 'none';
        }
        if (mode === 'static' || !words.length) {
            box.textContent = displayText;
        } else if (mode === 'karaoke_highlight') {
            words.forEach((word, wi) => {
                const span = document.createElement('span');
                span.className = 'editor-live-subtitle-word';
                span.textContent = wi < words.length - 1 ? `${word} ` : word;
                if (wi <= activeWord) span.style.color = opts.subtitle_highlight_color || '#ffd54a';
                box.appendChild(span);
            });
        } else {
            const visible = chunks[chunkIndex] || words;
            visible.forEach((word, wi) => {
                const span = document.createElement('span');
                span.className = wi === activeWord ? 'editor-live-subtitle-word is-pop' : 'editor-live-subtitle-word';
                span.textContent = wi < visible.length - 1 ? `${word} ` : word;
                if (wi === activeWord) span.style.color = opts.subtitle_highlight_color || '#ffd54a';
                box.appendChild(span);
            });
        }
        overlay.replaceChildren(box);
    }
    function setSrtStatus(message, state = '', record = current) {
        if (record) {
            record.srtStatusMessage = message;
            record.srtStatusState = state;
        }
        if (record && current !== record) return;
        const el = $('editor-srt-status');
        if (!el) return;
        el.textContent = message;
        el.dataset.state = state;
        // The tools menu floats over this line; close it so the message can be read.
        const tools = $('editor-srt-tools');
        if (tools && message) tools.open = false;
    }
    function refreshSrtControls() {
        if (!initialized) return;
        const card = $('editor-srt-card');
        if (!card) return;
        const record = current;
        const hasCues = Boolean(record?.srtCues?.length);
        card.hidden = !record || (!hasCues && !record.srtLoading && !record.srtLoadFailed);
        const locked = Boolean(record?.srtLocked || running(record) || record?.srtSaving || record?.busy || record?.recoveryRequired);
        const editable = Boolean(record && hasCues && !locked);
        if ($('editor-srt-count')) $('editor-srt-count').textContent = t('editor.value_cau', {value: record?.srtCues?.length || 0});
        const dirtyEl = $('editor-srt-dirty');
        if (dirtyEl) {
            dirtyEl.textContent = !record ? t('editor.chua_co_srt') : record.srtLoading ? t('editor.dang_nap_srt') :
                record.srtSaving ? t('editor.dang_luu_srt') : record.srtDirty ? t('editor.srt_chua_luu') : t('editor.da_dong_bo_srt');
            dirtyEl.dataset.dirty = String(Boolean(record?.srtDirty));
        }
        paintSrtStaleAlert(record);
        $('editor-srt-add-btn').disabled = !editable;
        $('editor-srt-save-btn').disabled = !editable || !record.srtDirty || record.srtInvalidCount > 0;
        $('editor-srt-restore-btn').disabled = !editable || !record.srtHasBackup;
        $('editor-srt-replace-all-btn').disabled = !editable || !($('editor-srt-search')?.value || '').trim();
        $('editor-srt-apply-glossary-btn').disabled = !editable;
        for (const id of ['editor-srt-check-btn', 'editor-srt-normalize-btn', 'editor-srt-ai-review-btn', 'editor-srt-extend-btn', 'editor-srt-shift-btn']) {
            if ($(id)) $(id).disabled = !editable;
        }
        for (const id of ['editor-srt-export-vtt-btn', 'editor-srt-export-bilingual-btn']) {
            if ($(id)) $(id).disabled = !record || !hasCues || Boolean(record.srtSaving);
        }
        const rowLocked = Boolean(record?.srtLocked || running(record) || record?.srtSaving);
        if (record && hasCues && record._lastRowLocked !== rowLocked) {
            record._lastRowLocked = rowLocked;
            const onlyOne = record.srtCues.length <= 1;
            for (const row of (record.srtRowByIndex || [])) {
                if (!row) continue;
                const head = row.children?.[0];
                if (head?.children) {
                    if (head.children[1]) head.children[1].disabled = rowLocked;
                    if (head.children[2]) head.children[2].disabled = rowLocked;
                    if (head.children[3]) head.children[3].disabled = rowLocked || onlyOne;
                }
                const last = row.children?.[row.children.length - 1];
                if (last?.dataset?.srtField === 'text') last.disabled = rowLocked;
            }
        }
        renderProjectTabs();
    }
    function populateEditorGlossaries(store) {
        if (store && Array.isArray(store.profiles) && store.profiles.length) {
            editorGlossaries = store.profiles;
            editorActiveGlossaryId = store.active_id || store.profiles[0].id;
            editorGlossariesLoaded = true;
        }
        const select = $('editor-srt-glossary-select');
        if (!select) return;
        const previous = select.value;
        const nodes = editorGlossaries.map(profile => {
            const option = document.createElement('option');
            option.value = profile.id;
            const count = Array.isArray(profile.entries) ? profile.entries.length : 0;
            option.textContent = `${profile.name}${count ? ` (${count})` : ''}`;
            return option;
        });
        select.replaceChildren(...nodes);
        select.value = editorGlossaries.some(p => p.id === previous) ? previous : editorActiveGlossaryId;
    }
    async function loadEditorGlossaries() {
        if (editorGlossariesLoaded) { populateEditorGlossaries(); return; }
        try {
            const data = await request('/api/glossaries');
            if (Array.isArray(data?.profiles) && data.profiles.length) populateEditorGlossaries(data);
        } catch (_) { /* Non-fatal in offline/mock tests. */ }
    }
    // The SRT list only renders the rows near its viewport, so a file with thousands of cues opens, filters and
    // scrolls without building thousands of rows. Row offsets come from measured heights; a row that has not been
    // on screen yet is estimated from the last measured row of the same shape (with or without the original line).
    const SRT_OVERSCAN_PX = 600, SRT_UNMEASURED_ROWS = 40, SRT_SEARCH_DEBOUNCE_MS = 140;
    const srtHeights = new WeakMap(), srtShapeHeights = new Map();
    let srtView = {record: null, positions: [], offsets: new Float64Array(1), gap: 0, start: 0, end: 0, rows: new Map()};
    let srtFrame = 0, srtResizeObserver = null, srtSearchTimer = 0;
    function clearSrtSearchTimer() {
        if (!srtSearchTimer) return;
        clearTimeout(srtSearchTimer);
        srtSearchTimer = 0;
    }
    function srtRowShape(cue) { return `${cue.raw_text ? 'raw' : 'plain'}:${cue.text.includes('\n') ? 2 : 1}`; }
    function srtRowHeight(cue) { return srtHeights.get(cue) ?? srtShapeHeights.get(srtRowShape(cue)) ?? (cue.raw_text ? 92 : 72); }
    function srtOffsets(positions, cues, gap) {
        const offsets = new Float64Array(positions.length + 1);
        for (let p = 0; p < positions.length; p++) offsets[p + 1] = offsets[p] + srtRowHeight(cues[positions[p]]) + gap;
        return offsets;
    }
    // The position whose row spans y (offsets[p] <= y < offsets[p + 1]), clamped to the last row.
    function srtPositionAt(offsets, y) {
        let lo = 0, hi = Math.max(0, offsets.length - 2);
        while (lo < hi) { const mid = (lo + hi) >> 1; if (offsets[mid + 1] > y) hi = mid; else lo = mid + 1; }
        return lo;
    }
    // [start, end) of the positions to render for a viewport; without layout (hidden list) the first rows.
    function srtWindow(offsets, scrollTop, viewport, overscan = SRT_OVERSCAN_PX) {
        const count = offsets.length - 1;
        if (count <= 0) return [0, 0];
        if (!(viewport > 0)) return [0, Math.min(count, SRT_UNMEASURED_ROWS)];
        return [srtPositionAt(offsets, Math.max(0, scrollTop - overscan)), Math.min(count, srtPositionAt(offsets, scrollTop + viewport + overscan) + 1)];
    }
    function srtPositionOf(index) {
        const positions = srtView.positions;
        let lo = 0, hi = positions.length - 1;
        while (lo <= hi) { const mid = (lo + hi) >> 1; if (positions[mid] === index) return mid; if (positions[mid] < index) lo = mid + 1; else hi = mid - 1; }
        return -1;
    }
    function setSrtSpace(list, above, below) {
        list.style.setProperty('--srt-space-above', `${Math.max(0, Math.round(above))}px`);
        list.style.setProperty('--srt-space-below', `${Math.max(0, Math.round(below))}px`);
    }
    function createSrtRow(record, i, position) {
        const cue = record.srtCues[i];
        const locked = Boolean(record.srtLocked || running(record) || record.srtSaving);
        const onlyOne = record.srtCues.length <= 1;
        const draft = record.srtTimeDrafts?.get(cue) || {};
        const row = document.createElement('div');
        row.className = 'editor-srt-row';
        row.setAttribute('role', 'listitem');
        row.setAttribute('aria-posinset', String(position + 1));
        row.setAttribute('aria-setsize', String(srtView.positions.length));
        row.dataset.cueIndex = String(i);
        if (i === record.activeCueIndex) row.dataset.active = 'true';

        const head = document.createElement('div');
        head.className = 'editor-srt-row-head';
        const seek = document.createElement('button');
        seek.type = 'button'; seek.className = 'btn-ghost editor-srt-seek';
        seek.textContent = `#${i + 1}`; seek.title = t('editor.tua_video_toi_cau_nay');
        seek.dataset.srtAction = 'seek'; seek.dataset.cueIndex = String(i);
        head.appendChild(seek);
        for (const field of ['start', 'end']) {
            const input = document.createElement('input');
            input.type = 'text'; input.className = 'editor-srt-time';
            input.value = Object.hasOwn(draft, field) ? draft[field] : formatSrtTimestamp(field === 'start' ? cue.start_ms : cue.end_ms);
            if (Object.hasOwn(draft, field)) input.setAttribute('aria-invalid', 'true');
            input.disabled = locked;
            input.dataset.srtField = field; input.dataset.cueIndex = String(i);
            input.setAttribute('aria-label', field === 'start' ? t('editor.moc_bat_dau_cau_value', {value: i + 1}) : t('editor.moc_ket_thuc_cau_value', {value: i + 1}));
            head.appendChild(input);
        }
        const del = document.createElement('button');
        del.type = 'button'; del.className = 'btn-ghost editor-srt-delete';
        del.textContent = t('editor.xoa'); del.title = onlyOne ? t('editor.can_giu_it_nhat_1') : t('editor.xoa_dong_phu_de_nay');
        del.disabled = locked || onlyOne;
        del.dataset.srtAction = 'delete'; del.dataset.cueIndex = String(i);
        head.appendChild(del);
        row.appendChild(head);

        if (cue.raw_text) {
            const raw = document.createElement('div');
            raw.className = 'editor-srt-raw';
            raw.textContent = cue.raw_text;
            row.appendChild(raw);
        }
        const textarea = document.createElement('textarea');
        textarea.className = 'editor-srt-text';
        textarea.rows = cue.text.includes('\n') ? 2 : 1;
        textarea.value = cue.text;
        textarea.disabled = locked;
        textarea.dataset.srtField = 'text'; textarea.dataset.cueIndex = String(i);
        textarea.setAttribute('aria-label', t('editor.noi_dung_cau_value', {value: i + 1}));
        row.appendChild(textarea);
        return row;
    }
    // Full rebuild after the cues or the search change. Invalid times typed so far are dropped, as before.
    function renderSrtList() {
        if (!initialized) return;
        const list = $('editor-srt-list');
        if (!list) return;
        const record = current;
        for (const row of srtView.rows.values()) srtResizeObserver?.unobserve?.(row);
        srtView = {record, positions: [], offsets: new Float64Array(1), gap: 0, start: 0, end: 0, rows: new Map()};
        if (record) { record.srtRowByIndex = []; record.srtInvalidCount = 0; record.srtTimeDrafts = new Map(); }
        list.replaceChildren();
        if (!record || !record.srtCues?.length) {
            setSrtSpace(list, 0, 0);
            refreshSrtControls();
            return;
        }
        const query = (record.srtSearch || '').trim().toLowerCase();
        record.srtCues.forEach((cue, i) => {
            if (!query || cue.text.toLowerCase().includes(query) || (cue.raw_text || '').toLowerCase().includes(query)) srtView.positions.push(i);
        });
        srtView.gap = typeof getComputedStyle === 'function' ? parseFloat(getComputedStyle(list).rowGap) || 0 : 0;
        srtView.offsets = srtOffsets(srtView.positions, record.srtCues, srtView.gap);
        record._lastRowLocked = Boolean(record.srtLocked || running(record) || record.srtSaving);
        if (!srtView.positions.length) setSrtSpace(list, 0, 0);
        else renderSrtWindow(true);
        refreshSrtControls();
    }
    function renderSrtWindow(force = false, settled = false) {
        const list = $('editor-srt-list'), record = current;
        if (!list || !record || srtView.record !== record || !srtView.positions.length) return;
        const [start, end] = srtWindow(srtView.offsets, Number(list.scrollTop) || 0, Number(list.clientHeight) || 0);
        if (!force && start === srtView.start && end === srtView.end) return;
        srtView.start = start; srtView.end = end;
        const rows = new Map();
        for (let p = start; p < end; p++) {
            const index = srtView.positions[p];
            rows.set(index, srtView.rows.get(index) || createSrtRow(record, index, p));
        }
        const leaving = [...srtView.rows].filter(([index]) => !rows.has(index)).map(([, row]) => row);
        // A field being edited is never detached silently: blurring it first commits its change event.
        const active = document.activeElement;
        if (active && leaving.some(row => row.contains?.(active))) active.blur?.();
        for (const row of leaving) srtResizeObserver?.unobserve?.(row);
        const ordered = [...rows.values()];
        if (typeof list.insertBefore === 'function') {
            // Rows that stay are left in place, so focus and the caret inside them survive scrolling.
            for (const row of leaving) row.remove();
            let after = null;
            for (let i = ordered.length - 1; i >= 0; i--) {
                if (ordered[i].parentNode !== list) list.insertBefore(ordered[i], after);
                after = ordered[i];
            }
        } else list.replaceChildren(...ordered);
        for (const [index, row] of rows) if (!srtView.rows.has(index)) srtResizeObserver?.observe(row);
        srtView.rows = rows;
        record.srtRowByIndex = [];
        for (const [index, row] of rows) record.srtRowByIndex[index] = row;
        setSrtSpace(list, srtView.offsets[start], srtView.offsets[srtView.offsets.length - 1] - srtView.offsets[end]);
        // Measuring corrects the estimates this window was chosen with; one more pass fills the viewport.
        if (measureSrtRows(ordered) && !settled) renderSrtWindow(false, true);
    }
    function measureSrtRows(rows) {
        const record = srtView.record, list = $('editor-srt-list');
        if (!record || !list) return false;
        let changed = false;
        for (const row of rows) {
            const cue = record.srtCues[Number(row.dataset.cueIndex)];
            const height = Number(row.offsetHeight) || 0;
            if (!cue || height <= 0) continue;
            srtShapeHeights.set(srtRowShape(cue), height);
            if (srtHeights.get(cue) !== height) { srtHeights.set(cue, height); changed = true; }
        }
        if (!changed) return false;
        // Keep the row at the top of the viewport where it is while the estimates above it are corrected.
        const old = srtView.offsets, scrollTop = Number(list.scrollTop) || 0;
        const anchor = srtPositionAt(old, scrollTop), within = scrollTop - old[anchor];
        srtView.offsets = srtOffsets(srtView.positions, record.srtCues, srtView.gap);
        const offsets = srtView.offsets;
        setSrtSpace(list, offsets[srtView.start], offsets[offsets.length - 1] - offsets[srtView.end]);
        const target = offsets[anchor] + within;
        if (scrollTop > 0 && Math.abs(target - scrollTop) >= 1) list.scrollTop = target;
        return true;
    }
    function scheduleSrtWindow() {
        if (srtFrame || typeof requestAnimationFrame !== 'function') return;
        srtFrame = requestAnimationFrame(() => { srtFrame = 0; renderSrtWindow(); });
    }
    function observeSrtResizes(entries) {
        const list = $('editor-srt-list');
        if (entries.some(entry => entry.target !== list)) measureSrtRows([...srtView.rows.values()]);
        scheduleSrtWindow();
    }
    // Scrolls the list so the cue's row is visible, rendering it first when it is outside the window.
    function scrollSrtCueIntoView(index) {
        const list = $('editor-srt-list'), record = current;
        if (!list || !record || srtView.record !== record) return null;
        let row = record.srtRowByIndex?.[index];
        if (!row) {
            const position = srtPositionOf(index);
            if (position < 0) return null;
            const top = srtView.offsets[position], bottom = srtView.offsets[position + 1] - srtView.gap;
            const viewTop = Number(list.scrollTop) || 0, height = Number(list.clientHeight) || 0;
            if (top < viewTop) list.scrollTop = top;
            else if (bottom > viewTop + height) list.scrollTop = Math.max(0, bottom - height);
            renderSrtWindow();
            row = record.srtRowByIndex?.[index];
        }
        if (row) scrollRowIntoList(list, row);
        return row || null;
    }
    function scrollRowIntoList(list, row) {
        if (!list || !row) return;
        const listHeight = Number(list.clientHeight) || 0;
        if (listHeight <= 0) return;
        const viewTop = Number(list.scrollTop) || 0;
        let rowTop, rowHeight;
        if (typeof list.getBoundingClientRect === 'function' && typeof row.getBoundingClientRect === 'function') {
            const lr = list.getBoundingClientRect(), rr = row.getBoundingClientRect();
            rowTop = rr.top - lr.top - (Number(list.clientTop) || 0) + viewTop;
            rowHeight = rr.height || Number(row.offsetHeight) || 0;
        } else {
            rowTop = Number(row.offsetTop) || 0;
            rowHeight = Number(row.offsetHeight) || 0;
        }
        const viewBottom = viewTop + listHeight, rowBottom = rowTop + rowHeight;
        let nextScrollTop = viewTop;
        if (rowTop < viewTop) nextScrollTop = Math.max(0, rowTop);
        else if (rowBottom > viewBottom) nextScrollTop = Math.max(0, rowBottom - listHeight);
        if (nextScrollTop !== viewTop) list.scrollTop = nextScrollTop;
    }
    function syncVideoCueTime(scrollIfIdle = true) {
        const record = current;
        if (!record || !record.srtCues?.length) { renderLiveSubtitle(); return; }
        const video = $('editor-video'), list = $('editor-srt-list');
        const ms = Math.round((finite(video.currentTime) ? video.currentTime : 0) * 1000);
        const nextIdx = findActiveCueIndex(record.srtCues, ms);
        if (nextIdx !== record.activeCueIndex) {
            const oldRow = record.activeCueIndex >= 0 ? record.srtRowByIndex?.[record.activeCueIndex] : null;
            if (oldRow) delete oldRow.dataset.active;
            record.activeCueIndex = nextIdx;
            const newRow = nextIdx >= 0 ? record.srtRowByIndex?.[nextIdx] : null;
            if (newRow) newRow.dataset.active = 'true';
            // The playing cue may be outside the rendered window; scrolling to it renders its row.
            if (nextIdx >= 0 && scrollIfIdle && list && !list.contains(document.activeElement)) scrollSrtCueIntoView(nextIdx);
        }
        renderLiveSubtitle();
    }
    async function loadSrt(record, {force = false} = {}) {
        if (!record || (record.srtDirty && !force) || record.srtLoading) return;
        const sequence = record.srtSequence = (record.srtSequence || 0) + 1;
        record.srtLoading = true;
        if (current === record) refreshSrtControls();
        try {
            const data = await request(`/api/editor/projects/${encodeURIComponent(record.jobId)}/srt`);
            if (record.srtSequence !== sequence) return;
            record.srtLoaded = true;
            record.srtLoadFailed = false;
            if (!Array.isArray(data?.cues)) {
                record.srtCues = [];
                if (current === record) renderSrtList();
                return;
            }
            if (record.srtDirty && !force) return;
            record.srtCues = data.cues.map((cue, idx) => ({
                index: idx + 1,
                start_ms: Number(cue.start_ms) || 0,
                end_ms: Number(cue.end_ms) || 1000,
                text: String(cue.text || ''),
                raw_text: typeof cue.raw_text === 'string' ? cue.raw_text : '',
            }));
            record.srtHasRaw = Boolean(data.has_raw);
            record.srtHasBackup = Boolean(data.has_backup);
            record.srtLocked = Boolean(data.locked);
            record.srtLockReason = typeof data.lock_reason === 'string' ? data.lock_reason : '';
            record.srtDirty = false;
            record.srtInvalidCount = 0;
            record.srtRevision = (record.srtRevision || 0) + 1;
            if (data.srt_stale_assets && typeof data.srt_stale_assets === 'object') {
                record.srtStaleAssets = {edited_video: Boolean(data.srt_stale_assets.edited_video), tts_audio: Boolean(data.srt_stale_assets.tts_audio)};
            }
            record.activeCueIndex = -1;
            record.lastLiveSubtitleKey = '';
            setSrtStatus(record.srtLocked ? record.srtLockReason : t('editor.da_nap_count_cau_phu', {count: record.srtCues.length}), '', record);
            if (current === record) {
                renderSrtList();
                syncVideoCueTime(false);
            }
        } catch (error) {
            if (record.srtSequence !== sequence) return;
            record.srtLoaded = false;
            record.srtLoadFailed = true;
            setSrtStatus(error.message, 'error', record);
        } finally {
            if (record.srtSequence === sequence) {
                record.srtLoading = false;
                if (current === record) refreshSrtControls();
            }
        }
    }
    function insertSrtCue() {
        const record = current;
        if (!record || !record.srtCues?.length || record.srtLocked || running(record)) return;
        const hadFilter = Boolean((record.srtSearch || '').trim());
        clearSrtSearchTimer();
        if (hadFilter) {
            record.srtSearch = '';
            if ($('editor-srt-search')) $('editor-srt-search').value = '';
        }
        const cues = record.srtCues;
        const afterIdx = record.selectedCueIndex >= 0 && record.selectedCueIndex < cues.length
            ? record.selectedCueIndex : (record.activeCueIndex >= 0 && record.activeCueIndex < cues.length ? record.activeCueIndex : cues.length - 1);
        const prev = cues[afterIdx], next = cues[afterIdx + 1];
        let start_ms, end_ms;
        if (next) {
            const gap = next.start_ms - prev.end_ms;
            if (gap >= 100) {
                start_ms = prev.end_ms;
                end_ms = Math.min(prev.end_ms + 2000, next.start_ms);
            } else {
                start_ms = next.start_ms > prev.start_ms ? Math.max(prev.start_ms, Math.min(prev.end_ms, next.start_ms)) : prev.start_ms;
                end_ms = Math.min(86400000, Math.max(start_ms + 500, next.start_ms));
            }
        } else {
            start_ms = Math.min(86399000, prev.end_ms);
            end_ms = Math.min(86400000, start_ms + 2000);
        }
        const insertAt = afterIdx + 1;
        cues.splice(insertAt, 0, {index: insertAt + 1, start_ms, end_ms, text: t('editor.phu_de_moi'), raw_text: ''});
        cues.forEach((cue, i) => { cue.index = i + 1; });
        record.srtDirty = true;
        record.srtRevision = (record.srtRevision || 0) + 1;
        record.selectedCueIndex = insertAt;
        record.lastLiveSubtitleKey = '';
        setSrtStatus(hadFilter
            ? t('editor.da_xoa_bo_loc_tim', {value: insertAt + 1})
            : t('editor.da_them_dong_value_bam', {value: insertAt + 1}));
        renderSrtList();
        const newRow = scrollSrtCueIntoView(insertAt);
        const textarea = newRow?.querySelector?.('[data-srt-field="text"]')
            || [...(newRow?.children || [])].find(node => node.dataset?.srtField === 'text');
        textarea?.focus?.({preventScroll: true}); textarea?.select?.();
        renderLiveSubtitle();
    }
    function deleteSrtCue(index) {
        const record = current;
        if (!record || !record.srtCues?.length || record.srtLocked || running(record)) return;
        if (record.srtCues.length <= 1) {
            setSrtStatus(t('editor.khong_the_xoa_dong_phu'), 'error');
            return;
        }
        if (index < 0 || index >= record.srtCues.length) return;
        record.srtCues.splice(index, 1);
        record.srtCues.forEach((cue, i) => { cue.index = i + 1; });
        record.srtDirty = true;
        record.srtRevision = (record.srtRevision || 0) + 1;
        record.activeCueIndex = -1;
        record.selectedCueIndex = Math.min(index, record.srtCues.length - 1);
        record.lastLiveSubtitleKey = '';
        setSrtStatus(t('editor.da_xoa_dong_value_bam', {value: index + 1}));
        renderSrtList();
        syncVideoCueTime(false);
    }
    function replaceAllInSrt() {
        const record = current;
        if (!record || !record.srtCues?.length || record.srtLocked || running(record)) return;
        const needle = ($('editor-srt-search')?.value || '');
        if (!needle.trim()) return;
        const replacement = $('editor-srt-replace')?.value || '';
        const escaped = needle.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
        const regex = new RegExp(escaped, 'gi');
        let changedCues = 0, hits = 0;
        for (const cue of record.srtCues) {
            const updated = cue.text.replace(regex, () => { hits += 1; return replacement; });
            if (updated !== cue.text) { cue.text = updated; changedCues += 1; }
        }
        if (changedCues > 0) {
            record.srtDirty = true;
            record.srtRevision = (record.srtRevision || 0) + 1;
            record.lastLiveSubtitleKey = '';
            renderSrtList();
            renderLiveSubtitle();
            setSrtStatus(t('editor.da_thay_hits_vi_tri', {hits, changedCues}));
        } else {
            setSrtStatus(t('editor.khong_tim_thay_chuoi_khop'));
        }
    }
    function validateLocalSrt(cues) {
        if (!Array.isArray(cues) || !cues.length) return t('editor.danh_sach_phu_de_phai');
        let prevStart = -1;
        for (let i = 0; i < cues.length; i++) {
            const cue = cues[i];
            if (!Number.isInteger(cue.start_ms) || !Number.isInteger(cue.end_ms) || cue.start_ms < 0 || cue.end_ms <= cue.start_ms) {
                return t('editor.cau_value_moc_thoi_gian', {value: i + 1});
            }
            if (cue.start_ms < prevStart) return t('editor.cau_value_moc_bat_dau', {value: i + 1});
            if (!String(cue.text || '').trim()) return t('editor.cau_value_noi_dung_khong', {value: i + 1});
            prevStart = cue.start_ms;
        }
        return '';
    }
    async function saveSrt(record = current, {targetJobId} = {}) {
        if (!record || !record.srtCues?.length || record.srtSaving || record.srtLocked || running(record)) return false;
        if (record.srtInvalidCount > 0) {
            setSrtStatus(t('editor.co_moc_thoi_gian_srt'), 'error', record);
            if (current === record) notify(t('editor.phu_de_srt_co_moc'), 'error');
            return false;
        }
        const localError = validateLocalSrt(record.srtCues);
        if (localError) { setSrtStatus(localError, 'error', record); return false; }
        const jobId = targetJobId || record.jobId;
        const revision = record.srtRevision || 0;
        record.srtSaving = true;
        if (current === record) refreshSrtControls();
        try {
            const payload = record.srtCues.map((cue, idx) => ({
                index: idx + 1, start_ms: cue.start_ms, end_ms: cue.end_ms, text: cue.text,
            }));
            const data = await request(`/api/editor/projects/${encodeURIComponent(jobId)}/srt`, {
                method: 'PUT', body: JSON.stringify({cues: payload}),
            });
            record.srtHasBackup = Boolean(data.has_backup);
            if (data.srt_stale_assets && typeof data.srt_stale_assets === 'object') {
                record.srtStaleAssets = {edited_video: Boolean(data.srt_stale_assets.edited_video), tts_audio: Boolean(data.srt_stale_assets.tts_audio)};
            }
            if ((record.srtRevision || 0) !== revision) {
                setSrtStatus(t('editor.da_luu_ban_srt_truoc'), '', record);
                return false;
            }
            if (Array.isArray(data.cues)) {
                record.srtCues = data.cues.map((cue, idx) => ({
                    index: idx + 1, start_ms: Number(cue.start_ms) || 0, end_ms: Number(cue.end_ms) || 1000,
                    text: String(cue.text || ''), raw_text: typeof cue.raw_text === 'string' ? cue.raw_text : '',
                }));
            }
            record.srtDirty = false;
            record.srtInvalidCount = 0;
            record.lastLiveSubtitleKey = '';
            setSrtStatus(t('editor.da_luu_count_cau_phu', {count: record.srtCues.length}), '', record);
            if (current === record) {
                renderSrtList();
                renderLiveSubtitle();
                notify(t('editor.da_luu_phu_de_srt'));
            }
            return true;
        } catch (error) {
            setSrtStatus(error.message, 'error', record);
            if (current === record) notify(error.message, 'error');
            return false;
        } finally {
            record.srtSaving = false;
            if (current === record) refreshSrtControls();
        }
    }
    async function applyGlossaryToSrt() {
        const record = current;
        if (!record || !record.srtCues?.length || record.srtSaving || record.srtLocked || running(record)) return;
        if (record.srtInvalidCount > 0) {
            setSrtStatus(t('editor.co_moc_thoi_gian_srt_2'), 'error', record);
            return;
        }
        const localError = validateLocalSrt(record.srtCues);
        if (localError) { setSrtStatus(localError, 'error', record); return; }
        const glossaryId = $('editor-srt-glossary-select')?.value || editorActiveGlossaryId || 'default';
        const revision = record.srtRevision || 0;
        record.srtSaving = true;
        refreshSrtControls();
        try {
            const payload = record.srtCues.map((cue, idx) => ({
                index: idx + 1, start_ms: cue.start_ms, end_ms: cue.end_ms, text: cue.text,
            }));
            const data = await request(`/api/editor/projects/${encodeURIComponent(record.jobId)}/srt/apply-glossary`, {
                method: 'POST', body: JSON.stringify({glossary_id: glossaryId, cues: payload, save: false}),
            });
            if ((record.srtRevision || 0) !== revision) return;
            if (Array.isArray(data.cues)) {
                record.srtCues = data.cues.map((cue, idx) => ({
                    index: idx + 1, start_ms: Number(cue.start_ms) || 0, end_ms: Number(cue.end_ms) || 1000,
                    text: String(cue.text || ''), raw_text: typeof cue.raw_text === 'string' ? cue.raw_text : '',
                }));
            }
            const changed = Number(data.changed_cues) || 0, reps = Number(data.replacements) || 0;
            if (changed > 0) {
                record.srtDirty = true;
                record.srtRevision = (record.srtRevision || 0) + 1;
            }
            if (data.saved && data.srt_stale_assets && typeof data.srt_stale_assets === 'object') {
                record.srtStaleAssets = {edited_video: Boolean(data.srt_stale_assets.edited_video), tts_audio: Boolean(data.srt_stale_assets.tts_audio)};
            }
            record.lastLiveSubtitleKey = '';
            setSrtStatus(changed > 0
                ? t('editor.da_ap_dung_value_sua', {value: data.glossary_name || glossaryId, reps, changed})
                : t('editor.bo_tu_dien_value_khong', {value: data.glossary_name || glossaryId}), '', record);
            if (current === record) {
                renderSrtList();
                renderLiveSubtitle();
            }
        } catch (error) {
            setSrtStatus(error.message, 'error', record);
        } finally {
            record.srtSaving = false;
            if (current === record) refreshSrtControls();
        }
    }
    // -- SRT tools: readability check, timing operations, export -------------------
    const SRT_ISSUE_LABELS = {
        cps: t('editor.doc_qua_nhanh'), line_length: t('editor.dong_qua_dai'), line_count: t('editor.qua_nhieu_dong'),
        too_short: t('editor.hien_qua_ngan'), too_long: t('editor.hien_qua_lau'), overlap: t('editor.de_len_cau_sau'),
    };
    function srtToolPayload(record) {
        return record.srtCues.map((cue, idx) => ({index: idx + 1, start_ms: cue.start_ms, end_ms: cue.end_ms, text: cue.text}));
    }
    function srtToolReady(record) {
        if (!record || !record.srtCues?.length || record.srtSaving || record.srtLocked || running(record)) return false;
        const localError = record.srtInvalidCount > 0 ? t('editor.co_moc_thoi_gian_srt_3') : validateLocalSrt(record.srtCues);
        if (localError) { setSrtStatus(localError, 'error', record); return false; }
        return true;
    }
    async function reviewSrt(useAi = false) {
        const record = current;
        if (!srtToolReady(record)) return;
        const revision = record.srtRevision || 0;
        record.srtSaving = true;
        refreshSrtControls();
        setSrtStatus(useAi ? t('editor.dang_ai_ra_soat_srt') : t('editor.dang_ra_soat_srt'), '', record);
        try {
            const data = await request(`/api/editor/projects/${encodeURIComponent(record.jobId)}/srt/review`, {
                method: 'POST',
                body: JSON.stringify({cues: srtToolPayload(record), use_ai: Boolean(useAi), capitalize_start: true, save: false}),
                timeoutMs: useAi ? 95000 : 30000,
            });
            if ((record.srtRevision || 0) !== revision || !Array.isArray(data.cues)) return;
            const changed = Array.isArray(data.changes) ? data.changes.length : 0;
            const appended = Array.isArray(data.appended) ? data.appended.length : 0;
            const interjections = Array.isArray(data.diagnostics?.interjection_cues) ? data.diagnostics.interjection_cues.length : 0;
            if (changed > 0 || appended > 0) {
                record.srtCues = data.cues.map((cue, idx) => ({
                    index: idx + 1, start_ms: Number(cue.start_ms) || 0, end_ms: Number(cue.end_ms) || 1000,
                    text: String(cue.text || ''), raw_text: typeof cue.raw_text === 'string' ? cue.raw_text : '',
                }));
                record.srtDirty = true;
                record.srtRevision = revision + 1;
                record.lastLiveSubtitleKey = '';
            }
            const tailRange = data.diagnostics?.missing_tail?.range_label || '';
            const suffix = tailRange ? t('editor.ket_qua_ra_srt_thieu_duoi', {range: tailRange}) : '';
            setSrtStatus(`${t('editor.ket_qua_ra_srt', {changed, appended, interjections})}${suffix}`, '', record);
            if (current === record && (changed > 0 || appended > 0)) {
                renderSrtList();
                renderLiveSubtitle();
            }
        } catch (error) {
            setSrtStatus(error.message, 'error', record);
        } finally {
            record.srtSaving = false;
            if (current === record) refreshSrtControls();
        }
    }
    async function checkSrtReadability() {
        const record = current;
        if (!srtToolReady(record)) return;
        try {
            const data = await request(`/api/editor/projects/${encodeURIComponent(record.jobId)}/srt/check`, {
                method: 'POST', body: JSON.stringify({cues: srtToolPayload(record)}),
            });
            const issues = Array.isArray(data.issues) ? data.issues : [];
            if (!issues.length) { setSrtStatus(t('editor.ca_cues_cau_deu_de', {cues: data.cues}), '', record); return; }
            const shown = issues.slice(0, 5).map(item =>
                t('editor.cau_value_map_cps_ky', {value: item.position + 1, map: item.issues.map(code => SRT_ISSUE_LABELS[code] || code).join(', '), cps: item.cps}));
            const rest = issues.length > shown.length ? t('editor.va_count_cau_khac', {count: issues.length - shown.length}) : '';
            setSrtStatus(t('editor.count_cues_cau_kho_doc', {count: issues.length, cues: data.cues, join: shown.join('; '), rest}), 'error', record);
        } catch (error) {
            setSrtStatus(error.message, 'error', record);
        }
    }
    async function transformSrt(operation, parameters, describe) {
        const record = current;
        if (!srtToolReady(record)) return;
        const revision = record.srtRevision || 0;
        record.srtSaving = true;
        refreshSrtControls();
        try {
            const data = await request(`/api/editor/projects/${encodeURIComponent(record.jobId)}/srt/transform`, {
                method: 'POST', body: JSON.stringify({operation, cues: srtToolPayload(record), ...parameters}),
            });
            if ((record.srtRevision || 0) !== revision || !Array.isArray(data.cues)) return;
            const changed = Number(data.changed_cues) || 0;
            if (changed > 0) {
                const rawTexts = record.srtCues.map(cue => cue.raw_text || '');
                const sameCount = data.cues.length === record.srtCues.length;
                record.srtCues = data.cues.map((cue, idx) => ({
                    index: idx + 1, start_ms: Number(cue.start_ms) || 0, end_ms: Number(cue.end_ms) || 1000,
                    text: String(cue.text || ''), raw_text: sameCount ? rawTexts[idx] : '',
                }));
                record.srtDirty = true;
                record.srtRevision = revision + 1;
                record.lastLiveSubtitleKey = '';
            }
            setSrtStatus(describe(changed), '', record);
            if (current === record && changed > 0) {
                renderSrtList();
                renderLiveSubtitle();
            }
        } catch (error) {
            setSrtStatus(error.message, 'error', record);
        } finally {
            record.srtSaving = false;
            if (current === record) refreshSrtControls();
        }
    }
    function extendFastSrtCues() {
        return transformSrt('extend', {}, changed => changed
            ? t('editor.da_keo_dai_changed_cau', {changed})
            : t('editor.khong_co_cau_nao_can'));
    }
    function shiftAllSrtCues() {
        const offset = Number($('editor-srt-shift-ms')?.value);
        if (!Number.isInteger(offset) || offset === 0) {
            setSrtStatus(t('editor.nhap_so_mili_giay_khac'), 'error', current);
            return undefined;
        }
        return transformSrt('shift', {offset_ms: offset}, changed =>
            t('editor.da_doi_changed_cau_value', {changed, value: offset > 0 ? t('editor.tre') : t('editor.som'), offset: Math.abs(offset)}));
    }
    async function exportSrt(format) {
        const record = current;
        if (!record || !record.srtCues?.length || record.srtSaving) return;
        if (record.srtDirty) { setSrtStatus(t('editor.hay_bam_luu_srt_truoc'), 'error', record); return; }
        try {
            const data = await request(`/api/editor/projects/${encodeURIComponent(record.jobId)}/srt/export`, {
                method: 'POST', body: JSON.stringify({format}),
            });
            setSrtStatus(t('editor.da_xuat_cues_cau_path', {cues: data.cues, path: data.path}), '', record);
        } catch (error) {
            setSrtStatus(error.message, 'error', record);
        }
    }
    async function restoreSrtBackup() {
        const record = current;
        if (!record || !record.srtHasBackup || record.srtSaving || record.srtLocked || running(record)) return;
        if (typeof window.confirm === 'function' && !window.confirm(t('editor.hoan_tac_phu_de_srt'))) return;
        const revision = record.srtRevision || 0;
        record.srtSaving = true;
        refreshSrtControls();
        try {
            const data = await request(`/api/editor/projects/${encodeURIComponent(record.jobId)}/srt/restore-backup`, {
                method: 'POST', body: '{}',
            });
            if ((record.srtRevision || 0) !== revision) return;
            if (Array.isArray(data.cues)) {
                record.srtCues = data.cues.map((cue, idx) => ({
                    index: idx + 1, start_ms: Number(cue.start_ms) || 0, end_ms: Number(cue.end_ms) || 1000,
                    text: String(cue.text || ''), raw_text: typeof cue.raw_text === 'string' ? cue.raw_text : '',
                }));
            }
            record.srtDirty = false;
            record.srtInvalidCount = 0;
            record.srtRevision = (record.srtRevision || 0) + 1;
            if (data.srt_stale_assets && typeof data.srt_stale_assets === 'object') {
                record.srtStaleAssets = {edited_video: Boolean(data.srt_stale_assets.edited_video), tts_audio: Boolean(data.srt_stale_assets.tts_audio)};
            }
            record.activeCueIndex = -1;
            record.lastLiveSubtitleKey = '';
            setSrtStatus(t('editor.da_khoi_phuc_phu_de'), '', record);
            if (current === record) {
                renderSrtList();
                syncVideoCueTime(false);
                notify(t('editor.da_hoan_tac_phu_de'));
            }
        } catch (error) {
            setSrtStatus(error.message, 'error', record);
        } finally {
            record.srtSaving = false;
            if (current === record) refreshSrtControls();
        }
    }
    async function ensureSrtSaved(record) {
        if (!record) return false;
        if (record.srtInvalidCount > 0) {
            setSrtStatus(t('editor.co_moc_thoi_gian_srt_4'), 'error', record);
            if (current === record) notify(t('editor.phu_de_srt_co_moc_2'), 'error');
            return false;
        }
        if (!record.srtDirty) return true;
        const ok = typeof window.confirm === 'function'
            ? window.confirm(t('editor.phu_de_srt_dang_co'))
            : false;
        if (!ok) {
            setSrtStatus(t('editor.hay_bam_luu_srt_truoc_2'), 'error', record);
            if (current === record) notify(t('editor.phu_de_srt_chua_duoc'), 'error');
            return false;
        }
        return await saveSrt(record, {targetJobId: record.jobId});
    }
    function endDrag() {
        if (!drag) return;
        const pointerId = drag.pointerId; drag = null;
        const rect = $('editor-crop-box');
        if (rect.hasPointerCapture?.(pointerId)) rect.releasePointerCapture(pointerId);
    }
    function pointerDown(event) {
        if (event.button !== 0 || !canEdit() || !validCrop(current.options.crop_box)) return;
        const content = sourceContent(); if (!content) return;
        event.preventDefault();
        drag = {record: current, pointerId: event.pointerId, x: event.clientX, y: event.clientY,
            box: {...current.options.crop_box}, handle: event.target.dataset.editorHandle || 'move', content};
        $('editor-crop-box').setPointerCapture?.(event.pointerId); $('editor-crop-box').focus({preventScroll: true});
    }
    function pointerMove(event) {
        if (!drag || drag.record !== current || drag.pointerId !== event.pointerId) return;
        const box = adjustCrop(drag.box, drag.handle, (event.clientX - drag.x) / drag.content.width, (event.clientY - drag.y) / drag.content.height);
        if (box) setCrop(box);
    }
    function cropKeys(event) {
        if (!canEdit() || !validCrop(current.options.crop_box) || !['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) return;
        event.preventDefault();
        const step = event.altKey ? .001 : .01, dx = event.key === 'ArrowLeft' ? -step : event.key === 'ArrowRight' ? step : 0;
        const dy = event.key === 'ArrowUp' ? -step : event.key === 'ArrowDown' ? step : 0;
        setCrop(adjustCrop(current.options.crop_box, event.shiftKey ? 'se' : 'move', dx, dy));
    }
    function readOption(control) {
        const key = control.dataset.editorOption;
        if (!canEdit() || !Object.hasOwn(defaults, key) || key === 'watermark_path') return false;
        const numeric = numericKeys.has(key), raw = numeric ? control.value : '';
        const value = control.type === 'checkbox' ? control.checked : numeric ? (raw.trim() ? Number(raw) : NaN) : control.value;
        if (Object.is(current.options[key], value) && (!numeric || !Object.hasOwn(current.numericDraft, key) || current.numericDraft[key] === raw)) return false;
        current.options[key] = value;
        if (key === 'pitch_semitones') current.options.tts_pitch = value;
        if (key === 'change_audio_pitch' && Object.hasOwn(current.options, 'tts_change_pitch')) current.options.tts_change_pitch = value;
        if (numeric) {
            const candidate = key === 'pitch_semitones'
                ? {...current.options, pitch_semitones: value, tts_pitch: value}
                : {...current.options, [key]: value};
            if (validateOptions(candidate).errors[key]) current.numericDraft[key] = raw;
            else delete current.numericDraft[key];
        }
        return true;
    }
    function updateVoicesStatus(provider = current?.options.tts_provider || $('editor-tts-provider')?.value || defaults.tts_provider) {
        const status = $('editor-voices-status');
        if (!status) return;
        const info = ttsProviderInfo(provider);
        if (provider === 'edge_tts') status.textContent = t('editor.hai_giong_viet_co_san');
        else if (provider === 'capcut_internal') status.textContent = t('editor.capcut_chi_nap_giong_khi');
        else if (provider === 'elevenlabs') {
            status.textContent = info?.configured
                ? t('editor.elevenlabs_san_sang_nap_giong')
                : t('editor.chua_cau_hinh_api_key_provider', {provider: info?.label || 'ElevenLabs'});
        } else if (provider === 'azure_speech') {
            status.textContent = info?.configured
                ? t('editor.azure_san_sang_nap_giong')
                : t('editor.chua_cau_hinh_api_key_provider', {provider: info?.label || 'Azure AI Speech'});
        } else {
            status.textContent = info?.requires_key && !info?.configured
                ? t('editor.chua_cau_hinh_api_key_provider', {provider: info?.label || provider})
                : t('editor.chi_ket_noi_dich_vu');
        }
    }
    function providerChanged(clearVoice = true) {
        voiceSequence++; current.voicesLoading = false;
        const provider = current.options.tts_provider;
        const info = ttsProviderInfo(provider);
        if (clearVoice) current.options.tts_voice = typeof info?.default_voice === 'string' ? info.default_voice : '';
        renderVoices();
        updateVoicesStatus(provider);
    }
    function optionChanged(event) {
        if (!readOption(event.target)) return;
        if (event.target.dataset.editorOption === 'tts_provider') providerChanged();
        else if (event.target.dataset.editorOption === 'tts_voice') renderVoices();
        edited(); syncOverlay(); refreshControls();
    }
    function syncFormOptions() {
        if (!canEdit()) return;
        const provider = current.options.tts_provider;
        let changed = false;
        // Capture the visible form atomically, including browser-restored values without input/change.
        // Do not repaint the voice select until its current selection has also been read.
        for (const control of optionControls) if (readOption(control)) changed = true;
        if (!changed) return;
        if (provider !== current.options.tts_provider) providerChanged(false);
        edited(); syncOverlay(); refreshControls();
    }
    function renderTtsProviders(list) {
        const select = $('editor-tts-provider');
        if (!select || !Array.isArray(list) || !list.length) return;
        const valid = list.filter(item => item && typeof item.name === 'string' && item.name);
        if (!valid.length) return;
        for (const item of valid) {
            if (!choices.tts_provider.includes(item.name)) choices.tts_provider.push(item.name);
            if (!Object.hasOwn(voiceCache, item.name)) voiceCache[item.name] = [];
        }
        const selected = current?.options.tts_provider || select.value || defaults.tts_provider;
        const nodes = valid.map(item => {
            const option = document.createElement('option');
            option.value = item.name;
            if (item.name === 'edge_tts') option.textContent = t('editor.edge_tts_tuy_chon');
            else if (item.official) {
                const suffix = item.requires_key && item.configured !== true ? t('editor.chua_cau_hinh') : t('editor.chinh_thuc');
                option.textContent = `${item.label || item.name} (${suffix})`;
            } else option.textContent = item.label || item.name;
            return option;
        });
        select.replaceChildren(...nodes);
        select.value = valid.some(item => item.name === selected) ? selected : valid[0].name;
    }
    function renderVoices() {
        const select = $('editor-tts-voice'), provider = current?.options.tts_provider || defaults.tts_provider, chosen = current?.options.tts_voice || '';
        const rows = voiceCache[provider] || [], nodes = [];
        const add = (value, label) => { const node = document.createElement('option'); node.value = value; node.textContent = label; nodes.push(node); };
        add('', rows.length ? t('editor.chon_giong_doc') : t('editor.bam_nap_danh_sach_giong'));
        for (const row of rows) add(row.id, row.name || row.id);
        if (chosen && !rows.some(row => row.id === chosen)) add(chosen, t('editor.chosen_da_luu', {chosen}));
        select.replaceChildren(...nodes); select.value = chosen;
        const voiceIdWrap = $('editor-tts-voice-id-wrap'), voiceIdInput = $('editor-tts-voice-id');
        if (voiceIdWrap) voiceIdWrap.hidden = provider !== 'elevenlabs';
        if (voiceIdInput && document.activeElement !== voiceIdInput) voiceIdInput.value = provider === 'elevenlabs' ? chosen : '';
    }
    async function loadVoices() {
        const record = current; if (!canEdit() || record.voicesLoading || record.busy) return;
        const provider = record.options.tts_provider, sequence = ++voiceSequence;
        const language = $('editor-tts-language')?.value || 'vi';
        record.voicesLoading = true; record.voiceRequest = sequence;
        refreshControls(); $('editor-voices-status').textContent = t('editor.dang_nap_danh_sach_giong');
        try {
            const data = await request(`/api/editor/voices?provider=${encodeURIComponent(provider)}&language=${encodeURIComponent(language)}`, {timeoutMs: 30000});
            if (current !== record || sequence !== voiceSequence || record.options.tts_provider !== provider) return;
            if (!Array.isArray(data.voices)) throw new Error(t('editor.danh_sach_giong_khong_hop'));
            const seen = new Set();
            voiceCache[provider] = data.voices.filter(row => row && typeof row.id === 'string' && row.id && !seen.has(row.id) &&
                typeof row.name === 'string' && (!row.provider || row.provider === provider) && (seen.add(row.id), true)).slice(0, 1000);
            renderVoices();
            $('editor-voices-status').textContent = [t('editor.da_nap_count_giong', {count: voiceCache[provider].length}), ...(data.warnings || []).filter(value => typeof value === 'string')].join(' ');
        } catch (error) {
            if (current === record && sequence === voiceSequence) { $('editor-voices-status').textContent = error.message; notify(error.message, 'error'); }
        } finally {
            if (record.voiceRequest === sequence) record.voicesLoading = false;
            if (current === record) refreshControls();
        }
    }
    async function loadCapabilities({refreshVoicesStatus = false} = {}) {
        const sequence = ++capabilitySequence; $('editor-runtime-refresh').disabled = true;
        try {
            const data = await request('/api/editor/capabilities');
            if (sequence !== capabilitySequence) return;
            if (typeof data.ffmpeg !== 'boolean' || typeof data.ffprobe !== 'boolean' || !data.encoders || !data.optional) throw new Error(t('editor.kha_nang_runtime_auto_edit'));
            capabilities = data;
            if ($('editor-runtime-python')) $('editor-runtime-python').value = data.runtime_python || '';
            if ($('editor-model-dir')) $('editor-model-dir').value = data.separation_model_dir || '';
            if ($('editor-model-filename')) $('editor-model-filename').value = data.separation_model || 'UVR-MDX-NET-Inst_HQ_3.onnx';
            if ($('editor-capcut-compat')) $('editor-capcut-compat').checked = data.capcut_compat === true;
            if ($('editor-capcut-detail') && data.capcut?.detail) $('editor-capcut-detail').textContent = t('editor.detail_khong_tu_lay_cookie', {detail: data.capcut.detail});
            const encoders = Object.entries(data.encoders).filter(([, available]) => available === true).map(([name]) => name);
            $('editor-capabilities-summary').textContent = coreReady() ? t('editor.ffmpeg_san_sang') : t('editor.thieu_ffmpeg_ffprobe');
            $('editor-runtime-core').textContent = `FFmpeg: ${data.ffmpeg ? t('editor.co') : t('editor.thieu')} · FFprobe: ${data.ffprobe ? t('editor.co') : t('editor.thieu')} · Encoder: ${encoders.join(', ') || t('editor.khong_kha_dung')}`;
            for (const [key, prefix] of [['edge_tts', 'edge'], ['audio_separator', 'separator']]) {
                const runtime = data.optional[key] || {}, command = typeof runtime.install_command === 'string' ? runtime.install_command : '';
                $(`editor-runtime-${prefix}-detail`).textContent = `${runtime.available ? t('editor.san_sang') : t('editor.chua_kha_dung')}${runtime.detail ? ` · ${String(runtime.detail)}` : ''}`;
                $(`editor-runtime-${prefix}-command`).value = command; $(`editor-runtime-${prefix}-copy`).disabled = !command;
            }
            for (const option of $('editor-encoder').options) if (['libx264', 'h264_nvenc'].includes(option.value)) option.disabled = data.encoders[option.value] !== true;
            if (Array.isArray(data.tts_providers)) renderTtsProviders(data.tts_providers);
            if (refreshVoicesStatus && !current?.voicesLoading) updateVoicesStatus();
            if (typeof CustomEvent === 'function' && typeof document.dispatchEvent === 'function') {
                document.dispatchEvent(new CustomEvent('vietsub:editor-capabilities-updated', {detail: data}));
            }
            if (!coreReady()) notify(t('editor.thieu_ffmpeg_ffprobe_co_the'), 'error');
        } catch (error) {
            if (sequence !== capabilitySequence) return;
            capabilities = null; $('editor-capabilities-summary').textContent = t('editor.chua_kiem_tra_duoc'); $('editor-runtime-core').textContent = error.message; notify(error.message, 'error');
        } finally {
            if (sequence === capabilitySequence) { $('editor-runtime-refresh').disabled = false; refreshControls(); }
        }
    }
    async function saveRuntime() {
        const button = $('editor-runtime-save'); if (!button || button.disabled) return;
        button.disabled = true;
        try {
            await request('/api/editor/runtime', {method: 'POST', body: JSON.stringify({
                python_path: $('editor-runtime-python').value.trim(), model_dir: $('editor-model-dir').value.trim(),
                model_filename: $('editor-model-filename').value.trim(), capcut_compat: $('editor-capcut-compat').checked === true,
            })});
            await loadCapabilities(); notify(t('editor.da_luu_runtime_chua_cai'));
        } catch (error) { notify(error.message, 'error'); }
        finally { button.disabled = false; }
    }
    async function copyCommand(prefix) {
        const input = $(`editor-runtime-${prefix}-command`); if (!input.value) return;
        try { await navigator.clipboard.writeText(input.value); notify(t('editor.da_sao_chep_lenh_app')); }
        catch (_) { input.focus(); input.select(); notify(t('editor.khong_truy_cap_duoc_clipboard'), 'error'); }
    }
    // -- Browser-style multi-project tabs for batch Auto Edit workflows -----------
    function tabLabel(record) {
        if (!record) return '';
        const manifest = record.snapshot?.manifest || {};
        return String(manifest.project_name || manifest.metadata?.title || manifest.project_id || record.jobId);
    }
    function tabStatus(record) {
        if (!record) return 'idle';
        if (running(record)) return 'running';
        if (record.task?.status === 'error') return 'error';
        if (record.videoOutput || record.task?.status === 'success' || record.snapshot?.manifest?.stages?.editor?.status === 'success') return 'success';
        return 'idle';
    }
    function tabStatusText(status) {
        if (status === 'running') return t('editor.tab_trang_thai_dang_chay');
        if (status === 'success') return t('editor.tab_trang_thai_xong');
        if (status === 'error') return t('editor.tab_trang_thai_loi');
        return t('editor.tab_trang_thai_san_sang');
    }
    function finishedTabIds() {
        return openTabIds.filter(id => {
            const record = records.get(id);
            return Boolean(record && tabStatus(record) === 'success' && !running(record) && !record.dirty && !record.srtDirty);
        });
    }
    function renderProjectTabs() {
        if (!initialized) return;
        const strip = $('editor-project-tabs');
        if (!strip) return;
        const empty = tabsEmptyNode || $('editor-tabs-empty');
        if (empty) {
            tabsEmptyNode = empty;
            empty.hidden = openTabIds.length > 0;
        }
        const nodes = [];
        if (empty) nodes.push(empty);
        for (const jobId of openTabIds) {
            const record = records.get(jobId);
            if (!record) continue;
            const active = current?.jobId === jobId;
            const status = tabStatus(record);
            const label = tabLabel(record);
            const statusLabel = tabStatusText(status);
            const hasUnsaved = Boolean(record.dirty || record.srtDirty);

            const wrap = document.createElement('div');
            wrap.className = 'editor-project-tab';
            wrap.setAttribute('role', 'presentation');
            wrap.dataset.tabJobId = jobId;
            wrap.dataset.active = String(active);
            wrap.dataset.status = status;

            const selectBtn = document.createElement('button');
            selectBtn.type = 'button';
            selectBtn.className = 'editor-tab-select';
            selectBtn.setAttribute('role', 'tab');
            selectBtn.setAttribute('aria-selected', String(active));
            selectBtn.setAttribute('aria-controls', 'editor-project');
            selectBtn.tabIndex = active ? 0 : -1;
            selectBtn.dataset.tabJobId = jobId;
            selectBtn.title = `${label} · ${statusLabel}`;

            const dot = document.createElement('span');
            dot.className = 'editor-tab-dot';
            dot.dataset.status = status;
            dot.setAttribute('aria-hidden', 'true');
            selectBtn.appendChild(dot);

            const titleSpan = document.createElement('span');
            titleSpan.className = 'editor-tab-title';
            titleSpan.textContent = label;
            selectBtn.appendChild(titleSpan);

            if (hasUnsaved) {
                const dirtySpan = document.createElement('span');
                dirtySpan.className = 'editor-tab-dirty';
                dirtySpan.textContent = '•';
                dirtySpan.setAttribute('aria-hidden', 'true');
                selectBtn.appendChild(dirtySpan);
            }

            const closeBtn = document.createElement('button');
            closeBtn.type = 'button';
            closeBtn.className = 'editor-tab-close';
            closeBtn.textContent = '\u00d7';
            closeBtn.dataset.tabCloseId = jobId;
            const closeLabel = t('editor.dong_tab_value', {value: label});
            closeBtn.setAttribute('aria-label', closeLabel);
            closeBtn.title = closeLabel;

            wrap.appendChild(selectBtn);
            wrap.appendChild(closeBtn);
            nodes.push(wrap);
        }
        strip.replaceChildren(...nodes);
        const closeDoneBtn = $('editor-tabs-close-done-btn');
        if (closeDoneBtn) {
            const doneCount = finishedTabIds().length;
            closeDoneBtn.hidden = doneCount === 0;
            closeDoneBtn.disabled = doneCount === 0;
        }
    }
    function saveCurrentTabViewState() {
        if (!current) return;
        const video = $('editor-video');
        if (video && finite(video.currentTime) && video.currentTime >= 0) current.videoTime = video.currentTime;
        current.inspectorTab = activeInspectorTab;
    }
    function applyTabVideoSeek(record) {
        const video = $('editor-video');
        const target = finite(record?.videoTime) && record.videoTime > 0 ? record.videoTime : 0;
        if (!video || target <= 0) { pendingVideoSeek = null; return; }
        if (video.readyState >= 1) {
            pendingVideoSeek = null;
            video.currentTime = target;
        } else {
            pendingVideoSeek = {jobId: record.jobId, time: target};
        }
    }
    function clearCurrentWorkspace() {
        clearSrtSearchTimer(); endDrag(); stopPolling(); voiceSequence++; hookSequence++;
        current = null; renderedOutputKey = null; pendingVideoSeek = null;
        if ($('editor-srt-search')) $('editor-srt-search').value = '';
        if ($('editor-srt-replace')) $('editor-srt-replace').value = '';
        if ($('editor-srt-status')) { $('editor-srt-status').textContent = ''; $('editor-srt-status').dataset.state = ''; }
        if ($('editor-hooks-status')) { $('editor-hooks-status').textContent = ''; $('editor-hooks-status').dataset.state = ''; }
        renderHooksList(null);
        renderSrtList();
        paintTask();
        paintOutput();
        syncOverlay();
        updateCropSummary();
        if (typeof window.VietSubWorkbench?.clearProject === 'function') {
            window.VietSubWorkbench.clearProject('editor');
        } else {
            if ($('editor-empty')) $('editor-empty').hidden = false;
            if ($('editor-video')) { $('editor-video').pause?.(); $('editor-video').hidden = true; }
            if ($('editor-video-placeholder')) $('editor-video-placeholder').hidden = false;
        }
        refreshControls();
        renderProjectTabs();
        notify(t('editor.da_dong_tab_project'));
    }
    function switchTab(jobId, {focus = false, silent = false} = {}) {
        if (!initialized || !openTabIds.includes(jobId)) return false;
        const record = records.get(jobId);
        if (!record) return false;
        setTabsPickerOpen(false);
        if (current !== record) {
            saveCurrentTabViewState();
            clearSrtSearchTimer(); endDrag(); stopPolling(); voiceSequence++; hookSequence++;
            current = record; renderedOutputKey = null;
            if ($('editor-srt-search')) $('editor-srt-search').value = record.srtSearch || '';
            if ($('editor-srt-replace')) $('editor-srt-replace').value = '';
            if ($('editor-srt-status')) {
                $('editor-srt-status').textContent = record.srtStatusMessage || '';
                $('editor-srt-status').dataset.state = record.srtStatusState || '';
            }
            if ($('editor-hooks-status')) {
                $('editor-hooks-status').textContent = '';
                $('editor-hooks-status').dataset.state = '';
            }
            window.VietSubWorkbench?.syncProject?.('editor', record.snapshot);
            if (record.inspectorTab && record.inspectorTab !== activeInspectorTab) {
                activeInspectorTab = record.inspectorTab;
                window.VietSubWorkbench?.selectInspector?.('editor', record.inspectorTab, false);
            }
            applyTabVideoSeek(record);
            writeForm(); paintTask(); paintOutput(); renderSrtList(); renderHooksList(record); syncVideoCueTime(false);
            if (running(record)) startPolling(record); else stopPolling();
            if (!silent) notify(t('editor.da_chuyen_sang_tab_name', {name: tabLabel(record)}));
        }
        renderProjectTabs();
        ensureBackgroundPolling();
        if (focus) {
            const btn = [...($('editor-project-tabs')?.querySelectorAll?.('[data-tab-job-id]') || [])]
                .find(node => node.tagName === 'BUTTON' && node.dataset?.tabJobId === jobId);
            btn?.focus?.({preventScroll: true});
            btn?.scrollIntoView?.({block: 'nearest', inline: 'nearest'});
        }
        return true;
    }
    function closeTab(jobId, {force = false} = {}) {
        const idx = openTabIds.indexOf(jobId);
        if (idx < 0) return false;
        const record = records.get(jobId);
        if (!force && record) {
            if (running(record)) {
                if (typeof window.confirm === 'function' && !window.confirm(t('editor.tab_dang_chay_xac_nhan_dong', {name: tabLabel(record)}))) return false;
            } else if (record.dirty || record.srtDirty) {
                if (typeof window.confirm === 'function' && !window.confirm(t('editor.tab_chua_luu_xac_nhan_dong', {name: tabLabel(record)}))) return false;
            }
        }
        openTabIds.splice(idx, 1);
        if (current?.jobId === jobId) {
            if (openTabIds.length > 0) {
                const nextId = openTabIds[Math.min(idx, openTabIds.length - 1)];
                switchTab(nextId, {silent: true});
            } else {
                clearCurrentWorkspace();
            }
        } else {
            renderProjectTabs();
        }
        ensureBackgroundPolling();
        return true;
    }
    function closeFinishedTabs() {
        const doneIds = finishedTabIds();
        if (!doneIds.length) { notify(t('editor.khong_co_tab_da_xong')); return 0; }
        let closed = 0;
        for (const id of doneIds) {
            if (closeTab(id, {force: true})) closed++;
        }
        if (closed > 0) notify(t('editor.da_dong_count_tab_xong', {count: closed}));
        return closed;
    }
    function stopBackgroundPolling() {
        clearTimeout(bgPollTimer);
        bgPollTimer = 0;
    }
    function backgroundRunningTabs() {
        return openTabIds
            .map(id => records.get(id))
            .filter(record => record && record !== current && running(record) && record.task?.id && (record.bgPollFailures || 0) < 5);
    }
    function ensureBackgroundPolling() {
        const pending = backgroundRunningTabs();
        if (!pending.length) { stopBackgroundPolling(); return; }
        if (bgPollTimer || bgPollRunning) return;
        bgPollTimer = setTimeout(pollBackgroundTabs, 2000);
    }
    async function pollBackgroundTabs() {
        bgPollTimer = 0;
        const targets = backgroundRunningTabs();
        if (!targets.length) return;
        bgPollRunning = true;
        try {
            for (const record of targets) {
                if (record === current || !running(record) || !record.task?.id) continue;
                const taskId = record.task.id;
                try {
                    const data = await request(`/api/editor/jobs/${encodeURIComponent(taskId)}`);
                    const task = data.task || data;
                    if (record.task?.id !== taskId) continue;
                    if (!validTask(task, record.jobId, record.previewTask) || task.id !== taskId) continue;
                    record.task = task;
                    record.bgPollFailures = 0;
                    if (!running(record) && record.srtLocked) {
                        record.srtLocked = false;
                        record.srtLockReason = '';
                    }
                    acceptOutput(record, task);
                    if (task.status === 'success' && record.srtStaleAssets) {
                        if (task.action === 'render') record.srtStaleAssets.edited_video = false;
                        if (task.action === 'tts') record.srtStaleAssets.tts_audio = false;
                    }
                } catch (_) {
                    record.bgPollFailures = (record.bgPollFailures || 0) + 1;
                }
            }
        } finally {
            bgPollRunning = false;
            renderProjectTabs();
            ensureBackgroundPolling();
        }
    }
    function setTabsPickerOpen(open) {
        const picker = $('editor-tabs-picker'), btn = $('editor-tabs-add-btn');
        if (!picker || !btn) return;
        pickerOpen = Boolean(open);
        picker.hidden = !pickerOpen;
        btn.setAttribute('aria-expanded', String(pickerOpen));
        if (pickerOpen) loadTabsPicker();
    }
    async function loadTabsPicker() {
        const statusEl = $('editor-tabs-picker-status'), listEl = $('editor-tabs-picker-list');
        if (!statusEl || !listEl) return;
        const seq = ++pickerSequence;
        statusEl.textContent = t('editor.dang_nap_danh_sach_project');
        statusEl.dataset.state = '';
        listEl.replaceChildren();
        try {
            const data = await request('/api/queue?status=success&limit=50');
            if (seq !== pickerSequence || !pickerOpen) return;
            const jobs = (Array.isArray(data?.jobs) ? data.jobs : [])
                .filter(job => job && typeof job.id === 'string' && job.id && job.status === 'success' && job.result_ready !== false);
            if (!jobs.length) {
                statusEl.textContent = t('editor.khong_co_project_san_sang');
                return;
            }
            statusEl.textContent = '';
            const items = jobs.map(job => {
                const isOpen = openTabIds.includes(job.id);
                const item = document.createElement('button');
                item.type = 'button';
                item.className = 'editor-tabs-picker-item';
                item.setAttribute('role', 'listitem');
                item.dataset.pickerJobId = job.id;
                const name = document.createElement('span');
                name.className = 'editor-tabs-picker-name';
                name.textContent = String(job.project_name || job.video_title || job.id);
                item.appendChild(name);
                if (isOpen) {
                    const badge = document.createElement('span');
                    badge.className = 'editor-tabs-picker-badge';
                    badge.textContent = t('editor.tab_da_mo');
                    item.appendChild(badge);
                }
                return item;
            });
            listEl.replaceChildren(...items);
        } catch (error) {
            if (seq !== pickerSequence || !pickerOpen) return;
            statusEl.textContent = error.message;
            statusEl.dataset.state = 'error';
        }
    }
    async function openProjectInNewTab(jobId) {
        if (!jobId) return;
        if (openTabIds.includes(jobId)) {
            switchTab(jobId, {focus: true});
            return;
        }
        const statusEl = $('editor-tabs-picker-status');
        if (statusEl) { statusEl.textContent = t('editor.dang_mo_project_trong_tab'); statusEl.dataset.state = ''; }
        try {
            const snapshot = await request(`/api/projects/${encodeURIComponent(jobId)}/handoff`, {
                method: 'POST', body: JSON.stringify({workspace: 'editor'}),
            });
            if (!snapshot?.manifest || snapshot.job_id !== jobId) throw new Error(t('editor.cau_hinh_auto_edit_tra'));
            setTabsPickerOpen(false);
            if (typeof window.VietSubWorkbench?.projectReceived === 'function') {
                window.VietSubWorkbench.projectReceived('editor', snapshot);
            } else {
                projectReceived(snapshot);
            }
        } catch (error) {
            if (statusEl && pickerOpen) { statusEl.textContent = error.message; statusEl.dataset.state = 'error'; }
            else notify(error.message, 'error');
        }
    }
    function projectReceived(snapshot, {refresh = false} = {}) {
        if (!snapshot?.manifest || typeof snapshot.job_id !== 'string' || !snapshot.job_id) return;
        if (!initialized) { pendingSnapshot = snapshot; return; }
        let record = records.get(snapshot.job_id);
        const changed = current !== record;
        if (!record) {
            const crop = validCrop(snapshot.manifest.crop_box) ? {...snapshot.manifest.crop_box} : null;
            record = {jobId: snapshot.job_id, snapshot, options: {...defaults, crop_box: crop}, dirty: false, revision: 0,
                loaded: false, loading: false, loadFailed: false, recoveryRequired: false, busy: '', cropError: '', cropDraft: null,
                numericDraft: {}, draftPersisted: false, lastCrop: crop, task: null, output: null, videoOutput: null, pollFailures: 0, bgPollFailures: 0,
                videoTime: 0, inspectorTab: activeInspectorTab,
                srtCues: [], srtDirty: false, srtLoaded: false, srtLoading: false, srtLoadFailed: false, srtSaving: false, srtRevision: 0,
                srtHasRaw: false, srtHasBackup: false, srtLocked: false, srtLockReason: '', srtSearch: '', srtInvalidCount: 0,
                srtStatusMessage: '', srtStatusState: '',
                srtStaleAssets: snapshot.srt_stale_assets ? {edited_video: Boolean(snapshot.srt_stale_assets.edited_video), tts_audio: Boolean(snapshot.srt_stale_assets.tts_audio)} : {edited_video: false, tts_audio: false},
                activeCueIndex: -1, selectedCueIndex: -1, srtRowByIndex: [], lastLiveSubtitleKey: '',
                hooks: [], hooksBusy: false};
            restoreDraft(record); records.set(record.jobId, record);
        }
        if (!openTabIds.includes(record.jobId)) openTabIds.push(record.jobId);
        record.snapshot = snapshot;
        if (snapshot.srt_stale_assets && typeof snapshot.srt_stale_assets === 'object') {
            record.srtStaleAssets = {edited_video: Boolean(snapshot.srt_stale_assets.edited_video), tts_audio: Boolean(snapshot.srt_stale_assets.tts_audio)};
        }
        if (current !== record) {
            saveCurrentTabViewState();
            clearSrtSearchTimer(); endDrag(); stopPolling(); voiceSequence++; hookSequence++; current = record; renderedOutputKey = null;
            if ($('editor-srt-search')) $('editor-srt-search').value = record.srtSearch || '';
            if ($('editor-srt-replace')) $('editor-srt-replace').value = '';
            if ($('editor-srt-status')) {
                $('editor-srt-status').textContent = record.srtStatusMessage || '';
                $('editor-srt-status').dataset.state = record.srtStatusState || '';
            }
            if ($('editor-hooks-status')) {
                $('editor-hooks-status').textContent = '';
                $('editor-hooks-status').dataset.state = '';
            }
            if (record.inspectorTab && record.inspectorTab !== activeInspectorTab) {
                activeInspectorTab = record.inspectorTab;
                window.VietSubWorkbench?.selectInspector?.('editor', record.inspectorTab, false);
            }
            applyTabVideoSeek(record);
            writeForm(); paintTask(); paintOutput(); renderSrtList(); renderHooksList(record); syncVideoCueTime(false);
            if (record.task && running(record)) startPolling(record);
        } else { updateCropSummary(); refreshControls(); syncOverlay(); }
        renderProjectTabs();
        ensureBackgroundPolling();
        $('editor-empty').hidden = true; $('editor-project').hidden = false;
        $('editor-project-status').textContent = snapshot.ready ? t('editor.project_san_sang_cho_auto') : t('editor.project_thieu_video_hoac_phu');
        if (refresh || (!record.loaded && !record.loading)) {
            const promise = loadProject(record);
            if (refresh && !record.srtDirty && record.snapshot?.availability?.translated_srt === true) {
                loadSrt(record, {force: true});
            }
            return promise;
        }
        if (changed) {
            if (record.srtLoadFailed && !record.srtLoading && record.snapshot?.availability?.translated_srt === true) {
                loadSrt(record);
            }
            notify(record.dirty ? t('editor.da_khoi_phuc_ban_chinh') : t('editor.da_nhan_cau_hinh_auto'));
        }
    }
    async function loadProject(record) {
        const sequence = record.loadSequence = (record.loadSequence || 0) + 1;
        record.loading = true; const revision = record.revision;
        if (current === record) refreshControls();
        try {
            const data = await request(`/api/editor/projects/${encodeURIComponent(record.jobId)}`);
            if (record.loadSequence !== sequence) return;
            if (data.snapshot?.job_id !== record.jobId || !data.snapshot.manifest) throw new Error(t('editor.cau_hinh_auto_edit_tra'));
            const validation = validateOptions(data.options), task = data.active_task ?? null, lastRender = data.last_render ?? null;
            if (Object.keys(validation.errors).length) throw new Error(t('editor.cau_hinh_auto_edit_da'));
            if (task && !validTask(task, record.jobId)) throw new Error(t('editor.tac_vu_dang_chay_khong'));
            if (lastRender && (!validTask(lastRender, record.jobId) || lastRender.action !== 'render' ||
                lastRender.status !== 'success' || lastRender.output_kind !== 'video')) throw new Error(t('editor.video_da_render_khong_dung'));
            record.snapshot = data.snapshot;
            if (data.snapshot.srt_stale_assets && typeof data.snapshot.srt_stale_assets === 'object') {
                record.srtStaleAssets = {edited_video: Boolean(data.snapshot.srt_stale_assets.edited_video), tts_audio: Boolean(data.snapshot.srt_stale_assets.tts_audio)};
            }
            if (record.revision === revision && !record.dirty) {
                record.options = validation.options; record.lastCrop = validation.options.crop_box;
                record.cropError = ''; record.cropDraft = null; record.numericDraft = {};
            }
            record.loaded = true; record.loadFailed = false; record.recoveryRequired = false; record.pollFailures = 0;
            // Preserve offscreen results too; painting alone depends on which project is visible.
            if (lastRender) acceptOutput(record, lastRender);
            if (task || !record.previewTask) { record.task = task; record.previewTask = false; }
            if (record.task) acceptOutput(record, record.task);
            persistDraft(record);
            if (current === record) {
                if (record.revision === revision && !record.dirty) writeForm();
                paintTask(); paintOutput();
                if (running(record)) startPolling(record); else stopPolling();
                notify(record.dirty ? t('editor.da_kiem_tra_may_chu') :
                    t('editor.da_nap_cau_hinh_render'));
            }
            if (record.snapshot.availability?.translated_srt === true && !record.srtLoaded) {
                loadSrt(record);
                loadEditorGlossaries();
            }
        } catch (error) {
            if (record.loadSequence !== sequence) return;
            // A network failure must not destroy a draft. Local defaults remain editable.
            record.loaded = true; record.loadFailed = true;
            if (current === record) notify(t('editor.message_ban_chinh_sua_hien', {message: error.message}), 'error');
        } finally {
            if (record.loadSequence === sequence) {
                record.loading = false;
                if (current === record) refreshControls();
                renderProjectTabs();
                ensureBackgroundPolling();
            }
        }
    }
    async function withAction(kind, action) {
        const record = current; if (!record || record.busy) return;
        record.busy = kind; refreshControls();
        try { await action(record); }
        catch (error) {
            if (error.uncertainMutation) {
                record.loadFailed = true; record.recoveryRequired = true; persistDraft(record);
            }
            if (current === record) notify(`${error.message}${error.uncertainMutation ? t('editor.phan_hoi_co_the_da') : ''}`, 'error');
        }
        finally {
            record.busy = '';
            if (current === record) refreshControls();
            else renderProjectTabs();
            ensureBackgroundPolling();
        }
    }
    function checkedOptions() {
        syncFormOptions();
        const validation = checkForm();
        if (Object.keys(validation.errors).length) throw new Error(t('editor.kiem_tra_cac_truong_duoc'));
        // Every new UI request opts into voice-only pitch and mirrors pitch_semitones <-> tts_pitch.
        return {...validation.options, tts_pitch: validation.options.pitch_semitones, tts_change_pitch: validation.options.change_audio_pitch};
    }
    async function save() {
        if ($('editor-save-btn').disabled) return;
        return withAction('save', async record => {
            const options = checkedOptions(), revision = record.revision;
            const data = await request(`/api/editor/projects/${encodeURIComponent(record.jobId)}`, {method: 'POST', body: JSON.stringify({options})});
            const validation = validateOptions(data.options);
            if (Object.keys(validation.errors).length) throw new Error(t('editor.may_chu_tra_ve_cau'));
            if (record.revision === revision) {
                record.options = validation.options; record.dirty = false; record.cropError = ''; record.cropDraft = null; record.numericDraft = {};
                if (current === record) writeForm();
            }
            record.loadFailed = false; record.recoveryRequired = false; persistDraft(record);
            if (current === record) {
                notify(record.dirty ? t('editor.da_luu_cau_hinh_truoc') : t('editor.da_luu_cau_hinh_auto'));
                if (typeof CustomEvent === 'function') document.dispatchEvent?.(new CustomEvent('vietsub:saved', {detail: {target: $('editor-save-btn')}}));
            }
        });
    }
    async function launch(action) {
        syncFormOptions();
        const buttonIds = {render: 'editor-render-btn', tts: 'editor-tts-generate-btn', extract_audio: 'editor-extract-btn', asr: 'editor-asr-btn'};
        const button = $(buttonIds[action] || 'editor-extract-btn');
        if (!button || button.disabled) return;
        return withAction(action, async record => {
            const targetJobId = record.jobId;
            const options = checkedOptions();
            if (action === 'tts' || (action === 'render' && options.tts_enabled)) requireVoice(options);
            if ((action === 'render' || action === 'tts') && !(await ensureSrtSaved(record))) return;
            const data = await request('/api/editor/jobs', {method: 'POST', body: JSON.stringify({job_id: targetJobId, action, options}), timeoutMs: 30000});
            const task = data.task || data;
            if (!validTask(task, targetJobId) || task.action !== action) throw new Error(t('editor.may_chu_tra_ve_tac'));
            record.task = task; record.pollFailures = 0; record.previewTask = false; acceptOutput(record, task);
            if (current === record) { paintTask(); paintOutput(); startPolling(record); notify(action === 'asr' ? t('editor.da_gui_tac_vu_asr') : t('editor.da_gui_tac_vu_ban')); }
        });
    }
    function requireVoice(options) {
        if (typeof options.tts_voice !== 'string' || !options.tts_voice.trim()) { $('editor-tts-voice').focus(); throw new Error(t('editor.chon_giong_doc_voi_capcut')); }
    }
    async function previewTts() {
        syncFormOptions();
        if ($('editor-tts-preview-btn').disabled) return;
        return withAction('preview', async record => {
            const options = checkedOptions(); requireVoice(options);
            const text = $('editor-tts-preview-text').value.trim();
            if (!text || text.length > 250) throw new Error(t('editor.noi_dung_nghe_thu_can'));
            const data = await request('/api/editor/tts/preview', {method: 'POST', timeoutMs: 30000, body: JSON.stringify({text,
                voice: options.tts_voice, provider: options.tts_provider, speed: options.tts_speed, pitch: options.pitch_semitones, allow_fallback: options.tts_fallback})});
            const task = data.task || data;
            if (!validTask(task, record.jobId, true)) throw new Error(t('editor.tac_vu_nghe_thu_khong'));
            record.task = task; record.previewTask = true; record.pollFailures = 0; acceptOutput(record, task);
            if (current === record) { paintTask(); paintOutput(); startPolling(record); notify(t('editor.dang_tao_mau_giong_audio')); }
        });
    }
    async function previewAudio() {
        if ($('editor-audio-preview').disabled) return;
        return withAction('audio_preview', async record => {
            const targetJobId = record.jobId;
            const options = checkedOptions();
            if (options.tts_enabled) requireVoice(options);
            if (options.tts_enabled && !(await ensureSrtSaved(record))) return;
            const data = await request(`/api/editor/projects/${encodeURIComponent(targetJobId)}/audio-preview`, {
                method: 'POST', timeoutMs: 30000, body: JSON.stringify({options})});
            const task = data.task || data;
            if (!validTask(task, targetJobId) || task.action !== 'audio_preview') throw new Error(t('editor.mau_nghe_thu_khong_dung'));
            record.task = task; record.previewTask = true; record.pollFailures = 0;
            if (current === record) { paintTask(); startPolling(record); notify(options.tts_enabled ? t('editor.dang_tao_mau_tts_3') : t('editor.dang_tao_mau_am_thanh')); }
        });
    }
    async function exportDraft() {
        if ($('editor-draft-btn').disabled) return;
        return withAction('capcut_draft', async record => {
            const targetJobId = record.jobId;
            const options = checkedOptions();
            if (options.tts_enabled) requireVoice(options);
            if (!(await ensureSrtSaved(record))) return;
            const data = await request(`/api/editor/projects/${encodeURIComponent(targetJobId)}/capcut-draft`, {
                method: 'POST', timeoutMs: 30000, body: JSON.stringify({options})});
            const task = data.task || data;
            if (!validTask(task, targetJobId) || task.action !== 'capcut_draft') throw new Error(t('editor.tac_vu_draft_khong_hop'));
            record.task = task; record.previewTask = false; record.pollFailures = 0;
            if (current === record) { paintTask(); startPolling(record); notify(t('editor.dang_chuan_bi_capcut_draft')); }
        });
    }
    function stopPolling() { clearTimeout(pollTimer); pollTimer = 0; pollGeneration++; }
    function startPolling(record) {
        stopPolling();
        if (current !== record || !running(record)) return;
        const generation = pollGeneration, id = record.task.id;
        pollTimer = setTimeout(() => poll(record, id, generation), 700);
    }
    async function poll(record, id, generation) {
        pollTimer = 0;
        if (current !== record || generation !== pollGeneration || record.task?.id !== id || !running(record)) return;
        try {
            const data = await request(`/api/editor/jobs/${encodeURIComponent(id)}`), task = data.task || data;
            if (current !== record || generation !== pollGeneration || record.task?.id !== id) return;
            if (!validTask(task, record.jobId, record.previewTask) || task.id !== id) throw new Error(t('editor.tien_do_tac_vu_khong'));
            record.task = task; record.pollFailures = 0;
            if (!running(record) && record.srtLocked) {
                record.srtLocked = false; record.srtLockReason = ''; renderSrtList();
            }
            paintTask(); acceptOutput(record, task); paintOutput(); refreshControls();
            if (task.status === 'error') notify(task.error || t('editor.tac_vu_auto_edit_that'), 'error');
            else if (task.status === 'cancelled') notify(t('editor.da_huy_tac_vu_ban'));
            else if (task.status === 'success') {
                if (record.srtStaleAssets) {
                    if (task.action === 'render') record.srtStaleAssets.edited_video = false;
                    if (task.action === 'tts') record.srtStaleAssets.tts_audio = false;
                }
                paintSrtStaleAlert(record);
                notify(t('editor.tac_vu_auto_edit_hoan'));
                window.VietSubVFX?.complete?.({kind: task.action === 'render' || task.action === 'capcut_draft' ? 'render' : 'audio',
                    id: task.id, status: 'success', target: $('editor-output')});
                if (task.action === 'audio_preview') {
                    const playback = $('editor-output-audio').play?.();
                    playback?.catch?.(() => notify(t('editor.mau_3_giay_da_san')));
                }
            }
        } catch (error) {
            if (current !== record || generation !== pollGeneration || record.task?.id !== id) return;
            record.pollFailures++;
            notify(t('editor.message_khong_tao_lai_tac', {message: error.message, value: record.pollFailures < 3 ? t('editor.dang_thu_theo_doi_lai') : t('editor.bam_theo_doi_lai_de')}), 'error');
            $('editor-task-retry').hidden = record.pollFailures < 3;
        }
        if (current === record && generation === pollGeneration && record.task?.id === id && running(record) && record.pollFailures < 3) {
            pollTimer = setTimeout(() => poll(record, id, generation), record.pollFailures ? 2500 : 1000);
        }
    }
    // Old saved tasks may still carry provider boilerplate. Real errors/fallbacks remain visible.
    // Shown beside the frame rate so "Tự động" never hides whether the GPU or the CPU encodes.
    const encoderLabels = {h264_nvenc: 'GPU NVENC', libx264: 'CPU x264'};
    // Worker phase codes are translated; terminal phases repeat the status and unknown codes stay hidden.
    const phaseLabels = Object.freeze({
        queued: '', prepare: t('editor.chuan_bi'), extract_audio: t('editor.trich_am_thanh'), separation: t('editor.tach_giong_va_nhac_nen'),
        asr_audio: t('editor.asr_tach_am_thanh'), asr_model: t('editor.asr_nap_model'), asr: t('editor.asr_nhan_dang'), asr_done: '',
        tts: t('editor.tao_giong_doc'), tts_preview: t('editor.tao_ban_nghe_thu_giong'), tts_audio: t('editor.xu_ly_am_thanh_giong'),
        audio_preview: t('editor.tao_ban_nghe_thu_am'), render: 'Render video', encode: t('editor.ma_hoa_video'),
        interrupted: t('editor.bi_gian_doan'), done: '', cancelled: '', error: '',
    });
    function actionableWarnings(values) {
        return Array.isArray(values) ? values.filter(value => typeof value === 'string' &&
            !/^CapCut uses an unofficial internal API; live entitlement and protocol stability are not guaranteed\.$/.test(value) &&
            !/^Edge TTS is an optional unofficial online provider; service availability is not guaranteed\.$/.test(value)) : [];
    }
    function paintTask() {
        const task = current?.task, active = running();
        const percent = task?.status === 'success' ? 100 : finite(task?.percent) ? clamp(task.percent, 0, 100) : 0;
        const phase = task?.phase || task?.stage || '';
        // Callback messages belong to synthesis and speech recognition; later FFmpeg phases can retain the last message.
        const phaseText = Object.hasOwn(phaseLabels, phase) ? phaseLabels[phase] : '';
        const liveDetail = (String(phase).startsWith('tts') && phase !== 'tts_audio') || String(phase).startsWith('asr');
        const detail = active && liveDetail && typeof task?.message === 'string' && task.message.trim() ? task.message : phaseText;
        $('editor-task-stage').textContent = task ? `${statuses[task.status]}${detail ? ` · ${String(detail)}` : ''}` : t('editor.chua_co_tac_vu');
        $('editor-task-percent').textContent = `${Math.round(percent)}%`;
        const encoderLabel = Object.hasOwn(encoderLabels, task?.encoder) ? encoderLabels[task.encoder] : '';
        $('editor-task-fps').textContent = `${finite(task?.fps) ? `${Number(task.fps.toFixed(1))} fps` : '— fps'}${encoderLabel ? ` · ${encoderLabel}` : ''}`;
        $('editor-task-fps').title = encoderLabel ? t('editor.bo_ma_hoa_dang_dung', {encoder: task.encoder}) : '';
        $('editor-task-progress').setAttribute('aria-valuenow', String(Number(percent.toFixed(1))));
        $('editor-task-progress').setAttribute('aria-valuetext', `${Math.round(percent)}% · ${detail || statuses[task?.status] || t('editor.chua_co_tac_vu')}`);
        $('editor-task-fill').style.width = `${percent}%`; $('editor-task-panel').setAttribute('aria-busy', String(active));
        $('editor-task-retry').hidden = !active || (current?.pollFailures || 0) < 3;
        const warnings = actionableWarnings(task?.warnings);
        if (task?.error && typeof task.error === 'string') warnings.push(task.error);
        const items = warnings.map(message => { const li = document.createElement('li'); li.textContent = message; return li; });
        $('editor-task-warnings').replaceChildren(...items); $('editor-task-warnings').hidden = !items.length;
    }
    function acceptOutput(record, task) {
        if (task.status !== 'success' || !['video', 'audio', 'archive', 'subtitle'].includes(task.output_kind)) return;
        const url = safeOutputUrl(task.output_url, record.jobId, task.id);
        record.output = {...task, url};
        if (task.action === 'render' && task.output_kind === 'video') record.videoOutput = {...task, url};
    }
    function paintOutput() {
        const output = current?.output, key = output ? `${current.jobId}:${output.id}:${output.url}:${output.output_kind}` : '';
        if (key === renderedOutputKey) return;
        renderedOutputKey = key;
        $('editor-output').hidden = !output;
        const video = $('editor-output-video'), audio = $('editor-output-audio'), link = $('editor-output-link');
        for (const player of [video, audio]) { player.pause(); player.removeAttribute('src'); player.hidden = true; }
        link.hidden = !output?.url; link.removeAttribute('href');
        link.textContent = output?.output_kind === 'subtitle' ? t('editor.mo_tai_srt') : t('editor.mo_ket_qua');
        if (!output) return;
        if (output.url) link.href = output.url;
        if (output.url && ['video', 'audio'].includes(output.output_kind)) {
            const player = output.output_kind === 'video' ? video : audio;
            player.src = output.url; player.hidden = false; player.load(); link.href = output.url;
        }
        const pathLabel = output.output_path || t('editor.da_tao_ket_qua');
        const summary = output.output_kind === 'subtitle' && Number.isInteger(output.cues)
            ? t('editor.ket_qua_asr_tom_tat', {path: pathLabel, count: output.cues, language: output.language || '?'})
            : pathLabel;
        $('editor-output-path').textContent = `${summary}${output.url ? '' : t('editor.may_chu_khong_cung_cap')}`;
    }
    async function cancelTask() {
        if ($('editor-cancel-btn').disabled) return;
        return withAction('cancel', async record => {
            const id = record.task.id;
            const data = await request(`/api/editor/jobs/${encodeURIComponent(id)}/cancel`, {method: 'POST', body: '{}'}), task = data.task || data;
            if (!validTask(task, record.jobId, record.previewTask) || task.id !== id) throw new Error(t('editor.phan_hoi_huy_tac_vu'));
            if (record.task?.id !== id) return;
            record.task = task;
            if (current === record) {
                paintTask(); startPolling(record);
                if (typeof CustomEvent === 'function') document.dispatchEvent?.(new CustomEvent('vietsub:dissolve', {detail: {target: $('editor-cancel-btn')}}));
                notify(task.status === 'cancelled' ? t('editor.da_huy_tac_vu') : t('editor.da_yeu_cau_huy_dang'));
            }
        });
    }
    async function uploadWatermark() {
        const input = $('editor-watermark-file'), file = input.files?.[0];
        if (!file || input.disabled || !canEdit() || current.busy || running()) return;
        return withAction('watermark', async record => {
            try {
                if (!/\.png$/i.test(file.name) || (file.type && file.type !== 'image/png')) throw new Error(t('editor.chon_anh_png_cho_logo'));
                const body = new FormData(); body.append('image', file);
                const data = await request(`/api/editor/projects/${encodeURIComponent(record.jobId)}/watermark`, {method: 'POST', body, timeoutMs: 60000});
                if (typeof data.watermark_path !== 'string' || !data.watermark_path || data.watermark_path.length > 4096) throw new Error(t('editor.may_chu_khong_tra_ve'));
                record.options.watermark_path = data.watermark_path; record.options.watermark_enabled = true; edited(record);
                if (current === record) {
                    $('editor-watermark-path').value = data.watermark_path; $('editor-watermark-enabled').checked = true;
                    notify(t('editor.da_nhan_logo_png_cac'));
                }
            } finally { input.value = ''; }
        });
    }
    async function sendToPublish() {
        if ($('editor-send-publish-btn').disabled) return;
        return withAction('handoff', async record => {
            const navigation = window.VietSubWorkbench?.workspaceState?.().revision;
            const snapshot = await request(`/api/projects/${encodeURIComponent(record.jobId)}/handoff`, {method: 'POST', body: JSON.stringify({workspace: 'uploader'})});
            if (snapshot.job_id !== record.jobId || !snapshot.manifest || snapshot.workspace !== 'uploader' || snapshot.ready !== true) throw new Error(t('editor.ban_giao_publish_hub_khong'));
            window.VietSubWorkbench?.projectReceived('uploader', snapshot);
            if (current === record && navigation === window.VietSubWorkbench?.workspaceState?.().revision && !$('workbench-shell').inert) window.VietSubWorkbench?.selectWorkspace('uploader', true);
            if (current === record) notify(t('editor.da_ban_giao_video_da'));
        });
    }
    function init() {
        if (initialized || !$('workspace-editor')) return;
        initialized = true; readDrafts();
        window.addEventListener('beforeunload', beforeUnload);
        optionControls = [...$('editor-options-form').querySelectorAll('[data-editor-option]')];
        controlByKey = Object.fromEntries(optionControls.map(control => [control.dataset.editorOption, control]));
        for (const control of optionControls) for (const type of ['input', 'change']) control.addEventListener(type, optionChanged);
        $('editor-options-form').addEventListener('submit', event => { event.preventDefault(); save(); });
        for (const field of cropFields) for (const type of ['input', 'change']) $(`editor-crop-${field}`).addEventListener(type, cropInputChanged);
        $('editor-crop-enabled').addEventListener('change', event => setCrop(event.target.checked ? current?.lastCrop || {x: .04, y: .64, width: .92, height: .30} : null));
        $('editor-crop-reset').addEventListener('click', () => setCrop(validCrop(current?.snapshot.manifest.crop_box) ? current.snapshot.manifest.crop_box : null));
        $('editor-crop-lower').addEventListener('click', () => setCrop({x: .04, y: .64, width: .92, height: .30}));
        $('editor-crop-box').addEventListener('pointerdown', pointerDown); $('editor-crop-box').addEventListener('keydown', cropKeys);
        $('editor-crop-box').addEventListener('lostpointercapture', endDrag);
        window.addEventListener('pointermove', pointerMove); window.addEventListener('pointerup', endDrag); window.addEventListener('pointercancel', endDrag);
        window.addEventListener('blur', endDrag); window.addEventListener('resize', () => { endDrag(); syncOverlay(); });
        for (const type of ['loadedmetadata', 'loadeddata']) $('editor-video').addEventListener(type, () => {
            if (pendingVideoSeek && current?.jobId === pendingVideoSeek.jobId && pendingVideoSeek.time > 0) {
                const target = pendingVideoSeek.time; pendingVideoSeek = null;
                $('editor-video').currentTime = target;
            }
            syncOverlay(); syncAudioControls(); syncVideoCueTime(false);
        });
        for (const type of ['timeupdate', 'seeked']) $('editor-video').addEventListener(type, () => syncVideoCueTime(true));
        $('editor-srt-add-btn')?.addEventListener('click', insertSrtCue);
        $('editor-srt-save-btn')?.addEventListener('click', () => saveSrt(current));
        $('editor-srt-restore-btn')?.addEventListener('click', restoreSrtBackup);
        $('editor-srt-replace-all-btn')?.addEventListener('click', replaceAllInSrt);
        $('editor-srt-apply-glossary-btn')?.addEventListener('click', applyGlossaryToSrt);
        $('editor-srt-check-btn')?.addEventListener('click', checkSrtReadability);
        $('editor-srt-normalize-btn')?.addEventListener('click', () => reviewSrt(false));
        $('editor-srt-ai-review-btn')?.addEventListener('click', () => reviewSrt(true));
        $('editor-srt-extend-btn')?.addEventListener('click', extendFastSrtCues);
        $('editor-srt-shift-btn')?.addEventListener('click', shiftAllSrtCues);
        $('editor-srt-export-vtt-btn')?.addEventListener('click', () => exportSrt('vtt'));
        $('editor-srt-export-bilingual-btn')?.addEventListener('click', () => exportSrt('bilingual'));
        const srtSearch = $('editor-srt-search');
        if (srtSearch) {
            const applySrtSearch = () => {
                clearSrtSearchTimer();
                if (!current) return;
                current.srtSearch = srtSearch.value || '';
                renderSrtList();
            };
            srtSearch.addEventListener('input', () => {
                if (!current) return;
                current.srtSearch = srtSearch.value || '';
                refreshSrtControls();
                clearSrtSearchTimer();
                const target = current;
                srtSearchTimer = setTimeout(() => {
                    srtSearchTimer = 0;
                    if (current !== target) return;
                    renderSrtList();
                }, SRT_SEARCH_DEBOUNCE_MS);
            });
            srtSearch.addEventListener('keydown', event => {
                if (event.key !== 'Enter' && event.key !== 'Escape') return;
                if (event.key === 'Escape') {
                    if (!srtSearch.value) return;
                    srtSearch.value = '';
                }
                event.preventDefault?.();
                applySrtSearch();
            });
        }
        document.addEventListener('vietsub:glossaries-updated', event => {
            if (event?.detail) populateEditorGlossaries(event.detail);
        });
        document.addEventListener('vietsub:apply-channel-preset', event => {
            if (event?.detail) applyChannelPreset(event.detail);
        });
        document.addEventListener('vietsub:audio-settings-updated', () => {
            loadCapabilities({refreshVoicesStatus: true});
        });
        document.addEventListener('vietsub:inspector-change', event => {
            const panel = String(event?.detail?.panel || '');
            const match = /^editor-inspector-(frame|audio|subtitle|export)-panel$/.exec(panel);
            if (match) {
                activeInspectorTab = match[1];
                if (current) current.inspectorTab = activeInspectorTab;
            }
        });
        const tabsStrip = $('editor-project-tabs');
        if (tabsStrip) {
            tabsStrip.addEventListener('click', event => {
                const closeBtn = event.target?.closest?.('[data-tab-close-id]') || (event.target?.dataset?.tabCloseId ? event.target : null);
                if (closeBtn) { closeTab(closeBtn.dataset.tabCloseId); return; }
                const tabBtn = event.target?.closest?.('[data-tab-job-id]') || (event.target?.dataset?.tabJobId ? event.target : null);
                if (tabBtn?.dataset?.tabJobId) switchTab(tabBtn.dataset.tabJobId, {focus: true});
            });
            tabsStrip.addEventListener('keydown', event => {
                if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key) || openTabIds.length < 2) return;
                const activeIdx = openTabIds.indexOf(current?.jobId || '');
                if (activeIdx < 0) return;
                event.preventDefault();
                const nextIdx = event.key === 'Home' ? 0 : event.key === 'End' ? openTabIds.length - 1
                    : (activeIdx + (event.key === 'ArrowRight' ? 1 : -1) + openTabIds.length) % openTabIds.length;
                switchTab(openTabIds[nextIdx], {focus: true});
            });
        }
        $('editor-tabs-add-btn')?.addEventListener('click', () => setTabsPickerOpen(!pickerOpen));
        $('editor-tabs-close-done-btn')?.addEventListener('click', closeFinishedTabs);
        $('editor-tabs-go-vietsub-btn')?.addEventListener('click', () => {
            setTabsPickerOpen(false);
            window.VietSubWorkbench?.focusSource?.();
        });
        $('editor-tabs-picker-list')?.addEventListener('click', event => {
            const item = event.target?.closest?.('[data-picker-job-id]') || (event.target?.dataset?.pickerJobId ? event.target : null);
            if (item?.dataset?.pickerJobId) openProjectInNewTab(item.dataset.pickerJobId);
        });
        document.addEventListener('click', event => {
            if (!pickerOpen) return;
            const bar = $('editor-tabs-bar');
            if (bar && !bar.contains?.(event.target)) setTabsPickerOpen(false);
        });
        document.addEventListener('keydown', event => {
            if (pickerOpen && event.key === 'Escape') {
                event.preventDefault();
                setTabsPickerOpen(false);
                $('editor-tabs-add-btn')?.focus?.({preventScroll: true});
            }
        });
        $('editor-suggest-hooks-btn')?.addEventListener('click', suggestHooks);
        $('editor-hooks-list')?.addEventListener('click', event => {
            const chip = event.target?.closest?.('[data-hook-text]') || (event.target?.dataset?.hookText ? event.target : null);
            if (!chip || !canEdit()) return;
            const input = $('editor-banner-text');
            input.value = chip.dataset.hookText;
            optionChanged({target: input});
            if ($('editor-hooks-status')) $('editor-hooks-status').textContent = t('editor.da_dien_cau_hook_vao');
        });
        const srtList = $('editor-srt-list');
        if (srtList) {
            srtList.addEventListener('scroll', scheduleSrtWindow, {passive: true});
            if (typeof ResizeObserver !== 'undefined') { srtResizeObserver = new ResizeObserver(observeSrtResizes); srtResizeObserver.observe(srtList); }
            srtList.addEventListener('click', event => {
                const target = event.target?.closest?.('[data-srt-action]') || (event.target?.dataset?.srtAction ? event.target : null);
                if (!target || !current) return;
                const idx = Number(target.dataset.cueIndex);
                if (!Number.isInteger(idx) || idx < 0 || idx >= current.srtCues.length) return;
                if (target.dataset.srtAction === 'seek') {
                    current.selectedCueIndex = idx;
                    const video = $('editor-video');
                    video.currentTime = current.srtCues[idx].start_ms / 1000;
                    syncVideoCueTime(false);
                } else if (target.dataset.srtAction === 'delete') {
                    deleteSrtCue(idx);
                }
            });
            srtList.addEventListener('focusin', event => {
                const idx = Number(event.target?.dataset?.cueIndex);
                if (current && Number.isInteger(idx) && idx >= 0 && idx < current.srtCues.length) current.selectedCueIndex = idx;
            });
            srtList.addEventListener('input', event => {
                const target = event.target;
                if (!current || target?.dataset?.srtField !== 'text') return;
                const idx = Number(target.dataset.cueIndex);
                if (!Number.isInteger(idx) || idx < 0 || idx >= current.srtCues.length) return;
                current.srtCues[idx].text = target.value;
                current.srtDirty = true;
                current.srtRevision = (current.srtRevision || 0) + 1;
                current.lastLiveSubtitleKey = '';
                refreshSrtControls();
                renderLiveSubtitle();
            });
            srtList.addEventListener('change', event => {
                const target = event.target;
                const field = target?.dataset?.srtField;
                if (!current || (field !== 'start' && field !== 'end')) return;
                const idx = Number(target.dataset.cueIndex);
                if (!Number.isInteger(idx) || idx < 0 || idx >= current.srtCues.length) return;
                const parsed = parseSrtTimestamp(target.value);
                const cue = current.srtCues[idx];
                const prev = current.srtCues[idx - 1], next = current.srtCues[idx + 1];
                let error = '';
                if (parsed === null) error = t('editor.cau_value_moc_thoi_gian_2', {value: idx + 1});
                else if (field === 'start' && parsed >= cue.end_ms) error = t('editor.cau_value_moc_bat_dau_2', {value: idx + 1});
                else if (field === 'end' && parsed <= cue.start_ms) error = t('editor.cau_value_moc_ket_thuc', {value: idx + 1});
                else if (field === 'start' && prev && parsed < prev.start_ms) error = t('editor.cau_value_moc_bat_dau', {value: idx + 1});
                else if (field === 'start' && next && parsed > next.start_ms) error = t('editor.cau_value_moc_bat_dau_3', {value: idx + 1});
                // Invalid text stays with the cue, not only in the field: its row can leave the window and come back.
                const drafts = current.srtTimeDrafts || (current.srtTimeDrafts = new Map());
                const draft = drafts.get(cue) || {};
                const wasInvalid = Object.hasOwn(draft, field);
                if (error) {
                    target.setAttribute('aria-invalid', 'true');
                    draft[field] = target.value; drafts.set(cue, draft);
                    if (!wasInvalid) current.srtInvalidCount += 1;
                    setSrtStatus(error, 'error');
                    refreshSrtControls();
                    return;
                }
                if (wasInvalid) {
                    delete draft[field];
                    if (!Object.keys(draft).length) drafts.delete(cue);
                    current.srtInvalidCount = Math.max(0, current.srtInvalidCount - 1);
                }
                target.setAttribute('aria-invalid', 'false');
                if (field === 'start') cue.start_ms = parsed; else cue.end_ms = parsed;
                target.value = formatSrtTimestamp(parsed);
                current.srtDirty = true;
                current.srtRevision = (current.srtRevision || 0) + 1;
                current.lastLiveSubtitleKey = '';
                setSrtStatus(t('editor.da_cap_nhat_moc_thoi', {value: idx + 1}));
                refreshSrtControls();
                syncVideoCueTime(false);
            });
        }
        for (const id of ['editor-output-video', 'editor-output-audio']) $(id).addEventListener('error', () => notify(t('editor.trinh_duyet_khong_phat_duoc'), 'error'));
        $('editor-save-btn').addEventListener('click', save); $('editor-render-btn').addEventListener('click', () => launch('render'));
        $('editor-extract-btn').addEventListener('click', () => launch('extract_audio')); $('editor-tts-generate-btn').addEventListener('click', () => launch('tts'));
        $('editor-asr-btn')?.addEventListener('click', () => launch('asr'));
        for (const type of ['input', 'change']) {
            $('editor-tts-voice-id')?.addEventListener(type, event => {
                if (!canEdit() || current.options.tts_provider !== 'elevenlabs') return;
                const value = String(event.target.value || '').trim();
                if (current.options.tts_voice === value) return;
                current.options.tts_voice = value;
                renderVoices(); edited(); refreshControls();
            });
        }
        $('editor-tts-preview-btn').addEventListener('click', previewTts); $('editor-load-voices-btn').addEventListener('click', loadVoices);
        $('editor-cancel-btn').addEventListener('click', cancelTask);
        $('editor-audio-preview')?.addEventListener('click', previewAudio);
        $('editor-draft-btn')?.addEventListener('click', exportDraft);
        $('editor-subtitle-default-style-btn')?.addEventListener('click', applyDefaultSubtitleStyle);
        $('editor-subtitle-apply-all-btn')?.addEventListener('click', applyStyleToAllMainSubtitles);
        for (const [id, key] of [['editor-speed-range', 'speed'], ['editor-tts-speed-range', 'tts_speed'], ['editor-pitch-range', 'pitch_semitones'], ['editor-outline-range', 'outline']]) {
            $(id)?.addEventListener('input', event => setAudioOption(key, Number(event.target.value)));
        }
        $('editor-isolate-vocals')?.addEventListener('change', event => setAudioOption('audio_mode', event.target.checked ? 'instrumental' : 'original'));
        $('editor-options-form').addEventListener('click', event => {
            const chip = event.target.closest?.('[data-pitch-preset]');
            if (chip && !chip.disabled) setAudioOption('pitch_semitones', Number(chip.dataset.pitchPreset));
            const preset = event.target.closest?.('[data-editor-preset]');
            if (preset && !preset.disabled && Object.hasOwn(choices, preset.dataset.editorPreset)) setAudioOption(preset.dataset.editorPreset, preset.dataset.presetValue);
        });
        $('editor-task-retry').addEventListener('click', () => { if (current) { current.pollFailures = 0; paintTask(); startPolling(current); } });
        $('editor-watermark-file').addEventListener('change', uploadWatermark); $('editor-send-publish-btn').addEventListener('click', sendToPublish);
        $('settings-editor-runtime-btn')?.addEventListener('click', () => {
            $('settings-close-btn').click();
            window.VietSubWorkbench?.selectWorkspace('editor', true);
            $('editor-runtime').open = true;
            $('editor-runtime').scrollIntoView({block: 'nearest'});
            $('editor-runtime-python')?.focus({preventScroll: true});
        });
        $('editor-runtime-refresh').addEventListener('click', loadCapabilities);
        $('editor-runtime-save')?.addEventListener('click', saveRuntime);
        for (const prefix of ['edge', 'separator']) $(`editor-runtime-${prefix}-copy`).addEventListener('click', () => copyCommand(prefix));
        // app.js already owns #editor-refresh-project -> Workbench refresh -> projectReceived(..., {refresh: true}).
        if (typeof ResizeObserver !== 'undefined') { observer = new ResizeObserver(() => { endDrag(); syncOverlay(); }); observer.observe($('editor-source-surface')); }
        refreshControls(); loadCapabilities();
        if (pendingSnapshot) { const snapshot = pendingSnapshot; pendingSnapshot = null; projectReceived(snapshot); }
    }
    window.VietSubEditor = {init, projectReceived, switchTab, closeTab, closeFinishedTabs,
        state: () => ({job_id: current?.jobId || '', options: current ? clone(current.options) : null, dirty: Boolean(current?.dirty),
            task: current?.task ? clone(current.task) : null, loading: Boolean(current?.loading), busy: current?.busy || '',
            revision: current?.revision || 0, loadFailed: Boolean(current?.loadFailed), recoveryRequired: Boolean(current?.recoveryRequired),
            cropDraft: current?.cropDraft ? {...current.cropDraft} : null, cropError: current?.cropError || '',
            numericDraft: current ? {...current.numericDraft} : {}, draftPersisted: Boolean(current?.draftPersisted),
            output: current?.output ? clone(current.output) : null, videoOutput: current?.videoOutput ? clone(current.videoOutput) : null,
            srtDirty: Boolean(current?.srtDirty), srtCount: current?.srtCues?.length || 0, srtInvalidCount: current?.srtInvalidCount || 0,
            activeCueIndex: current ? current.activeCueIndex : -1, srtHasBackup: Boolean(current?.srtHasBackup),
            srtStaleAssets: current?.srtStaleAssets ? {...current.srtStaleAssets} : {edited_video: false, tts_audio: false},
            tabs: openTabIds.map(id => {
                const rec = records.get(id);
                return {job_id: id, title: tabLabel(rec), status: tabStatus(rec), active: current?.jobId === id,
                    dirty: Boolean(rec?.dirty || rec?.srtDirty), inspector_tab: rec?.inspectorTab || 'frame'};
            })}),
        helpers: {actionableWarnings, applySubtitleCase, estimatedDuration, defaults, validateOptions, validCrop, containRect, adjustCrop, safeOutputUrl, validTask, draftStorageKey, validatedDraft,
            formatSrtTimestamp, parseSrtTimestamp, findActiveCueIndex, sliceWordsBalanced, srtWindow}};
    window.addEventListener('load', init);
})();
