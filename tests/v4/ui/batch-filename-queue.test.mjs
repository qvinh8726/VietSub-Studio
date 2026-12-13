// Unit tests for Batch Render Queue: Windows-safe filename formatting, drag reorder, SSE stage mapping, tab badges.
import assert from 'node:assert/strict';
import {test} from 'node:test';
import {loadV4UiEnvironment} from './test-loader.mjs';

test('formatOutputFilename formats all 5 tokens and sanitizes forbidden Windows characters', () => {
    const {modules} = loadV4UiEnvironment();
    const {formatOutputFilename} = modules.utils;

    const res = formatOutputFilename('{series}_Tap{ep}_{title}_{date}_{preset}.mp4', {
        series: 'Đấu Phá: Thương/Khung?',
        ep: '05',
        title: 'Hẹn*Ước<Ba>Năm|Chiến"Đấu\\',
        date: '2026-12-10',
        preset: 'donghua_gold',
    });

    assert.equal(res.sanitized, true);
    assert.equal(res.filename.endsWith('.mp4'), true);
    assert.doesNotMatch(res.filename, /[<>:"/\\|?*\x00-\x1f]/);
    assert.match(res.filename, /^Đấu Phá_ Thương_Khung__Tap05_Hẹn_Ước_Ba_Năm_Chiến_Đấu__2026-12-10_donghua_gold\.mp4$/);
});

test('formatOutputFilename guards Windows reserved device names and missing video suffixes', () => {
    const {modules} = loadV4UiEnvironment();
    const {formatOutputFilename} = modules.utils;

    const conRes = formatOutputFilename('{title}.mp4', {title: 'CON'});
    assert.equal(conRes.filename, '_CON.mp4');
    assert.equal(conRes.sanitized, true);

    const nulRes = formatOutputFilename('{title}.mkv', {title: 'nul... '});
    assert.equal(nulRes.filename, '_nul.mkv');

    const comRes = formatOutputFilename('{title}', {title: 'COM1'});
    assert.equal(comRes.filename, '_COM1.mp4');
    assert.ok(comRes.warnings.length >= 2);
});

test('reorderQueueItems moves drag-and-drop items immutably without mutating original array', () => {
    const {modules} = loadV4UiEnvironment();
    const {reorderQueueItems} = modules.batchRenderQueue;

    const orig = ['tab_a', 'tab_b', 'tab_c', 'tab_d'];
    const moved = reorderQueueItems(orig, 3, 1);
    assert.deepEqual([...moved], ['tab_a', 'tab_d', 'tab_b', 'tab_c']);
    assert.deepEqual(orig, ['tab_a', 'tab_b', 'tab_c', 'tab_d']);
    assert.deepEqual([...reorderQueueItems(orig, -1, 2)], orig);
});

test('mapSseEventToStage maps every v4 SSE event cleanly across the 5 render stages', () => {
    const {modules} = loadV4UiEnvironment();
    const {mapSseEventToStage} = modules.batchRenderQueue;

    assert.equal(mapSseEventToStage({event_type: 'v4.audio.progress', stage: 'isolate', progress_pct: 20}).stageLabel, 'Tách vocal');
    assert.equal(mapSseEventToStage({event_type: 'v4.audio.progress', stage: 'tts', progress_pct: 45}).stageLabel, 'TTS & Mix');
    assert.equal(mapSseEventToStage({event_type: 'v4.visual.progress', stage: 'mask', progress_pct: 60}).stageLabel, 'Mask Blur');
    assert.equal(mapSseEventToStage({event_type: 'v4.render.progress', stage: 'render', progress_pct: 82}).stageLabel, 'Render GPU');
    assert.equal(mapSseEventToStage({event_type: 'v4.qc.completed', stage: 'qc', progress_pct: 100}).stageLabel, 'QC');
});

test('resolveTabStatusBadge returns accurate Vietnamese tab pills for all lifecycle states', () => {
    const {modules} = loadV4UiEnvironment();
    const {resolveTabStatusBadge} = modules.batchRenderQueue;

    assert.equal(resolveTabStatusBadge({render_status: 'idle', qc_passed: true, qc_score: 96}).text, 'Chờ');
    assert.equal(resolveTabStatusBadge({render_status: 'idle'}, {status: 'running', progressPct: 64}).text, 'Đang chạy 64%');
    assert.equal(resolveTabStatusBadge({render_status: 'success', qc_passed: true, qc_score: 96.5}).text, 'QC Đạt');
    assert.equal(resolveTabStatusBadge({render_status: 'success', qc_passed: false, qc_score: 72}).text, 'QC Cảnh báo');
});
