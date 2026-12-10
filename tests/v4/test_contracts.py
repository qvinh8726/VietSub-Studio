"""Exhaustive validation, serialization and round-trip tests for v4 frozen contracts."""
from __future__ import annotations

import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from vietsub.v4.contracts import (
    DEFAULT_OUTPUT_NAME_TEMPLATE,
    MAX_EPISODE_SUMMARIES,
    SCHEMA_VERSION,
    STYLE_PRESET_FORMAT,
    AudioConfig,
    BlurZone,
    ContinuityMemory,
    ContractValidationError,
    CueTtsState,
    CueV4,
    EpisodeSummary,
    KeywordHighlight,
    OcrZone,
    ProjectV4,
    QcIssue,
    QcReport,
    RenderState,
    SafeZone,
    SeriesProfileV4,
    StylePresetFileV4,
    SubtitleStylePreset,
    V4Event,
    VideoMeta,
)
from vietsub.v4.mocks.fixtures import (
    sample_project_v4,
    sample_series_profile_v4,
    sample_style_preset_v4,
)


class ProjectV4ContractTests(unittest.TestCase):
    def test_project_dict_json_and_atomic_file_round_trip(self) -> None:
        original = sample_project_v4()
        encoded_dict = original.to_dict()
        self.assertEqual(encoded_dict["version"], SCHEMA_VERSION)
        self.assertEqual(ProjectV4.from_dict(encoded_dict), original)

        raw_json = original.to_json()
        self.assertEqual(ProjectV4.from_json(raw_json), original)

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "project.vss.json"
            saved_path = original.save(target)
            self.assertEqual(Path(saved_path), target)
            loaded = ProjectV4.load(target)
            self.assertEqual(loaded, original)

    def test_project_rejects_wrong_version_unknown_keys_and_duplicate_json_keys(self) -> None:
        data = sample_project_v4().to_dict()

        bad_version = copy.deepcopy(data)
        bad_version["version"] = "5.0"
        with self.assertRaises(ContractValidationError):
            ProjectV4.from_dict(bad_version)

        extra_field = copy.deepcopy(data)
        extra_field["unexpected_field"] = 123
        with self.assertRaises(ContractValidationError):
            ProjectV4.from_dict(extra_field)

        dup_json = '{"project_id": "p1", "project_id": "p2", "version": "4.0"}'
        with self.assertRaises(ContractValidationError):
            ProjectV4.from_json(dup_json)

        nan_json = '{"project_id": "p1", "version": "4.0", "video_meta": {"fps": NaN}}'
        with self.assertRaises(ContractValidationError):
            ProjectV4.from_json(nan_json)

    def test_project_rejects_invalid_booleans_boxes_bboxes_colors_and_timing(self) -> None:
        with self.assertRaises(ContractValidationError):
            VideoMeta.from_dict({"width": True})

        with self.assertRaises(ContractValidationError):
            VideoMeta.from_dict({"audio_sample_rate": 4000})

        with self.assertRaises(ContractValidationError):
            OcrZone.from_dict({"id": "z1", "x": 0.6, "y": 0.1, "w": 0.5, "h": 0.2})

        with self.assertRaises(ContractValidationError):
            OcrZone.from_dict({"id": "z1", "x": 0.1, "y": 0.1, "w": 0.0, "h": 0.2})

        with self.assertRaises(ContractValidationError):
            BlurZone.from_dict({"id": "b1", "x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2, "mode": "magic"})

        with self.assertRaises(ContractValidationError):
            BlurZone.from_dict({"id": "b1", "x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2, "solid_color": "red"})

        with self.assertRaises(ContractValidationError):
            CueV4.from_dict({"id": "c1", "index": 1, "start_ms": 2000, "end_ms": 1000})

        for bad_bbox in ([10, 20, 30], [-1, 0, 10, 10], [0, 0, 0, 10], [True, 0, 10, 10]):
            with self.assertRaises(ContractValidationError):
                CueV4.from_dict({"id": "c1", "index": 1, "start_ms": 0, "end_ms": 1000, "ocr_bboxes": [bad_bbox]})

        with self.assertRaises(ContractValidationError):
            KeywordHighlight.from_dict({"word": "test", "start_char": 5, "end_char": 2})

        with self.assertRaises(ContractValidationError):
            CueTtsState.from_dict({"status": "unknown_status"})

    def test_project_rejects_duplicate_ids_and_indices(self) -> None:
        proj = sample_project_v4()
        dup_zone = copy.deepcopy(proj.to_dict())
        dup_zone["ocr_zones"].append(copy.deepcopy(dup_zone["ocr_zones"][0]))
        with self.assertRaises(ContractValidationError):
            ProjectV4.from_dict(dup_zone)

        dup_cue = copy.deepcopy(proj.to_dict())
        dup_cue["cues"][1]["id"] = dup_cue["cues"][0]["id"]
        with self.assertRaises(ContractValidationError):
            ProjectV4.from_dict(dup_cue)

        dup_idx = copy.deepcopy(proj.to_dict())
        dup_idx["cues"][1]["index"] = dup_idx["cues"][0]["index"]
        with self.assertRaises(ContractValidationError):
            ProjectV4.from_dict(dup_idx)

    def test_style_audio_qc_and_render_bounds(self) -> None:
        with self.assertRaises(ContractValidationError):
            SubtitleStylePreset.from_dict({"alignment": 0})
        with self.assertRaises(ContractValidationError):
            SubtitleStylePreset.from_dict({"alignment": 10})
        with self.assertRaises(ContractValidationError):
            SafeZone.from_dict({"top_pct": 0.46, "bottom_pct": 0.1})
        with self.assertRaises(ContractValidationError):
            AudioConfig.from_dict({"target_lufs": -2.0})
        with self.assertRaises(ContractValidationError):
            AudioConfig.from_dict({"max_tts_speed": 2.5})
        with self.assertRaises(ContractValidationError):
            AudioConfig.from_dict({"ducking_db": 3.0})
        with self.assertRaises(ContractValidationError):
            AudioConfig.from_dict({"model_name": "../evil.onnx"})
        with self.assertRaises(ContractValidationError):
            QcReport.from_dict({"score": 105.0})
        with self.assertRaises(ContractValidationError):
            QcIssue.from_dict({"id": "i1", "severity": "fatal", "code": "X", "message": "bad"})
        with self.assertRaises(ContractValidationError):
            RenderState.from_dict({"progress_pct": 120.0})

        style = SubtitleStylePreset.from_dict({"primary_color": "#ABCDEF"})
        self.assertEqual(style.primary_color, "#abcdef")

    def test_refuses_symlinks_on_load_and_save(self) -> None:
        proj = sample_project_v4()
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "project.vss.json"
            proj.save(target)
            with patch.object(os.path, "islink", return_value=True):
                with self.assertRaises(ContractValidationError):
                    ProjectV4.load(target)
                with self.assertRaises(ContractValidationError):
                    proj.save(target)


class SeriesProfileAndStylePresetTests(unittest.TestCase):
    def test_series_profile_round_trip_and_default_template(self) -> None:
        profile = sample_series_profile_v4()
        self.assertEqual(profile.output_name_template, DEFAULT_OUTPUT_NAME_TEMPLATE)
        self.assertEqual(SeriesProfileV4.from_json(profile.to_json()), profile)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "series_profile.json"
            profile.save(path)
            self.assertEqual(SeriesProfileV4.load(path), profile)

        filename = profile.render_output_filename(12, 'Hẹn ước: "Ba/Năm"?')
        self.assertTrue(filename.endswith(".mp4"))
        self.assertNotIn(":", filename)
        self.assertNotIn("/", filename)
        self.assertNotIn("?", filename)
        self.assertIn("Tap12", filename)

    def test_series_profile_enforces_max_10_episode_summaries(self) -> None:
        summaries = [
            EpisodeSummary(episode_number=ep, title=f"Ep {ep}", summary=f"Summary {ep}")
            for ep in range(1, MAX_EPISODE_SUMMARIES + 2)
        ]
        with self.assertRaises(ContractValidationError):
            ContinuityMemory(episode_summaries=summaries).validate()

        memory = ContinuityMemory()
        for ep in range(1, 15):
            memory = memory.record_episode_summary(
                EpisodeSummary(episode_number=ep, title=f"Ep {ep}", summary=f"Summary {ep}")
            )
        self.assertEqual(len(memory.episode_summaries), MAX_EPISODE_SUMMARIES)
        self.assertEqual([item.episode_number for item in memory.episode_summaries], list(range(5, 15)))

        # Upsert existing episode without growing beyond 10
        memory = memory.record_episode_summary(EpisodeSummary(episode_number=10, title="Updated", summary="New"))
        self.assertEqual(len(memory.episode_summaries), MAX_EPISODE_SUMMARIES)
        ep10 = next(item for item in memory.episode_summaries if item.episode_number == 10)
        self.assertEqual(ep10.title, "Updated")

    def test_series_profile_rejects_bad_template_and_duplicate_glossary(self) -> None:
        data = sample_series_profile_v4().to_dict()
        bad_tpl = copy.deepcopy(data)
        bad_tpl["output_name_template"] = "{series}_{unknown}.mp4"
        with self.assertRaises(ContractValidationError):
            SeriesProfileV4.from_dict(bad_tpl)

        bad_ext = copy.deepcopy(data)
        bad_ext["output_name_template"] = "{series}_Tap{ep}.exe"
        with self.assertRaises(ContractValidationError):
            SeriesProfileV4.from_dict(bad_ext)

        dup_gloss = copy.deepcopy(data)
        dup_gloss["glossary"].append({"source": "萧炎", "target": "Khác"})
        with self.assertRaises(ContractValidationError):
            SeriesProfileV4.from_dict(dup_gloss)

    def test_style_preset_round_trip_and_format_validation(self) -> None:
        preset = sample_style_preset_v4()
        self.assertEqual(preset.format, STYLE_PRESET_FORMAT)
        self.assertEqual(StylePresetFileV4.from_json(preset.to_json()), preset)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "style_preset.json"
            preset.save(path)
            self.assertEqual(StylePresetFileV4.load(path), preset)

        bad_format = preset.to_dict()
        bad_format["format"] = "something-else"
        with self.assertRaises(ContractValidationError):
            StylePresetFileV4.from_dict(bad_format)

    def test_v4_event_round_trip_and_sse_format(self) -> None:
        event = V4Event(
            seq=7,
            event_type="v4.render.progress",
            project_id="proj_1",
            task_id="task_9",
            stage="render",
            progress_pct=42.5,
            message="Encoding",
            payload={"fps": 120.0},
            timestamp="2026-12-10T10:00:00+0000",
        )
        self.assertEqual(V4Event.from_dict(event.to_dict()), event)
        sse_text = event.to_sse()
        self.assertIn("id: 7\n", sse_text)
        self.assertIn("event: v4.render.progress\n", sse_text)
        data_line = next(line for line in sse_text.splitlines() if line.startswith("data: "))
        self.assertEqual(json.loads(data_line[6:])["progress_pct"], 42.5)

        with self.assertRaises(ContractValidationError):
            V4Event.from_dict({"seq": 1, "event_type": "v4.invalid", "project_id": "p"})


if __name__ == "__main__":
    unittest.main()
