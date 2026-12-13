// Unit tests for V4ApiClient, SSE incremental parser, network error fallback & Studio mount lifecycle.
import assert from 'node:assert/strict';
import {test} from 'node:test';
import {loadV4UiEnvironment} from './test-loader.mjs';

test('createSseParser handles arbitrarily split TCP chunks, keep-alives, and JSON V4Events', () => {
    const {modules} = loadV4UiEnvironment();
    const {createSseParser} = modules.api;

    const frames = [];
    const parser = createSseParser(frame => frames.push(frame));

    parser.feed(': keep-alive\n\nid: 7\nevent: v4.render.progress\ndata: {"seq":7,"event_type":"v4.render.');
    assert.equal(frames.length, 0);

    parser.feed('progress","project_id":"p1","stage":"render","progress_pct":65}\n\n');
    assert.equal(frames.length, 1);
    assert.equal(frames[0].id, '7');
    assert.equal(frames[0].event, 'v4.render.progress');
    assert.equal(frames[0].data.progress_pct, 65);

    parser.feed('id: 8\nevent: v4.render.completed\ndata: {"seq":8,"event_type":"v4.render.completed","project_id":"p1"}\n');
    parser.end();
    assert.equal(frames.length, 2);
    assert.equal(frames[1].data.seq, 8);
});

test('V4EventStream sends X-VietSub-Token, parses frames, updates lastSeq, and handles network outage gracefully', async () => {
    const {modules} = loadV4UiEnvironment();
    const {V4EventStream} = modules.api;

    const received = [];
    const states = [];
    let capturedHeaders = null;
    let capturedUrl = '';

    const mockFetch = async (url, init) => {
        capturedUrl = url;
        capturedHeaders = init.headers;
        const sseBody = [
            'id: 12',
            'event: v4.qc.completed',
            'data: {"seq":12,"event_type":"v4.qc.completed","project_id":"proj_1","stage":"qc","progress_pct":100}',
            '',
            '',
        ].join('\n');
        return {
            ok: true,
            status: 200,
            text: async () => sseBody,
        };
    };

    const stream = new V4EventStream({
        baseUrl: 'http://127.0.0.1:5040',
        getToken: () => 'secret-v4-token',
        fetchImpl: mockFetch,
        onEvent: evt => received.push(evt),
        onStateChange: st => states.push(st),
    });

    await stream.connect({projectId: 'proj_1', afterSeq: 5, once: true});
    assert.equal(capturedUrl, 'http://127.0.0.1:5040/api/v4/events?project_id=proj_1&after_seq=5&once=1');
    assert.equal(capturedHeaders['X-VietSub-Token'], 'secret-v4-token');
    assert.equal(received.length, 1);
    assert.equal(received[0].seq, 12);
    assert.equal(stream.lastSeq, 12);
    assert.ok(states.includes('connected'));

    // Network failure marks stream offline cleanly without unhandled rejection
    const failStates = [];
    const failingStream = new V4EventStream({
        baseUrl: 'http://127.0.0.1:5040',
        fetchImpl: async () => { throw new Error('ECONNREFUSED'); },
        onStateChange: st => failStates.push(st),
    });
    await failingStream.connect({once: true});
    assert.ok(failStates.includes('offline'));
    failingStream.disconnect();
});

test('V4ApiClient surfaces V4ApiError when offlineFallback=false and falls back cleanly when offlineFallback=true', async () => {
    const {modules} = loadV4UiEnvironment();
    const {V4ApiClient, V4ApiError} = modules.api;

    const strictClient = new V4ApiClient({
        baseUrl: 'http://127.0.0.1:5040',
        offlineFallback: false,
        fetchImpl: async () => { throw new Error('Failed to fetch'); },
    });
    await assert.rejects(
        () => strictClient.listProjects(),
        err => err instanceof V4ApiError && err.networkError === true
    );

    const resilientClient = new V4ApiClient({
        baseUrl: 'http://127.0.0.1:5040',
        offlineFallback: true,
        fetchImpl: async () => { throw new Error('Failed to fetch'); },
    });
    const list = await resilientClient.listProjects();
    assert.equal(resilientClient.mode, 'offline-sandbox');
    assert.ok(list.projects.length >= 2);

    // 404 on preview-tts falls back to instant proxy WAV blob
    const wavClient = new V4ApiClient({
        baseUrl: 'http://127.0.0.1:5040',
        offlineFallback: false,
        fetchImpl: async () => ({ok: false, status: 404, headers: {get: () => 'application/json'}, json: async () => ({error: 'Not found'})}),
    });
    const preview = await wavClient.previewCueTts('proj_demo_ep01', 'cue_0001', {text: 'Xin chào'});
    assert.equal(preview.source, 'proxy-fallback');
    assert.ok(preview.blob);
});

test('V4ApiClient matches exact Mock Server URL paths (including /qc/autofix) and mounts Studio UI cleanly', async () => {
    const {document, ui, modules} = loadV4UiEnvironment();
    const {V4ApiClient} = modules.api;

    const calls = [];
    const recordingFetch = async (url, init) => {
        calls.push({method: init.method, url});
        return {
            ok: true,
            status: 200,
            headers: {get: () => 'application/json'},
            json: async () => ({ok: true, project: {project_id: 'p1'}, fixed_issue_ids: ['q1']}),
        };
    };

    const client = new V4ApiClient({baseUrl: 'http://127.0.0.1:5040', token: 'tok', fetchImpl: recordingFetch, offlineFallback: false});
    await client.autoFixQc('proj_demo_ep01', ['qc_001']);
    await client.applySeriesProfile('series_doupo', 'proj_demo_ep01');
    await client.syncSeriesContinuity('series_doupo', 'proj_demo_ep01');
    await client.exportStylePreset('preset_donghua_gold');

    assert.deepEqual(calls.map(c => `${c.method} ${c.url}`), [
        'POST http://127.0.0.1:5040/api/v4/projects/proj_demo_ep01/qc/autofix',
        'POST http://127.0.0.1:5040/api/v4/series-profiles/series_doupo/apply/proj_demo_ep01',
        'POST http://127.0.0.1:5040/api/v4/series-profiles/series_doupo/continuity/sync',
        'GET http://127.0.0.1:5040/api/v4/style-presets/preset_donghua_gold/export',
    ]);

    // Mount full Studio Shell in offline sandbox mode and verify lifecycle + destroy
    const host = document.createElement('div');
    const controller = ui.mount(host, {forceOffline: true});
    await new Promise(r => setTimeout(r, 25));
    const st = controller.getState();
    assert.equal(st.mode, 'offline-sandbox');
    assert.ok(st.projectCount >= 2);
    assert.ok(st.activeProjectId);
    controller.seekTo(5000);
    assert.equal(controller.getState().playheadMs, 5000);
    controller.destroy();
});
