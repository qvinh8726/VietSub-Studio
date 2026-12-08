"""Tests for SRT dialogue normalization, interjection filtering, AI review, CLI, and /srt/review API."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app
from tools import review_srt as review_cli
from vietsub.core import srt_review, srt_utils


class SrtReviewCoreTests(unittest.TestCase):
    def test_interjection_filter_catches_laughter_and_keeps_dialogue(self):
        for sample in (
            "Haha",
            "Hi hi",
            "Hú",
            "hahaha",
            "Hừ...",
            "Oa!",
            "Hí hí!",
            "Khà khà",
            "[cười lớn]",
            "(nhạc nền)",
            "<i>Haha!</i>",
        ):
            with self.subTest(sample=sample):
                self.assertTrue(srt_review.is_interjection_only(sample))

        for dialogue in (
            "Haha, thật vậy sao?",
            "Ôi trời ơi, cô ấy tới rồi!",
            "A",
            "B",
            "Xin chào mọi người",
            "Hừ, tôi không tin đâu.",
            "",
            "...",
        ):
            with self.subTest(dialogue=dialogue):
                self.assertFalse(srt_review.is_interjection_only(dialogue))

    def test_case_modes_preserve_vietnamese_diacritics_and_tags(self):
        text = "<i>đừng lo lắng</i>, tôi ở đây. ngày mai sẽ ổn!"
        self.assertEqual(srt_review.apply_case_mode(text, "original"), text)
        self.assertEqual(
            srt_review.apply_case_mode(text, "upper"),
            "<i>ĐỪNG LO LẮNG</i>, TÔI Ở ĐÂY. NGÀY MAI SẼ ỔN!",
        )
        self.assertEqual(
            srt_review.apply_case_mode("ĐỪNG LO! Ngày Mai", "lower"),
            "đừng lo! ngày mai",
        )
        self.assertEqual(
            srt_review.apply_case_mode("<i>đừng lo</i>. ngày mai sẽ ổn!", "sentence"),
            "<i>Đừng lo</i>. Ngày mai sẽ ổn!",
        )
        self.assertEqual(
            srt_review.apply_case_mode("đường đi về nhà", "title"),
            "Đường Đi Về Nhà",
        )

    def test_capitalize_and_pronoun_replacements_respect_boundaries(self):
        cues = [
            {"index": 1, "start_ms": 0, "end_ms": 2000, "text": "anh ấy nói bánh rất ngon và lạnh"},
            {"index": 2, "start_ms": 2100, "end_ms": 4000, "text": "- anh ơi chờ chút\n- được rồi"},
        ]
        updated, changes = srt_review.normalize_cues(
            cues,
            capitalize_start=True,
            pronoun_map={"anh ấy": "cô ấy", "anh": "cô"},
        )
        self.assertEqual(updated[0]["text"], "Cô ấy nói bánh rất ngon và lạnh")
        self.assertEqual(updated[1]["text"], "- Cô ơi chờ chút\n- Được rồi")
        self.assertEqual(len(changes), 2)
        self.assertIn("pronoun", changes[0]["reasons"])
        self.assertIn("capitalize_start", changes[0]["reasons"])

    def test_analyze_dialogue_detects_missing_tail_and_unmatched_raw_cues(self):
        vi_cues = [
            {"index": 1, "start_ms": 1000, "end_ms": 3000, "text": "hahaha"},
            {"index": 2, "start_ms": 296000, "end_ms": 300000, "text": "cô ấy bước ra và"},
        ]
        raw_cues = [
            {"index": 1, "start_ms": 1000, "end_ms": 3000, "text": "哈哈哈"},
            {"index": 2, "start_ms": 296000, "end_ms": 300000, "text": "她走出来"},
            {"index": 3, "start_ms": 300500, "end_ms": 306000, "text": "最后她终于明白了一切"},
            {"index": 4, "start_ms": 306500, "end_ms": 311500, "text": "谢谢大家的观看"},
        ]
        diag = srt_review.analyze_dialogue(vi_cues, video_duration_ms=312000, raw_cues=raw_cues)
        self.assertEqual(len(diag["interjection_cues"]), 1)
        self.assertEqual(diag["interjection_cues"][0]["index"], 1)
        self.assertEqual(diag["lowercase_start_cues"], [2])
        self.assertEqual([c["index"] for c in diag["truncated_cues"]], [2])
        self.assertIsNotNone(diag["missing_tail"])
        self.assertEqual(diag["missing_tail"]["last_cue_end_ms"], 300000)
        self.assertEqual(diag["missing_tail"]["video_duration_ms"], 312000)
        self.assertEqual(len(diag["unmatched_raw_cues"]), 2)

    def test_ai_review_fixes_pronouns_appends_missing_tail_and_rejects_cjk(self):
        vi_cues = [
            {"index": 1, "start_ms": 1000, "end_ms": 3000, "text": "anh ấy không hề sợ hãi."},
            {"index": 2, "start_ms": 297000, "end_ms": 300000, "text": "nhưng rồi mọi chuyện kết thúc."},
        ]
        raw_cues = [
            {"index": 1, "start_ms": 1000, "end_ms": 3000, "text": "她一点也不害怕"},
            {"index": 2, "start_ms": 297000, "end_ms": 300000, "text": "但一切结束了"},
            {"index": 3, "start_ms": 300500, "end_ms": 311500, "text": "她微笑着走向新的开始"},
        ]

        def fake_ai(_messages):
            return json.dumps({
                "edits": [
                    {"index": 1, "text": "cô ấy không hề sợ hãi.", "reason": "Sửa xưng hô nhân vật nữ"},
                    {"index": 2, "text": "她不合法", "reason": "invalid CJK must be rejected"},
                ],
                "appended_cues": [
                    {"start_ms": 300500, "end_ms": 311500, "text": "cô mỉm cười bước sang khởi đầu mới.", "reason": "Bổ sung đoạn 05:00-05:12"},
                ],
                "notes": ["Đã đổi Anh -> Cô cho nhân vật nữ và bổ sung đoạn cuối 05:00-05:12."],
            }, ensure_ascii=False)

        result = srt_review.review_cues_with_ai(
            vi_cues,
            fake_ai,
            raw_cues=raw_cues,
            video_duration_ms=312000,
            context_note="Nhân vật chính là nữ",
        )
        self.assertEqual(len(result["cues"]), 3)
        self.assertEqual(result["cues"][0]["text"], "Cô ấy không hề sợ hãi.")
        self.assertEqual(result["cues"][1]["text"], "Nhưng rồi mọi chuyện kết thúc.")
        self.assertEqual(result["cues"][2]["text"], "Cô mỉm cười bước sang khởi đầu mới.")
        self.assertEqual(len(result["appended"]), 1)
        self.assertTrue(result["notes"])

    def test_edge_cases_formatting_json_extraction_and_diagnostics(self):
        # Plain sentence mode (no tags), speaker dashes, digits, and invalid case mode.
        self.assertEqual(
            srt_review.apply_case_mode("100 người. ngày mai!\n- chào cô\ndòng tiếp", "sentence"),
            "100 người. Ngày mai!\n- Chào cô\ndòng tiếp",
        )
        self.assertEqual(srt_review.apply_case_mode("<i>2026</i> hôm nay", "sentence"), "<i>2026</i> hôm nay")
        self.assertEqual(srt_review.apply_case_mode("x_1 từ", "title"), "X_1 Từ")
        self.assertEqual(srt_review.capitalize_cue_start("<i>được</i>\nkhông gạch\n- 123"), "<i>Được</i>\nkhông gạch\n- 123")
        self.assertEqual(srt_review.capitalize_cue_start(""), "")
        with self.assertRaises(ValueError):
            srt_review.apply_case_mode("abc", "unsupported")

        # Pronoun replacement casing variants + empty/no-op maps.
        self.assertEqual(srt_review.apply_pronoun_replacements("ANH, Anh, anh, aNh", {"anh": "cô"}), "CÔ, Cô, cô, cô")
        self.assertEqual(srt_review.apply_pronoun_replacements("x", {}), "x")
        self.assertEqual(srt_review.apply_pronoun_replacements("x", {"  ": ""}), "x")
        self.assertFalse(srt_review.is_interjection_only(123))  # type: ignore[arg-type]
        self.assertFalse(srt_review.is_interjection_only("[không phải sfx]"))

        # Diagnostics: long lines, dense TTS, unclosed quote, hour-long tail without video_duration_ms, spacing fix.
        cues = [
            {"index": 1, "start_ms": 0, "end_ms": 500, "text": '  "Câu này quá dài cho một dòng phụ đề và đọc rất nhanh trong năm trăm mili giây'},
            {"index": 2, "start_ms": 600, "end_ms": 1200, "text": "Tiếp nối ngay"},
            {"index": 3, "start_ms": 3_600_000, "end_ms": 3_602_000, "text": "123"},
        ]
        norm, changes = srt_review.normalize_cues(cues, capitalize_start=False)
        self.assertTrue(any("spacing" in ch["reasons"] for ch in changes))
        raw = [
            {"index": 1, "start_ms": 0, "end_ms": 500, "text": ""},
            {"index": 2, "start_ms": 3_605_000, "end_ms": 3_610_000, "text": "尾声"},
        ]
        diag = srt_review.analyze_dialogue(norm, raw_cues=raw)
        self.assertEqual(diag["long_line_cues"], [1])
        self.assertEqual(len(diag["dense_tts_cues"]), 1)
        self.assertEqual(diag["truncated_cues"][0]["reason"], "unclosed_quote")
        self.assertIn("01:00:", diag["missing_tail"]["range_label"])

        # Prompt with style_note and matched raw cues sample + fenced/prefixed JSON extraction + bad items ignored.
        prompt = srt_review.build_ai_review_prompt(
            norm,
            raw_cues=[{"index": 1, "start_ms": 0, "end_ms": 500, "text": "原句"}],
            style_note="Tự nhiên",
        )
        self.assertIn("raw_cues_sample", prompt)
        fenced = '```json\n{"edits": ["bad", {"index": true, "text": "x"}, {"index": 1, "text": "a\\u0007b"}, {"index": 1, "text": "Câu sửa mới"}], "appended_cues": ["bad", {"start_ms": true, "end_ms": 10, "text": "x"}, {"start_ms": 1, "end_ms": 0, "text": "x"}, {"start_ms": 3605000, "end_ms": 3609000, "text": "中文"}], "notes": ["ok"]}\n```'
        parsed = srt_review.parse_ai_review_response(fenced, norm)
        self.assertEqual(parsed["cues"][0]["text"], "Câu sửa mới")
        self.assertEqual(parsed["appended"], [])

        prose = 'Kết quả rà soát: {"edits": [], "appended_cues": [], "notes": []}'
        self.assertEqual(srt_review.parse_ai_review_response(prose, norm)["changes"], [])
        for bad_json in ("", "no json here", '{"edits": "not-a-list", "appended_cues": []}'):
            with self.assertRaises(ValueError):
                srt_review.parse_ai_review_response(bad_json, norm)


class SrtReviewCliTests(unittest.TestCase):
    def test_cli_dry_run_never_overwrites_and_apply_writes_with_backup(self):
        with tempfile.TemporaryDirectory(prefix="vietsub-review-cli-") as tmp:
            root = Path(tmp)
            srt_path = root / "demo.vi.srt"
            original = "1\n00:00:00,500 --> 00:00:02,500\nanh ấy đi rồi.\n\n2\n00:00:03,000 --> 00:00:04,500\nhaha!\n"
            srt_path.write_text(original, encoding="utf-8")

            stdout = io.StringIO()
            with patch("sys.stdout", stdout):
                code = review_cli.run_cli([str(srt_path), "--pronoun", "anh ấy=cô ấy", "--json"])
            self.assertEqual(code, 0)
            payload = json.loads(stdout.getvalue())
            self.assertTrue(payload["dry_run"])
            self.assertFalse(payload["applied"])
            self.assertEqual(payload["cues"][0]["text"], "Cô ấy đi rồi.")
            self.assertEqual(srt_path.read_text(encoding="utf-8"), original)

            stdout2 = io.StringIO()
            with patch("sys.stdout", stdout2):
                code = review_cli.run_cli([str(srt_path), "--pronoun", "anh ấy=cô ấy", "--apply", "--json"])
            self.assertEqual(code, 0)
            payload2 = json.loads(stdout2.getvalue())
            self.assertTrue(payload2["applied"])
            saved = srt_utils.read_srt_file(str(srt_path))
            self.assertEqual(saved[0]["text"], "Cô ấy đi rồi.")
            self.assertTrue(Path(srt_utils.backup_path_for(str(srt_path))).is_file())


class SrtReviewApiTests(unittest.TestCase):
    JOB = "job-srt-review-1"

    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="vietsub-srt-review-api-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.project = self.root / "project"
        self.project.mkdir()
        (self.project / "demo.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
        self.raw = self.project / "demo.raw.srt"
        self.vi = self.project / "demo.vi.srt"
        self.raw.write_text(
            "1\n00:00:00,500 --> 00:00:02,000\n她来了\n\n"
            "2\n00:05:00,500 --> 00:05:11,500\n她终于说出了真相\n",
            encoding="utf-8",
        )
        self.vi.write_text("1\n00:00:00,500 --> 00:00:02,000\nanh ấy đã đến.\n", encoding="utf-8")
        (self.root / "config").mkdir()
        job = {
            "id": self.JOB, "status": "success", "result_ready": True, "video_id": "v1",
            "source_url": "", "project_name": "demo",
            "result": {
                "project_name": "demo", "project_dir": str(self.project),
                "video": str(self.project / "demo.mp4"),
                "raw_srt": str(self.raw), "translated_srt": str(self.vi),
            },
        }
        self.enterContext(patch.dict(app.app.config, TESTING=True))
        self.enterContext(patch.object(app, "CONFIG_DIR", str(self.root / "config")))
        self.enterContext(patch.object(app, "workflow_jobs", [job]))
        self.enterContext(patch.object(app, "current_job_id", None))
        self.enterContext(patch.object(app, "prefetch_job_id", None))
        self.enterContext(patch.object(app, "log_to_app"))
        self.client = app.app.test_client()
        self.url = f"/api/editor/projects/{self.JOB}/srt/review"

    def test_review_local_dry_run_and_save(self):
        before = self.vi.read_text(encoding="utf-8")
        res = self.client.post(self.url, json={"pronoun_map": {"anh ấy": "cô ấy"}})
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        data = res.get_json()
        self.assertTrue(data["dry_run"])
        self.assertFalse(data["saved"])
        self.assertEqual(data["cues"][0]["text"], "Cô ấy đã đến.")
        self.assertEqual(self.vi.read_text(encoding="utf-8"), before)

        res2 = self.client.post(self.url, json={"pronoun_map": {"anh ấy": "cô ấy"}, "save": True})
        self.assertEqual(res2.status_code, 200, res2.get_data(as_text=True))
        self.assertTrue(res2.get_json()["saved"])
        saved = srt_utils.read_srt_file(str(self.vi))
        self.assertEqual(saved[0]["text"], "Cô ấy đã đến.")

    def test_review_ai_mode_rejects_notebook_and_redacts_errors(self):
        with patch.object(app, "get_translation_runtime_config", return_value={"provider": "notebook"}):
            res = self.client.post(self.url, json={"use_ai": True})
        self.assertEqual(res.status_code, 400)
        self.assertIn("API", res.get_json()["error"])

        runtime_cfg = {"provider": "deepseek", "label": "DeepSeek", "model": "deepseek-chat", "api_key": "sk-secret-1234567890"}
        with patch.object(app, "get_translation_runtime_config", return_value=runtime_cfg), \
             patch.object(app, "call_openai_compatible_api", side_effect=app.TranslationApiError("failed Bearer sk-secret-1234567890")):
            res = self.client.post(self.url, json={"use_ai": True})
        self.assertEqual(res.status_code, 502)
        self.assertNotIn("sk-secret-1234567890", res.get_json()["error"])

    def test_review_ai_mode_returns_preview_with_appended_tail(self):
        runtime_cfg = {"provider": "deepseek", "label": "DeepSeek", "model": "deepseek-chat", "api_key": "sk-test"}
        ai_json = json.dumps({
            "edits": [{"index": 1, "text": "Cô ấy đã đến.", "reason": "Nhân vật nữ"}],
            "appended_cues": [{"start_ms": 300500, "end_ms": 311500, "text": "Cô cuối cùng đã nói ra sự thật.", "reason": "Bổ sung đoạn cuối"}],
            "notes": ["Đã sửa đại từ và thêm đoạn cuối."],
        }, ensure_ascii=False)
        with patch.object(app, "get_translation_runtime_config", return_value=runtime_cfg), \
             patch.object(app, "call_openai_compatible_api", return_value=ai_json):
            res = self.client.post(self.url, json={"use_ai": True, "context_note": "Nhân vật chính là nữ"})
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        data = res.get_json()
        self.assertTrue(data["dry_run"])
        self.assertTrue(data["used_ai"])
        self.assertEqual(len(data["cues"]), 2)
        self.assertEqual(data["cues"][0]["text"], "Cô ấy đã đến.")
        self.assertEqual(data["cues"][1]["text"], "Cô cuối cùng đã nói ra sự thật.")
        self.assertEqual(len(data["appended"]), 1)

    def test_video_duration_probe_passes_video_path_before_ffprobe_in_api_and_cli(self):
        # Regression: probe_media takes (path, ffprobe), never (ffprobe, path).
        video_file = str(self.project / "demo.mp4")
        self.raw.unlink()
        seen_calls = []

        def fake_probe(path, ffprobe):
            seen_calls.append((path, ffprobe))
            return {"duration": 312.0}

        with (
            patch.object(app, "resolve_ffprobe_executable", return_value="fake-ffprobe"),
            patch("vietsub.editor.renderer.probe_media", side_effect=fake_probe),
        ):
            res = self.client.post(self.url, json={"use_ai": False})
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        self.assertEqual(seen_calls, [(video_file, "fake-ffprobe")])
        tail = res.get_json()["diagnostics"]["missing_tail"]
        self.assertIsNotNone(tail)
        self.assertEqual(tail["video_duration_ms"], 312000)

        cli_calls = []

        def fake_cli_probe(path, ffprobe):
            cli_calls.append((path, ffprobe))
            return {"duration": 312.0}

        with (
            patch("tools.review_srt.shutil.which", return_value="fake-ffprobe"),
            patch("vietsub.editor.renderer.probe_media", side_effect=fake_cli_probe),
        ):
            duration_ms = review_cli._probe_video_duration_ms(video_file)
        self.assertEqual(duration_ms, 312000)
        self.assertEqual(cli_calls, [(video_file, "fake-ffprobe")])


if __name__ == "__main__":
    unittest.main()
