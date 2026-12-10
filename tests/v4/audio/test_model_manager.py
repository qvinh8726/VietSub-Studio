"""Unit tests for AudioModelManager: Windows provider probing, registry, lazy download, SHA-256."""
from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path
from threading import Event
from types import SimpleNamespace

from vietsub.v4.audio import (
    CPU_FALLBACK_PROVIDER,
    AudioModelManager,
    AudioPipelineError,
    ModelSpec,
)
from vietsub.v4.audio.model_manager import DownloadProgressFn
from vietsub.v4.contracts.events import InMemoryEventBus, V4Event


class AudioModelManagerTests(unittest.TestCase):
    def test_provider_priority_cuda_dml_cpu_and_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mgr_cuda = AudioModelManager(
                tmp,
                ort_module_loader=lambda: SimpleNamespace(
                    get_available_providers=lambda: [
                        "CPUExecutionProvider",
                        "DmlExecutionProvider",
                        "CUDAExecutionProvider",
                    ]
                ),
            )
            probe_cuda = mgr_cuda.detect_execution_providers()
            self.assertTrue(probe_cuda.onnxruntime_installed)
            self.assertEqual(probe_cuda.active_provider, "CUDAExecutionProvider")
            self.assertEqual(
                probe_cuda.available_providers,
                ("CUDAExecutionProvider", "DmlExecutionProvider", "CPUExecutionProvider"),
            )

            mgr_dml = AudioModelManager(
                tmp,
                ort_module_loader=lambda: SimpleNamespace(
                    get_available_providers=lambda: ["CPUExecutionProvider", "DmlExecutionProvider"]
                ),
            )
            self.assertEqual(mgr_dml.detect_execution_providers().active_provider, "DmlExecutionProvider")

            mgr_cpu = AudioModelManager(
                tmp,
                ort_module_loader=lambda: SimpleNamespace(
                    get_available_providers=lambda: ["CPUExecutionProvider"]
                ),
            )
            self.assertEqual(mgr_cpu.detect_execution_providers().active_provider, "CPUExecutionProvider")

            mgr_missing = AudioModelManager(tmp, ort_module_loader=lambda: None)
            probe_missing = mgr_missing.detect_execution_providers()
            self.assertFalse(probe_missing.onnxruntime_installed)
            self.assertEqual(probe_missing.active_provider, CPU_FALLBACK_PROVIDER)

    def test_registry_contains_vocal_and_speaker_models_and_refuses_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mgr = AudioModelManager(tmp, ort_module_loader=lambda: None)
            vocal_ids = {spec.model_id for spec in mgr.list_models("vocal_separation")}
            spk_ids = {spec.model_id for spec in mgr.list_models("speaker_embedding")}
            self.assertIn("kim_vocal_2", vocal_ids)
            self.assertIn("uvr_mdx_inst_hq_3", vocal_ids)
            self.assertIn("wespeaker_resnet34", spk_ids)
            self.assertIn("campplus_voxceleb", spk_ids)

            with self.assertRaises(ValueError):
                mgr.get_model_path("../escape.onnx")
            with self.assertRaises(ValueError):
                mgr.get_model_path(r"sub\model.onnx")

    def test_lazy_download_emits_v4_events_and_verifies_sha256(self) -> None:
        payload = b"mock-onnx-weights-v4-audio" * 64
        good_sha = hashlib.sha256(payload).hexdigest()
        bad_sha = "0" * 64

        with tempfile.TemporaryDirectory() as tmp:
            mgr = AudioModelManager(tmp, ort_module_loader=lambda: None)
            spec = ModelSpec(
                model_id="test_vocal_model",
                filename="test_vocal_model.onnx",
                category="vocal_separation",
                url="https://example.invalid/models/test_vocal_model.onnx",
                sha256=good_sha,
                size_bytes=len(payload),
            )
            mgr.register_model(spec)
            bus = InMemoryEventBus()
            received_events: list[V4Event] = []

            # Offline default refuses download when missing.
            with self.assertRaises(FileNotFoundError):
                mgr.ensure_model("test_vocal_model", allow_download=False)

            def fake_download(
                url: str,
                dest: Path,
                report: DownloadProgressFn,
                cancel: Event | None,
            ) -> None:
                _ = (url, cancel)
                half = len(payload) // 2
                dest.write_bytes(payload[:half])
                report(half, len(payload))
                dest.write_bytes(payload)
                report(len(payload), len(payload))

            path = mgr.ensure_model(
                "test_vocal_model",
                allow_download=True,
                event_bus=bus,
                project_id="proj_dl",
                task_id="task_dl",
                on_event=received_events.append,
                downloader=fake_download,
            )
            self.assertTrue(path.is_file())
            self.assertTrue(mgr.is_model_installed("test_vocal_model"))
            self.assertTrue(mgr.verify_sha256(path, good_sha))
            event_types = [ev.event_type for ev in received_events]
            self.assertIn("v4.audio.progress", event_types)
            self.assertEqual(event_types[-1], "v4.audio.completed")
            self.assertGreaterEqual(len(bus.history(0, project_id="proj_dl")), 3)

            # Tampered SHA-256 expectation raises AudioPipelineError.
            with self.assertRaises(AudioPipelineError):
                mgr.ensure_model("test_vocal_model", expected_sha256=bad_sha)


if __name__ == "__main__":
    unittest.main()
