"""Contract tests: the app's network and browser code replayed against recorded answers.

The fixtures in tests/fixtures/contracts were recorded from the real services and browsers
by tools/record_contracts.py. Each test checks two things: the request the app sends today
is the request that was recorded, and the app understands the recorded answer.
"""
import io
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

try:
    from . import _isolation  # python -m unittest tests.test_contracts
except ImportError:
    import _isolation  # noqa: F401  (python -m unittest discover -s tests)

import app
from vietsub.desktop import updater
from vietsub.sources import browser as browser_source

FIXTURES = Path(__file__).parent / "fixtures" / "contracts"


def fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class ReplayServer:
    """A loopback HTTP server that answers every POST with one recorded response and keeps the request."""

    def __init__(self, response):
        replay = self
        self.received = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                replay.received.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()},
                                        "body": json.loads(body.decode("utf-8"))})
                payload = json.dumps(response["body"], ensure_ascii=False).encode("utf-8")
                self.send_response(response["status"])
                for name, value in response["headers"].items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def origin(self):
        return f"http://127.0.0.1:{self.server.server_port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class TranslationApiContracts(unittest.TestCase):
    def replay(self, name):
        recorded = fixture(name)
        server = ReplayServer(recorded["response"])
        self.addCleanup(server.close)
        path = urlsplit(recorded["request"]["url"]).path
        preset = app.TRANSLATION_PROVIDER_PRESETS[recorded["provider"]]
        config = {"provider": recorded["provider"], "label": preset["label"], "model": preset["model"],
                  "base_url": server.origin + path.removesuffix("/chat/completions"), "api_key": "sk-test-key"}
        body = recorded["request"]["body"]
        try:
            outcome = app.call_openai_compatible_api(config, body["messages"], max_tokens=body["max_tokens"],
                                                     stream=body["stream"])
        except app.TranslationApiError as error:
            outcome = error
        self.assertEqual(len(server.received), 1, "one request, no silent retry")
        return recorded, server.received[0], outcome

    def assert_request_matches(self, recorded, sent):
        request = recorded["request"]
        self.assertEqual(sent["path"], urlsplit(request["url"]).path)
        self.assertEqual(sent["body"], request["body"], "the JSON body the provider was recorded with")
        for name, value in request["headers"].items():
            expected = {"authorization": "Bearer sk-test-key",
                        "user-agent": f"VietSub-Studio/{app.APP_VERSION}"}.get(name.lower(), value)
            self.assertEqual(sent["headers"].get(name.lower()), expected, name)

    def test_the_recorded_providers_are_the_ones_the_app_offers(self):
        recorded = {path.name.split("-")[2] for path in FIXTURES.glob("http-translation-*.json")}
        offered = {name for name, preset in app.TRANSLATION_PROVIDER_PRESETS.items() if preset["base_url"]}
        self.assertEqual(recorded, offered)
        for name in recorded:
            self.assertEqual(urlsplit(fixture(f"http-translation-{name}-invalid-key.json")["request"]["url"]).geturl(),
                             app.chat_completions_url(app.TRANSLATION_PROVIDER_PRESETS[name]["base_url"]))

    def test_a_rejected_key_is_reported_with_the_providers_own_words_and_never_retried(self):
        for name, words in (("deepseek", "Authentication Fails"), ("openrouter", "Invalid API key")):
            with self.subTest(provider=name):
                recorded, sent, outcome = self.replay(f"http-translation-{name}-invalid-key.json")
                self.assert_request_matches(recorded, sent)
                self.assertIsInstance(outcome, app.TranslationApiError)
                self.assertEqual({"status": outcome.status, "retryable": outcome.retryable},
                                 recorded["app_outcome"]["error"])
                self.assertIn(f"HTTP 401: {words}", str(outcome))
                self.assertFalse(outcome.stream_unsupported)

    def test_only_deepseek_gets_its_extra_fields_and_only_openrouter_its_attribution_headers(self):
        deepseek = fixture("http-translation-deepseek-invalid-key.json")["request"]
        openrouter = fixture("http-translation-openrouter-invalid-key.json")["request"]
        self.assertEqual(deepseek["body"]["thinking"], {"type": "disabled"})
        self.assertNotIn("thinking", openrouter["body"])
        self.assertEqual(openrouter["headers"]["X-title"], "VietSub Studio")
        self.assertNotIn("X-title", deepseek["headers"])
        for request in (deepseek, openrouter):
            self.assertEqual(request["headers"]["Authorization"], "Bearer <redacted>", "no key in a fixture")


class ReleaseApiContract(unittest.TestCase):
    def setUp(self):
        self.recorded = fixture("http-github-latest-release.json")
        self.requests = []

    def urlopen(self, request, timeout):
        self.requests.append(request)
        return io.BytesIO(json.dumps(self.recorded["response"]["body"]).encode("utf-8"))

    def test_the_update_check_sends_the_recorded_request_and_reads_the_recorded_release(self):
        payload = updater.fetch_latest_release_payload(current_version=app.APP_VERSION, urlopen=self.urlopen)
        request, = self.requests
        expected = self.recorded["request"]
        self.assertEqual((request.get_method(), request.full_url), (expected["method"], expected["url"]))
        sent = dict(request.header_items())
        self.assertEqual({**expected["headers"], "User-agent": f"VietSub-Studio/{app.APP_VERSION}"}, sent)
        version = payload["tag_name"].lstrip("v")
        updater.parse_release_version(version)
        self.assertEqual(updater.validate_release_url(payload["html_url"]), payload["html_url"])
        archive, checksum, signature = updater.select_update_assets(payload, version)
        self.assertEqual([asset["name"] for asset in (archive, checksum, signature)],
                         list(updater.signed_release_asset_names(version)))

    def test_the_status_built_from_the_recorded_release(self):
        status = updater.get_update_status(
            cache={}, cache_lock=threading.Lock(), current_version="0.0.1", supports_update=lambda: True,
            fetch_payload=lambda: updater.fetch_latest_release_payload(current_version="0.0.1", urlopen=self.urlopen))
        release = self.recorded["response"]["body"]
        self.assertEqual((status["latest_version"], status["update_available"], status["release_url"]),
                         (release["tag_name"].lstrip("v"), True, release["html_url"]))
        self.assertTrue(status["automatic_update_supported"], "the published release has the signed assets")


class ReplaySession:
    """A CDP session that only accepts the recorded commands, in the recorded order."""

    def __init__(self, test, commands):
        self.test, self.commands, self.detached = test, list(commands), False

    def send(self, method, params=None):
        self.test.assertTrue(self.commands, f"an unrecorded command: {method}")
        expected = self.commands.pop(0)
        self.test.assertEqual((method, params), (expected["method"], expected["params"]))
        return expected["result"]

    def detach(self):
        self.detached = True


class ReplayContext:
    def __init__(self, session):
        self.session = session

    def new_cdp_session(self, page):
        return self.session


class Page:
    def __init__(self):
        self.fronted = 0

    def bring_to_front(self):
        self.fronted += 1


class BrowserCdpContracts(unittest.TestCase):
    BROWSERS = ("chrome", "edge", "chromium")

    def test_the_debug_endpoint_of_each_real_browser_is_recognised_as_its_kind_only(self):
        accepted_as = {"chrome": {"chrome", "custom"}, "edge": {"edge", "custom"}, "chromium": {"chrome", "custom"}}
        for name in self.BROWSERS:
            recorded = fixture(f"cdp-{name}.json")["version_endpoint"]
            payload = {**recorded, "webSocketDebuggerUrl": recorded["webSocketDebuggerUrl"].format(port=43117)}
            for kind in ("chrome", "edge", "custom"):
                with self.subTest(browser=name, kind=kind):
                    self.assertEqual(browser_source.is_valid_debug_payload(payload, kind, 43117),
                                     kind in accepted_as[name], recorded["Browser"])
            self.assertTrue(browser_source.is_valid_debug_payload(payload, None, 43117))
            self.assertFalse(browser_source.is_valid_debug_payload(payload, None, 43118), "another port")
            elsewhere = {**payload, "webSocketDebuggerUrl": payload["webSocketDebuggerUrl"].replace("127.0.0.1", "10.0.0.5")}
            self.assertFalse(browser_source.is_valid_debug_payload(elsewhere, None, 43117), "not this machine")

    def test_showing_and_hiding_the_window_sends_exactly_the_recorded_commands(self):
        for name in self.BROWSERS:
            for action, visible in (("show", True), ("hide", False)):
                with self.subTest(browser=name, action=action):
                    recorded = fixture(f"cdp-{name}.json")["window_visibility"][action]
                    session, page = ReplaySession(self, recorded["commands"]), Page()
                    with patch.object(app, "browser_operation_state", app.local()):
                        returned = app.set_browser_window_visibility(ReplayContext(session), page, visible)
                    self.assertEqual(returned, recorded["returned"])
                    self.assertEqual(session.commands, [], "every recorded command was sent")
                    self.assertTrue(session.detached)
                    self.assertEqual(page.fronted, 1 if visible else 0)

    def test_the_recordings_hold_the_window_commands_the_app_relies_on(self):
        for name in self.BROWSERS:
            visibility = fixture(f"cdp-{name}.json")["window_visibility"]
            show = [(command["method"], command["params"]) for command in visibility["show"]["commands"]]
            window = visibility["show"]["commands"][0]["result"]["windowId"]
            self.assertEqual(show, [
                ("Browser.getWindowForTarget", None),
                ("Browser.setWindowBounds", {"windowId": window, "bounds": {"windowState": "normal"}}),
                ("Browser.setWindowBounds", {"windowId": window,
                                             "bounds": {"left": 80, "top": 60, "width": 1280, "height": 900}}),
            ], name)
            self.assertEqual(visibility["hide"]["commands"][-1]["params"]["bounds"], {"windowState": "minimized"})
            self.assertNotIn("error", json.dumps(visibility), "no browser refused a command")

    def test_a_browser_that_refuses_a_command_is_reported_as_not_shown(self):
        class Refusing:
            def send(self, method, params=None):
                raise RuntimeError("Protocol error (Browser.getWindowForTarget): Browser window not found")

        with patch.object(app, "browser_operation_state", app.local()):
            self.assertFalse(app.set_browser_window_visibility(ReplayContext(Refusing()), Page(), True))


class FixtureHygiene(unittest.TestCase):
    def test_fixtures_carry_their_date_and_nothing_that_looks_like_a_secret(self):
        names = sorted(path.name for path in FIXTURES.glob("*.json"))
        self.assertEqual(names, ["cdp-chrome.json", "cdp-chromium.json", "cdp-edge.json", "http-github-latest-release.json",
                                 "http-translation-deepseek-invalid-key.json",
                                 "http-translation-openrouter-invalid-key.json"])
        for name in names:
            text = (FIXTURES / name).read_text(encoding="utf-8")
            self.assertRegex(json.loads(text)["recorded_at"], r"^\d{4}-\d{2}-\d{2}$")
            self.assertNotRegex(text, r"sk-[A-Za-z0-9_-]{8,}|Bearer (?!<redacted>)\S|ghp_|/devtools/browser/[1-9a-f]", name)


if __name__ == "__main__":
    unittest.main()
