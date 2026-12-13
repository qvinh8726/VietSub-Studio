// Unit tests for static/v4/contracts.js (v4.0 Frozen Frontend Contracts).
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import vm from 'node:vm';

const source = readFileSync(new URL('../../static/v4/contracts.js', import.meta.url), 'utf8');

function loadContracts() {
    const sandbox = {window: {}, globalThis: {}};
    vm.runInNewContext(source, sandbox, {filename: 'static/v4/contracts.js'});
    assert.ok(sandbox.window.VietSubV4Contracts, 'window.VietSubV4Contracts must be registered');
    return sandbox.window.VietSubV4Contracts;
}

test('v4 frontend factories produce valid ProjectV4, SeriesProfileV4, and StylePresetFileV4', () => {
    const c = loadContracts();
    assert.equal(c.SCHEMA_VERSION, '4.0');
    assert.equal(c.DEFAULT_OUTPUT_NAME_TEMPLATE, '{series}_Tap{ep}_{title}.mp4');
    assert.equal(c.MAX_EPISODE_SUMMARIES, 10);

    const project = c.createDefaultProjectV4('proj_ui_01', {
        ocr_zones: [c.createDefaultOcrZone()],
        blur_zones: [c.createDefaultBlurZone({mode: 'dynamic', feather_px: 12, padding_px: 8, hysteresis_ms: 250, fade_ms: 120, blur_sigma: 12})],
        cues: [c.createDefaultCueV4({ocr_bboxes: [[100, 800, 500, 60]]})],
    });
    assert.deepEqual(JSON.parse(JSON.stringify(c.validateProjectV4(project))), {ok: true, errors: []});

    const series = c.createDefaultSeriesProfileV4('series_ui', 'Phàm Nhân Tu Tiên');
    assert.deepEqual(JSON.parse(JSON.stringify(c.validateSeriesProfileV4(series))), {ok: true, errors: []});

    const preset = c.createDefaultStylePresetFileV4('preset_ui', 'Gold Sub');
    assert.deepEqual(JSON.parse(JSON.stringify(c.validateStylePresetFileV4(preset))), {ok: true, errors: []});
});

test('v4 frontend validators reject invalid versions, boxes, bboxes, colors, and >10 episode summaries', () => {
    const c = loadContracts();

    const badProject = c.createDefaultProjectV4('proj_bad', {
        version: '3.3',
        blur_zones: [c.createDefaultBlurZone({x: 0.8, w: 0.5, solid_color: 'not-hex'})],
        cues: [c.createDefaultCueV4({start_ms: 5000, end_ms: 1000, ocr_bboxes: [[0, 0, 0, 50]]})],
    });
    const projRes = c.validateProjectV4(badProject);
    assert.equal(projRes.ok, false);
    assert.ok(projRes.errors.some(e => e.field === 'version'));
    assert.ok(projRes.errors.some(e => e.field.startsWith('blur_zones[0]')));
    assert.ok(projRes.errors.some(e => e.field.includes('ocr_bboxes')));

    const tooManyEps = Array.from({length: 11}, (_, i) => ({episode_number: i + 1, title: `Tập ${i + 1}`, summary: 'ok', key_events: [], updated_at: ''}));
    const badSeries = c.createDefaultSeriesProfileV4('s1', 'Test', {
        continuity_memory: {characters: [], pronoun_matrix: [], episode_summaries: tooManyEps},
    });
    const seriesRes = c.validateSeriesProfileV4(badSeries);
    assert.equal(seriesRes.ok, false);
    assert.ok(seriesRes.errors.some(e => e.field === 'continuity_memory.episode_summaries'));

    const badPreset = c.createDefaultStylePresetFileV4('p1', 'Bad', {format: 'wrong-format'});
    assert.equal(c.validateStylePresetFileV4(badPreset).ok, false);
});

test('migrateV3ManifestToV4Preview upgrades a v3 manifest into a valid v4 project', () => {
    const c = loadContracts();
    const v3 = {
        schema_version: 1,
        project_id: 'abc12345',
        project_name: 'Demo v3',
        assets: {video: 'C:/Demo/video.mp4'},
        crop_box: {x: 0.05, y: 0.8, width: 0.9, height: 0.15},
        source_resolution: {width: 1920, height: 1080},
        editor_options: {
            mask_mode: 'boxblur', blur_strength: 10, padding_px: 8,
            font: 'Be Vietnam Pro', font_size: 46, text_color: '#ffffff',
            subtitle_position: 'bottom', subtitle_animation: 'word_pop',
            audio_mode: 'instrumental', tts_enabled: true, tts_provider: 'edge_tts', tts_voice: 'vi-VN-NamMinhNeural',
        },
    };
    const migrated = c.migrateV3ManifestToV4Preview(
        v3,
        [{index: 1, start_ms: 0, end_ms: 2000, text: '你好'}],
        [{index: 1, start_ms: 0, end_ms: 2000, text: 'Xin chào'}],
    );
    assert.deepEqual(JSON.parse(JSON.stringify(c.validateProjectV4(migrated))), {ok: true, errors: []});
    assert.equal(migrated.ocr_zones.length, 1);
    assert.equal(migrated.blur_zones.length, 1);
    assert.equal(migrated.cues[0].raw_text, '你好');
    assert.equal(migrated.cues[0].translated_text, 'Xin chào');
    assert.equal(migrated.voice_cast.DEFAULT.voice_id, 'vi-VN-NamMinhNeural');
});
