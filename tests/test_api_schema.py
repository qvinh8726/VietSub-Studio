"""Declared request bodies: one check before a route runs, and the same shape in the OpenAPI document."""
import unittest
from unittest.mock import patch

try:
    from . import _isolation  # python -m unittest tests.test_api_schema
except ImportError:
    import _isolation  # noqa: F401  (python -m unittest discover -s tests)

import app
from vietsub.api import openapi, routes_settings, schema
from vietsub.api.schema import Body, Field


class BodyTests(unittest.TestCase):
    BODY = Body({
        "ids": Field("array", required=True, items="string"),
        "mode": Field("string", choices=("fast", "accurate")),
        "name": Field("string", nullable=True, max_length=5),
        "dry_run": Field("boolean"),
        "count": Field("integer"),
        "ratio": Field("number"),
        "options": Field("object"),
        "anything": Field("any"),
    })

    def test_a_body_that_fits_has_no_problem(self):
        for value in ({"ids": []}, {"ids": ["a"], "mode": "fast", "name": None, "dry_run": False, "count": 3,
                                    "ratio": 0.5, "options": {}, "anything": [1, {"x": None}], "unknown": 1},
                      {"ids": ["a", "b"], "ratio": 2, "name": "12345"}):
            self.assertIsNone(self.BODY.problem(value), value)

    def test_the_first_problem_names_the_field_and_what_it_must_be(self):
        cases = (
            ({}, "ids", "Thiếu trường bắt buộc 'ids'."),
            ({"ids": "a"}, "ids", "Trường 'ids' phải là danh sách."),
            ({"ids": ["a", 1]}, "ids", "Mỗi phần tử của 'ids' phải là chuỗi."),
            ({"ids": [], "mode": "slow"}, "mode", "Trường 'mode' chỉ nhận: fast, accurate."),
            ({"ids": [], "name": "123456"}, "name", "Trường 'name' dài quá 5 ký tự."),
            ({"ids": [], "name": 5}, "name", "Trường 'name' phải là chuỗi."),
            ({"ids": [], "dry_run": 1}, "dry_run", "Trường 'dry_run' phải là true hoặc false."),
            ({"ids": [], "count": True}, "count", "Trường 'count' phải là số nguyên."),
            ({"ids": [], "count": 1.5}, "count", "Trường 'count' phải là số nguyên."),
            ({"ids": [], "ratio": "1"}, "ratio", "Trường 'ratio' phải là số."),
            ({"ids": [], "ratio": float("nan")}, "ratio", "Trường 'ratio' phải là số."),
            ({"ids": [], "options": []}, "options", "Trường 'options' phải là đối tượng JSON."),
            ({"ids": None}, "ids", "Trường 'ids' phải là danh sách."),
        )
        for value, field, message in cases:
            with self.subTest(value=value):
                problem = self.BODY.problem(value)
                self.assertEqual((problem.field, problem.message), (field, message))

    def test_a_closed_body_refuses_unknown_fields_and_can_word_every_problem_itself(self):
        closed = Body({"workspace": Field("string", required=True, choices=("editor", "uploader"))}, closed=True)
        self.assertIsNone(closed.problem({"workspace": "editor"}))
        problem = closed.problem({"workspace": "editor", "path": "C:/x"})
        self.assertEqual((problem.field, problem.message), ("path", "Trường không được hỗ trợ: 'path'."))
        worded = Body(closed.fields, closed=True, message="Chỉ nhận workspace.")
        for value in ({}, {"workspace": "x"}, {"workspace": "editor", "path": 1}):
            self.assertEqual(worded.problem(value).message, "Chỉ nhận workspace.")

    def test_the_json_schema_of_a_body(self):
        self.assertEqual(Body({"ids": Field("array", required=True, items="string"),
                               "mode": Field("string", choices=("a", "b"), nullable=True),
                               "free": Field("any")}, closed=True).json_schema(), {
            "type": "object", "required": ["ids"], "additionalProperties": False,
            "properties": {"ids": {"type": "array", "items": {"type": "string"}},
                           "mode": {"type": ["string", "null"], "enum": ["a", "b", None]}, "free": {}}})

    def test_field_declarations_are_checked_when_they_are_written(self):
        for bad in (lambda: Field("text"), lambda: Field("string", items="string"), lambda: Field("array", items="list"),
                    lambda: Field("boolean", choices=("a",)), lambda: Field("integer", max_length=3)):
            with self.assertRaises(ValueError):
                bad()


class RouteSchemaTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(app.app.config, TESTING=True))
        self.client = app.app.test_client()

    def test_a_wrongly_typed_field_is_refused_before_the_route_runs(self):
        with patch.object(app, "bulk_delete_jobs") as delete, patch.object(app, "enqueue_workflow") as enqueue:
            for path, body, field in (("/api/queue/bulk-delete", {"ids": ["a"], "dry_run": "yes"}, "dry_run"),
                                      ("/api/queue/bulk-delete", {"ids": "a"}, "ids"),
                                      ("/api/queue", {"url": 5}, "url"),
                                      ("/api/open-folder", {"path": ["C:/"]}, "path"),
                                      ("/api/settings", {"check_updates_on_start": "no"}, "check_updates_on_start"),
                                      ("/api/channel-presets", {"name": "x", "editor_options": "none"}, "editor_options")):
                with self.subTest(path=path, body=body):
                    response = self.client.post(path, json=body)
                    self.assertEqual(response.status_code, 400)
                    self.assertEqual(response.get_json()["field"], field)
                    self.assertIn(f"'{field}'", response.get_json()["error"])
        delete.assert_not_called()
        enqueue.assert_not_called()

    def test_a_route_with_its_own_sentence_keeps_its_answer_exactly(self):
        for path in ("/api/glossaries/active", "/api/channel-presets/active"):
            for body in ({}, {"active_id": 5}, {"active_id": "x", "extra": 1}):
                response = self.client.post(path, json=body)
                self.assertEqual((response.status_code, response.get_json()),
                                 (400, {"error": "JSON cần chứa đúng trường active_id."}), (path, body))
        response = self.client.post("/api/projects/job-1/handoff", json={"workspace": "editor", "manifest_path": "C:/x"})
        self.assertEqual(response.get_json(), {"error": "Chỉ nhận workspace editor hoặc uploader; không nhận đường dẫn file."})

    def test_null_still_clears_what_it_used_to_clear(self):
        for field in ("translation_api_key", "output_dir", "translation_instructions", "crop_coords"):
            self.assertIsNone(routes_settings.SETTINGS_BODY.problem({field: None}), field)

    def test_a_body_that_is_not_an_object_keeps_the_route_s_own_answer(self):
        for path in ("/api/queue", "/api/queue/bulk-delete", "/api/process", "/api/previews"):
            response = self.client.post(path, json=["not", "an", "object"])
            self.assertEqual((response.status_code, response.get_json()), (400, {"error": "JSON body is required"}), path)

    def test_every_json_route_of_the_new_blueprints_declares_its_body(self):
        declared, undeclared = [], []
        for rule in app.app.url_map.iter_rules():
            view = app.app.view_functions[rule.endpoint]
            if not rule.endpoint.split(".")[0] in {"vietsub", "settings", "system"}:
                continue
            for method in sorted(rule.methods & {"POST", "PUT", "PATCH"}):
                takes_json = "get_json" in (getattr(view, "__wrapped__", view).__code__.co_names)
                if schema.body_of(view, method) is not None:
                    declared.append(f"{method} {rule.rule}")
                elif takes_json:
                    undeclared.append(f"{method} {rule.rule}")
        self.assertEqual(undeclared, [])
        self.assertGreaterEqual(len(declared), 18)

    def test_the_openapi_document_describes_the_declared_bodies(self):
        document = openapi.build_document(app.app, app.APP_VERSION)
        delete = document["paths"]["/api/queue/bulk-delete"]["post"]["requestBody"]
        self.assertTrue(delete["required"])
        body = delete["content"]["application/json"]["schema"]
        self.assertEqual(body["required"], ["ids"])
        self.assertEqual(body["properties"]["dry_run"], {"type": "boolean"})
        self.assertNotIn("requestBody", document["paths"]["/api/queue"]["get"])
        self.assertIn("requestBody", document["paths"]["/api/queue"]["post"])
        self.assertNotIn("requestBody", document["paths"]["/api/progress"]["get"])


if __name__ == "__main__":
    unittest.main()
