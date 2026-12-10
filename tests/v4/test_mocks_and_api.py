"""Tests for v4 stub interfaces, deterministic mocks, InMemoryEventBus and Mock HTTP/SSE API."""
from __future__ import annotations

import unittest
from typing import Any

from vietsub.v4.contracts import InMemoryEventBus, V4Event
from vietsub.v4.interfaces import (
    IContinuityMemoryManager,
    IDynamicMaskBuilder,
    IHybridAudioMixer,
    IMultiVoiceTtsEngine,
    IMultiZoneOcrEngine,
    IProjectV4Repository,
    IQcAnalyzer,
    IQcAutoFixer,
    ISemanticLineBreaker,
    ISeriesProfileRepository,
    ISpeakerDiarizer,
    IStylePresetRepository,
    ISubtitleRendererV4,
    IVocalIsolator,
)
from vietsub.v4.mocks import (
    create_mock_registry,
    sample_project_v4,
    sample_series_profile_v4,
    sample_style_preset_v4,
    sample_v3_manifest,
)
from vietsub.v4.mocks.server import API_TOKEN_HEADER, create_mock_app


class InterfaceAndEventBusTests(unittest.TestCase):
    def test_mock_registry_implements_all_frozen_abcs(self) -> None:
        reg = create_mock_registry(seed_demo=True)
        self.assertIsInstance(reg.projects, IProjectV4Repository)
        self.assertIsInstance(reg.series_profiles, ISeriesProfileRepository)
        self.assertIsInstance(reg.style_presets, IStylePresetRepository)
        self.assertIsInstance(reg.ocr_engine, IMultiZoneOcrEngine)
        self.assertIsInstance(reg.mask_builder, IDynamicMaskBuilder)
        self.assertIsInstance(reg.line_breaker, ISemanticLineBreaker)
        self.assertIsInstance(reg.renderer, ISubtitleRendererV4)
        self.assertIsInstance(reg.diarizer, ISpeakerDiarizer)
        self.assertIsInstance(reg.vocal_isolator, IVocalIsolator)
        self.assertIsInstance(reg.tts_engine, IMultiVoiceTtsEngine)
        self.assertIsInstance(reg.audio_mixer, IHybridAudioMixer)
        self.assertIsInstance(reg.qc_analyzer, IQcAnalyzer)
        self.assertIsInstance(reg.qc_fixer, IQcAutoFixer)
        self.assertIsInstance(reg.continuity_manager, IContinuityMemoryManager)

    def test_in_memory_event_bus_publish_history_and_subscribers(self) -> None:
        bus = InMemoryEventBus(capacity=10)
        received: list[V4Event] = []
        bus.subscribe(received.append)

        e1 = bus.publish("v4.visual.progress", "p1", stage="ocr", progress_pct=50.0, message="half")
        e2 = bus.publish("v4.audio.progress", "p2", stage="tts", progress_pct=80.0, message="almost")
        self.assertEqual((e1.seq, e2.seq), (1, 2))
        self.assertEqual(len(received), 2)
        self.assertEqual([e.seq for e in bus.history(after_seq=0, project_id="p1")], [1])
        self.assertEqual([e.seq for e in bus.history(after_seq=1)], [2])

        bus.unsubscribe(received.append)
        bus.publish("v4.qc.completed", "p1", progress_pct=100.0)
        self.assertEqual(len(received), 2)


class MockHttpApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.token = "test-v4-secret-token"
        self.app = create_mock_app(seed_demo=True, api_token=self.token)
        self.client = self.app.test_client()
        self.headers = {API_TOKEN_HEADER: self.token}

    def test_token_guard_and_health(self) -> None:
        denied = self.client.get("/api/v4/health")
        self.assertEqual(denied.status_code, 403)

        ok = self.client.get("/api/v4/health", headers=self.headers)
        self.assertEqual(ok.status_code, 200)
        body: dict[str, Any] = ok.get_json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["schema_version"], "4.0")
        self.assertEqual(body["projects"], 1)

    def test_projects_crud_partial_updates_and_v3_migration(self) -> None:
        listed = self.client.get("/api/v4/projects", headers=self.headers)
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.get_json()["total"], 1)

        # Create via v3 migration
        manifest, raw_cues, vi_cues = sample_v3_manifest()
        created = self.client.post(
            "/api/v4/projects",
            headers=self.headers,
            json={"migrate_from_v3_manifest": manifest, "raw_cues": raw_cues, "translated_cues": vi_cues},
        )
        self.assertEqual(created.status_code, 201)
        pid = created.get_json()["project"]["project_id"]

        # Invalid payload -> 400
        bad = self.client.post("/api/v4/projects", headers=self.headers, json={"project_id": "x", "version": "9.0"})
        self.assertEqual(bad.status_code, 400)

        # Partial updates: zones, voice-cast, style, cues
        zones_resp = self.client.put(
            f"/api/v4/projects/{pid}/zones",
            headers=self.headers,
            json={"ocr_zones": [sample_project_v4().ocr_zones[0].to_dict()]},
        )
        self.assertEqual(zones_resp.status_code, 200)

        vc_resp = self.client.put(
            f"/api/v4/projects/{pid}/voice-cast",
            headers=self.headers,
            json={"audio_config": sample_project_v4().audio_config.to_dict()},
        )
        self.assertEqual(vc_resp.status_code, 200)

        style_resp = self.client.put(
            f"/api/v4/projects/{pid}/style",
            headers=self.headers,
            json={"subtitle_style_preset": sample_project_v4().subtitle_style_preset.to_dict()},
        )
        self.assertEqual(style_resp.status_code, 200)

        cues_resp = self.client.patch(
            f"/api/v4/projects/{pid}/cues",
            headers=self.headers,
            json={"cues": [cue.to_dict() for cue in sample_project_v4().cues]},
        )
        self.assertEqual(cues_resp.status_code, 200)
        self.assertEqual(len(cues_resp.get_json()["cues"]), 3)

        deleted = self.client.delete(f"/api/v4/projects/{pid}", headers=self.headers)
        self.assertEqual(deleted.status_code, 200)
        missing = self.client.get(f"/api/v4/projects/{pid}", headers=self.headers)
        self.assertEqual(missing.status_code, 404)

    def test_visual_audio_qc_pipelines_and_sse_events(self) -> None:
        pid = "proj_demo_ep01"

        self.assertEqual(self.client.post(f"/api/v4/projects/{pid}/visual/ocr", headers=self.headers, json={}).status_code, 202)
        mask = self.client.post(f"/api/v4/projects/{pid}/visual/mask-preview", headers=self.headers, json={})
        self.assertEqual(mask.status_code, 200)
        self.assertEqual(mask.get_json()["active_zone_count"], 2)

        # Seed rich cues back then test format + audio + qc + autofix + render
        proj = sample_project_v4(pid)
        proj.cues[0].formatted_lines = []
        proj.cues[0].tts.speed_ratio = 1.6
        self.assertEqual(self.client.put(f"/api/v4/projects/{pid}", headers=self.headers, json=proj.to_dict()).status_code, 200)

        self.assertEqual(self.client.post(f"/api/v4/projects/{pid}/audio/diarize", headers=self.headers, json={}).status_code, 202)
        self.assertEqual(self.client.post(f"/api/v4/projects/{pid}/audio/isolate-vocals", headers=self.headers, json={}).status_code, 202)
        self.assertEqual(self.client.post(f"/api/v4/projects/{pid}/audio/synthesize-tts", headers=self.headers, json={}).status_code, 202)
        self.assertEqual(self.client.post(f"/api/v4/projects/{pid}/audio/mix", headers=self.headers, json={}).status_code, 202)

        # Re-introduce auto-fixable issues and test QC + AutoFix
        self.assertEqual(self.client.put(f"/api/v4/projects/{pid}", headers=self.headers, json=proj.to_dict()).status_code, 200)
        qc = self.client.post(f"/api/v4/projects/{pid}/qc/analyze", headers=self.headers, json={})
        self.assertEqual(qc.status_code, 200)
        issues = qc.get_json()["qc_report"]["issues"]
        self.assertGreaterEqual(len(issues), 2)

        fixed = self.client.post(f"/api/v4/projects/{pid}/qc/autofix", headers=self.headers, json={"issue_ids": None})
        self.assertEqual(fixed.status_code, 200)
        self.assertGreaterEqual(len(fixed.get_json()["fixed_issue_ids"]), 2)

        fmt = self.client.post(f"/api/v4/projects/{pid}/visual/format-subtitles", headers=self.headers, json={})
        self.assertEqual(fmt.status_code, 200)

        render = self.client.post(f"/api/v4/projects/{pid}/visual/render", headers=self.headers, json={})
        self.assertEqual(render.status_code, 202)
        self.assertEqual(render.get_json()["render_state"]["status"], "success")

        sse = self.client.get(f"/api/v4/events?project_id={pid}&after_seq=0&once=1", headers=self.headers)
        self.assertEqual(sse.status_code, 200)
        self.assertIn("text/event-stream", sse.content_type)
        text = sse.get_data(as_text=True)
        self.assertIn("event: v4.hello", text)
        self.assertIn("event: v4.render.completed", text)

    def test_series_profiles_and_style_presets_endpoints(self) -> None:
        series = sample_series_profile_v4("series_new")
        created = self.client.post("/api/v4/series-profiles", headers=self.headers, json=series.to_dict())
        self.assertEqual(created.status_code, 201)

        applied = self.client.post("/api/v4/series-profiles/series_new/apply/proj_demo_ep01", headers=self.headers, json={})
        self.assertEqual(applied.status_code, 200)
        self.assertEqual(applied.get_json()["project"]["series_profile_id"], "series_new")

        synced = self.client.post(
            "/api/v4/series-profiles/series_new/continuity/sync",
            headers=self.headers,
            json={"project_id": "proj_demo_ep01"},
        )
        self.assertEqual(synced.status_code, 200)
        self.assertLessEqual(len(synced.get_json()["series_profile"]["continuity_memory"]["episode_summaries"]), 10)

        exported = self.client.get("/api/v4/style-presets/preset_donghua_gold/export", headers=self.headers)
        self.assertEqual(exported.status_code, 200)
        imported_payload = exported.get_json()
        imported_payload["preset_id"] = "preset_imported"
        imported = self.client.post("/api/v4/style-presets/import", headers=self.headers, json=imported_payload)
        self.assertEqual(imported.status_code, 201)
        self.assertEqual(imported.get_json()["style_preset"]["preset_id"], "preset_imported")

        # Verify CRUD delete works
        preset2 = sample_style_preset_v4("preset_tmp")
        self.assertEqual(self.client.post("/api/v4/style-presets", headers=self.headers, json=preset2.to_dict()).status_code, 201)
        self.assertEqual(self.client.delete("/api/v4/style-presets/preset_tmp", headers=self.headers).status_code, 200)


if __name__ == "__main__":
    unittest.main()
