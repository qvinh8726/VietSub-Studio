"""The desktop window gets the API token over the native bridge, not inside the page."""
import sys
import threading
import types
import unittest
from unittest.mock import patch

import app


class DesktopTokenTests(unittest.TestCase):
    def setUp(self):
        self.client = app.app.test_client()

    def test_browser_mode_keeps_the_token_in_the_page(self):
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn(f'<meta name="api-token" content="{app.API_TOKEN}">', html)

    def test_the_desktop_page_has_no_token_and_the_bridge_supplies_it(self):
        with patch.object(app, "desktop_bridge_token", True):
            html = self.client.get("/").get_data(as_text=True)
        self.assertIn('<meta name="api-token" content="">', html)
        self.assertNotIn(app.API_TOKEN, html)
        self.assertEqual(app.DesktopApi(object()).get_api_token(), app.API_TOKEN)
        self.assertFalse(app.desktop_bridge_token, "bridge mode is only on while the native window runs")

    def test_the_token_script_runs_before_every_script_that_sends_requests(self):
        html = self.client.get("/").get_data(as_text=True)
        order = [html.index(f'src="/static/{name}"') for name in
                 ("api-token.js", "workbench.js", "editor.js", "uploader.js", "app.js")]
        self.assertEqual(order, sorted(order))
        self.assertEqual(self.client.get("/static/api-token.js").status_code, 200)

    def test_run_desktop_app_enables_bridge_token_before_serving_and_clears_after_close(self):
        events = []
        serving = threading.Event()

        class FakeServer:
            server_port = 54321

            def serve_forever(self):
                events.append(("serve_forever", app.desktop_bridge_token))
                serving.set()

            def shutdown(self):
                events.append(("shutdown", app.desktop_bridge_token))

            def server_close(self):
                events.append(("server_close", app.desktop_bridge_token))

        class FakeEventSlot:
            def __iadd__(self, callback):
                self._callback = callback
                return self

        class FakeWindow:
            def __init__(self):
                self.events = types.SimpleNamespace(loaded=FakeEventSlot())

        fake_window = FakeWindow()
        fake_webview = types.SimpleNamespace(
            create_window=lambda *_args, **_kwargs: fake_window,
            start=lambda **_kwargs: (serving.wait(5), fake_window.events.loaded._callback()),
        )

        with (
            patch.dict(sys.modules, {"webview": fake_webview}),
            patch.object(app, "ensure_initial_desktop_shortcut"),
            patch.object(app, "initialize_queue_state"),
            patch.object(app, "initialize_uploader_state"),
            patch.object(app, "initialize_editor_history"),
            patch.object(app, "make_server", return_value=FakeServer()),
            patch.object(app, "native_window_watchdog"),
            patch.object(app, "request_app_shutdown", side_effect=lambda: events.append(("shutdown_app", app.desktop_bridge_token))),
        ):
            app.run_desktop_app()

        self.assertEqual(
            events,
            [
                ("serve_forever", True),
                ("shutdown_app", True),
                ("shutdown", True),
                ("server_close", True),
            ],
        )
        self.assertFalse(app.desktop_bridge_token)


if __name__ == "__main__":
    unittest.main()
