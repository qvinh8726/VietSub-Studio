// WCAG 2 contrast of the design tokens in static/style.css (AA: 4.5:1 for normal text).
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';

const css = readFileSync(new URL('../../static/style.css', import.meta.url), 'utf8');
const app = readFileSync(new URL('../../app.py', import.meta.url), 'utf8');

function token(name) {
    const match = css.match(new RegExp(`--${name}:[ ]*(#[0-9a-fA-F]{6})[ ]*;`));
    assert.ok(match, `token --${name} must be a #RRGGBB colour`);
    return match[1];
}
function luminance(hex) {
    const [r, g, b] = [1, 3, 5].map(index => parseInt(hex.slice(index, index + 2), 16) / 255)
        .map(value => value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4);
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
function contrast(first, second) {
    const [high, low] = [luminance(first), luminance(second)].sort((a, b) => b - a);
    return (high + 0.05) / (low + 0.05);
}

test('text tokens reach WCAG AA on every surface they are used on', () => {
    for (const text of ['text-1', 'text-2', 'text-3']) {
        for (const surface of ['surface-0', 'surface-1', 'surface-2', 'surface-3', 'surface-input']) {
            const ratio = contrast(token(text), token(surface));
            assert.ok(ratio >= 4.5, `--${text} on --${surface} is ${ratio.toFixed(2)}:1`);
        }
    }
});

test('labels on the accent colour reach WCAG AA in rest, hover and active states', () => {
    for (const fill of ['accent', 'accent-hover', 'accent-active']) {
        const ratio = contrast(token('on-accent'), token(fill));
        assert.ok(ratio >= 4.5, `--on-accent on --${fill} is ${ratio.toFixed(2)}:1`);
    }
    assert.match(css, /\.btn-primary \{[^}]*background: var\(--accent\);[^}]*color: var\(--on-accent\);/);
    // The switch knob is a non-text component: 3:1 against its track is enough.
    assert.ok(contrast(token('switch-knob'), token('accent')) >= 3);
});

test('the native window background equals the page background', () => {
    const match = app.match(/^WINDOW_BACKGROUND_COLOR = "(#[0-9a-fA-F]{6})"$/m);
    assert.ok(match, 'app.py must declare WINDOW_BACKGROUND_COLOR');
    assert.equal(match[1].toLowerCase(), token('surface-0').toLowerCase());
    assert.match(app, /background_color=WINDOW_BACKGROUND_COLOR,/);
});
