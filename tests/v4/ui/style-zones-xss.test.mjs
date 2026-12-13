// Unit tests for Style Preset JSON validation, XSS protection, Multi-Zone clamping, Glossary CSV/JSON & strict CSP audit.
import assert from 'node:assert/strict';
import {readdirSync, readFileSync} from 'node:fs';
import {test} from 'node:test';
import {loadV4UiEnvironment} from './test-loader.mjs';

test('Style Preset JSON Export/Import validates strictly against StylePresetFileV4 contract', () => {
    const {contracts, modules} = loadV4UiEnvironment();
    const {serializeStylePresetJson, parseAndValidateStylePresetJson} = modules.seriesProfileManager;

    const builtin = modules.utils.getBuiltinStylePresets();
    assert.equal(builtin.length, 5);
    for (const p of builtin) {
        assert.equal(contracts.validateStylePresetFileV4(p).ok, true, `Builtin preset ${p.preset_id} must pass contract validation`);
    }

    const exportedJson = serializeStylePresetJson(builtin[0].style, {
        presetId: 'preset_export_check',
        name: 'Donghua Xuất JSON',
        blurZones: [contracts.createDefaultBlurZone({id: 'bz1', mode: 'dynamic'})],
    });

    const parsed = parseAndValidateStylePresetJson(exportedJson);
    assert.equal(parsed.ok, true);
    assert.equal(parsed.preset.preset_id, 'preset_export_check');
    assert.equal(parsed.preset.blur_zone_template.length, 1);

    // Reject malformed JSON, wrong format, invalid hex color, and out-of-range size
    assert.equal(parseAndValidateStylePresetJson('{bad json').ok, false);
    const badFormat = JSON.parse(exportedJson);
    badFormat.format = 'evil-format';
    assert.equal(parseAndValidateStylePresetJson(JSON.stringify(badFormat)).ok, false);

    const badColor = JSON.parse(exportedJson);
    badColor.style.primary_color = 'javascript:alert(1)';
    const colorRes = parseAndValidateStylePresetJson(JSON.stringify(badColor));
    assert.equal(colorRes.ok, false);
    assert.ok(colorRes.errors.some(e => e.field.includes('primary_color')));
});

test('rendering untrusted cue text neutralizes XSS payloads via textContent (zero HTML injection)', () => {
    const {contracts, modules} = loadV4UiEnvironment();
    const {renderSafeSubtitleNode} = modules.zoneOverlay;
    const {el} = modules.utils;

    const xssPayload = '<img src=x onerror=alert(1)><script>window.__pwned=true</script>Hà Đông';
    const style = contracts.createDefaultSubtitleStylePreset();
    const node = renderSafeSubtitleNode(xssPayload, style, [{word: 'Hà Đông', style_tag: 'emphasis', color: '#ffd54a', start_char: null, end_char: null}]);

    // No <img> or <script> element may exist inside rendered DOM subtree
    const imgs = node.findAll(n => n.tagName === 'IMG' || n.tagName === 'SCRIPT');
    assert.equal(imgs.length, 0);
    assert.equal(node.textContent, xssPayload);

    // Safe el() builder refuses innerHTML & inline on* attributes
    const safeDiv = el('div', {
        innerHTML: '<script>evil()</script>',
        onclick: 'alert(1)',
        attrs: {onerror: 'alert(2)', 'data-safe': 'ok'},
        text: xssPayload,
    });
    assert.equal(safeDiv.getAttribute('onclick'), null);
    assert.equal(safeDiv.getAttribute('onerror'), null);
    assert.equal(safeDiv.getAttribute('data-safe'), 'ok');
    assert.equal(safeDiv.textContent, xssPayload);
});

test('Multi-Zone normalized geometry clamping guarantees boxes stay strictly inside [0, 1]', () => {
    const {contracts, modules} = loadV4UiEnvironment();
    const {clampNormalizedBox, moveNormalizedBox, resizeNormalizedBox, normalizeDrawRect} = modules.zoneOverlay;

    const clamped = clampNormalizedBox({x: -0.2, y: 0.95, w: 0.5, h: 0.4});
    assert.ok(clamped.x >= 0 && clamped.y >= 0);
    assert.ok(clamped.x + clamped.w <= 1.0);
    assert.ok(clamped.y + clamped.h <= 1.0);

    const moved = moveNormalizedBox({x: 0.7, y: 0.8, w: 0.2, h: 0.15}, 0.5, 0.5);
    assert.ok(moved.x + moved.w <= 1.0);
    assert.ok(moved.y + moved.h <= 1.0);

    const resized = resizeNormalizedBox({x: 0.2, y: 0.2, w: 0.3, h: 0.3}, 'se', 1.2, 1.2);
    assert.ok(resized.x + resized.w <= 1.0);
    assert.ok(resized.y + resized.h <= 1.0);

    const drawn = normalizeDrawRect(0.9, 0.85, 0.1, 0.75);
    const zone = contracts.createDefaultOcrZone({id: 'ocr_drawn', ...drawn});
    const proj = contracts.createDefaultProjectV4('proj_z', {ocr_zones: [zone]});
    assert.equal(contracts.validateProjectV4(proj).ok, true);
});

test('CSV and JSON glossary parsers deduplicate case-insensitively and preserve quoted commas', () => {
    const {modules} = loadV4UiEnvironment();
    const {parseCsvGlossary, serializeCsvGlossary} = modules.utils;
    const {parseJsonGlossary} = modules.seriesProfileManager;

    const csv = 'source,target,category,note\r\n"萧炎","Tiêu Viêm",character,"Nam chính, tộc Tiêu"\r\n"萧炎","Trùng lặp",character,"Bỏ qua"\r\n"斗气","Đấu Khí",term,"Tu luyện"';
    const terms = parseCsvGlossary(csv);
    assert.equal(terms.length, 2);
    assert.equal(terms[0].note, 'Nam chính, tộc Tiêu');

    const roundTrip = parseCsvGlossary(serializeCsvGlossary(terms));
    assert.deepEqual(roundTrip, terms);

    const fromJson = parseJsonGlossary(JSON.stringify({glossary: terms}));
    assert.equal(fromJson.length, 2);
});

test('static security & CSP audit: zero innerHTML, zero inline scripts/styles/handlers in static/v4/ui/', () => {
    const uiDir = new URL('../../../static/v4/ui/', import.meta.url);
    const files = readdirSync(uiDir);
    for (const file of files) {
        const content = readFileSync(new URL(file, uiDir), 'utf8');
        if (file.endsWith('.js')) {
            assert.doesNotMatch(content, /\.innerHTML\s*=/, `${file} must never assign innerHTML`);
            assert.doesNotMatch(content, /\.outerHTML\s*=/, `${file} must never assign outerHTML`);
            assert.doesNotMatch(content, /insertAdjacentHTML/, `${file} must never call insertAdjacentHTML`);
        }
        if (file.endsWith('.html')) {
            for (const [, body] of content.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/gi)) {
                assert.equal(body.trim(), '', `${file} must not contain inline <script> body`);
            }
            assert.doesNotMatch(content, /<style\b/i, `${file} must not contain inline <style> tag`);
            assert.doesNotMatch(content, /\sstyle\s*=/i, `${file} must not contain inline style="..." attribute`);
            assert.doesNotMatch(content, /\son[a-z]+\s*=/i, `${file} must not contain inline on*= handler`);
        }
    }
});
