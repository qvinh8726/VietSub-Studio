// Unit tests for QC Inspector Panel (jump events, grouping, badge, auto-fix) and Voice Cast Panel.
import assert from 'node:assert/strict';
import {test} from 'node:test';
import {loadV4UiEnvironment} from './test-loader.mjs';

test('classifyQcBadge formats score badge and LUFS accurately', () => {
    const {modules} = loadV4UiEnvironment();
    const {classifyQcBadge} = modules.qcPanel;

    const okBadge = classifyQcBadge({score: 96.4, passed: true, measured_lufs: -14.0, issues: []});
    assert.equal(okBadge.scoreText, '96/100 — Sẵn sàng đăng');
    assert.equal(okBadge.lufsText, '-14.0 LUFS');
    assert.equal(okBadge.tone, 'ok');

    const warnBadge = classifyQcBadge({
        score: 72, passed: true, measured_lufs: -15.2,
        issues: [{id: 'q1', severity: 'warning', code: 'TTS_SPEED_EXCEEDED', auto_fixable: true}],
    });
    assert.equal(warnBadge.scoreText, '72/100 — Cần xử lý');
    assert.equal(warnBadge.tone, 'warn');
    assert.equal(warnBadge.autoFixableCount, 1);
});

test('clicking a QC issue emits exact timestamp_ms and cue_id (with cue.start_ms fallback)', () => {
    const {contracts, document, modules} = loadV4UiEnvironment();
    const {QcPanel, buildQcJumpEvent} = modules.qcPanel;

    const project = contracts.createDefaultProjectV4('proj_qc', {
        cues: [
            contracts.createDefaultCueV4({id: 'cue_0001', index: 1, start_ms: 1200, end_ms: 4200, translated_text: 'Câu 1'}),
            contracts.createDefaultCueV4({id: 'cue_0002', index: 2, start_ms: 8450, end_ms: 11200, translated_text: 'Câu 2'}),
        ],
        qc_report: contracts.createDefaultQcReport({
            score: 74,
            passed: false,
            measured_lufs: -14.1,
            issues: [
                {id: 'qc_e1', severity: 'error', code: 'TTS_SPEED_CRITICAL', cue_id: 'cue_0002', timestamp_ms: 8450, message: 'Quá nhanh', auto_fixable: true},
                {id: 'qc_w1', severity: 'warning', code: 'MISSING_LINE_BREAKS', cue_id: 'cue_0001', timestamp_ms: null, message: 'Chưa ngắt dòng', auto_fixable: true},
            ],
        }),
    });

    // Pure fallback test when timestamp_ms is null
    const fallbackJump = buildQcJumpEvent(project.qc_report.issues[1], project.cues);
    assert.equal(fallbackJump.cueId, 'cue_0001');
    assert.equal(fallbackJump.timestampMs, 1200);

    // Interactive DOM click -> emits both onJump callback and EventBus `qc:jump`
    const received = [];
    const bus = modules.utils.createEventBus();
    bus.on('qc:jump', payload => received.push({source: 'bus', payload}));

    const host = document.createElement('div');
    const panel = new QcPanel(host, {
        bus,
        onJump: payload => received.push({source: 'cb', payload}),
    });
    panel.setProject(project);

    const issueButtons = host.findAll(n => n.className.includes('v4-qc-issue-item'));
    assert.equal(issueButtons.length, 2);
    issueButtons[0].click();

    assert.equal(received.length, 2);
    assert.equal(received[0].payload.cueId, 'cue_0002');
    assert.equal(received[0].payload.timestampMs, 8450);
    assert.equal(received[1].payload.cueId, 'cue_0002');
    assert.equal(received[1].payload.timestampMs, 8450);
});

test('VoiceCastPanel builds speaker rows, infers acoustic tags, and auto-assigns missing voices', () => {
    const {contracts, modules} = loadV4UiEnvironment();
    const {buildSpeakerRows, autoAssignVoicesForRows} = modules.voiceCastPanel;

    const project = contracts.createDefaultProjectV4('proj_voice', {
        cues: [
            contracts.createDefaultCueV4({id: 'c1', index: 1, start_ms: 0, end_ms: 2000, speaker_id: 'SPK_01', character_name: 'Tiêu Viêm', translated_text: 'Đi thôi!'}),
            contracts.createDefaultCueV4({id: 'c2', index: 2, start_ms: 2500, end_ms: 5000, speaker_id: 'SPK_02', character_name: 'Dược Lão', translated_text: 'Đừng vội.'}),
            contracts.createDefaultCueV4({id: 'c3', index: 3, start_ms: 5200, end_ms: 7500, speaker_id: 'SPK_03', character_name: 'Huân Nhi', translated_text: 'Cẩn thận nhé!'}),
        ],
        voice_cast: {
            SPK_02: {voice_id: 'duoc_lao_clone', provider: 'local_clone', pitch: -2.5, rate: 0.95, volume_db: 0, clone_ref_audio_path: 'ref.wav'},
        },
    });

    const rows = buildSpeakerRows(project);
    assert.equal(rows.length, 3);
    assert.equal(rows.find(r => r.speakerId === 'SPK_02').acousticTag, 'Nam trầm');
    assert.equal(rows.find(r => r.speakerId === 'SPK_03').acousticTag, 'Nữ');

    const cast = autoAssignVoicesForRows(rows, project.voice_cast);
    assert.equal(cast.SPK_02.voice_id, 'duoc_lao_clone'); // preserves existing cast
    assert.ok(cast.SPK_01.voice_id);
    assert.equal(cast.SPK_03.voice_id, 'vi-VN-HoaiMyNeural');
});
