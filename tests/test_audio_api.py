"""The speech routes and the two places ASR is used: a VietSub job (instead of OCR) and an Auto Edit task.

Secrets go through a reversible stand-in for DPAPI, providers through stand-ins: nothing
leaves the machine and no model is loaded.
"""
import json
import math
import shutil
import subprocess
import tempfile
import threading
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

try:
    from . import _isolation
except ImportError:
    import _isolation  # noqa: F401
import app
from vietsub.core.transcript import Segment, Transcript
from vietsub.editor import renderer
from vietsub.editor.jobs import EditorJobs
from vietsub.services.asr import base as asr_base
from vietsub.services.asr import registry as asr_registry
from vietsub.services.asr import service as asr_service
from vietsub.services.asr.faster_whisper import FasterWhisperProvider
from vietsub.services.tts.elevenlabs import ElevenLabsProvider
from vietsub.services.workflow import runner

KEY = "sk_test_0123456789abcdef0123456789abcdef"
VI = "1\n00:00:00,000 --> 00:00:01,000\nXin chào thế giới\n"
FFMPEG, FFPROBE = shutil.which("ffmpeg"), shutil.which("ffprobe")


def protect(secret):
    return "test:" + secret[::-1]


def unprotect(protected):
    if not protected.startswith("test:"):
        raise ValueError("not a test secret")
    return protected[5:][::-1]


class AudioRoutesTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="vietsub-audio-api-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(patch.dict(app.app.config, TESTING=True))
        self.jobs = EditorJobs()
        self.addCleanup(self.jobs.shutdown)
        self.enterContext(patch.object(app.editor_api, "jobs", self.jobs))
        self.enterContext(patch.object(app, "CONFIG_DIR", str(self.root)))
        self.enterContext(patch.object(app, "CONFIG_PATH", str(self.root / "config.json")))
        self.enterContext(patch.object(app, "shutdown_event", threading.Event()))
        self.enterContext(patch.object(app, "current_job_id", ""))
        self.enterContext(patch.object(app, "prefetch_job_id", ""))
        self.enterContext(patch.object(app, "log_to_app"))
        self.enterContext(patch.object(app, "protect_text_secret", side_effect=protect))
        self.enterContext(patch.object(app, "unprotect_config_secret", side_effect=unprotect))
        self.project = {"project_dir": str(self.root), "project_name": "clip", "video": str(self.root / "clip.mp4"),
                        "source_video": str(self.root / "clip.mp4"), "raw_srt": str(self.root / "clip.raw.srt"),
                        "translated_srt": str(self.root / "clip.vi.srt")}
        Path(self.project["video"]).write_bytes(b"video")
        Path(self.project["raw_srt"]).write_text(VI, encoding="utf-8")
        Path(self.project["translated_srt"]).write_text(VI, encoding="utf-8")
        self.job = {"id": "one", "status": "success", "result_ready": True, "result": self.project,
                    "source_type": "local", "source_video": self.project["video"]}
        self.enterContext(patch.object(app, "workflow_jobs", [self.job]))
        self.client = app.app.test_client()

    def test_settings_round_trip_without_ever_returning_a_key(self):
        view = self.client.get("/api/audio/settings").get_json()
        self.assertEqual(view["asr"]["subtitle_source"], "ocr")
        self.assertEqual([provider["name"] for provider in view["tts"]["providers"]],
                         ["capcut_internal", "edge_tts", "elevenlabs", "azure_speech"])
        self.assertFalse(view["tts"]["elevenlabs"]["api_key_set"])
        response = self.client.post("/api/audio/settings", json={
            "subtitle_source": "asr", "asr_model": "large-v3-turbo", "asr_language": "zh",
            "elevenlabs_api_key": KEY, "elevenlabs_model": "eleven_multilingual_v2",
            "elevenlabs_voice_id": "JBFqnCBsd6RMkjVDRZzb", "azure_speech_region": "eastus",
            "azure_speech_voice": "vi-VN-HoaiMyNeural"})
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertNotIn(KEY, response.get_data(as_text=True))
        saved = app.load_app_config()
        self.assertEqual(saved["tts_api_keys_protected"], {"elevenlabs": protect(KEY)})
        self.assertEqual((saved["subtitle_source"], saved["asr_model"], saved["asr_language"]), ("asr", "large-v3-turbo", "zh"))
        view = self.client.get("/api/audio/settings").get_json()
        self.assertTrue(view["tts"]["elevenlabs"]["api_key_set"])
        self.assertEqual(view["tts"]["elevenlabs"]["model"], "eleven_multilingual_v2")
        self.assertEqual(view["tts"]["elevenlabs"]["voice_id"], "JBFqnCBsd6RMkjVDRZzb")
        self.assertEqual(view["tts"]["azure_speech"]["voice"], "vi-VN-HoaiMyNeural")
        self.assertNotIn(KEY, json.dumps(view))

    def test_bad_or_unknown_fields_save_nothing(self):
        for data in ({"asr_beam_size": 0}, {"elevenlabs_api_key": "short"}, {"elevenlabs_voice_id": "bad!"},
                     {"azure_speech_voice": "not a voice"}, {"subtitle_source": "both"},
                     {"surprise": True}, {"asr_vad_filter": "yes"}):
            with self.subTest(data=data):
                response = self.client.post("/api/audio/settings", json=data)
                self.assertEqual(response.status_code, 400, response.get_json())
        self.assertNotIn("asr_beam_size", app.load_app_config())
        self.assertEqual(self.client.post("/api/audio/settings", data="nope", content_type="text/plain").status_code, 400)

    def test_asr_status_reports_the_runtime_check(self):
        with patch.object(FasterWhisperProvider, "availability", return_value={"available": False, "reason": "missing"}):
            body = self.client.get("/api/asr/status").get_json()
        self.assertEqual((body["available"], body["settings"]["asr_model"]), (False, "small"))

    def test_official_voices_need_a_saved_key_and_get_it_decrypted(self):
        response = self.client.get("/api/editor/voices?provider=elevenlabs")
        self.assertEqual(response.status_code, 400)
        self.assertIn("API key ElevenLabs", response.get_json()["error"])
        self.client.post("/api/audio/settings", json={"elevenlabs_api_key": KEY})
        seen = []

        def voices(provider_self, language="vi"):
            seen.append((provider_self.api_key, language))
            return [{"id": "JBFqnCBsd6RMkjVDRZzb", "name": "George", "language": "multilingual", "provider": "elevenlabs"}]
        with patch.object(ElevenLabsProvider, "voices", voices):
            response = self.client.get("/api/editor/voices?provider=elevenlabs&language=vi")
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(seen, [(KEY, "vi")])
        self.assertEqual(response.get_json()["voices"][0]["name"], "George")
        self.assertEqual(self.client.get("/api/editor/voices?provider=unknown").status_code, 400)

    def test_capabilities_list_the_providers_and_whether_they_are_configured(self):
        # Azure AI Speech requires BOTH API key and region before it is considered configured.
        self.client.post("/api/audio/settings", json={
            "azure_speech_api_key": KEY, "azure_speech_voice": "vi-VN-NamMinhNeural",
            "elevenlabs_voice_id": "JBFqnCBsd6RMkjVDRZzb",
        })
        with patch.object(renderer, "detect_encoders", return_value={}), \
                patch("vietsub.editor.runtime.availability", return_value={}):
            providers = self.client.get("/api/editor/capabilities").get_json()["tts_providers"]
        self.assertEqual({item["name"]: item["configured"] for item in providers},
                         {"capcut_internal": True, "edge_tts": True, "elevenlabs": False, "azure_speech": False})
        self.assertEqual({item["name"]: item["default_voice"] for item in providers},
                         {"capcut_internal": "", "edge_tts": "", "elevenlabs": "JBFqnCBsd6RMkjVDRZzb",
                          "azure_speech": "vi-VN-NamMinhNeural"})

        # Missing Azure region returns HTTP 400 early for voices, preview, and TTS jobs.
        missing_region = self.client.get("/api/editor/voices?provider=azure_speech")
        self.assertEqual(missing_region.status_code, 400)
        self.assertIn("region", missing_region.get_json()["error"].lower())
        with patch.object(app, "resolve_ffmpeg_executable", return_value="ffmpeg"), \
                patch.object(app, "resolve_ffprobe_executable", return_value="ffprobe"):
            refused_job = self.client.post("/api/editor/jobs", json={
                "job_id": "one", "action": "tts",
                "options": {"tts_provider": "azure_speech", "tts_voice": "vi-VN-NamMinhNeural"},
            })
            self.assertEqual(refused_job.status_code, 400)
            self.assertIn("region", refused_job.get_json()["error"].lower())
            refused_preview = self.client.post("/api/editor/tts/preview", json={
                "text": "Xin chào", "voice": "vi-VN-NamMinhNeural", "provider": "azure_speech",
            })
            self.assertEqual(refused_preview.status_code, 400)
            self.assertIn("region", refused_preview.get_json()["error"].lower())

        # Once region is configured as well, azure_speech becomes configured.
        self.client.post("/api/audio/settings", json={"azure_speech_region": "southeastasia"})
        with patch.object(renderer, "detect_encoders", return_value={}), \
                patch("vietsub.editor.runtime.availability", return_value={}):
            providers = self.client.get("/api/editor/capabilities").get_json()["tts_providers"]
        self.assertEqual({item["name"]: item["configured"] for item in providers},
                         {"capcut_internal": True, "edge_tts": True, "elevenlabs": False, "azure_speech": True})

    def test_health_relaxes_videocr_and_requires_ffmpeg_when_subtitle_source_is_asr(self):
        self.client.post("/api/audio/settings", json={"subtitle_source": "asr"})
        with (
            patch.object(app, "resolve_videocr_cli", return_value=str(self.root / "missing-videocr.exe")),
            patch.object(app, "resolve_ffmpeg_executable", return_value="ffmpeg"),
            patch.object(app, "get_translation_runtime_config", return_value={
                "provider": "deepseek", "label": "DeepSeek API", "model": "deepseek-chat",
            }),
            patch.object(app, "validate_translation_provider", return_value="deepseek"),
        ):
            data = self.client.get("/api/health").get_json()
        self.assertFalse(data["checks"]["videocr"]["ok"])
        self.assertFalse(data["checks"]["videocr"]["required"])
        self.assertTrue(data["checks"]["ffmpeg"]["ok"])
        self.assertTrue(data["checks"]["ffmpeg"]["required"])
        self.assertTrue(data["ready_local"])

        with (
            patch.object(app, "resolve_videocr_cli", return_value=str(self.root / "missing-videocr.exe")),
            patch.object(app, "resolve_ffmpeg_executable", return_value=""),
            patch.object(app, "get_translation_runtime_config", return_value={
                "provider": "deepseek", "label": "DeepSeek API", "model": "deepseek-chat",
            }),
            patch.object(app, "validate_translation_provider", return_value="deepseek"),
        ):
            missing_ffmpeg = self.client.get("/api/health").get_json()
        self.assertFalse(missing_ffmpeg["checks"]["ffmpeg"]["ok"])
        self.assertTrue(missing_ffmpeg["checks"]["ffmpeg"]["required"])
        self.assertFalse(missing_ffmpeg["ready_local"])

    def test_tts_task_with_an_official_provider_carries_the_key_in_memory_only(self):
        captured = {}

        def execute(identifier, project, options, action, **kwargs):
            captured.update(kwargs["capcut_config"])
            output = self.root / "voice.wav"
            output.write_bytes(b"RIFF")
            return {"output_path": str(output), "output_kind": "audio"}
        options = {"tts_provider": "elevenlabs", "tts_voice": "JBFqnCBsd6RMkjVDRZzb"}
        with patch.object(app, "resolve_ffmpeg_executable", return_value="ffmpeg"), \
                patch.object(app, "resolve_ffprobe_executable", return_value="ffprobe"):
            refused = self.client.post("/api/editor/jobs", json={"job_id": "one", "action": "tts", "options": options})
            self.assertEqual(refused.status_code, 400, refused.get_json())
            self.client.post("/api/audio/settings", json={"elevenlabs_api_key": KEY})
            with patch.object(renderer, "execute", side_effect=execute):
                response = self.client.post("/api/editor/jobs", json={"job_id": "one", "action": "tts", "options": options})
                self.assertEqual(response.status_code, 202, response.get_json())
                self.jobs.work.join()
        self.assertEqual(captured["_tts_credentials"], {"elevenlabs": KEY})
        self.assertNotIn("_tts_credentials", app.load_app_config())
        self.assertNotIn(KEY, Path(app.CONFIG_PATH).read_text(encoding="utf-8"))

    def test_asr_task_publishes_a_downloadable_srt(self):
        srt = self.root / "clip.asr.0123456789.srt"

        def execute(identifier, project, options, action, **kwargs):
            self.assertEqual(action, "asr")
            srt.write_bytes(VI.encode("utf-8"))
            return {"output_path": str(srt), "output_kind": "subtitle", "language": "vi", "cues": 1}
        with patch.object(app, "resolve_ffmpeg_executable", return_value="ffmpeg"), \
                patch.object(app, "resolve_ffprobe_executable", return_value="ffprobe"), \
                patch.object(renderer, "execute", side_effect=execute):
            response = self.client.post("/api/editor/jobs", json={"job_id": "one", "action": "asr"})
            self.assertEqual(response.status_code, 202, response.get_json())
            self.jobs.work.join()
        task = self.client.get("/api/editor/jobs/" + response.get_json()["id"]).get_json()
        self.assertEqual((task["status"], task["output_kind"]), ("success", "subtitle"), task)
        with self.client.get(task["output_url"]) as download:
            self.assertEqual(download.mimetype, "application/x-subrip")
            self.assertEqual(download.get_data(as_text=True), VI)


class VietSubJobTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="vietsub-asr-job-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.project = {"video": str(self.root / "clip.mp4"), "raw_srt": str(self.root / "clip.raw.srt")}
        for name, value in (("update_progress", None), ("log_to_app", None), ("report_step_progress", None),
                            ("resolve_ffmpeg_executable", "ffmpeg"), ("run_videocr", str(self.root / "ocr.srt"))):
            self.enterContext(patch.object(app, name, return_value=value))

    def test_asr_source_replaces_ocr_and_maps_the_ocr_language(self):
        calls = []

        def transcribe(media, output, **kwargs):
            calls.append((media, output, kwargs))
            kwargs["progress"]({"stage": "asr", "percent": 40, "message": "Đang nhận dạng"})
            kwargs["progress"]({"stage": "asr_done", "percent": 100, "message": "Xong"})
            return {"path": output, "warnings": []}
        config = {"subtitle_source": "asr", "asr_model": "medium", "editor_runtime_python": "C:/py/python.exe"}
        with patch.object(asr_service, "transcribe_media", side_effect=transcribe):
            raw = runner._ocr_step(self.project, "download", "ch", None, True, None, config)
        self.assertEqual(raw, self.project["raw_srt"])
        media, output, kwargs = calls[0]
        self.assertEqual((media, output, kwargs["language"], kwargs["settings"].model, kwargs["runtime_python"]),
                         (self.project["video"], self.project["raw_srt"], "zh", "medium", "C:/py/python.exe"))
        app.run_videocr.assert_not_called()
        app.report_step_progress.assert_any_call(40, 100)
        logged = [call.args[0] for call in app.log_to_app.call_args_list]
        self.assertIn("Xong", logged)
        self.assertNotIn("Đang nhận dạng", logged)

    def test_default_source_still_runs_ocr_and_cancel_becomes_a_workflow_cancel(self):
        raw = runner._ocr_step(self.project, "download", "ch", None, True, None, {})
        self.assertEqual(raw, str(self.root / "ocr.srt"))
        with patch.object(asr_service, "transcribe_media", side_effect=asr_base.AsrCancelled("stop")), \
                patch.object(app, "cancel_requested", return_value=True), self.assertRaises(app.WorkflowCancelled):
            runner._ocr_step(self.project, "download", "en", None, True, None, {"subtitle_source": "asr"})


class FakeEngine:
    def availability(self):
        return {"available": True}

    def transcribe(self, audio_path, *, language, cancel=None, progress=None, timeout=0):
        progress({"stage": "asr", "percent": 50, "message": "Đang nhận dạng"})
        return Transcript((Segment(0.1, 0.9, "Xin chào"),), language="vi", duration=2.0)


@unittest.skipUnless(FFMPEG and FFPROBE, "FFmpeg/ffprobe required")
class AutoEditTranscribeTests(unittest.TestCase):
    def test_asr_action_writes_a_new_srt_next_to_the_video(self):
        with tempfile.TemporaryDirectory(prefix="vietsub-asr-render-") as directory:
            root = Path(directory)
            audio = root / "voice.wav"
            with wave.open(str(audio), "wb") as stream:
                stream.setnchannels(1)
                stream.setsampwidth(2)
                stream.setframerate(16000)
                stream.writeframes(b"".join(int(6000 * math.sin(i / 5)).to_bytes(2, "little", signed=True) for i in range(32000)))
            subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=64x64:d=2",
                            "-i", str(audio), "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "pcm_s16le",
                            str(root / "clip.mov")], check=True, timeout=60)
            video = root / "clip.mov"
            translated = root / "clip.vi.srt"
            translated.write_text(VI, encoding="utf-8")
            project = {"project_dir": str(root), "assets": {"video": str(video), "translated_srt": str(translated)}}
            updates = []
            with patch.object(asr_registry, "create", return_value=FakeEngine()):
                result = renderer.execute("a" * 32, project, {}, "asr", ffmpeg=FFMPEG, ffprobe=FFPROBE, fonts_dir=None,
                                          cancel=threading.Event(), update=lambda **values: updates.append(values),
                                          capcut_config={"asr_model": "tiny"})
            output = Path(result["output_path"])
            self.assertEqual((output.name, result["output_kind"], result["cues"]), ("clip.asr.aaaaaaaaaa.srt", "subtitle", 1))
            self.assertEqual(output.read_text(encoding="utf-8"), "1\n00:00:00,100 --> 00:00:00,900\nXin chào\n")
            self.assertIn({"phase": "asr", "fps": 0, "percent": 50, "message": "Đang nhận dạng"}, updates)
            self.assertFalse((root / ".vietsub-editor" / ("a" * 32)).exists())


if __name__ == "__main__":
    unittest.main()
