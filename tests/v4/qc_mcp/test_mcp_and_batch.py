"""End-to-end JSON-RPC 2.0 tests for all v4_* MCP tools, resources, batch crash/resume & Flask routes."""
from __future__ import annotations

import json
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any

from flask import Flask

from vietsub.core.mcp import McpServer
from vietsub.v4.contracts.events import V4Event
from vietsub.v4.contracts.project import ProjectV4
from vietsub.v4.mocks.fixtures import sample_series_profile_v4, sample_style_preset_v4
from vietsub.v4.mocks.providers import create_mock_registry
from vietsub.v4.qc_mcp.batch_orchestrator import (
    BATCH_STAGES,
    BatchItemState,
    build_unique_output_path,
)
from vietsub.v4.qc_mcp.providers import CallableLlmProvider
from vietsub.v4.qc_mcp.routes import create_qc_mcp_blueprint
from vietsub.v4.qc_mcp.storage import BatchCheckpointStore
from vietsub.v4.qc_mcp.tools_v4 import (
    create_v4_mcp_server,
    create_v4_qc_mcp_registry,
    register_v4_tools,
)


def _rpc_call(server: McpServer, method: str, params: dict[str, Any] | None = None, req_id: int = 1) -> dict[str, Any]:
    raw = json.dumps({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}, ensure_ascii=False)
    reply = server.handle_json_text(raw)
    if reply is None:
        raise AssertionError("Expected JSON-RPC reply, got None")
    return json.loads(reply)


def _call_tool(server: McpServer, name: str, arguments: dict[str, Any] | None = None, req_id: int = 1) -> dict[str, Any]:
    resp = _rpc_call(server, "tools/call", {"name": name, "arguments": arguments or {}}, req_id=req_id)
    if "error" in resp:
        raise AssertionError(f"JSON-RPC error calling {name}: {resp['error']}")
    result: dict[str, Any] = resp["result"]
    if result.get("isError"):
        raise AssertionError(f"Tool {name} returned isError=True: {result['content']}")
    return result["structuredContent"]


class McpV4ToolsAndBatchTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_all_mcp_v4_tools_and_resources_via_json_rpc(self) -> None:
        def fake_llm(system_prompt: str, user_prompt: str) -> str:
            if "voice_cast" in system_prompt:
                return json.dumps(
                    {
                        "voice_cast": {
                            "SPK_03": {"voice_id": "vi-VN-HoaiMyNeural", "provider": "edge_tts", "pitch": 1.0, "rate": 1.0}
                        }
                    }
                )
            if "repairs" in user_prompt:
                return json.dumps(
                    {
                        "repairs": [
                            {"cue_id": "cue_0001", "translated_text": "Ba mươi năm Hà Đông, ba mươi năm Hà Tây!"},
                            {"cue_id": "cue_0002", "translated_text": "Tiêu Viêm vận chuyển Đấu Khí!"},
                        ]
                    },
                    ensure_ascii=False,
                )
            return json.dumps({"characters": [], "pronoun_matrix": [], "episode_summary": "Tóm tắt tập 1.", "key_events": []})

        registry = create_mock_registry(seed_demo=True)
        server, runtime = create_v4_mcp_server(
            registry,
            llm_provider=CallableLlmProvider(fake_llm),
            checkpoint_dir=self.root / "checkpoints",
            verify_tts_files=False,
        )

        # 1. Protocol initialize + tools/list + resources/list
        init = _rpc_call(server, "initialize", {"protocolVersion": "2025-03-26"})
        self.assertEqual(init["result"]["serverInfo"]["name"], "vietsub-studio-v4")

        tools_list = _rpc_call(server, "tools/list")["result"]["tools"]
        tool_names = {tool["name"] for tool in tools_list}
        for required_tool in (
            "v4_manage_series_profile",
            "v4_review_srt",
            "v4_cast_voices",
            "v4_qc_inspect",
            "v4_auto_fix_qc",
            "v4_batch_render",
            "v4_get_job_status",
            "v4_cancel_job",
            "v4_project_list",
            "v4_series_list",
            "v4_style_list",
        ):
            self.assertIn(required_tool, tool_names)

        resources = _rpc_call(server, "resources/list")["result"]["resources"]
        uris = {r["uri"] for r in resources}
        self.assertTrue({"vietsub://v4/projects", "vietsub://v4/series-profiles", "vietsub://v4/style-presets", "vietsub://v4/batch-jobs"} <= uris)
        res_read = _rpc_call(server, "resources/read", {"uri": "vietsub://v4/projects"})
        self.assertIn("proj_demo_ep01", res_read["result"]["contents"][0]["text"])

        # 2. v4_manage_series_profile: list, create, get (with context), update, extract_continuity, delete
        listed = _call_tool(server, "v4_manage_series_profile", {"action": "list"})
        self.assertEqual(listed["total"], 1)

        new_profile = sample_series_profile_v4("series_test_crud").to_dict()
        new_profile["series_name"] = "Phàm Nhân Tu Tiên"
        created = _call_tool(server, "v4_manage_series_profile", {"action": "create", "profile": new_profile})
        self.assertEqual(created["series_profile"]["profile_id"], "series_test_crud")

        fetched = _call_tool(
            server,
            "v4_manage_series_profile",
            {"action": "get", "profile_id": "series_test_crud", "include_context": True, "max_tokens": 1200},
        )
        self.assertIn("translation_context", fetched)
        self.assertIn("Phàm Nhân Tu Tiên", fetched["translation_context"])

        new_profile["style_note"] = "Gọn gàng sắc bén."
        updated_prof = _call_tool(
            server,
            "v4_manage_series_profile",
            {"action": "update", "profile_id": "series_test_crud", "profile": new_profile},
        )
        self.assertEqual(updated_prof["series_profile"]["style_note"], "Gọn gàng sắc bén.")

        extracted = _call_tool(
            server,
            "v4_manage_series_profile",
            {"action": "extract_continuity", "profile_id": "series_doupo", "project_id": "proj_demo_ep01"},
        )
        self.assertIn("translation_context", extracted)

        deleted = _call_tool(server, "v4_manage_series_profile", {"action": "delete", "profile_id": "series_test_crud"})
        self.assertTrue(deleted["deleted"])

        # 3. Inject defects into proj_demo_ep01 then test v4_review_srt (report_only vs apply_fixes)
        proj = registry.projects.get("proj_demo_ep01")
        self.assertIsNotNone(proj)
        if proj is None:
            return
        proj.cues[0].translated_text = "ba mươi năm 河东，ba mươi năm Hà Tây！"
        proj.cues[1].raw_text = "萧炎运转斗气！"
        proj.cues[1].translated_text = "Tiêu Viêm vận chuyển nội lực dài quá mức cho phép!"
        proj.cues[1].tts.speed_ratio = 1.75
        proj.cues[2].speaker_id = "SPK_03"
        proj.cues[2].character_name = "Huân Nhi"
        registry.projects.save(proj)

        report_only = _call_tool(server, "v4_review_srt", {"project_id": "proj_demo_ep01", "mode": "report_only"})
        self.assertFalse(report_only["applied"])
        self.assertGreaterEqual(report_only["change_count"], 1)

        applied_srt = _call_tool(server, "v4_review_srt", {"project_id": "proj_demo_ep01", "mode": "apply_fixes"})
        self.assertTrue(applied_srt["applied"])

        # 4. v4_cast_voices (diarization + series inheritance + LLM cast for SPK_03 + manual override)
        cast_res = _call_tool(
            server,
            "v4_cast_voices",
            {
                "project_id": "proj_demo_ep01",
                "series_profile_id": "series_doupo",
                "run_diarization": True,
                "overrides": {
                    "SPK_01": {"voice_id": "custom_hero_voice", "provider": "edge_tts", "pitch": -0.5, "rate": 1.0}
                },
            },
        )
        self.assertIn("SPK_03", cast_res["llm_cast_speakers"])
        self.assertEqual(cast_res["voice_cast"]["SPK_01"]["voice_id"], "custom_hero_voice")

        # 5. v4_qc_inspect (single project & all_tabs) + v4_auto_fix_qc
        inspected_one = _call_tool(server, "v4_qc_inspect", {"project_id": "proj_demo_ep01", "verify_tts_files": False})
        self.assertFalse(inspected_one["passed"])
        inspected_all = _call_tool(server, "v4_qc_inspect", {"all_tabs": True, "verify_tts_files": False})
        self.assertEqual(inspected_all["inspected_count"], 1)

        fixed = _call_tool(server, "v4_auto_fix_qc", {"project_id": "proj_demo_ep01", "max_rounds": 2, "verify_tts_files": False})
        self.assertGreater(fixed["after_score"], fixed["before_score"])
        self.assertTrue(fixed["passed"])

        # 6. Architecture CRUD tools sanity
        self.assertEqual(_call_tool(server, "v4_project_list")["total"], 1)
        self.assertEqual(_call_tool(server, "v4_style_list")["total"], 1)
        exported_style = _call_tool(server, "v4_style_export", {"preset_id": "preset_donghua_gold"})
        exported_style["preset_id"] = "preset_copy"
        self.assertEqual(_call_tool(server, "v4_style_import", {"style_preset": exported_style})["style_preset"]["preset_id"], "preset_copy")

        # 7. Cancel job test on a paused batch
        gate = threading.Event()
        started = threading.Event()

        def blocking_hook(_job_id: str, _item: BatchItemState, stage: str) -> None:
            if stage == "audio":
                started.set()
                gate.wait(timeout=5.0)

        cancel_server, cancel_rt = create_v4_mcp_server(
            registry,
            checkpoint_dir=self.root / "cancel_ckpts",
            stage_hook=blocking_hook,
            verify_tts_files=False,
        )
        batch_resp = _call_tool(
            cancel_server,
            "v4_batch_render",
            {"tab_ids": ["proj_demo_ep01"], "output_dir": str(self.root / "cancel_out")},
        )
        self.assertTrue(started.wait(timeout=5.0))
        cancelled = _call_tool(cancel_server, "v4_cancel_job", {"job_id": batch_resp["job_id"]})
        self.assertEqual(cancelled["status"], "cancelled")
        gate.set()
        cancel_rt.batch_orchestrator.wait_for_job(batch_resp["job_id"], timeout=5.0)

        # Ensure runtime reference is used cleanly
        self.assertGreater(runtime.registry.event_bus.last_seq, 0)

    def test_batch_render_crash_at_ep2_of_3_then_resume_completes_3_of_3(self) -> None:
        # Prepare a real folder of 3 video files + persistent atomic stores!
        video_folder = self.root / "donghua_season1"
        video_folder.mkdir()
        for ep in (1, 2, 3):
            (video_folder / f"DouPo_Ep0{ep}_Raw.mp4").write_bytes(b"fake-mp4")

        out_dir = self.root / "exports"
        data_dir = self.root / "v4_data"
        ckpt_dir = self.root / "checkpoints"

        # Process 1: crashes on Episode 2 at stage "visual"
        registry_p1 = create_v4_qc_mcp_registry(data_dir, verify_tts_files=False)
        profile = sample_series_profile_v4("series_doupo")
        profile.continuity_memory.episode_summaries = []
        registry_p1.series_profiles.save(profile)

        executed_p1: list[tuple[int | None, str]] = []
        events_p1: list[V4Event] = []
        registry_p1.event_bus.subscribe(events_p1.append)

        def crash_on_ep2_visual(_job_id: str, item: BatchItemState, stage: str) -> None:
            executed_p1.append((item.episode_number, stage))
            if item.episode_number == 2 and stage == "visual":
                raise RuntimeError("Simulated power loss at episode 2 visual stage")

        server_p1 = McpServer(name="vietsub-v4-p1", version="4.0.0")
        rt_p1 = register_v4_tools(
            server_p1,
            registry_p1,
            checkpoint_dir=ckpt_dir,
            stage_hook=crash_on_ep2_visual,
            verify_tts_files=False,
        )

        # Start non-blocking batch via JSON-RPC 2.0
        started = _call_tool(
            server_p1,
            "v4_batch_render",
            {
                "folder_path": str(video_folder),
                "series_profile_id": "series_doupo",
                "output_dir": str(out_dir),
                "auto_fix_qc": True,
                "update_continuity": True,
            },
        )
        job_id = started["job_id"]
        self.assertTrue(job_id.startswith("batch_"))
        self.assertEqual(started["total_items"], 3)

        crashed_status = rt_p1.batch_orchestrator.wait_for_job(job_id, timeout=10.0)
        self.assertEqual(crashed_status["status"], "failed")
        self.assertEqual(crashed_status["completed_items"], 1)
        self.assertEqual(crashed_status["items"][0]["status"], "completed")
        self.assertEqual(crashed_status["items"][0]["completed_stages"], list(BATCH_STAGES))
        self.assertEqual(crashed_status["items"][1]["status"], "failed")
        self.assertEqual(crashed_status["items"][1]["completed_stages"], ["ingest", "audio"])
        self.assertEqual(crashed_status["items"][1]["current_stage"], "visual")
        self.assertEqual(crashed_status["items"][2]["status"], "pending")
        self.assertTrue(any(ev.event_type == "v4.error" and ev.stage == "visual" for ev in events_p1))

        # Process 2 (fresh restart reading atomic disk stores & checkpoint): resume job!
        registry_p2 = create_v4_qc_mcp_registry(data_dir, verify_tts_files=False)
        executed_p2: list[tuple[int | None, str]] = []
        events_p2: list[V4Event] = []
        registry_p2.event_bus.subscribe(events_p2.append)

        def record_p2(_job_id: str, item: BatchItemState, stage: str) -> None:
            executed_p2.append((item.episode_number, stage))

        server_p2 = McpServer(name="vietsub-v4-p2", version="4.0.0")
        rt_p2 = register_v4_tools(
            server_p2,
            registry_p2,
            checkpoint_dir=ckpt_dir,
            stage_hook=record_p2,
            verify_tts_files=False,
        )

        # Resume via MCP v4_batch_render(resume_job_id=...)
        resumed = _call_tool(server_p2, "v4_batch_render", {"resume_job_id": job_id})
        self.assertEqual(resumed["job_id"], job_id)
        final_status = rt_p2.batch_orchestrator.wait_for_job(job_id, timeout=10.0)
        polled = _call_tool(server_p2, "v4_get_job_status", {"job_id": job_id})
        self.assertEqual(polled["status"], "completed")
        self.assertEqual(final_status["completed_items"], 3)
        self.assertEqual(final_status["progress_pct"], 100.0)

        # Episode 1 MUST have been completely skipped on resume!
        ep1_stages_p2 = [stage for ep, stage in executed_p2 if ep == 1]
        self.assertEqual(ep1_stages_p2, [])
        # Episode 2 MUST resume at "visual" and NOT re-run "ingest" or "audio"!
        ep2_stages_p2 = [stage for ep, stage in executed_p2 if ep == 2]
        self.assertEqual(ep2_stages_p2, ["visual", "mux", "qc", "continuity"])
        # Episode 3 MUST run all 6 stages!
        ep3_stages_p2 = [stage for ep, stage in executed_p2 if ep == 3]
        self.assertEqual(ep3_stages_p2, list(BATCH_STAGES))

        # Verify Windows-safe output filenames & continuity updated for all 3 episodes
        for item in final_status["items"]:
            name = Path(item["output_path"]).name
            self.assertTrue(name.endswith(".mp4"))
            self.assertIn("Tap", name)
            self.assertFalse(any(ch in name for ch in '<>:"/\\|?*'))

        updated_series = registry_p2.series_profiles.get("series_doupo")
        self.assertIsNotNone(updated_series)
        if updated_series is not None:
            self.assertEqual([ep.episode_number for ep in updated_series.continuity_memory.episode_summaries], [1, 2, 3])

        self.assertTrue(any(ev.event_type == "v4.render.completed" and ev.stage == "batch" for ev in events_p2))

        # Verify collision-free Windows-safe filename helper
        reserved: set[str] = set()
        proj_win = ProjectV4(project_id="p_win", episode_number=5, project_name='CON: Battle <1>?*')
        p_a = build_unique_output_path(out_dir, profile, proj_win, reserved)
        p_b = build_unique_output_path(out_dir, profile, proj_win, reserved)
        self.assertNotEqual(p_a, p_b)
        self.assertTrue(Path(p_b).stem.endswith("_2"))

    def test_flask_qc_mcp_blueprint_endpoints(self) -> None:
        registry = create_mock_registry(seed_demo=True)
        _, runtime = create_v4_mcp_server(
            registry,
            checkpoint_dir=self.root / "flask_ckpts",
            verify_tts_files=False,
        )
        app = Flask(__name__)
        app.register_blueprint(create_qc_mcp_blueprint(runtime))
        client = app.test_client()

        qc_resp = client.post("/api/v4/projects/proj_demo_ep01/qc/analyze", json={})
        self.assertEqual(qc_resp.status_code, 200)
        self.assertIn("qc_report", qc_resp.get_json())

        fix_resp = client.post("/api/v4/projects/proj_demo_ep01/qc/autofix", json={"max_rounds": 1})
        self.assertEqual(fix_resp.status_code, 200)

        series_resp = client.get("/api/v4/series-profiles")
        self.assertEqual(series_resp.status_code, 200)
        self.assertEqual(series_resp.get_json()["total"], 1)

        sync_resp = client.post(
            "/api/v4/series-profiles/series_doupo/continuity/sync",
            json={"project_id": "proj_demo_ep01"},
        )
        self.assertEqual(sync_resp.status_code, 200)

        preset = sample_style_preset_v4("preset_bp")
        imp = client.post("/api/v4/style-presets/import", json=preset.to_dict())
        self.assertEqual(imp.status_code, 201)
        self.assertEqual(client.get("/api/v4/style-presets/preset_bp/export").status_code, 200)

        jobs = client.get("/api/v4/batch-jobs")
        self.assertEqual(jobs.status_code, 200)
        self.assertEqual(jobs.get_json()["total"], 0)
        _ = BatchCheckpointStore(self.root / "flask_ckpts")


if __name__ == "__main__":
    unittest.main()
