"""Record what the outside world really answers, for the offline contract tests.

    python tools/record_contracts.py http      translation providers (no account needed) and the GitHub release API
    python tools/record_contracts.py cdp       Chrome, Edge and Chromium installed here, each with a throwaway profile

Every exchange is made by the app's own code, so the recorded request is the request the
app sends. Fixtures land in tests/fixtures/contracts/ and are replayed by
tests/test_contracts.py without network or browser.

Nothing secret is written: the translation requests carry a made-up key (the providers'
answer to it, an authentication error, is the contract recorded here), Authorization
headers are replaced, and debugger URLs lose their port and id. To record an answer that
needs an account, set VIETSUB_RECORD_API_KEY for one run; the key is never stored.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUTPUT = ROOT / "tests" / "fixtures" / "contracts"
FAKE_KEY = "sk-recorded-fixture-not-a-real-key"
KEPT_RESPONSE_HEADERS = ("content-type", "retry-after")
MESSAGES = [{"role": "system", "content": "Translate to Vietnamese."}, {"role": "user", "content": "你好"}]


def write(name, value):
    OUTPUT.mkdir(parents=True, exist_ok=True)
    path = OUTPUT / name
    path.write_text(json.dumps(value, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print(f"recorded {path.relative_to(ROOT).as_posix()}")


def scrub(text, secret):
    """Remove the key (also when a provider echoes part of it) from a recorded body."""
    for part in {secret, secret[-4:], secret[:8]} if secret else ():
        text = text.replace(part, "<redacted>")
    return text


def recorded_request(request, secret):
    headers = {name: ("Bearer <redacted>" if name.lower() == "authorization" else value)
               for name, value in sorted(request.header_items())}
    body = json.loads(request.data.decode("utf-8")) if request.data else None
    return {"method": request.get_method(), "url": request.full_url, "headers": headers, "body": body}


def recorded_response(status, headers, raw, secret):
    text = scrub(raw.decode("utf-8", "replace"), secret)
    try:
        body = json.loads(text)
    except ValueError:
        body = text
    kept = {name.lower(): value for name, value in headers.items() if name.lower() in KEPT_RESPONSE_HEADERS}
    return {"status": status, "headers": kept, "body": body}


def record_translation(app, provider):
    """One chat-completions call of the app's own client against the provider's real endpoint."""
    preset = app.TRANSLATION_PROVIDER_PRESETS[provider]
    secret = os.environ.get("VIETSUB_RECORD_API_KEY") or FAKE_KEY
    config = {"provider": provider, "label": preset["label"], "base_url": preset["base_url"], "model": preset["model"],
              "api_key": secret}
    captured = {}
    opener = app.open_translation_api_request

    def recording_open(request, timeout):
        captured["request"] = recorded_request(request, secret)
        try:
            response = opener(request, timeout=timeout)
        except urllib.error.HTTPError as error:
            raw = error.read()
            captured["response"] = recorded_response(error.code, error.headers, raw, secret)
            raise urllib.error.HTTPError(error.url, error.code, error.msg, error.headers,
                                         __import__("io").BytesIO(raw)) from None
        raw = response.read()
        captured["response"] = recorded_response(response.status, response.headers, raw, secret)
        response.read = __import__("io").BytesIO(raw).read
        return response

    app.open_translation_api_request = recording_open
    try:
        outcome = {"result": app.call_openai_compatible_api(config, MESSAGES, max_tokens=64, stream=False)}
    except app.TranslationApiError as error:
        outcome = {"error": {"status": error.status, "retryable": error.retryable}}
    finally:
        app.open_translation_api_request = opener
    authenticated = secret != FAKE_KEY
    write(f"http-translation-{provider}-{'completion' if authenticated else 'invalid-key'}.json",
          {"recorded_at": time.strftime("%Y-%m-%d"), "provider": provider, "authenticated": authenticated,
           "app_outcome": outcome, **captured})


def record_release(app):
    from vietsub.desktop import updater
    captured = {}

    def recording_urlopen(request, timeout):
        captured["request"] = recorded_request(request, "")
        response = urllib.request.urlopen(request, timeout=timeout)  # nosec B310 - the app's fixed GitHub API URL
        raw = response.read()
        captured["response"] = recorded_response(response.status, response.headers, raw, "")
        response.read = __import__("io").BytesIO(raw).read
        return response

    updater.fetch_latest_release_payload(current_version=app.APP_VERSION, urlopen=recording_urlopen)
    # Account details of whoever published the release are not part of the contract.
    release = captured["response"]["body"]
    for holder in (release, *release.get("assets", [])):
        for field in ("author", "uploader"):
            if isinstance(holder.get(field), dict):
                holder[field] = {"login": holder[field].get("login")}
    write("http-github-latest-release.json", {"recorded_at": time.strftime("%Y-%m-%d"), **captured})


class RecordingSession:
    """A CDP session that remembers every command, its parameters and the browser's answer."""

    def __init__(self, session, log):
        self._session, self._log = session, log

    def send(self, method, params=None):
        entry = {"method": method, "params": params}
        self._log.append(entry)
        try:
            entry["result"] = self._session.send(method, params) if params is not None else self._session.send(method)
        except Exception as error:      # whatever the browser refuses is part of the recording
            entry["error"] = type(error).__name__
            raise
        return entry["result"]

    def detach(self):
        self._session.detach()


class RecordingContext:
    def __init__(self, context, log):
        self._context, self._log = context, log

    def new_cdp_session(self, page):
        return RecordingSession(self._context.new_cdp_session(page), self._log)


def record_browser(app, playwright, kind, executable):
    """Launch one real browser the way the app does and record its DevTools answers."""
    from vietsub.sources import browser as browser_source

    with tempfile.TemporaryDirectory(prefix="vietsub-record-cdp-", ignore_cleanup_errors=True) as profile:
        process = subprocess.Popen(browser_source.launch_command(executable, profile, port=0, headless=True))
        try:
            port_file = Path(profile) / "DevToolsActivePort"
            deadline = time.monotonic() + 30
            while not port_file.is_file() and time.monotonic() < deadline:
                time.sleep(0.2)
            port = int(port_file.read_text(encoding="utf-8").splitlines()[0])
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=5) as response:  # nosec B310
                version = json.load(response)
            browser = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
            context = browser.contexts[0]
            page = context.pages[0] if context.pages else context.new_page()
            show, hide = [], []
            shown = app.set_browser_window_visibility(RecordingContext(context, show), page, True)
            hidden = app.set_browser_window_visibility(RecordingContext(context, hide), page, False)
            browser.close()
        finally:
            process.terminate()
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.wait(10)
    # The port and the browser id differ on every launch; the tests put their own port in.
    version["webSocketDebuggerUrl"] = re.sub(r"ws://127\.0\.0\.1:\d+/devtools/browser/[0-9a-f-]+",
                                             "ws://127.0.0.1:{port}/devtools/browser/00000000-0000-0000-0000-000000000000",
                                             version["webSocketDebuggerUrl"])
    write(f"cdp-{kind}.json", {"recorded_at": time.strftime("%Y-%m-%d"), "kind": kind, "headless": True,
                               "version_endpoint": version,
                               "window_visibility": {"show": {"returned": shown, "commands": show},
                                                     "hide": {"returned": hidden, "commands": hide}}})


def record_cdp(app):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browsers = {"chrome": app.resolve_chrome_executable(), "edge": app.resolve_edge_executable(),
                    "chromium": playwright.chromium.executable_path}
        for kind, executable in browsers.items():
            if executable and os.path.isfile(executable):
                record_browser(app, playwright, kind, executable)
            else:
                print(f"skipped {kind}: not installed here")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=("http", "cdp"))
    arguments = parser.parse_args(argv)
    # The app must not read or write the real settings while recording.
    with tempfile.TemporaryDirectory(prefix="vietsub-record-") as config:
        os.environ["VIETSUB_STUDIO_CONFIG_DIR"] = config
        import app

        if arguments.what == "http":
            for provider in ("deepseek", "openrouter"):
                record_translation(app, provider)
            record_release(app)
        else:
            record_cdp(app)
    return 0


if __name__ == "__main__":
    sys.exit(main())
