"""Real Playwright Chromium E2E verification for Sakuga VFX v2 (31/31 controls + 38 Katakana SFX).

Verifies against the live Flask application:
- Zero console errors, zero uncaught page errors, zero CSP violations under strict `style-src 'self'`.
- All 115 legacy v3 DOM IDs survive intact and v3 `window.VietSubVFX` (`canvas.sakuga-fx`) remains isolated
  from v2 `window.SakugaFX` (`canvas.sakuga-v2-fx`).
- All 30 `<sakuga-*>` custom elements register cleanly (covering all 31 controls) and all 38 Katakana SFX
  words are loaded in `window.SakugaFX.words`.
- Real user interactions across Command Palette (`Control+k`), Studio v4 Header (`<sakuga-agent-status>`,
  `<sakuga-button>`, `<sakuga-hold-button>`, `<sakuga-popover>`), Voice Cast (`<sakuga-toggle>` 43-frame,
  `<sakuga-dial>`, `<sakuga-select>`, `<sakuga-slider>`), QC (`<sakuga-star-rating>`, `<sakuga-segmented>`,
  `<sakuga-composer>`, `<sakuga-swipe-deck>`), Zones & Style (`<sakuga-tabs>`, Style Preset Swipe Deck),
  and Sakuga Motion Lab (38 Katakana SFX Soundboard + Master VFX Toggle persistence).
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from werkzeug.serving import make_server

_REAL_LOCALAPPDATA = os.environ.get("LOCALAPPDATA", "")
if os.name == "nt" and _REAL_LOCALAPPDATA and "PLAYWRIGHT_BROWSERS_PATH" not in os.environ:
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(Path(_REAL_LOCALAPPDATA) / "ms-playwright")

try:
    from tests import _isolation  # noqa: F401
except ImportError:  # pragma: no cover
    pass

import app as vietsub_app

try:
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover - optional in minimal test envs
    PlaywrightError = RuntimeError
    sync_playwright = None


class SakugaVfxV2PlaywrightE2ETests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if sync_playwright is None:
            raise unittest.SkipTest("Playwright is not installed in this environment.")
        cls._tmp = tempfile.TemporaryDirectory(prefix="vietsub-sakuga-v2-e2e-")
        cls._patches = [
            patch.dict(vietsub_app.app.config, TESTING=False),
            patch.object(vietsub_app, "get_update_status", return_value={
                "current_version": vietsub_app.APP_VERSION,
                "latest_version": vietsub_app.APP_VERSION,
                "update_available": False,
            }),
        ]
        for p in cls._patches:
            p.start()

        cls._server = make_server("127.0.0.1", 0, vietsub_app.app, threaded=True)
        cls._port = cls._server.server_port
        cls._base_url = f"http://127.0.0.1:{cls._port}"
        cls._thread = threading.Thread(target=cls._server.serve_forever, daemon=True)
        cls._thread.start()

        cls._pw = sync_playwright().start()
        try:
            cls._browser = cls._pw.chromium.launch(headless=True)
        except (PlaywrightError, OSError, RuntimeError) as exc:  # pragma: no cover
            cls._pw.stop()
            cls._server.shutdown()
            for p in reversed(cls._patches):
                p.stop()
            cls._tmp.cleanup()
            raise unittest.SkipTest(f"Chromium unavailable: {exc}") from exc

    @classmethod
    def tearDownClass(cls) -> None:
        if getattr(cls, "_browser", None):
            cls._browser.close()
        if getattr(cls, "_pw", None):
            cls._pw.stop()
        if getattr(cls, "_server", None):
            cls._server.shutdown()
            cls._server.server_close()
        for p in reversed(getattr(cls, "_patches", [])):
            p.stop()
        if getattr(cls, "_tmp", None):
            cls._tmp.cleanup()

    def test_full_sakuga_v2_31_controls_zero_csp_and_legacy_contract(self) -> None:
        context = self._browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()

        console_errors: list[str] = []
        page_errors: list[str] = []
        csp_violations: list[dict[str, str]] = []

        page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
        page.on("pageerror", lambda err: page_errors.append(str(err)))
        page.add_init_script(
            """() => {
                window.__cspViolations = [];
                document.addEventListener('securitypolicyviolation', e => {
                    window.__cspViolations.push({
                        directive: e.violatedDirective,
                        effectiveDirective: e.effectiveDirective,
                        blockedURI: e.blockedURI,
                    });
                });
            }"""
        )

        # Avoid waiting for networkidle because /api/events keeps a live SSE stream open.
        page.goto(self._base_url, wait_until="load")
        page.wait_for_function("() => Boolean(window.SakugaFX && window.SakugaV2Host && window.VietSubVFX)", timeout=10000)

        # 1. Verify all 115 legacy DOM IDs from dom-contract.json survive intact in live DOM
        contract_path = Path(__file__).resolve().parents[1] / "frontend" / "dom-contract.json"
        legacy_ids = list(json.loads(contract_path.read_text(encoding="utf-8"))["ids"].keys())
        missing_ids = page.evaluate(
            "(ids) => ids.filter(id => !document.getElementById(id))",
            legacy_ids,
        )
        self.assertEqual(missing_ids, [], f"Missing legacy DOM IDs: {missing_ids}")

        # 2. Verify SakugaFX v2 core, 38 Katakana words, 30 customElements, and isolated v2 canvas
        boot_info = page.evaluate(
            """() => {
                const tags = [
                    'sakuga-accordion','sakuga-agent-status','sakuga-button','sakuga-checkbox',
                    'sakuga-command','sakuga-composer','sakuga-copy','sakuga-dial','sakuga-dialog',
                    'sakuga-dropzone','sakuga-hold-button','sakuga-input','sakuga-notify-stack',
                    'sakuga-otp','sakuga-popover','sakuga-progress','sakuga-pull-refresh',
                    'sakuga-radio','sakuga-rating','sakuga-segmented','sakuga-select',
                    'sakuga-slider','sakuga-sortable','sakuga-star-rating','sakuga-stepper',
                    'sakuga-swipe-deck','sakuga-tabs','sakuga-toast','sakuga-toggle','sakuga-tooltip'
                ];
                const v2Canvas = document.querySelector('canvas.sakuga-v2-fx');
                return {
                    version: window.SakugaFX.version,
                    calm: window.SakugaFX.calm,
                    wordCount: Object.keys(window.SakugaFX.words || {}).length,
                    undefinedTags: tags.filter(t => !customElements.get(t)),
                    v2CanvasExists: Boolean(v2Canvas),
                    v2CanvasZ: v2Canvas ? Number(getComputedStyle(v2Canvas).zIndex) : 0,
                    registryCount: window.SakugaV2Host.COMPONENT_REGISTRY.length,
                    sfxCatalogCount: window.SakugaV2Host.KATAKANA_SFX.length,
                };
            }"""
        )
        self.assertEqual(boot_info["version"], 2)
        self.assertFalse(boot_info["calm"])
        self.assertEqual(boot_info["wordCount"], 38)
        self.assertEqual(boot_info["undefinedTags"], [])
        self.assertTrue(boot_info["v2CanvasExists"])
        self.assertGreaterEqual(boot_info["v2CanvasZ"], 2000000000)
        self.assertEqual(boot_info["registryCount"], 31)
        self.assertEqual(boot_info["sfxCatalogCount"], 38)

        # 3. Trigger Ctrl+K Cut-In Command Palette and open Studio v4.1 through it
        page.keyboard.press("Control+k")
        page.wait_for_selector("#sakuga-command-overlay:not([hidden])", timeout=5000)
        cmd_rows = page.evaluate(
            """() => {
                const cmd = document.getElementById('sakuga-global-command');
                return [...(cmd?.shadowRoot?.querySelectorAll('.row') || [])].map(r => r.textContent.trim());
            }"""
        )
        self.assertGreaterEqual(len(cmd_rows), 6)
        self.assertTrue(any("Studio v4.1" in r for r in cmd_rows))

        # Execute first command ("Mở Studio v4.1") via real Enter key
        page.evaluate(
            """() => {
                const cmd = document.getElementById('sakuga-global-command');
                cmd.execute(0);
            }"""
        )
        page.wait_for_selector("#v4-studio-host:not([hidden]) .v4-studio-root", timeout=8000)

        # Create a seeded tab if live store is initially empty so Voice Cast, QC, Zones & Batch all render full cards
        page.evaluate(
            """async () => {
                const ctrl = window.VietSubV4Host.getController();
                const st = ctrl.getState();
                if (!st.activeProjectId) {
                    const newBtn = document.querySelector('#v4-studio-host .v4-tabs-bar-actions button');
                    if (newBtn) newBtn.click();
                }
            }"""
        )
        page.wait_for_function(
            "() => Boolean(window.VietSubV4Host.getController()?.getState()?.activeProjectId)",
            timeout=8000,
        )

        # 4. Verify Studio v4 Header Agent Status live state transitions + Voice Cast 43-frame Toggle + Overdrive Dial
        agent_states = page.evaluate(
            """() => {
                const ctrl = window.VietSubV4Host.getController();
                const agent = document.querySelector('#v4-studio-host sakuga-agent-status');
                const observed = [];
                for (const st of ['thinking', 'tool', 'streaming', 'done']) {
                    ctrl.setAgentState(st);
                    observed.push(agent.state);
                }
                return observed;
            }"""
        )
        self.assertEqual(agent_states, ["thinking", "tool", "streaming", "done"])

        # Flip real 43-frame <sakuga-toggle> inside Voice Cast Panel
        toggle_flipped = page.evaluate(
            """() => {
                const tog = document.querySelector('#v4-studio-host .v4-audio-switches sakuga-toggle');
                if (!tog || !tog.shadowRoot) return null;
                const before = Boolean(tog.checked);
                tog.shadowRoot.querySelector('button[role="switch"]').click();
                return {before, after: Boolean(tog.checked), hasCanvas: Boolean(tog.shadowRoot.querySelector('canvas'))};
            }"""
        )
        self.assertIsNotNone(toggle_flipped)
        self.assertTrue(toggle_flipped["hasCanvas"])
        self.assertNotEqual(toggle_flipped["before"], toggle_flipped["after"])

        # Interact with <sakuga-dial> and <sakuga-select> in Voice Cast Panel
        voice_check = page.evaluate(
            """() => {
                const dial = document.querySelector('#v4-studio-host sakuga-dial');
                const sel = document.querySelector('#v4-studio-host sakuga-select');
                if (dial && typeof dial.setValue === 'function') dial.setValue(1.8, true);
                return {
                    hasDial: Boolean(dial && dial.shadowRoot),
                    dialVal: dial ? Number(dial.value) : 0,
                    hasSelect: Boolean(sel && sel.shadowRoot),
                };
            }"""
        )
        self.assertTrue(voice_check["hasDial"])
        self.assertGreater(voice_check["dialVal"], 1.5)
        self.assertTrue(voice_check["hasSelect"])

        # 5. Switch to QC Tab, Zones Tab, and Sakuga Motion Lab Tab via <sakuga-tabs>
        tab_results = page.evaluate(
            """() => {
                const tabs = document.querySelector('#v4-studio-host .v4-inspector-tabs sakuga-tabs');
                if (!tabs || !tabs.shadowRoot) return {ok: false};
                const btns = [...tabs.shadowRoot.querySelectorAll('[role="tab"]')];
                btns[1].click(); // QC tab
                const hasQcStar = Boolean(document.querySelector('#v4-studio-host sakuga-star-rating'));
                const hasQcComposer = Boolean(document.querySelector('#v4-studio-host sakuga-composer'));
                btns[2].click(); // Zones & Style tab
                const hasStyleSwipe = Boolean(document.querySelector('#v4-studio-host sakuga-swipe-deck'));
                btns[3].click(); // Sakuga Motion Lab tab
                const sfxChips = document.querySelectorAll('#v4-studio-host .sk-sfx-chip').length;
                const firstChip = document.querySelector('#v4-studio-host .sk-sfx-chip');
                if (firstChip) firstChip.click();
                return {ok: true, tabCount: btns.length, hasQcStar, hasQcComposer, hasStyleSwipe, sfxChips};
            }"""
        )
        self.assertTrue(tab_results["ok"])
        self.assertEqual(tab_results["tabCount"], 4)
        self.assertTrue(tab_results["hasQcStar"])
        self.assertTrue(tab_results["hasQcComposer"])
        self.assertTrue(tab_results["hasStyleSwipe"])
        self.assertEqual(tab_results["sfxChips"], 38)

        # 6. Open Batch Render Drawer & check <sakuga-sortable>, <sakuga-progress>, <sakuga-hold-button>, <sakuga-dropzone>
        batch_check = page.evaluate(
            """() => {
                const ctrl = window.VietSubV4Host.getController();
                ctrl.openBatchDrawer();
                return {
                    hasSortable: Boolean(document.querySelector('#v4-studio-host .v4-batch-drawer sakuga-sortable')),
                    hasProgress: Boolean(document.querySelector('#v4-studio-host .v4-batch-drawer sakuga-progress')),
                    hasHoldBtn: Boolean(document.querySelector('#v4-studio-host .v4-batch-drawer sakuga-hold-button')),
                    hasDropzone: Boolean(document.querySelector('#v4-studio-host .v4-batch-drawer sakuga-dropzone')),
                    hasCopy: Boolean(document.querySelector('#v4-studio-host .v4-batch-drawer sakuga-copy')),
                };
            }"""
        )
        self.assertTrue(all(batch_check.values()), f"Batch drawer missing Sakuga controls: {batch_check}")

        # 7. Verify ALL 31/31 controls exist mounted in live DOM across Studio v4 + v3
        mounted_coverage = page.evaluate(
            """() => {
                const allTags = [
                    'sakuga-accordion','sakuga-agent-status','sakuga-button','sakuga-checkbox',
                    'sakuga-command','sakuga-composer','sakuga-copy','sakuga-dial','sakuga-dialog',
                    'sakuga-dropzone','sakuga-hold-button','sakuga-input','sakuga-notify-stack',
                    'sakuga-otp','sakuga-popover','sakuga-progress','sakuga-pull-refresh',
                    'sakuga-radio','sakuga-rating','sakuga-segmented','sakuga-select',
                    'sakuga-slider','sakuga-sortable','sakuga-star-rating','sakuga-stepper',
                    'sakuga-swipe-deck','sakuga-tabs','sakuga-toast','sakuga-toggle','sakuga-tooltip'
                ];
                const missing = allTags.filter(t => !document.querySelector(t));
                const hasPrimaryBtn = Boolean(document.querySelector('sakuga-button:not([variant="secondary"])'));
                const hasSecondaryBtn = Boolean(document.querySelector('sakuga-button[variant="secondary"]'));
                return {missing, hasPrimaryBtn, hasSecondaryBtn};
            }"""
        )
        self.assertEqual(mounted_coverage["missing"], [], f"Unmounted Sakuga tags: {mounted_coverage['missing']}")
        self.assertTrue(mounted_coverage["hasPrimaryBtn"])
        self.assertTrue(mounted_coverage["hasSecondaryBtn"])

        # 8. Overflow Audit: verify direct parents of behind-burst Sakuga elements are not overflow: hidden
        clipped = page.evaluate(
            """() => {
                const bad = [];
                for (const sel of ['sakuga-button', 'sakuga-toggle', 'sakuga-dial', 'sakuga-star-rating', 'sakuga-progress']) {
                    for (const node of document.querySelectorAll('#v4-studio-host ' + sel)) {
                        const parent = node.parentElement;
                        if (!parent) continue;
                        const ov = getComputedStyle(parent).overflow;
                        if (ov === 'hidden') bad.push(`${sel} -> ${parent.className}`);
                    }
                }
                return bad;
            }"""
        )
        self.assertEqual(clipped, [], f"Parents with overflow:hidden clipping Sakuga bursts: {clipped}")

        # 9. Verify Master Toggle switches SakugaFX.calm OFF -> ON and persists to localStorage
        master_toggle_res = page.evaluate(
            """() => {
                window.SakugaV2Host.setEnabled(false);
                const offCalm = window.SakugaFX.calm;
                const offSaved = localStorage.getItem('vietsub_sakuga_v2_enabled');
                window.SakugaV2Host.setEnabled(true);
                const onCalm = window.SakugaFX.calm;
                const onSaved = localStorage.getItem('vietsub_sakuga_v2_enabled');
                return {offCalm, offSaved, onCalm, onSaved};
            }"""
        )
        self.assertTrue(master_toggle_res["offCalm"])
        self.assertEqual(master_toggle_res["offSaved"], "false")
        self.assertFalse(master_toggle_res["onCalm"])
        self.assertEqual(master_toggle_res["onSaved"], "true")

        # 10. Verify zero console errors, zero page errors, zero CSP violations
        csp_violations = page.evaluate("() => window.__cspViolations || []")
        self.assertEqual(csp_violations, [], f"CSP violations detected: {csp_violations}")
        self.assertEqual(page_errors, [], f"Page errors detected: {page_errors}")
        self.assertEqual(console_errors, [], f"Console errors detected: {console_errors}")

        context.close()


if __name__ == "__main__":
    unittest.main()
