"""SRT tools of the editor API: export to other formats, readability check, editing operations."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app
from vietsub.core import srt_utils

RAW = "1\n00:00:00,200 --> 00:00:02,000\n青云宗掌门来了\n\n2\n00:00:02,200 --> 00:00:04,500\n九天剑诀威力无穷\n"
VI = ("1\n00:00:00,200 --> 00:00:02,000\nChưởng môn Thanh Vân Tông đã đến.\n\n"
      "2\n00:00:02,200 --> 00:00:04,500\nCửu Thiên Kiếm Quyết <uy lực> vô song!\n")
JOB = "job-srt-tools-1"


class SrtToolsApiTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="vietsub-srt-tools-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.project = self.root / "dự án"
        self.project.mkdir()
        (self.project / "demo.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
        self.raw, self.vi = self.project / "demo.raw.srt", self.project / "demo.vi.srt"
        self.raw.write_text(RAW, encoding="utf-8")
        self.vi.write_text(VI, encoding="utf-8")
        (self.root / "config").mkdir()
        job = {"id": JOB, "status": "success", "result_ready": True, "video_id": "v1", "source_url": "", "project_name": "demo",
               "result": {"project_name": "demo", "project_dir": str(self.project), "video": str(self.project / "demo.mp4"),
                          "raw_srt": str(self.raw), "translated_srt": str(self.vi)}}
        self.enterContext(patch.dict(app.app.config, TESTING=True))
        self.enterContext(patch.object(app, "CONFIG_DIR", str(self.root / "config")))
        self.enterContext(patch.object(app, "workflow_jobs", [job]))
        self.enterContext(patch.object(app, "current_job_id", None))
        self.enterContext(patch.object(app, "prefetch_job_id", None))
        self.enterContext(patch.object(app, "log_to_app"))
        self.client = app.app.test_client()
        self.base = f"/api/editor/projects/{JOB}/srt"

    def post(self, action, body, job=None):
        url = self.base if job is None else f"/api/editor/projects/{job}/srt"
        return self.client.post(f"{url}/{action}", json=body)

    def test_webvtt_is_written_next_to_the_srt_and_escapes_markup(self):
        response = self.post("export", {"format": "vtt"})
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        target = self.project / "demo.vi.vtt"
        self.assertEqual(response.get_json(), {"job_id": JOB, "format": "vtt", "path": str(target), "cues": 2})
        text = target.read_bytes().decode("utf-8")
        self.assertTrue(text.startswith("WEBVTT\n\n1\n00:00:00.200 --> 00:00:02.000\nChưởng môn"))
        self.assertIn("&lt;uy lực&gt;", text)
        self.assertNotIn("\r", text)
        self.assertEqual(self.vi.read_text(encoding="utf-8"), VI, "exporting never changes the SRT")
        self.assertEqual([path.name for path in self.project.glob("*.tmp")], [])

    def test_bilingual_srt_pairs_each_line_with_the_original_text(self):
        response = self.post("export", {"format": "bilingual"})
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        target = self.project / "demo.vi.bilingual.srt"
        self.assertEqual(response.get_json()["path"], str(target))
        cues = srt_utils.read_srt_file(str(target))
        self.assertEqual([cue["text"] for cue in cues],
                         ["Chưởng môn Thanh Vân Tông đã đến.\n青云宗掌门来了", "Cửu Thiên Kiếm Quyết <uy lực> vô song!\n九天剑诀威力无穷"])
        self.raw.unlink()
        again = self.post("export", {"format": "bilingual"})
        self.assertEqual(again.status_code, 409)
        self.assertIn("song ngữ", again.get_json()["error"])

    def test_export_rejects_unknown_formats_fields_and_projects(self):
        for body in ({"format": "docx"}, {}, {"format": "vtt", "path": "C:/Windows/x.vtt"}):
            with self.subTest(body=body):
                self.assertEqual(self.post("export", body).status_code, 400)
        self.assertEqual(self.post("export", {"format": "vtt"}, job="missing").status_code, 404)
        self.assertEqual(sorted(path.name for path in self.project.iterdir()), ["demo.mp4", "demo.raw.srt", "demo.vi.srt"])

    def test_the_check_reports_fast_and_long_cues_for_saved_or_unsaved_text(self):
        saved = self.post("check", {}).get_json()
        self.assertEqual((saved["cues"], saved["problems"], saved["issues"]), (2, 0, []))
        self.assertEqual(saved["limits"], {"max_cps": 20, "max_line_chars": 42})
        unsaved = [{"index": 1, "start_ms": 0, "end_ms": 600, "text": "Câu này quá dài để đọc kịp trong sáu trăm mili giây thôi"},
                   {"index": 2, "start_ms": 5000, "end_ms": 8000, "text": "ổn"}]
        report = self.post("check", {"cues": unsaved}).get_json()
        self.assertEqual(report["problems"], 1)
        self.assertEqual((report["issues"][0]["position"], report["issues"][0]["issues"]),
                         (0, ["cps", "line_length", "too_short"]))
        relaxed = self.post("check", {"cues": unsaved, "max_cps": 60, "max_line_chars": 120}).get_json()
        self.assertEqual(relaxed["issues"][0]["issues"], ["cps", "too_short"])
        for body in ({"max_cps": 1}, {"max_cps": "20"}, {"max_line_chars": True}, {"cues": []}, {"cues": "x"}, {"extra": 1}):
            with self.subTest(body=body):
                self.assertEqual(self.post("check", body).status_code, 400)
        self.assertEqual(self.post("check", {}, job="missing").status_code, 404)

    def test_transform_returns_new_cues_and_saves_nothing(self):
        cues = srt_utils.parse_srt_text(VI)
        shifted = self.post("transform", {"operation": "shift", "offset_ms": 300}).get_json()
        self.assertEqual([(cue["start_ms"], cue["end_ms"]) for cue in shifted["cues"]], [(500, 2300), (2500, 4800)])
        self.assertEqual((shifted["operation"], shifted["changed_cues"]), ("shift", 2))
        split = self.post("transform", {"operation": "split", "position": 0, "text_offset": 10, "cues": cues}).get_json()
        self.assertEqual([cue["text"] for cue in split["cues"]][:2], ["Chưởng môn", "Thanh Vân Tông đã đến."])
        self.assertEqual([cue["index"] for cue in split["cues"]], [1, 2, 3])
        merged = self.post("transform", {"operation": "merge", "position": 0, "cues": split["cues"]}).get_json()
        self.assertEqual(merged["cues"], cues)
        fast = [{"index": 1, "start_ms": 0, "end_ms": 300, "text": "x" * 40}, {"index": 2, "start_ms": 5000, "end_ms": 9000, "text": "ổn"}]
        extended = self.post("transform", {"operation": "extend", "cues": fast}).get_json()
        self.assertEqual((extended["cues"][0]["end_ms"], extended["changed_cues"]), (2000, 1))
        self.assertEqual(self.vi.read_text(encoding="utf-8"), VI)
        self.assertEqual(sorted(path.name for path in self.project.iterdir()), ["demo.mp4", "demo.raw.srt", "demo.vi.srt"])

    def test_transform_refuses_bad_operations_and_parameters(self):
        for body in ({"operation": "rotate"}, {}, {"operation": "shift"}, {"operation": "shift", "offset_ms": 1.5},
                     {"operation": "shift", "offset_ms": -500}, {"operation": "split", "position": 0, "text_offset": 0},
                     {"operation": "split", "position": 9, "text_offset": 3}, {"operation": "merge", "position": 1},
                     {"operation": "merge", "position": 0, "separator": " | "}, {"operation": "extend", "max_cps": 0}):
            with self.subTest(body=body):
                response = self.post("transform", body)
                self.assertEqual(response.status_code, 400, response.get_data(as_text=True))
                self.assertIn("error", response.get_json())

    def test_the_tools_stay_inside_the_project_folder(self):
        outside = self.root / "ngoài.vi.srt"
        outside.write_text(VI, encoding="utf-8")
        app.workflow_jobs[0]["result"]["translated_srt"] = str(outside)
        for action, body in (("export", {"format": "vtt"}), ("check", {}), ("transform", {"operation": "shift", "offset_ms": 10})):
            with self.subTest(action=action):
                self.assertGreaterEqual(self.post(action, body).status_code, 400)
        self.assertEqual(sorted(path.name for path in self.root.iterdir()), ["config", "dự án", "ngoài.vi.srt"])


if __name__ == "__main__":
    unittest.main()
