"""The desktop window gets the API token over the native bridge, not inside the page."""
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


if __name__ == "__main__":
    unittest.main()
