// Automated Full-Effect Integrity Audit for Sakuga VFX v2 (31/31 controls + 38 Katakana SFX + 43-frame Toggle).
import assert from 'node:assert/strict';
import {existsSync, readdirSync, readFileSync, statSync} from 'node:fs';
import {test} from 'node:test';
import {execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';

const VENDOR_DIR = new URL('../../../static/v4/vendor/sakuga/', import.meta.url);
const UI_DIR = new URL('../../../static/v4/ui/', import.meta.url);
const ROUTES_PATH = new URL('../../../vietsub/api/routes_system.py', import.meta.url);
const NOTICES_PATH = new URL('../../../THIRD_PARTY_NOTICES.md', import.meta.url);

const EXPECTED_VENDOR_FILES = [
    'core.js',
    // 19 new in v2
    'accordion.js', 'agent-status.js', 'command.js', 'composer.js', 'copy.js',
    'dial.js', 'dialog.js', 'dropzone.js', 'hold-button.js', 'notify-stack.js',
    'otp.js', 'popover.js', 'pull-refresh.js', 'segmented.js', 'select.js',
    'sortable.js', 'star-rating.js', 'stepper.js', 'swipe-deck.js',
    // 11 classic files (12 controls: primary + secondary button + 10 classic)
    'button.js', 'checkbox.js', 'input.js', 'progress.js', 'radio.js',
    'rating.js', 'slider.js', 'tabs.js', 'toast.js', 'toggle.js', 'tooltip.js',
];

const EXPECTED_CUSTOM_ELEMENTS = [
    'sakuga-accordion', 'sakuga-agent-status', 'sakuga-button', 'sakuga-checkbox',
    'sakuga-command', 'sakuga-composer', 'sakuga-copy', 'sakuga-dial',
    'sakuga-dialog', 'sakuga-dropzone', 'sakuga-hold-button', 'sakuga-input',
    'sakuga-notify-stack', 'sakuga-otp', 'sakuga-popover', 'sakuga-progress',
    'sakuga-pull-refresh', 'sakuga-radio', 'sakuga-rating', 'sakuga-segmented',
    'sakuga-select', 'sakuga-slider', 'sakuga-sortable', 'sakuga-star-rating',
    'sakuga-stepper', 'sakuga-swipe-deck', 'sakuga-tabs', 'sakuga-toast',
    'sakuga-toggle', 'sakuga-tooltip',
];

const EXPECTED_38_WORDS = [
    'don', 'gogo', 'kachi', 'pon', 'shu', 'zuza', 'dogon', 'bashi', 'supa', 'bachi',
    'shubaba', 'kira', 'shupa', 'patapata', 'pachin', 'basha', 'hyun', 'kacha',
    'kasha', 'basa', 'shun', 'kyu', 'katakata', 'doon', 'ka', 'zudon', 'gigigi',
    'zubaan', 'shakin', 'kiraan', 'hyururu', 'bon', 'shururu', 'fuwa', 'gachan',
    'byun', 'buon', 'dododo',
];

test('all 31 verbatim Sakuga VFX v2 vendor files exist with intact core & full FX primitives', () => {
    const actual = readdirSync(VENDOR_DIR).filter(f => f.endsWith('.js')).sort();
    assert.deepEqual(actual, [...EXPECTED_VENDOR_FILES].sort());

    const coreSrc = readFileSync(new URL('core.js', VENDOR_DIR), 'utf8');
    const wordsMatch = coreSrc.match(/const WORDS = (\{.*?\});/);
    assert.ok(wordsMatch, 'core.js must retain traced Katakana WORDS dictionary');
    const wordsObj = JSON.parse(wordsMatch[1]);
    assert.equal(Object.keys(wordsObj).length, 38, 'core.js must keep all 38 Katakana SFX words');
    for (const key of EXPECTED_38_WORDS) {
        assert.ok(Array.isArray(wordsObj[key]) && wordsObj[key].length === 3, `missing Katakana SFX word: ${key}`);
    }

    for (const primitive of [
        'window.SakugaFX', 'yutaponCubes', 'smokePlume', 'kutsunaBolt', 'focusLines',
        'windRibbon', 'smearTrail', 'liquidBurst', 'itanoContrail', 'scrollUnfurl',
        'mechaExhaust', 'dialBackfire', 'zSlash', 'starNova', 'groundSlamSmoke',
    ]) {
        assert.ok(coreSrc.includes(primitive), `core.js must retain intact FX primitive: ${primitive}`);
    }

    // Verify 43-frame WebP sprite sheet inside toggle.js (unmodified, >500KB)
    const toggleUrl = new URL('toggle.js', VENDOR_DIR);
    const toggleSrc = readFileSync(toggleUrl, 'utf8');
    assert.ok(statSync(toggleUrl).size > 500_000, 'toggle.js must preserve the full 43-frame painted WebP sprite');
    assert.ok(toggleSrc.includes('data:image/webp;base64,'), 'toggle.js must retain embedded WebP data URI');

    // Verify every single component file preserves its sakuga core block & custom element registration
    const foundTags = [];
    for (const file of EXPECTED_VENDOR_FILES) {
        if (file === 'core.js') continue;
        const src = readFileSync(new URL(file, VENDOR_DIR), 'utf8');
        assert.ok(src.includes('// >>> sakuga core'), `${file} must keep verbatim sakuga core block`);
        const tagMatch = src.match(/define\(['"](sakuga-[a-z-]+)['"]/);
        assert.ok(tagMatch, `${file} must define a <sakuga-*> custom element`);
        foundTags.push(tagMatch[1]);
    }
    assert.deepEqual(foundTags.sort(), [...EXPECTED_CUSTOM_ELEMENTS].sort());
});

test('every vendor Sakuga file and static/v4/ui JS file passes node --check syntax verification', () => {
    for (const file of EXPECTED_VENDOR_FILES) {
        execFileSync(process.execPath, ['--check', fileURLToPath(new URL(file, VENDOR_DIR))]);
    }
    for (const file of readdirSync(UI_DIR)) {
        if (file.endsWith('.js')) {
            execFileSync(process.execPath, ['--check', fileURLToPath(new URL(file, UI_DIR))]);
        }
    }
});

test('routes_system.py allowlists all 31 vendor files + v4.1 integration assets and THIRD_PARTY_NOTICES.md cites MIT', () => {
    const routesSrc = readFileSync(ROUTES_PATH, 'utf8');
    for (const file of EXPECTED_VENDOR_FILES) {
        assert.ok(routesSrc.includes(`"v4/vendor/sakuga/${file}"`), `routes_system.py missing allowlist entry for ${file}`);
    }
    for (const asset of [
        'v4/ui/sakuga-v2-theme.css',
        'v4/ui/sakuga-v2-preload.js',
        'v4/ui/sakuga-v2-csp-patch.js',
        'v4/ui/sakuga-motion-lab.js',
        'v4/ui/sakuga-v2-enhancer.js',
    ]) {
        assert.ok(routesSrc.includes(`"${asset}"`), `routes_system.py missing allowlist entry for ${asset}`);
    }

    assert.ok(existsSync(NOTICES_PATH), 'THIRD_PARTY_NOTICES.md must exist');
    const notices = readFileSync(NOTICES_PATH, 'utf8');
    assert.match(notices, /finktheartist\/sakuga-vfx/);
    assert.match(notices, /MIT License/);
    assert.match(notices, /7528b254aad27dbb60273ad37961457139da6680/);
});
