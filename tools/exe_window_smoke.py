"""Run the packaged EXE in its normal window mode and look inside its WebView2 page.

    python tools/exe_window_smoke.py --exe "dist_portable/VietSub Studio.exe"

In window mode the page is served without the API token and gets it from the native
pywebview bridge. This script proves that path in the real executable:

1. it starts the EXE with an isolated config folder that holds a v2.1 queue file and a setting;
2. it attaches to the WebView2 page over the DevTools protocol (the WebView2 runtime opens a
   debugging port when WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS asks for one; the app is unchanged);
3. it checks that the served HTML carried no token, that the page obtained one from the bridge,
   and that Queue and Settings loaded with it (the migrated jobs and the seeded setting are on
   screen), that the live event stream is open, and that a request without the token gets 403;
4. it closes the window like a user would and checks the process exits.

Nothing outside the temporary folder is touched. Exit status 0 means every check passed.
"""
from __future__ import annotations

import argparse
import contextlib
import ctypes
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from ctypes import wintypes
from pathlib import Path

LEGACY_JOBS = [
    {"id": f"smoke-job-{number}", "source_url": f"https://www.douyin.com/video/74000000000000000{number}",
     "video_id": f"74000000000000000{number}", "video_title": f"Video kiểm thử {number}", "source_video": "",
     "project_name": f"Dự án kiểm thử {number}", "ocr_lang": "ch", "crop_coords": None, "video_resolution": None,
     "preview_id": "", "use_saved_crop": True, "source_type": "douyin", "managed_source": False, "status": status,
     "step": "resolve", "error": error, "result": {}, "needs_edge_login": False, "resume_step": "download",
     "created_at": 1_700_000_000 + number, "started_at": None, "finished_at": None}
    for number, status, error in ((1, "queued", ""), (2, "error", "Lỗi của lần chạy trước"))
]
PAGE_STATE = """async () => {
    await window.VietSubToken.ready;
    const status = name => (performance.getEntriesByType('resource').filter(entry => entry.name.includes(name)).pop() || {}).responseStatus;
    const bare = await fetch('/api/queue');
    return {
        bridge: typeof (window.pywebview && window.pywebview.api && window.pywebview.api.get_api_token),
        token: document.querySelector('meta[name="api-token"]').content,
        ready: document.documentElement.dataset.appReady,
        queueCount: document.getElementById('queue-count').textContent,
        queueTitles: [...document.querySelectorAll('#queue-list .queue-item')].map(item => item.textContent),
        queueStatus: status('/api/queue'), settingsStatus: status('/api/settings'),
        ocrLang: document.getElementById('ocr-lang').value,
        outputHelp: document.getElementById('output-help').textContent,
        stream: eventStreamActive, withoutToken: bare.status,
    };
}"""


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def get(url, headers=None, timeout=5):
    """(status, body) of a GET; an HTTP error status is returned, not raised."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers or {}), timeout=timeout) as response:  # nosec B310 - loopback URLs only
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        return error.code, ""


def desktop_shortcut_state():
    """(size, modification time) of each "VietSub Studio.lnk" a first run could write; missing ones are None."""
    profile = Path(os.environ.get("USERPROFILE", ""))
    candidates = [profile / "Desktop", profile / "OneDrive" / "Desktop", Path(os.environ.get("PUBLIC", "")) / "Desktop"]
    state = {}
    for folder in candidates:
        path = folder / "VietSub Studio.lnk"
        with contextlib.suppress(OSError):
            stat = path.stat()
            state[str(path)] = (stat.st_size, stat.st_mtime_ns)
    return state


def windows_of(executable):
    """Top-level windows that belong to a process running ``executable``."""
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    kernel32.OpenProcess.restype = wintypes.HANDLE
    wanted, found = os.path.normcase(str(executable)), []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(handle, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(handle, ctypes.byref(pid))
        process = kernel32.OpenProcess(0x1000, False, pid.value)          # PROCESS_QUERY_LIMITED_INFORMATION
        if process:
            buffer, size = ctypes.create_unicode_buffer(32768), wintypes.DWORD(32768)
            if kernel32.QueryFullProcessImageNameW(wintypes.HANDLE(process), 0, buffer, ctypes.byref(size)) \
                    and os.path.normcase(buffer.value) == wanted and user32.IsWindowVisible(handle):
                found.append(handle)
            kernel32.CloseHandle(wintypes.HANDLE(process))
        return True

    user32.EnumWindows(visit, 0)
    return found


def stop(process, executable):
    """Close the window as a user would; returns whether the app then exited by itself."""
    for handle in windows_of(executable):
        ctypes.windll.user32.PostMessageW(handle, 0x0010, 0, 0)            # WM_CLOSE
    try:
        process.wait(30)
        return True
    except subprocess.TimeoutExpired:
        taskkill = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32" / "taskkill.exe"
        subprocess.run([str(taskkill), "/F", "/T", "/PID", str(process.pid)], capture_output=True, check=False)
        return False


def describe_failure(process, config, debug_port):
    """Print what the app did when its page could not be reached, before the folder is removed."""
    print(f"--- diagnostics: app exit code so far: {process.poll()}", flush=True)
    with socket.socket() as probe:
        probe.settimeout(1)
        print(f"--- diagnostics: DevTools port {debug_port} accepts connections: "
              f"{probe.connect_ex(('127.0.0.1', debug_port)) == 0}")
    tasklist = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32" / "tasklist.exe"
    running = subprocess.run([str(tasklist), "/FO", "CSV", "/NH"], capture_output=True, text=True, check=False).stdout
    for name in ("VietSub Studio.exe", "msedgewebview2.exe", "msedge.exe", "chrome.exe"):
        print(f"--- diagnostics: {name} processes: {running.count(chr(34) + name + chr(34))}")
    print(f"--- diagnostics: config folder: {sorted(path.name for path in config.iterdir())}")
    log = config / "vietsub-studio.log"
    if log.is_file():
        print("--- diagnostics: last lines of the app log")
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines()[-40:]:
            print("    " + line.encode("ascii", "backslashreplace").decode("ascii"))


def inspect_page(debug_port, timeout):
    """The state of the app's page inside WebView2, read over the DevTools protocol."""
    from playwright.sync_api import sync_playwright

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with contextlib.suppress(OSError):
            if get(f"http://127.0.0.1:{debug_port}/json/version", timeout=2)[0] == 200:
                break
        time.sleep(0.5)
    else:
        raise RuntimeError("WebView2 did not open its DevTools port; is the WebView2 runtime installed?")
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{debug_port}")
        try:
            while time.monotonic() < deadline:
                pages = [page for context in browser.contexts for page in context.pages
                         if page.url.startswith("http://127.0.0.1:")]
                if pages:
                    break
                time.sleep(0.5)
            else:
                raise RuntimeError("The app window never loaded its page.")
            page = pages[0]
            page.wait_for_selector("html[data-app-ready='1']", state="attached",
                                   timeout=max(1.0, deadline - time.monotonic()) * 1000)
            page.wait_for_selector("#queue-list .queue-item", timeout=15000)
            return page.url, page.evaluate(PAGE_STATE)
        finally:
            browser.close()         # detaches from the WebView2; the app keeps running


def check(url, state):
    """[(what, passed, detail)] for everything the smoke test asserts."""
    served_status, served_html = get(url)
    token = state["token"]
    authorized_status, authorized_body = get(url.rstrip("/") + "/api/queue", {"X-VietSub-Token": token})
    jobs = json.loads(authorized_body).get("jobs") if authorized_status == 200 else None
    titles = " ".join(state["queueTitles"])
    return [
        ("the window listens on loopback only", url.startswith("http://127.0.0.1:"), url),
        ("the served HTML carries no token", served_status == 200 and 'name="api-token" content=""' in served_html,
         f"HTTP {served_status}"),
        ("the page has the native bridge", state["bridge"] == "function", state["bridge"]),
        ("the page received a token from the bridge", len(token) >= 32, f"{len(token)} characters"),
        ("the first loads finished", state["ready"] == "1", state["ready"]),
        ("Queue loaded with the token", state["queueStatus"] == 200 and state["queueCount"] == str(len(LEGACY_JOBS)),
         f"HTTP {state['queueStatus']}, {state['queueCount']} job(s) shown"),
        ("the jobs of the v2.1 queue file are on screen", all(job["project_name"] in titles for job in LEGACY_JOBS),
         f"{len(state['queueTitles'])} row(s)"),
        ("Settings loaded with the token", state["settingsStatus"] == 200 and state["ocrLang"] == "ja"
         and "Để trống sẽ lưu tại" in state["outputHelp"], f"HTTP {state['settingsStatus']}, ocr_lang={state['ocrLang']}"),
        ("the live event stream is open", state["stream"] is True, str(state["stream"])),
        ("a request without the token is refused", state["withoutToken"] == 403 and get(url.rstrip("/") + "/api/queue")[0] == 403,
         f"HTTP {state['withoutToken']}"),
        ("the bridge token is the server's token", authorized_status == 200 and jobs is not None
         and [job["id"] for job in jobs] == [job["id"] for job in LEGACY_JOBS], f"HTTP {authorized_status}"),
    ]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--timeout", type=float, default=120.0, help="seconds to wait for the window to load")
    arguments = parser.parse_args(argv)
    executable = arguments.exe.resolve(strict=True)
    if os.name != "nt":
        print("The window mode exists on Windows only.", file=sys.stderr)
        return 2
    shortcut = desktop_shortcut_state()
    config = Path(tempfile.mkdtemp(prefix="vietsub-window-smoke-"))
    results, exited = [], False
    try:
        # No desktop shortcut and no update check: the test must not touch the machine or the network.
        # (An app with an explicit config folder never creates the shortcut; the flag covers older builds.)
        (config / "app_config.json").write_text(json.dumps(
            {"desktop_shortcut_initialized": True, "check_updates_on_start": False, "ocr_lang": "ja"}), encoding="utf-8")
        (config / "workflow_queue.json").write_text(json.dumps({"version": 1, "jobs": LEGACY_JOBS}, ensure_ascii=False),
                                                    encoding="utf-8")
        debug_port = free_port()
        environment = {**os.environ, "VIETSUB_STUDIO_CONFIG_DIR": str(config),
                       "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS": f"--remote-debugging-port={debug_port}"}
        process = subprocess.Popen([str(executable)], env=environment)
        from playwright.sync_api import Error as PlaywrightError
        try:
            url, state = inspect_page(debug_port, arguments.timeout)
            results = check(url, state)
        except (RuntimeError, OSError, PlaywrightError) as error:
            results = [("the window loaded and its page could be inspected", False, f"{type(error).__name__}: {error}")]
            describe_failure(process, config, debug_port)
        finally:
            exited = stop(process, executable)
        results.append(("closing the window ends the process", exited, f"exit code {process.returncode}"))
        results.append(("the queue was moved into jobs.sqlite3 and the JSON file kept as a backup",
                        (config / "jobs.sqlite3").is_file() and (config / "workflow_queue.json.migrated").is_file()
                        and not (config / "workflow_queue.json").exists(), ""))
    finally:
        for _ in range(20):                 # the WebView2 helper processes release the folder a moment later
            shutil.rmtree(config, ignore_errors=True)
            if not config.exists():
                break
            time.sleep(0.5)
    results.append(("the temporary config folder is gone", not config.exists(), ""))
    results.append(("the desktop shortcut was not touched", desktop_shortcut_state() == shortcut, ""))
    for what, passed, detail in results:
        print(f"{'PASS' if passed else 'FAIL'}  {what}{f' ({detail})' if detail else ''}")
    return 0 if results and all(passed for _, passed, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
