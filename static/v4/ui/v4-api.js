/* VietSub Studio v4.0 — REST API Client, SSE Event Stream & Offline Sandbox Adapter.
 * Exact 1:1 path alignment with vietsub/v4/mocks/server.py + graceful fallback handling.
 */
(() => {
    'use strict';

    const root = typeof window !== 'undefined' ? window : globalThis;
    const modules = root.VietSubV4UIModules || (root.VietSubV4UIModules = {});
    const TOKEN_HEADER = 'X-VietSub-Token';

    function getUtils() {
        return modules.utils;
    }

    function getContracts() {
        return root.VietSubV4Contracts || globalThis.VietSubV4Contracts;
    }

    class V4ApiError extends Error {
        constructor(message, {status = 0, code = 'API_ERROR', networkError = false, details = null} = {}) {
            super(message);
            this.name = 'V4ApiError';
            this.status = status;
            this.code = code;
            this.networkError = Boolean(networkError);
            this.details = details;
        }
    }

    /**
     * Incremental SSE frame parser — handles arbitrarily split chunks, multi-line data,
     * keep-alive comments, and JSON V4Event decoding.
     */
    function createSseParser(onFrame) {
        let buffer = '';
        let eventType = '';
        let eventId = '';
        let dataLines = [];

        function flush() {
            if (!eventType && !eventId && dataLines.length === 0) return;
            const rawData = dataLines.join('\n');
            let parsed = null;
            if (rawData) {
                try {
                    parsed = JSON.parse(rawData);
                } catch (_) {
                    parsed = {raw: rawData};
                }
            }
            const frame = {
                id: eventId || (parsed && parsed.seq !== undefined ? String(parsed.seq) : ''),
                event: eventType || (parsed && parsed.event_type) || 'message',
                data: parsed,
                rawData,
            };
            eventType = '';
            eventId = '';
            dataLines = [];
            if (typeof onFrame === 'function') onFrame(frame);
        }

        return {
            feed(chunkText) {
                if (!chunkText) return;
                buffer += String(chunkText).replace(/\r\n/g, '\n').replace(/\r/g, '\n');
                let idx = buffer.indexOf('\n');
                while (idx !== -1) {
                    const line = buffer.slice(0, idx);
                    buffer = buffer.slice(idx + 1);
                    if (line === '') {
                        flush();
                    } else if (!line.startsWith(':')) {
                        const colon = line.indexOf(':');
                        const field = colon === -1 ? line : line.slice(0, colon);
                        let value = colon === -1 ? '' : line.slice(colon + 1);
                        if (value.startsWith(' ')) value = value.slice(1);
                        if (field === 'event') eventType = value;
                        else if (field === 'id') eventId = value;
                        else if (field === 'data') dataLines.push(value);
                    }
                    idx = buffer.indexOf('\n');
                }
            },
            end() {
                if (buffer) {
                    this.feed('\n');
                }
                flush();
            },
            reset() {
                buffer = '';
                eventType = '';
                eventId = '';
                dataLines = [];
            },
        };
    }

    /** Heuristic Vietnamese phrase shortener for 1-click AI Shorten fallback. */
    function shortenVietnameseText(text, targetRatio = 0.78) {
        const original = String(text || '').trim();
        if (!original) return original;
        const fillers = [
            /\b(?:thực sự|thật sự|quả thật|rất là|cực kỳ|vô cùng|đang là|bây giờ thì|hiện tại thì)\s+/gi,
            /\b(?:một cách|có thể nói là|như thế này|như vậy đó)\s+/gi,
        ];
        let condensed = original;
        for (const re of fillers) {
            condensed = condensed.replace(re, '');
        }
        condensed = condensed.replace(/\s+/g, ' ').trim();
        if (condensed.length >= original.length * 0.9) {
            const words = condensed.split(' ');
            const keepCount = Math.max(3, Math.floor(words.length * Math.min(0.85, Math.max(0.55, targetRatio))));
            if (keepCount < words.length) {
                const punct = /[.!?…]$/.exec(condensed)?.[0] || '';
                condensed = words.slice(0, keepCount).join(' ').replace(/[,;:\s]+$/, '') + punct;
            }
        }
        return condensed || original;
    }

    /** Rich seeded sandbox data for standalone offline demo mode (100% contract-valid). */
    function createOfflineSandboxStore(onSyntheticEvent) {
        const c = getContracts();
        const u = getUtils();
        const now = () => new Date().toISOString();
        let seq = 1;

        const emitEvent = (eventType, projectId, extra = {}) => {
            const evt = {
                seq: seq++,
                event_type: eventType,
                project_id: projectId || '',
                task_id: extra.task_id || '',
                stage: extra.stage || '',
                progress_pct: extra.progress_pct ?? 0,
                message: extra.message || '',
                payload: extra.payload || {},
                timestamp: now(),
            };
            if (typeof onSyntheticEvent === 'function') onSyntheticEvent(evt);
            return evt;
        };

        const presets = new Map();
        for (const p of u.getBuiltinStylePresets()) {
            presets.set(p.preset_id, u.deepClone(p));
        }

        const defaultStyle = u.deepClone(presets.get('preset_donghua_gold').style);
        const ocrZones = [
            c.createDefaultOcrZone({id: 'ocr_main', label: 'Phụ đề chính', x: 0.08, y: 0.78, w: 0.84, h: 0.16, lang: 'ch', priority: 1}),
            c.createDefaultOcrZone({id: 'ocr_sign', label: 'Bảng chiêu thức', x: 0.15, y: 0.06, w: 0.70, h: 0.12, lang: 'ch', priority: 2}),
        ];
        const blurZones = [
            c.createDefaultBlurZone({
                id: 'blur_main', label: 'Che sub gốc dưới', mode: 'dynamic', mask_type: 'gaussian',
                x: 0.06, y: 0.77, w: 0.88, h: 0.18, feather_px: 14, padding_px: 10,
                hysteresis_ms: 250, fade_ms: 120, blur_sigma: 14.0,
            }),
            c.createDefaultBlurZone({
                id: 'blur_watermark', label: 'Che logo góc trên', mode: 'static', mask_type: 'boxblur',
                x: 0.82, y: 0.03, w: 0.15, h: 0.08, feather_px: 8, padding_px: 4,
                hysteresis_ms: 0, fade_ms: 0, blur_sigma: 10.0,
            }),
        ];
        const voiceCast = {
            SPK_01: {voice_id: 'vi-VN-NamMinhNeural', provider: 'edge_tts', pitch: 0.0, rate: 1.05, volume_db: 0.0, clone_ref_audio_path: ''},
            SPK_02: {voice_id: 'duoc_lao_clone', provider: 'local_clone', pitch: -2.0, rate: 0.95, volume_db: 1.0, clone_ref_audio_path: 'C:/Voices/duoc_lao_ref.wav'},
            SPK_03: {voice_id: 'vi-VN-HoaiMyNeural', provider: 'edge_tts', pitch: 1.5, rate: 1.0, volume_db: 0.0, clone_ref_audio_path: ''},
        };
        const audioConfig = c.createDefaultAudioConfig({
            vocal_isolation_enabled: true, hybrid_gating_enabled: true, gating_crossfade_ms: 80,
            ducking_db: -12.0, target_lufs: -14.0, max_tts_speed: 1.35, audio_mode: 'instrumental',
            bgm_volume: 0.4, tts_enabled: true, diarization_enabled: true,
        });

        const series1 = c.createDefaultSeriesProfileV4('series_doupo', 'Đấu Phá Thương Khung', {
            output_name_template: '{series}_Tap{ep}_{title}.mp4',
            ocr_zones: u.deepClone(ocrZones),
            blur_zones: u.deepClone(blurZones),
            subtitle_style_preset: u.deepClone(defaultStyle),
            glossary: [
                {source: '萧炎', target: 'Tiêu Viêm', note: 'Nam chính', category: 'character'},
                {source: '药老', target: 'Dược Lão', note: 'Sư phụ trong nhẫn', category: 'character'},
                {source: '斗气', target: 'Đấu Khí', note: 'Hệ thống tu luyện', category: 'term'},
            ],
            voice_cast: u.deepClone(voiceCast),
            audio_config: u.deepClone(audioConfig),
            continuity_memory: {
                characters: [
                    {character_id: 'char_tieuvien', name: 'Tiêu Viêm', aliases: ['Viêm nhi', 'Tam thiếu gia'], gender: 'male', speaker_id: 'SPK_01', role_note: 'Nam chính kiên nghị.'},
                    {character_id: 'char_duoclao', name: 'Dược Lão', aliases: ['Dược Trần'], gender: 'male', speaker_id: 'SPK_02', role_note: 'Sư phụ luyện dược sư.'},
                    {character_id: 'char_huanhi', name: 'Huân Nhi', aliases: ['Cổ Huân Nhi'], gender: 'female', speaker_id: 'SPK_03', role_note: 'Thanh mai trúc mã.'},
                ],
                pronoun_matrix: [
                    {speaker: 'Tiêu Viêm', listener: 'Dược Lão', self_pronoun: 'đệ tử', address_pronoun: 'sư phụ', tone_note: 'Tôn kính'},
                    {speaker: 'Dược Lão', listener: 'Tiêu Viêm', self_pronoun: 'ta', address_pronoun: 'ngươi', tone_note: 'Thân mật uy nghiêm'},
                    {speaker: 'Huân Nhi', listener: 'Tiêu Viêm', self_pronoun: 'muội', address_pronoun: 'Tiêu Viêm ca ca', tone_note: 'Dịu dàng'},
                ],
                episode_summaries: [
                    {episode_number: 1, title: 'Hẹn ước ba năm', summary: 'Nạp Lan Yên Nhiên tới Tiêu gia từ hôn; Tiêu Viêm lập hẹn ước ba năm.', key_events: ['Từ hôn tại Tiêu gia', 'Lập hẹn ước ba năm'], updated_at: now()},
                ],
            },
            style_note: 'Văn phong tiên hiệp cổ trang gọn gàng, giàu khí thế.',
            created_at: now(),
            updated_at: now(),
        });

        const series2 = c.createDefaultSeriesProfileV4('series_phamnhan', 'Phàm Nhân Tu Tiên', {
            output_name_template: '{series}_Tap{ep}_{title}.mp4',
            ocr_zones: [c.createDefaultOcrZone({id: 'ocr_pn_main', label: 'Sub chính', x: 0.1, y: 0.80, w: 0.80, h: 0.14, lang: 'ch', priority: 1})],
            blur_zones: [c.createDefaultBlurZone({id: 'blur_pn_main', label: 'Che sub gốc', mode: 'dynamic', x: 0.08, y: 0.79, w: 0.84, h: 0.16})],
            subtitle_style_preset: u.deepClone(presets.get('preset_cinema_clean').style),
            glossary: [{source: '韩立', target: 'Hàn Lập', note: 'Nam chính', category: 'character'}],
            voice_cast: {SPK_01: {voice_id: 'vi-VN-NamMinhNeural', provider: 'edge_tts', pitch: -1.0, rate: 1.0, volume_db: 0.0, clone_ref_audio_path: ''}},
            audio_config: u.deepClone(audioConfig),
            style_note: 'Giọng kể trầm ổn, tiết tấu chắc chắn.',
            created_at: now(),
            updated_at: now(),
        });

        const seriesProfiles = new Map([
            [series1.profile_id, series1],
            [series2.profile_id, series2],
        ]);

        const proj1 = c.createDefaultProjectV4('proj_demo_ep01', {
            project_name: 'Đấu Phá Thương Khung - Tập 1',
            series_profile_id: 'series_doupo',
            episode_number: 1,
            source_video_path: 'C:/Videos/DouPo/ep01_raw.mp4',
            video_meta: c.createDefaultVideoMeta({width: 1920, height: 1080, fps: 30, duration_ms: 45000, audio_sample_rate: 48000}),
            ocr_zones: u.deepClone(ocrZones),
            blur_zones: u.deepClone(blurZones),
            voice_cast: u.deepClone(voiceCast),
            subtitle_style_preset: u.deepClone(defaultStyle),
            audio_config: u.deepClone(audioConfig),
            cues: [
                c.createDefaultCueV4({
                    id: 'cue_0001', index: 1, start_ms: 1200, end_ms: 4400,
                    raw_text: '三十年河东，三十年河西！',
                    translated_text: 'Ba mươi năm Hà Đông, ba mươi năm Hà Tây!',
                    formatted_lines: ['Ba mươi năm Hà Đông,', 'ba mươi năm Hà Tây!'],
                    keywords: [{word: 'Hà Đông', style_tag: 'emphasis', color: '#ffd54a', start_char: 13, end_char: 20}],
                    ocr_bboxes: [[320, 860, 1280, 74]],
                    speaker_id: 'SPK_01', character_name: 'Tiêu Viêm',
                    tts: c.createDefaultCueTtsState({audio_path: 'C:/Videos/DouPo/.v4/tts/cue_0001.wav', duration_ms: 2700, speed_ratio: 1.0, lane_index: 0, status: 'ready'}),
                }),
                c.createDefaultCueV4({
                    id: 'cue_0002', index: 2, start_ms: 4800, end_ms: 7300,
                    raw_text: '莫欺少年穷！',
                    translated_text: 'Đừng bao giờ khinh thường thiếu niên lúc còn nghèo khó!',
                    formatted_lines: ['Đừng bao giờ khinh thường', 'thiếu niên lúc còn nghèo khó!'],
                    keywords: [{word: 'thiếu niên', style_tag: 'warning', color: '#ff5e5e', start_char: 26, end_char: 36}],
                    ocr_bboxes: [[420, 865, 1080, 72]],
                    speaker_id: 'SPK_01', character_name: 'Tiêu Viêm',
                    tts: c.createDefaultCueTtsState({audio_path: 'C:/Videos/DouPo/.v4/tts/cue_0002.wav', duration_ms: 3450, speed_ratio: 1.38, lane_index: 0, status: 'ready'}),
                }),
                c.createDefaultCueV4({
                    id: 'cue_0003', index: 3, start_ms: 6900, end_ms: 10200,
                    raw_text: '萧炎哥哥，小心！',
                    translated_text: 'Tiêu Viêm ca ca, cẩn thận phía trước!',
                    formatted_lines: ['Tiêu Viêm ca ca,', 'cẩn thận phía trước!'],
                    ocr_bboxes: [[500, 860, 920, 70]],
                    speaker_id: 'SPK_03', character_name: 'Huân Nhi',
                    tts: c.createDefaultCueTtsState({audio_path: 'C:/Videos/DouPo/.v4/tts/cue_0003.wav', duration_ms: 2600, speed_ratio: 1.05, lane_index: 1, status: 'ready'}),
                }),
                c.createDefaultCueV4({
                    id: 'cue_0004', index: 4, start_ms: 11000, end_ms: 13200,
                    raw_text: '小家伙，别冲动，现在出手你会暴露焚诀的秘密！',
                    translated_text: 'Tiểu gia hỏa, thật sự đừng nóng nảy, lúc này ra tay ngươi sẽ lập tức để lộ bí mật Phần Quyết!',
                    formatted_lines: ['Tiểu gia hỏa, đừng nóng nảy,', 'ra tay sẽ lộ bí mật Phần Quyết!'],
                    ocr_bboxes: [[280, 860, 1360, 74]],
                    speaker_id: 'SPK_02', character_name: 'Dược Lão',
                    tts: c.createDefaultCueTtsState({audio_path: 'C:/Videos/DouPo/.v4/tts/cue_0004.wav', duration_ms: 3650, speed_ratio: 1.66, lane_index: 0, pitch_shift: -2.0, status: 'ready'}),
                    qc_flags: ['TTS_SPEED_EXCEEDED'],
                }),
                c.createDefaultCueV4({
                    id: 'cue_0005', index: 5, start_ms: 14500, end_ms: 18100,
                    raw_text: '三年之后，我必上云岚宗！',
                    translated_text: 'Ba năm sau, ta nhất định đích thân lên Vân Lam Tông!',
                    formatted_lines: ['Ba năm sau, ta nhất định', 'đích thân lên Vân Lam Tông!'],
                    ocr_bboxes: [[380, 862, 1140, 72]],
                    speaker_id: 'SPK_01', character_name: 'Tiêu Viêm',
                    tts: c.createDefaultCueTtsState({audio_path: 'C:/Videos/DouPo/.v4/tts/cue_0005.wav', duration_ms: 3100, speed_ratio: 1.0, lane_index: 0, status: 'ready'}),
                }),
            ],
            qc_report: c.createDefaultQcReport({
                score: 79.0,
                passed: false,
                measured_lufs: -14.1,
                issues: [
                    {id: 'qc_001', severity: 'error', code: 'TTS_SPEED_CRITICAL', cue_id: 'cue_0004', timestamp_ms: 11000, message: 'Tốc độ TTS câu #4 đạt 1.66x (vượt ngưỡng đỏ 1.50x) — nên dùng AI Rút gọn.', auto_fixable: true},
                    {id: 'qc_002', severity: 'warning', code: 'TTS_SPEED_EXCEEDED', cue_id: 'cue_0002', timestamp_ms: 4800, message: 'Tốc độ TTS câu #2 đạt 1.38x (vượt ngưỡng 1.35x).', auto_fixable: true},
                    {id: 'qc_003', severity: 'info', code: 'OVERLAP_MULTI_SPEAKER', cue_id: 'cue_0003', timestamp_ms: 6900, message: 'Tiêu Viêm và Huân Nhi nói chồng nhau 400ms (đã tự phân 2 lane).', auto_fixable: false},
                ],
                checked_at: now(),
            }),
            created_at: now(),
            updated_at: now(),
        });

        const proj2 = c.createDefaultProjectV4('proj_demo_ep02', {
            project_name: 'Đấu Phá Thương Khung - Tập 2',
            series_profile_id: 'series_doupo',
            episode_number: 2,
            source_video_path: 'C:/Videos/DouPo/ep02_raw.mp4',
            video_meta: c.createDefaultVideoMeta({width: 1920, height: 1080, fps: 30, duration_ms: 32000, audio_sample_rate: 48000}),
            ocr_zones: u.deepClone(ocrZones),
            blur_zones: u.deepClone(blurZones),
            voice_cast: u.deepClone(voiceCast),
            subtitle_style_preset: u.deepClone(defaultStyle),
            audio_config: u.deepClone(audioConfig),
            cues: [
                c.createDefaultCueV4({
                    id: 'cue_0001', index: 1, start_ms: 1500, end_ms: 4900,
                    raw_text: '药老现身！', translated_text: 'Dược Lão cuối cùng cũng đã hiện thân!',
                    formatted_lines: ['Dược Lão cuối cùng cũng đã hiện thân!'],
                    ocr_bboxes: [[480, 860, 960, 72]],
                    speaker_id: 'SPK_01', character_name: 'Tiêu Viêm',
                    tts: c.createDefaultCueTtsState({duration_ms: 2800, speed_ratio: 1.0, lane_index: 0, status: 'ready'}),
                }),
                c.createDefaultCueV4({
                    id: 'cue_0002', index: 2, start_ms: 5500, end_ms: 9200,
                    raw_text: '拜我为师，你可愿意？', translated_text: 'Bái ta làm sư phụ, ngươi có bằng lòng không?',
                    formatted_lines: ['Bái ta làm sư phụ,', 'ngươi có bằng lòng không?'],
                    ocr_bboxes: [[410, 860, 1100, 72]],
                    speaker_id: 'SPK_02', character_name: 'Dược Lão',
                    tts: c.createDefaultCueTtsState({duration_ms: 3000, speed_ratio: 1.0, lane_index: 0, status: 'ready'}),
                }),
            ],
            qc_report: c.createDefaultQcReport({score: 96.5, passed: true, measured_lufs: -14.0, issues: [], checked_at: now()}),
            render_state: c.createDefaultRenderState({status: 'success', progress_pct: 100, output_path: 'C:/Exports/DauPhaThuongKhung_Tap2.mp4'}),
            created_at: now(),
            updated_at: now(),
        });

        const projects = new Map([
            [proj1.project_id, proj1],
            [proj2.project_id, proj2],
        ]);

        const summarize = p => ({
            project_id: p.project_id,
            project_name: p.project_name,
            version: p.version,
            series_profile_id: p.series_profile_id,
            episode_number: p.episode_number,
            cue_count: p.cues.length,
            qc_score: p.qc_report.score,
            qc_passed: p.qc_report.passed,
            render_status: p.render_state.status,
            updated_at: p.updated_at,
        });

        const analyzeProjectQc = project => {
            const issues = [];
            let idx = 1;
            const cjkRe = /[\u3400-\u4dbf\u4e00-\u9fff]/;
            for (const cue of project.cues) {
                if (cjkRe.test(cue.translated_text || '')) {
                    issues.push({
                        id: `qc_${String(idx++).padStart(3, '0')}`, severity: 'error', code: 'UNTRANSLATED_CJK',
                        cue_id: cue.id, timestamp_ms: cue.start_ms,
                        message: `Câu #${cue.index} vẫn còn sót ký tự chữ Hán.`, auto_fixable: false,
                    });
                }
                const ratio = Number(cue.tts?.speed_ratio || 1);
                if (ratio > 1.5) {
                    issues.push({
                        id: `qc_${String(idx++).padStart(3, '0')}`, severity: 'error', code: 'TTS_SPEED_CRITICAL',
                        cue_id: cue.id, timestamp_ms: cue.start_ms,
                        message: `Tốc độ TTS câu #${cue.index} (${ratio.toFixed(2)}x) vượt ngưỡng đỏ 1.50x.`, auto_fixable: true,
                    });
                } else if (ratio > (project.audio_config?.max_tts_speed || 1.35)) {
                    issues.push({
                        id: `qc_${String(idx++).padStart(3, '0')}`, severity: 'warning', code: 'TTS_SPEED_EXCEEDED',
                        cue_id: cue.id, timestamp_ms: cue.start_ms,
                        message: `Tốc độ TTS câu #${cue.index} (${ratio.toFixed(2)}x) vượt ngưỡng ${project.audio_config.max_tts_speed}x.`, auto_fixable: true,
                    });
                }
            }
            const penalty = issues.reduce((sum, i) => sum + (i.severity === 'error' || i.severity === 'critical' ? 15 : i.severity === 'warning' ? 6 : 1), 0);
            const score = Math.max(0, Math.round((100 - penalty) * 10) / 10);
            const passed = !issues.some(i => i.severity === 'error' || i.severity === 'critical');
            return {
                score, passed, measured_lufs: project.audio_config?.target_lufs ?? -14.0,
                issues, checked_at: now(),
            };
        };

        return {
            async request(method, path, body = null) {
                const cleanPath = path.split('?')[0];
                if (method === 'GET' && cleanPath === '/api/v4/health') {
                    return {ok: true, mode: 'offline-sandbox', schema_version: '4.0', projects: projects.size, series_profiles: seriesProfiles.size, style_presets: presets.size};
                }
                if (method === 'GET' && cleanPath === '/api/v4/projects') {
                    const list = [...projects.values()].map(summarize);
                    return {projects: list, total: list.length};
                }
                if (method === 'POST' && cleanPath === '/api/v4/projects') {
                    const raw = body?.project || body || {};
                    const pid = raw.project_id || u.generateId('proj');
                    const created = c.createDefaultProjectV4(pid, {...raw, project_id: pid, created_at: now(), updated_at: now()});
                    projects.set(pid, created);
                    emitEvent('v4.project.updated', pid, {message: 'Đã tạo project mới'});
                    return {project: u.deepClone(created)};
                }
                const projMatch = /^\/api\/v4\/projects\/([^/]+)(?:\/(.*))?$/.exec(cleanPath);
                if (projMatch) {
                    const pid = decodeURIComponent(projMatch[1]);
                    const sub = projMatch[2] || '';
                    const project = projects.get(pid);
                    if (!project) throw new V4ApiError(`Không tìm thấy project ${pid}`, {status: 404, code: 'NOT_FOUND'});

                    if (!sub) {
                        if (method === 'GET') return {project: u.deepClone(project)};
                        if (method === 'DELETE') { projects.delete(pid); return {deleted: true, project_id: pid}; }
                        if (method === 'PUT') {
                            const next = u.deepClone(body?.project || body);
                            next.project_id = pid;
                            next.updated_at = now();
                            projects.set(pid, next);
                            emitEvent('v4.project.updated', pid, {message: 'Đã lưu project'});
                            return {project: u.deepClone(next)};
                        }
                    }
                    if (sub === 'cues' && method === 'PATCH') {
                        project.cues = u.deepClone(body?.cues || []);
                        project.updated_at = now();
                        emitEvent('v4.project.updated', pid, {stage: 'cues', message: 'Đã cập nhật phụ đề'});
                        return {project_id: pid, cues: u.deepClone(project.cues)};
                    }
                    if (sub === 'zones' && method === 'PUT') {
                        if (body?.ocr_zones) project.ocr_zones = u.deepClone(body.ocr_zones);
                        if (body?.blur_zones) project.blur_zones = u.deepClone(body.blur_zones);
                        project.updated_at = now();
                        emitEvent('v4.project.updated', pid, {stage: 'zones', message: 'Đã lưu vùng OCR/Blur'});
                        return {project_id: pid, ocr_zones: u.deepClone(project.ocr_zones), blur_zones: u.deepClone(project.blur_zones)};
                    }
                    if (sub === 'voice-cast' && method === 'PUT') {
                        if (body?.voice_cast) project.voice_cast = u.deepClone(body.voice_cast);
                        if (body?.audio_config) project.audio_config = u.deepClone(body.audio_config);
                        project.updated_at = now();
                        emitEvent('v4.project.updated', pid, {stage: 'audio', message: 'Đã cập nhật phân vai giọng đọc'});
                        return {project_id: pid, voice_cast: u.deepClone(project.voice_cast), audio_config: u.deepClone(project.audio_config)};
                    }
                    if (sub === 'style' && method === 'PUT') {
                        project.subtitle_style_preset = u.deepClone(body?.subtitle_style_preset || body);
                        project.updated_at = now();
                        emitEvent('v4.project.updated', pid, {stage: 'style', message: 'Đã cập nhật Style Preset'});
                        return {project_id: pid, subtitle_style_preset: u.deepClone(project.subtitle_style_preset)};
                    }
                    if (sub === 'visual/mask-preview' && method === 'POST') {
                        const enabled = project.blur_zones.filter(z => z.enabled);
                        const dynamic = enabled.filter(z => z.mode === 'dynamic');
                        const w = project.video_meta.width || 1920;
                        const h = project.video_meta.height || 1080;
                        const fg = enabled.map((z, i) => `crop=${Math.round(z.w * w)}:${Math.round(z.h * h)}:${Math.round(z.x * w)}:${Math.round(z.y * h)},gblur=sigma=${z.blur_sigma}[mask_${i}]`).join(';') || 'null';
                        return {project_id: pid, filtergraph: fg, active_zone_count: enabled.length, dynamic_zone_count: dynamic.length, warnings: []};
                    }
                    if (sub === 'visual/format-subtitles' && method === 'POST') {
                        emitEvent('v4.visual.completed', pid, {stage: 'format', progress_pct: 100, message: 'Đã ngắt dòng ngữ nghĩa'});
                        return {project_id: pid, cues: u.deepClone(project.cues)};
                    }
                    if (sub === 'visual/ocr' && method === 'POST') {
                        emitEvent('v4.visual.progress', pid, {stage: 'ocr', progress_pct: 50, message: 'Đang quét OCR đa vùng...'});
                        emitEvent('v4.visual.completed', pid, {stage: 'ocr', progress_pct: 100, message: 'Hoàn tất OCR'});
                        return {task_id: u.generateId('ocr'), cues: u.deepClone(project.cues)};
                    }
                    if (sub === 'visual/render' && method === 'POST') {
                        const taskId = u.generateId('rnd');
                        const outPath = body?.output_path || `C:/Exports/${pid}.v4.mp4`;
                        emitEvent('v4.audio.progress', pid, {task_id: taskId, stage: 'isolate', progress_pct: 15, message: 'Đang tách vocal gốc...'});
                        emitEvent('v4.audio.progress', pid, {task_id: taskId, stage: 'tts', progress_pct: 40, message: 'Đang tổng hợp TTS & Mix -14 LUFS...'});
                        emitEvent('v4.visual.progress', pid, {task_id: taskId, stage: 'mask', progress_pct: 60, message: 'Đang dựng Dynamic Blur Mask...'});
                        emitEvent('v4.render.progress', pid, {task_id: taskId, stage: 'render', progress_pct: 85, message: 'Đang mã hóa GPU h264_nvenc...'});
                        project.render_state = c.createDefaultRenderState({status: 'success', progress_pct: 100, output_path: outPath, phase: 'done', task_id: taskId, encoder: 'h264_nvenc'});
                        project.qc_report = analyzeProjectQc(project);
                        emitEvent('v4.qc.completed', pid, {task_id: taskId, stage: 'qc', progress_pct: 95, message: `QC: ${project.qc_report.score}/100`});
                        emitEvent('v4.render.completed', pid, {task_id: taskId, stage: 'render', progress_pct: 100, message: 'Xuất video hoàn tất', payload: u.deepClone(project.render_state)});
                        return {task_id: taskId, render_state: u.deepClone(project.render_state)};
                    }
                    if (sub === 'audio/diarize' && method === 'POST') {
                        project.cues.forEach((cue, i) => {
                            if (!cue.speaker_id) cue.speaker_id = `SPK_${String((i % 3) + 1).padStart(2, '0')}`;
                        });
                        emitEvent('v4.audio.completed', pid, {stage: 'diarize', progress_pct: 100, message: 'AI đã tự động phân vai nhân vật'});
                        return {task_id: u.generateId('dia'), cues: u.deepClone(project.cues)};
                    }
                    if (sub === 'audio/isolate-vocals' && method === 'POST') {
                        emitEvent('v4.audio.completed', pid, {stage: 'isolate', progress_pct: 100, message: 'Đã tách vocal & giữ SFX gốc'});
                        return {task_id: u.generateId('iso'), vocals_path: `C:/Exports/${pid}/.v4/vocals.wav`, instrumental_path: `C:/Exports/${pid}/.v4/instrumental.wav`, model_name: project.audio_config.model_name, duration_ms: project.video_meta.duration_ms};
                    }
                    if (sub === 'audio/synthesize-tts' && method === 'POST') {
                        project.cues.forEach(cue => {
                            const win = Math.max(200, cue.end_ms - cue.start_ms);
                            const est = Math.max(350, (cue.translated_text || '').length * 64);
                            cue.tts.duration_ms = est;
                            cue.tts.speed_ratio = Math.round(u.clamp(est / win, 1.0, 2.0) * 100) / 100;
                            cue.tts.status = 'ready';
                        });
                        emitEvent('v4.audio.completed', pid, {stage: 'tts', progress_pct: 100, message: 'Đã tạo giọng TTS tất cả câu thoại'});
                        return {task_id: u.generateId('tts'), cues: u.deepClone(project.cues)};
                    }
                    if (sub === 'audio/mix' && method === 'POST') {
                        project.qc_report.measured_lufs = project.audio_config.target_lufs;
                        emitEvent('v4.audio.completed', pid, {stage: 'mix', progress_pct: 100, message: `Đã mix & chuẩn hóa ${project.audio_config.target_lufs} LUFS`});
                        return {task_id: u.generateId('mix'), output_path: `C:/Exports/${pid}/.v4/mixed.wav`, measured_lufs: project.audio_config.target_lufs, peak_dbfs: -1.0, duration_ms: project.video_meta.duration_ms};
                    }
                    if (sub === 'qc/analyze' && method === 'POST') {
                        project.qc_report = analyzeProjectQc(project);
                        emitEvent('v4.qc.completed', pid, {stage: 'qc', progress_pct: 100, payload: u.deepClone(project.qc_report)});
                        return {project_id: pid, qc_report: u.deepClone(project.qc_report)};
                    }
                    if (sub === 'qc/autofix' && method === 'POST') {
                        const targetIds = Array.isArray(body?.issue_ids) ? new Set(body.issue_ids) : null;
                        const fixed = [];
                        for (const issue of project.qc_report.issues) {
                            if (issue.auto_fixable && (!targetIds || targetIds.has(issue.id))) {
                                const cue = project.cues.find(item => item.id === issue.cue_id);
                                if (cue) {
                                    cue.translated_text = shortenVietnameseText(cue.translated_text, 0.72);
                                    cue.formatted_lines = [cue.translated_text];
                                    const maxSpd = project.audio_config?.max_tts_speed || 1.35;
                                    cue.tts.speed_ratio = Math.min(1.22, maxSpd);
                                    cue.tts.duration_ms = Math.round((cue.end_ms - cue.start_ms) * 0.92);
                                    cue.tts.auto_shortened_count = (cue.tts.auto_shortened_count || 0) + 1;
                                    cue.qc_flags = (cue.qc_flags || []).filter(f => f !== issue.code);
                                    fixed.push(issue.id);
                                }
                            }
                        }
                        project.qc_report = analyzeProjectQc(project);
                        project.updated_at = now();
                        emitEvent('v4.qc.completed', pid, {stage: 'autofix', progress_pct: 100, payload: u.deepClone(project.qc_report)});
                        return {project: u.deepClone(project), fixed_issue_ids: fixed};
                    }
                }

                // Series Profiles
                if (cleanPath === '/api/v4/series-profiles') {
                    if (method === 'GET') {
                        const list = [...seriesProfiles.values()].map(p => u.deepClone(p));
                        return {series_profiles: list, total: list.length};
                    }
                    if (method === 'POST') {
                        const raw = u.deepClone(body?.series_profile || body);
                        raw.updated_at = now();
                        if (!raw.created_at) raw.created_at = raw.updated_at;
                        seriesProfiles.set(raw.profile_id, raw);
                        return {series_profile: u.deepClone(raw)};
                    }
                }
                const applyMatch = /^\/api\/v4\/series-profiles\/([^/]+)\/apply\/([^/]+)$/.exec(cleanPath);
                if (applyMatch && method === 'POST') {
                    const prof = seriesProfiles.get(decodeURIComponent(applyMatch[1]));
                    const proj = projects.get(decodeURIComponent(applyMatch[2]));
                    if (!prof || !proj) throw new V4ApiError('Không tìm thấy hồ sơ hoặc project', {status: 404});
                    proj.series_profile_id = prof.profile_id;
                    proj.ocr_zones = u.deepClone(prof.ocr_zones);
                    proj.blur_zones = u.deepClone(prof.blur_zones);
                    proj.subtitle_style_preset = u.deepClone(prof.subtitle_style_preset);
                    proj.voice_cast = u.deepClone(prof.voice_cast);
                    proj.audio_config = u.deepClone(prof.audio_config);
                    proj.updated_at = now();
                    emitEvent('v4.project.updated', proj.project_id, {stage: 'series_apply', message: `Đã áp dụng hồ sơ ${prof.series_name}`});
                    return {project: u.deepClone(proj)};
                }
                const syncMatch = /^\/api\/v4\/series-profiles\/([^/]+)\/continuity\/sync$/.exec(cleanPath);
                if (syncMatch && method === 'POST') {
                    const prof = seriesProfiles.get(decodeURIComponent(syncMatch[1]));
                    const proj = projects.get(body?.project_id);
                    if (!prof || !proj) throw new V4ApiError('Không tìm thấy hồ sơ hoặc project', {status: 404});
                    const epNum = proj.episode_number ?? (prof.continuity_memory.episode_summaries.length + 1);
                    const snippet = proj.cues.slice(0, 3).map(item => item.translated_text).join(' ').slice(0, 260) || 'Tóm tắt tập tự động.';
                    const filtered = prof.continuity_memory.episode_summaries.filter(e => e.episode_number !== epNum);
                    filtered.push({episode_number: epNum, title: proj.project_name || `Tập ${epNum}`, summary: snippet, key_events: [`Đồng bộ từ ${proj.project_id}`], updated_at: now()});
                    filtered.sort((a, b) => a.episode_number - b.episode_number);
                    prof.continuity_memory.episode_summaries = filtered.slice(-10);
                    prof.updated_at = now();
                    return {series_profile: u.deepClone(prof)};
                }
                const seriesItemMatch = /^\/api\/v4\/series-profiles\/([^/]+)$/.exec(cleanPath);
                if (seriesItemMatch) {
                    const id = decodeURIComponent(seriesItemMatch[1]);
                    if (method === 'GET') {
                        const found = seriesProfiles.get(id);
                        if (!found) throw new V4ApiError('Không tìm thấy hồ sơ Series', {status: 404});
                        return {series_profile: u.deepClone(found)};
                    }
                    if (method === 'PUT') {
                        const next = u.deepClone(body?.series_profile || body);
                        next.profile_id = id;
                        next.updated_at = now();
                        seriesProfiles.set(id, next);
                        return {series_profile: u.deepClone(next)};
                    }
                    if (method === 'DELETE') {
                        seriesProfiles.delete(id);
                        return {deleted: true, profile_id: id};
                    }
                }

                // Style Presets
                if (cleanPath === '/api/v4/style-presets') {
                    if (method === 'GET') {
                        const list = [...presets.values()].map(p => u.deepClone(p));
                        return {style_presets: list, total: list.length};
                    }
                    if (method === 'POST') {
                        const next = u.deepClone(body?.style_preset || body);
                        presets.set(next.preset_id, next);
                        return {style_preset: u.deepClone(next)};
                    }
                }
                if (cleanPath === '/api/v4/style-presets/import' && method === 'POST') {
                    const next = u.deepClone(body?.style_preset || body);
                    presets.set(next.preset_id, next);
                    return {style_preset: u.deepClone(next)};
                }
                const exportMatch = /^\/api\/v4\/style-presets\/([^/]+)\/export$/.exec(cleanPath);
                if (exportMatch && method === 'GET') {
                    const found = presets.get(decodeURIComponent(exportMatch[1]));
                    if (!found) throw new V4ApiError('Không tìm thấy Style Preset', {status: 404});
                    return u.deepClone(found);
                }
                const styleDelMatch = /^\/api\/v4\/style-presets\/([^/]+)$/.exec(cleanPath);
                if (styleDelMatch && method === 'DELETE') {
                    const id = decodeURIComponent(styleDelMatch[1]);
                    presets.delete(id);
                    return {deleted: true, preset_id: id};
                }

                throw new V4ApiError(`Endpoint chưa hỗ trợ trong sandbox: ${method} ${cleanPath}`, {status: 404, code: 'NOT_FOUND'});
            },
        };
    }

    /**
     * Resilient SSE client using Fetch streaming (supports X-VietSub-Token header!)
     * with automatic exponential backoff and `after_seq` resumption.
     */
    class V4EventStream {
        constructor({baseUrl = '', getToken = null, fetchImpl = null, onEvent = null, onStateChange = null, retryBaseMs = 1000, retryMaxMs = 10000} = {}) {
            this.baseUrl = String(baseUrl || '').replace(/\/+$/, '');
            this.getToken = typeof getToken === 'function' ? getToken : () => '';
            this.fetchImpl = fetchImpl || (typeof fetch === 'function' ? fetch.bind(globalThis) : null);
            this.onEvent = onEvent;
            this.onStateChange = onStateChange;
            this.retryBaseMs = retryBaseMs;
            this.retryMaxMs = retryMaxMs;
            this.lastSeq = 0;
            this.projectId = '';
            this.state = 'idle';
            this._controller = null;
            this._retryTimer = null;
            this._retryAttempt = 0;
            this._stopped = true;
        }

        _setState(nextState, detail = '') {
            this.state = nextState;
            if (typeof this.onStateChange === 'function') {
                try { this.onStateChange(nextState, detail); } catch (_) { /* ignore */ }
            }
        }

        connect({projectId = '', afterSeq = null, once = false} = {}) {
            this.disconnect();
            this._stopped = false;
            this.projectId = projectId || '';
            if (typeof afterSeq === 'number' && Number.isInteger(afterSeq) && afterSeq >= 0) {
                this.lastSeq = afterSeq;
            }
            this._retryAttempt = 0;
            return this._open(once);
        }

        disconnect() {
            this._stopped = true;
            if (this._retryTimer) {
                clearTimeout(this._retryTimer);
                this._retryTimer = null;
            }
            if (this._controller) {
                try { this._controller.abort(); } catch (_) { /* ignore */ }
                this._controller = null;
            }
            this._setState('disconnected');
        }

        _buildUrl(once = false) {
            const params = new URLSearchParams();
            if (this.projectId) params.set('project_id', this.projectId);
            params.set('after_seq', String(this.lastSeq));
            if (once) params.set('once', '1');
            return `${this.baseUrl}/api/v4/events?${params.toString()}`;
        }

        async _open(once = false) {
            if (this._stopped || !this.fetchImpl) {
                this._setState('offline', 'Không có fetch streaming API.');
                return;
            }
            this._setState(this._retryAttempt > 0 ? 'reconnecting' : 'connecting');
            const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
            this._controller = controller;

            const headers = {Accept: 'text/event-stream'};
            const token = await Promise.resolve(this.getToken());
            if (token) headers[TOKEN_HEADER] = token;

            const parser = createSseParser(frame => {
                if (frame.data && typeof frame.data.seq === 'number' && frame.data.seq > this.lastSeq) {
                    this.lastSeq = frame.data.seq;
                } else if (frame.id && /^\d+$/.test(frame.id)) {
                    this.lastSeq = Math.max(this.lastSeq, Number(frame.id));
                }
                if (typeof this.onEvent === 'function' && frame.data) {
                    this.onEvent(frame.data, frame);
                }
            });

            try {
                const response = await this.fetchImpl(this._buildUrl(once), {
                    method: 'GET',
                    headers,
                    signal: controller ? controller.signal : undefined,
                });
                if (!response.ok) {
                    throw new V4ApiError(`SSE HTTP ${response.status}`, {status: response.status});
                }
                this._retryAttempt = 0;
                this._setState('connected');

                if (response.body && typeof response.body.getReader === 'function') {
                    const reader = response.body.getReader();
                    const decoder = typeof TextDecoder !== 'undefined' ? new TextDecoder('utf-8') : null;
                    while (!this._stopped) {
                        const {done, value} = await reader.read();
                        if (done) break;
                        const text = typeof value === 'string'
                            ? value
                            : decoder ? decoder.decode(value, {stream: true}) : String(value);
                        parser.feed(text);
                    }
                    parser.end();
                } else if (typeof response.text === 'function') {
                    const fullText = await response.text();
                    parser.feed(fullText);
                    parser.end();
                }

                if (!once && !this._stopped) {
                    this._scheduleReconnect();
                }
            } catch (error) {
                if (this._stopped || error?.name === 'AbortError') return;
                this._setState('offline', error?.message || 'Mất kết nối SSE');
                if (!once) this._scheduleReconnect();
            }
        }

        _scheduleReconnect() {
            if (this._stopped) return;
            const delay = Math.min(this.retryMaxMs, this.retryBaseMs * Math.pow(2, this._retryAttempt));
            this._retryAttempt = Math.min(this._retryAttempt + 1, 6);
            this._setState('reconnecting', `Thử kết nối lại sau ${Math.round(delay / 1000)}s`);
            this._retryTimer = setTimeout(() => {
                this._retryTimer = null;
                if (!this._stopped) this._open(false);
            }, delay);
        }
    }

    /** Primary v4 HTTP + SSE API client matching vietsub/v4/mocks/server.py 100%. */
    class V4ApiClient {
        constructor({baseUrl = '', token = '', fetchImpl = null, offlineFallback = true, forceOffline = false, onEvent = null, onConnectionChange = null} = {}) {
            this.baseUrl = String(baseUrl || '').replace(/\/+$/, '');
            this._explicitToken = token || '';
            this.fetchImpl = fetchImpl || (typeof fetch === 'function' ? fetch.bind(globalThis) : null);
            this.offlineFallback = Boolean(offlineFallback);
            this.forceOffline = Boolean(forceOffline);
            this.mode = forceOffline ? 'offline-sandbox' : 'live';
            this._onEvent = onEvent;
            this._onConnectionChange = onConnectionChange;
            this._offlineStore = null;
            this._stream = null;
        }

        setBaseUrl(url) {
            this.baseUrl = String(url || '').replace(/\/+$/, '');
        }

        setToken(token) {
            this._explicitToken = String(token || '');
        }

        setForceOffline(flag) {
            this.forceOffline = Boolean(flag);
            this.mode = this.forceOffline ? 'offline-sandbox' : 'live';
        }

        async resolveToken() {
            if (this._explicitToken) return this._explicitToken;
            if (root.VietSubToken) {
                try {
                    if (root.VietSubToken.ready) await root.VietSubToken.ready;
                    return String(root.VietSubToken.get?.() || '');
                } catch (_) { /* ignore */ }
            }
            return '';
        }

        _getOfflineStore() {
            if (!this._offlineStore) {
                this._offlineStore = createOfflineSandboxStore(evt => {
                    if (typeof this._onEvent === 'function') this._onEvent(evt);
                });
            }
            return this._offlineStore;
        }

        async request(method, path, body = null, {allowOfflineFallback = true} = {}) {
            if (this.forceOffline) {
                this.mode = 'offline-sandbox';
                return this._getOfflineStore().request(method, path, body);
            }
            if (!this.fetchImpl) {
                if (this.offlineFallback && allowOfflineFallback) {
                    this.mode = 'offline-sandbox';
                    return this._getOfflineStore().request(method, path, body);
                }
                throw new V4ApiError('Fetch API không khả dụng.', {networkError: true, code: 'NO_FETCH'});
            }

            const headers = {Accept: 'application/json'};
            const token = await this.resolveToken();
            if (token) headers[TOKEN_HEADER] = token;

            const init = {method, headers};
            if (method !== 'GET' && method !== 'HEAD') {
                headers['Content-Type'] = 'application/json';
                init.body = JSON.stringify(body !== null && body !== undefined ? body : {});
            }

            let response;
            try {
                response = await this.fetchImpl(`${this.baseUrl}${path}`, init);
            } catch (err) {
                if (this.offlineFallback && allowOfflineFallback) {
                    this.mode = 'offline-sandbox';
                    if (typeof this._onConnectionChange === 'function') {
                        this._onConnectionChange('offline-sandbox', 'Đang chạy chế độ Sandbox ngoại tuyến');
                    }
                    return this._getOfflineStore().request(method, path, body);
                }
                throw new V4ApiError(err?.message || 'Không thể kết nối máy chủ VietSub v4.', {
                    status: 0, code: 'NETWORK_ERROR', networkError: true,
                });
            }

            this.mode = 'live';
            let payload = null;
            const contentType = response.headers?.get?.('content-type') || '';
            if (contentType.includes('application/json')) {
                try { payload = await response.json(); } catch (_) { payload = null; }
            } else {
                const text = typeof response.text === 'function' ? await response.text() : '';
                if (text) {
                    try { payload = JSON.parse(text); } catch (_) { payload = {raw: text}; }
                }
            }

            if (!response.ok) {
                const msg = (payload && payload.error) || `Yêu cầu thất bại (HTTP ${response.status})`;
                throw new V4ApiError(msg, {
                    status: response.status,
                    code: response.status === 404 ? 'NOT_FOUND' : response.status === 403 ? 'FORBIDDEN' : 'HTTP_ERROR',
                    details: payload,
                });
            }
            return payload;
        }

        // -- Projects --
        health() { return this.request('GET', '/api/v4/health'); }
        listProjects() { return this.request('GET', '/api/v4/projects'); }
        createProject(payload) { return this.request('POST', '/api/v4/projects', payload); }
        getProject(projectId) { return this.request('GET', `/api/v4/projects/${encodeURIComponent(projectId)}`); }
        saveProject(projectId, project) { return this.request('PUT', `/api/v4/projects/${encodeURIComponent(projectId)}`, {project}); }
        deleteProject(projectId) { return this.request('DELETE', `/api/v4/projects/${encodeURIComponent(projectId)}`); }
        patchCues(projectId, cues) { return this.request('PATCH', `/api/v4/projects/${encodeURIComponent(projectId)}/cues`, {cues}); }
        putZones(projectId, zones) { return this.request('PUT', `/api/v4/projects/${encodeURIComponent(projectId)}/zones`, zones); }
        putVoiceCast(projectId, payload) { return this.request('PUT', `/api/v4/projects/${encodeURIComponent(projectId)}/voice-cast`, payload); }
        putStyle(projectId, subtitleStylePreset) {
            return this.request('PUT', `/api/v4/projects/${encodeURIComponent(projectId)}/style`, {subtitle_style_preset: subtitleStylePreset});
        }

        // -- Visual Pipeline --
        runVisualOcr(projectId, body = {}) { return this.request('POST', `/api/v4/projects/${encodeURIComponent(projectId)}/visual/ocr`, body); }
        previewMask(projectId) { return this.request('POST', `/api/v4/projects/${encodeURIComponent(projectId)}/visual/mask-preview`, {}); }
        formatSubtitles(projectId) { return this.request('POST', `/api/v4/projects/${encodeURIComponent(projectId)}/visual/format-subtitles`, {}); }
        startRender(projectId, outputPath = '') {
            const payload = outputPath ? {output_path: outputPath} : {};
            return this.request('POST', `/api/v4/projects/${encodeURIComponent(projectId)}/visual/render`, payload);
        }

        // -- Audio & Multi-Voice Pipeline --
        runDiarize(projectId) { return this.request('POST', `/api/v4/projects/${encodeURIComponent(projectId)}/audio/diarize`, {}); }
        runIsolateVocals(projectId) { return this.request('POST', `/api/v4/projects/${encodeURIComponent(projectId)}/audio/isolate-vocals`, {}); }
        runSynthesizeTts(projectId) { return this.request('POST', `/api/v4/projects/${encodeURIComponent(projectId)}/audio/synthesize-tts`, {}); }
        runAudioMix(projectId) { return this.request('POST', `/api/v4/projects/${encodeURIComponent(projectId)}/audio/mix`, {}); }

        /**
         * Instant Proxy Audio Preview (< 0.5s):
         * Calls `POST /api/v4/projects/{id}/cues/{cue_id}/preview-tts`.
         * Gracefully falls back to instant local synthetic WAV if backend endpoint returns 404 or offline.
         */
        async previewCueTts(projectId, cueId, options = {}) {
            const u = getUtils();
            const path = `/api/v4/projects/${encodeURIComponent(projectId)}/cues/${encodeURIComponent(cueId)}/preview-tts`;
            if (!this.forceOffline && this.fetchImpl) {
                try {
                    const headers = {'Content-Type': 'application/json'};
                    const token = await this.resolveToken();
                    if (token) headers[TOKEN_HEADER] = token;
                    const res = await this.fetchImpl(`${this.baseUrl}${path}`, {
                        method: 'POST',
                        headers,
                        body: JSON.stringify(options || {}),
                    });
                    if (res.ok) {
                        const ct = res.headers?.get?.('content-type') || '';
                        if (ct.includes('audio/') || ct.includes('octet-stream')) {
                            const blob = await res.blob();
                            return {source: 'server-wav', blob, url: typeof URL !== 'undefined' ? URL.createObjectURL(blob) : ''};
                        }
                        const data = await res.json();
                        if (data && data.audio_url) {
                            return {source: 'server-url', url: data.audio_url, data};
                        }
                    }
                } catch (_) {
                    // Graceful fallback to local instant proxy WAV below
                }
            }
            const blob = u.createProxySpeechWavBlob(options.text || 'Nghe thử giọng Việt', {
                pitch: options.pitch || 0,
                rate: options.rate || 1.0,
                volumeDb: options.volume_db || 0,
                mode: 'tts',
            });
            return {
                source: 'proxy-fallback',
                blob,
                url: typeof URL !== 'undefined' && typeof Blob !== 'undefined' && blob instanceof Blob ? URL.createObjectURL(blob) : '',
            };
        }

        /** Source voice clip preview at character's first cue with graceful fallback. */
        async previewSourceAudio(projectId, cueId, options = {}) {
            const u = getUtils();
            const path = `/api/v4/projects/${encodeURIComponent(projectId)}/cues/${encodeURIComponent(cueId)}/source-audio`;
            if (!this.forceOffline && this.fetchImpl) {
                try {
                    const headers = {};
                    const token = await this.resolveToken();
                    if (token) headers[TOKEN_HEADER] = token;
                    const res = await this.fetchImpl(`${this.baseUrl}${path}`, {method: 'GET', headers});
                    if (res.ok) {
                        const blob = await res.blob();
                        return {source: 'server-wav', blob, url: typeof URL !== 'undefined' ? URL.createObjectURL(blob) : ''};
                    }
                } catch (_) { /* fallback below */ }
            }
            const blob = u.createProxySpeechWavBlob(options.text || 'Giọng gốc nhân vật', {
                pitch: -2,
                rate: 1.0,
                mode: 'source',
            });
            return {
                source: 'proxy-fallback',
                blob,
                url: typeof URL !== 'undefined' && typeof Blob !== 'undefined' && blob instanceof Blob ? URL.createObjectURL(blob) : '',
            };
        }

        /** 1-click AI Shorten for fast red cues (>1.50x) with graceful mock-server fallback. */
        async shortenCueAi(projectId, cue, allCues) {
            const path = `/api/v4/projects/${encodeURIComponent(projectId)}/cues/${encodeURIComponent(cue.id)}/shorten`;
            try {
                return await this.request('POST', path, {cue_id: cue.id, text: cue.translated_text}, {allowOfflineFallback: false});
            } catch (err) {
                if (err?.status !== 404 && !err?.networkError && !this.forceOffline) throw err;
            }
            const u = getUtils();
            const updatedCues = u.deepClone(allCues || []);
            const target = updatedCues.find(item => item.id === cue.id);
            if (!target) return {cues: updatedCues, shortened: false};
            target.translated_text = shortenVietnameseText(target.translated_text, 0.72);
            target.formatted_lines = [target.translated_text];
            const windowMs = Math.max(250, target.end_ms - target.start_ms);
            const estMs = Math.max(350, target.translated_text.length * 58);
            target.tts.duration_ms = Math.min(windowMs, estMs);
            target.tts.speed_ratio = Math.round(u.clamp(estMs / windowMs, 1.0, 1.24) * 100) / 100;
            target.tts.auto_shortened_count = (target.tts.auto_shortened_count || 0) + 1;
            const res = await this.patchCues(projectId, updatedCues);
            return {cues: res.cues || updatedCues, cue: target, shortened: true};
        }

        // -- Auto-QC --
        analyzeQc(projectId) { return this.request('POST', `/api/v4/projects/${encodeURIComponent(projectId)}/qc/analyze`, {}); }
        autoFixQc(projectId, issueIds = null) {
            return this.request('POST', `/api/v4/projects/${encodeURIComponent(projectId)}/qc/autofix`, {issue_ids: issueIds});
        }

        // -- Series Profiles --
        listSeriesProfiles() { return this.request('GET', '/api/v4/series-profiles'); }
        createSeriesProfile(seriesProfile) { return this.request('POST', '/api/v4/series-profiles', {series_profile: seriesProfile}); }
        getSeriesProfile(profileId) { return this.request('GET', `/api/v4/series-profiles/${encodeURIComponent(profileId)}`); }
        updateSeriesProfile(profileId, seriesProfile) {
            return this.request('PUT', `/api/v4/series-profiles/${encodeURIComponent(profileId)}`, {series_profile: seriesProfile});
        }
        deleteSeriesProfile(profileId) { return this.request('DELETE', `/api/v4/series-profiles/${encodeURIComponent(profileId)}`); }
        applySeriesProfile(profileId, projectId) {
            return this.request('POST', `/api/v4/series-profiles/${encodeURIComponent(profileId)}/apply/${encodeURIComponent(projectId)}`, {});
        }
        syncSeriesContinuity(profileId, projectId) {
            return this.request('POST', `/api/v4/series-profiles/${encodeURIComponent(profileId)}/continuity/sync`, {project_id: projectId});
        }

        // -- Style Presets --
        listStylePresets() { return this.request('GET', '/api/v4/style-presets'); }
        createStylePreset(stylePreset) { return this.request('POST', '/api/v4/style-presets', {style_preset: stylePreset}); }
        exportStylePreset(presetId) { return this.request('GET', `/api/v4/style-presets/${encodeURIComponent(presetId)}/export`); }
        importStylePreset(stylePreset) { return this.request('POST', '/api/v4/style-presets/import', {style_preset: stylePreset}); }
        deleteStylePreset(presetId) { return this.request('DELETE', `/api/v4/style-presets/${encodeURIComponent(presetId)}`); }

        // -- SSE Event Bus --
        connectEvents({projectId = '', afterSeq = 0, once = false} = {}) {
            if (this.forceOffline) {
                if (typeof this._onConnectionChange === 'function') {
                    this._onConnectionChange('offline-sandbox', 'SSE Sandbox nội bộ');
                }
                return null;
            }
            if (!this._stream) {
                this._stream = new V4EventStream({
                    baseUrl: this.baseUrl,
                    getToken: () => this.resolveToken(),
                    fetchImpl: this.fetchImpl,
                    onEvent: evt => {
                        if (typeof this._onEvent === 'function') this._onEvent(evt);
                    },
                    onStateChange: (state, detail) => {
                        if (typeof this._onConnectionChange === 'function') this._onConnectionChange(state, detail);
                    },
                });
            } else {
                this._stream.baseUrl = this.baseUrl;
            }
            this._stream.connect({projectId, afterSeq, once});
            return this._stream;
        }

        disconnectEvents() {
            if (this._stream) this._stream.disconnect();
        }
    }

    modules.api = Object.freeze({
        TOKEN_HEADER,
        V4ApiError,
        V4EventStream,
        V4ApiClient,
        createSseParser,
        shortenVietnameseText,
        createOfflineSandboxStore,
    });
})();
