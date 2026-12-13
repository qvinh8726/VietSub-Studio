// Unit tests for Mini Waveform Timeline: 50ms snapping, live speed_ratio, multi-lane, overlap, blur bar, split/merge.
import assert from 'node:assert/strict';
import {test} from 'node:test';
import {loadV4UiEnvironment} from './test-loader.mjs';

test('snapMs snaps gently to 50ms grid and nearby cue anchors', () => {
    const {modules} = loadV4UiEnvironment();
    const {snapMs} = modules.waveformTimeline;

    assert.equal(snapMs(1224, 50), 1200);
    assert.equal(snapMs(1226, 50), 1250);
    assert.equal(snapMs(-40, 50), 0);

    // Anchor within 35ms threshold overrides 50ms grid
    assert.equal(snapMs(4182, 50, [4200, 8000], 35), 4200);
    // Anchor outside threshold falls back to 50ms grid
    assert.equal(snapMs(4130, 50, [4200], 35), 4150);
});

test('resizeCueEdge snaps to 50ms, enforces minimum duration, and recalculates speed_ratio live', () => {
    const {contracts, modules} = loadV4UiEnvironment();
    const {resizeCueEdge, estimateSpeechDurationMs, classifyCueStatus} = modules.waveformTimeline;

    const cues = [
        contracts.createDefaultCueV4({
            id: 'cue_0001', index: 1, start_ms: 1000, end_ms: 4000,
            translated_text: 'Ba mươi năm Hà Đông, ba mươi năm Hà Tây!',
            speaker_id: 'SPK_01',
            tts: contracts.createDefaultCueTtsState({duration_ms: 3000, speed_ratio: 1.0, lane_index: 0, status: 'ready'}),
        }),
    ];
    const baseSpeechMs = estimateSpeechDurationMs(cues[0]); // 3000ms

    // Shrink right edge from 4000ms -> 2980ms (snaps to 3000ms => window 2000ms => 3000/2000 = 1.50x -> warn)
    const shrunk1 = resizeCueEdge(cues, 'cue_0001', 'right', 2980, {gridMs: 50, maxDurationMs: 20000, baseSpeechMs});
    assert.equal(shrunk1.changed, true);
    assert.equal(shrunk1.cue.end_ms, 3000);
    assert.equal(shrunk1.cue.tts.speed_ratio, 1.5);
    assert.equal(classifyCueStatus(shrunk1.cue).level, 'warn');

    // Shrink further to 2800ms => window 1800ms => 3000/1800 = 1.67x -> danger + showAiShorten
    const shrunk2 = resizeCueEdge(cues, 'cue_0001', 'right', 2810, {gridMs: 50, maxDurationMs: 20000, baseSpeechMs});
    assert.equal(shrunk2.cue.end_ms, 2800);
    assert.equal(shrunk2.cue.tts.speed_ratio, 1.67);
    const danger = classifyCueStatus(shrunk2.cue);
    assert.equal(danger.level, 'danger');
    assert.equal(danger.showAiShorten, true);

    // Drag left edge past end_ms - 200ms clamps cleanly to maintain valid cue window
    const clampedLeft = resizeCueEdge(cues, 'cue_0001', 'left', 3950, {gridMs: 50, maxDurationMs: 20000, baseSpeechMs});
    assert.equal(clampedLeft.cue.start_ms, 3800);
    assert.equal(clampedLeft.cue.end_ms - clampedLeft.cue.start_ms, 200);
});

test('assignCueLanes separates multi-speaker overlaps and flags same-speaker collisions as danger', () => {
    const {contracts, modules} = loadV4UiEnvironment();
    const {assignCueLanes, classifyCueStatus} = modules.waveformTimeline;

    const cues = [
        contracts.createDefaultCueV4({id: 'c1', index: 1, start_ms: 1000, end_ms: 4000, speaker_id: 'SPK_01'}),
        contracts.createDefaultCueV4({id: 'c2', index: 2, start_ms: 3000, end_ms: 5500, speaker_id: 'SPK_02'}),
        contracts.createDefaultCueV4({id: 'c3', index: 3, start_ms: 3500, end_ms: 6000, speaker_id: 'SPK_01'}),
    ];

    const layout = assignCueLanes(cues);
    assert.equal(layout.laneCount, 3);
    assert.notEqual(layout.laneMap.get('c1'), layout.laneMap.get('c2'));
    assert.equal(layout.sameSpeakerOverlapIds.has('c1'), true);
    assert.equal(layout.sameSpeakerOverlapIds.has('c3'), true);
    assert.equal(layout.sameSpeakerOverlapIds.has('c2'), false);

    assert.equal(classifyCueStatus(cues[0], layout.sameSpeakerOverlapIds).level, 'danger');
    assert.equal(classifyCueStatus(cues[1], layout.sameSpeakerOverlapIds).level, 'ok');
});

test('computeBlurActiveIntervals merges adjacent dynamic cues within hysteresis_ms', () => {
    const {contracts, modules} = loadV4UiEnvironment();
    const {computeBlurActiveIntervals} = modules.waveformTimeline;

    const zones = [
        contracts.createDefaultBlurZone({id: 'b1', mode: 'dynamic', hysteresis_ms: 300, fade_ms: 120, enabled: true}),
        contracts.createDefaultBlurZone({id: 'b2', mode: 'static', hysteresis_ms: 0, enabled: true}),
    ];
    const cues = [
        contracts.createDefaultCueV4({id: 'c1', index: 1, start_ms: 1000, end_ms: 2000, ocr_bboxes: [[10, 10, 100, 40]]}),
        contracts.createDefaultCueV4({id: 'c2', index: 2, start_ms: 2250, end_ms: 3500, ocr_bboxes: [[10, 10, 100, 40]]}),
        contracts.createDefaultCueV4({id: 'c3', index: 3, start_ms: 5000, end_ms: 6200, ocr_bboxes: [[10, 10, 100, 40]]}),
    ];

    const intervals = computeBlurActiveIntervals(zones, cues);
    assert.equal(intervals.length, 2);
    assert.equal(intervals[0].start_ms, 1000);
    assert.equal(intervals[0].end_ms, 3500);
    assert.equal(intervals[1].start_ms, 5000);
    assert.equal(intervals[1].end_ms, 6200);
});

test('splitCueAtPlayhead and mergeCueWithNext preserve strict ProjectV4 cue validity', () => {
    const {contracts, modules} = loadV4UiEnvironment();
    const {splitCueAtPlayhead, mergeCueWithNext} = modules.waveformTimeline;

    const initial = [
        contracts.createDefaultCueV4({
            id: 'cue_0001', index: 1, start_ms: 1000, end_ms: 5000,
            raw_text: '三十年河东三十年河西',
            translated_text: 'Ba mươi năm Hà Đông ba mươi năm Hà Tây',
            speaker_id: 'SPK_01',
        }),
    ];

    const splitRes = splitCueAtPlayhead(initial, 'cue_0001', 3000);
    assert.equal(splitRes.split, true);
    assert.equal(splitRes.cues.length, 2);
    assert.equal(splitRes.cues[0].end_ms, 3000);
    assert.equal(splitRes.cues[1].start_ms, 3000);
    assert.equal(splitRes.cues[1].index, 2);

    const projAfterSplit = contracts.createDefaultProjectV4('proj_split_test', {cues: splitRes.cues});
    assert.equal(contracts.validateProjectV4(projAfterSplit).ok, true);

    const mergedRes = mergeCueWithNext(splitRes.cues, 'cue_0001');
    assert.equal(mergedRes.merged, true);
    assert.equal(mergedRes.cues.length, 1);
    assert.equal(mergedRes.cues[0].start_ms, 1000);
    assert.equal(mergedRes.cues[0].end_ms, 5000);
    assert.match(mergedRes.cues[0].translated_text, /Hà Đông.*Hà Tây/);
});
