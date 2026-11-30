"""AppContext: the feature APIs see the host through an explicit, late-bound member list."""
import unittest
from pathlib import Path
from unittest.mock import patch

import app
from vietsub.core.context import CONTEXT_MEMBERS, AppContext, LateBoundContext

ROOT = Path(__file__).resolve().parents[1]


class LateBoundContextTests(unittest.TestCase):
    def mapping(self):
        return {member: member.upper() for member in CONTEXT_MEMBERS}

    def test_the_mapping_must_cover_exactly_the_protocol_members(self):
        self.assertEqual(CONTEXT_MEMBERS, frozenset(AppContext.__annotations__))
        complete = self.mapping()
        LateBoundContext({}, complete)
        with self.assertRaisesRegex(ValueError, r"unmapped \['api_token'\]"):
            LateBoundContext({}, {key: value for key, value in complete.items() if key != "api_token"})
        with self.assertRaisesRegex(ValueError, r"unknown \['everything'\]"):
            LateBoundContext({}, {**complete, "everything": "globals"})

    def test_members_are_resolved_on_every_access_and_nothing_else_is_reachable(self):
        namespace = {"API_TOKEN": "first", "SECRET_NOT_IN_CONTEXT": "hidden"}
        context = LateBoundContext(namespace, self.mapping())
        self.assertEqual(context.api_token, "first")
        namespace["API_TOKEN"] = "rotated"
        self.assertEqual(context.api_token, "rotated")
        self.assertRaisesRegex(AttributeError, "no member 'SECRET_NOT_IN_CONTEXT'",
                               lambda: context.SECRET_NOT_IN_CONTEXT)
        self.assertRaisesRegex(AttributeError, "does not define 'CONFIG_DIR'", lambda: context.config_dir)
        self.assertIn("CONFIG_DIR", context.undefined())
        self.assertNotIn("API_TOKEN", context.undefined())


class HostContextTests(unittest.TestCase):
    def test_the_host_defines_every_mapped_name_and_hands_only_the_context_to_the_apis(self):
        self.assertEqual(app.APP_CONTEXT.undefined(), [])
        self.assertEqual({member for member, _ in app.CONTEXT_MEMBERS}, set(CONTEXT_MEMBERS))
        self.assertIs(app.editor_api.ctx, app.APP_CONTEXT)
        self.assertIs(app.uploader_api.ctx, app.APP_CONTEXT)
        self.assertFalse(hasattr(app.editor_api, "app"))
        self.assertFalse(hasattr(app.uploader_api, "app"))
        self.assertIs(app.APP_CONTEXT.editor_api, app.editor_api)
        self.assertIs(app.APP_CONTEXT.uploader_api, app.uploader_api)

    def test_a_value_patched_on_the_host_is_seen_through_the_context(self):
        with patch.object(app, "API_TOKEN", "patched-token"), patch.object(app, "log_to_app") as log:
            self.assertEqual(app.APP_CONTEXT.api_token, "patched-token")
            app.APP_CONTEXT.log("xin chào")
        log.assert_called_once_with("xin chào")
        self.assertNotEqual(app.APP_CONTEXT.api_token, "patched-token")

    def test_the_host_module_is_no_longer_passed_around_or_looked_up_by_name(self):
        for relative in ("vietsub/editor/api.py", "vietsub/uploader/api.py"):
            source = (ROOT / relative).read_text(encoding="utf-8")
            self.assertNotIn("self.app", source, relative)
            self.assertNotIn("app_runtime", source, relative)
        host = (ROOT / "app.py").read_text(encoding="utf-8")
        self.assertNotIn("globals().get(", host)
        self.assertNotIn("register_editor_api(sys.modules", host)
        self.assertNotIn("register_uploader_api(sys.modules", host)


if __name__ == "__main__":
    unittest.main()
