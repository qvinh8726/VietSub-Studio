"""Speech recognition: segment-to-cue rules, settings, the faster-whisper worker and the media service.

The worker runs for real in a child Python process, against a stand-in ``faster_whisper``
package (and a small ``numpy`` stand-in) put first on its PYTHONPATH, so no model, network
or GPU is needed. The service cases decode real audio with FFmpeg and are skipped without it.
"""
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import wave
from itertools import pairwise
from pathlib import Path
from unittest.mock import patch

from vietsub.core import srt_utils
from vietsub.core.transcript import Segment, Transcript, clean_text, to_cues
from vietsub.services.asr import base, faster_whisper, registry, service, settings

FFMPEG = shutil.which("ffmpeg")

FAKE_WHISPER = '''
import json, os, time
MODE = os.environ.get("FAKE_WHISPER_MODE", "ok")
if MODE == "import":
    raise ImportError("No module named 'ctranslate2'")
class LocalEntryNotFoundError(FileNotFoundError):
    pass
class Info:
    language, language_probability, duration = "vi", 0.97, 0.0
class Seg:
    def __init__(self, start, end, text):
        self.start, self.end, self.text = start, end, text
class WhisperModel:
    def __init__(self, model, device="auto", compute_type="default", download_root=None, local_files_only=False):
        record = os.environ.get("FAKE_WHISPER_RECORD")
        if record:
            with open(record, "a", encoding="utf-8") as stream:
                stream.write(json.dumps({"model": model, "device": device, "compute_type": compute_type,
                                         "download_root": download_root, "local_files_only": local_files_only}) + "\\n")
        if MODE == "gpu" and device != "cpu":
            raise RuntimeError("Library cublas64_12.dll is not found or cannot be loaded")
        if MODE == "missing":
            raise LocalEntryNotFoundError("Cannot find an appropriate cached snapshot folder")
        if MODE == "size":
            raise ValueError("Invalid model size 'huge', expected one of: tiny, base, small")
        if MODE == "crash":
            os._exit(7)
    def transcribe(self, audio, language=None, beam_size=5, vad_filter=False, condition_on_previous_text=True):
        if MODE == "slow":
            time.sleep(30)
        info = Info()
        info.duration = len(audio) / 16000
        info.language = language or "vi"
        def segments():
            yield Seg(0.0, 1.5, " Xin chào")
            yield Seg(1.5, 3.25, " các bạn ")
        return segments(), info
'''
FAKE_NUMPY = '''
float32 = "float32"
class Samples:
    def __init__(self, count):
        self.count = count
    def astype(self, kind):
        return self
    def __truediv__(self, other):
        return self
    def __len__(self):
        return self.count
def frombuffer(data, dtype):
    return Samples(len(data) // 2)
'''


def write_wav(path, seconds=4.0, rate=16000, frequency=440):
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(rate)
        count = round(seconds * rate)
        stream.writeframes(b"".join(int(8000 * math.sin(2 * math.pi * frequency * i / rate)).to_bytes(2, "little", signed=True)
                                    for i in range(count)))


class TranscriptTests(unittest.TestCase):
    def test_cues_are_cleaned_ordered_and_never_run_into_the_next_one(self):
        cues = to_cues([Segment(2.0, 2.1, "  Câu   hai\n"), Segment(0.0, 2.5, "Câu một"), Segment(3.0, 2.0, "Ngược"),
                        Segment(4.0, 5.0, "   "), Segment(float("nan"), 1.0, "Lỗi")], duration_ms=4500)
        self.assertEqual([(cue["start_ms"], cue["end_ms"], cue["text"]) for cue in cues],
                         [(0, 2000, "Câu một"), (2000, 2400, "Câu hai"), (3000, 3400, "Ngược")])
        self.assertEqual([cue["index"] for cue in cues], [1, 2, 3])
        self.assertEqual(srt_utils.validate_cues([dict(cue) for cue in cues]), [dict(cue) for cue in cues])

    def test_repeated_text_is_merged_and_audio_end_bounds_the_last_cue(self):
        cues = to_cues([Segment(0.0, 1.0, "Cảm ơn"), Segment(1.5, 2.0, "Cảm ơn"), Segment(9.0, 12.0, "Hết"),
                        Segment(20.0, 21.0, "Quá giờ")], duration_ms=10_000)
        self.assertEqual([(cue["start_ms"], cue["end_ms"], cue["text"]) for cue in cues],
                         [(0, 2000, "Cảm ơn"), (9000, 10_000, "Hết")])

    def test_long_segments_split_at_sentences_then_words_with_time_shared_by_length(self):
        latin = "This first sentence is short. " + "The second sentence goes on and on with many more words than a line holds."
        cues = to_cues([Segment(0.0, 10.0, latin)])
        self.assertGreater(len(cues), 1)
        self.assertTrue(all(len(cue["text"]) <= 84 for cue in cues))
        self.assertEqual(cues[0]["text"], "This first sentence is short.")
        self.assertEqual(" ".join(cue["text"] for cue in cues), latin)
        self.assertEqual((cues[0]["start_ms"], cues[-1]["end_ms"]), (0, 10_000))
        self.assertTrue(all(a["end_ms"] <= b["start_ms"] for a, b in pairwise(cues)))

    def test_cjk_text_uses_its_own_shorter_limit_and_joins_without_spaces(self):
        chinese = "今天我们来学习一个非常有用的技巧，" * 3 + "谢谢大家。"
        cues = to_cues([Segment(0.0, 6.0, chinese)])
        self.assertTrue(all(len(cue["text"]) <= 32 for cue in cues))
        self.assertEqual("".join(cue["text"] for cue in cues), chinese)
        self.assertEqual(to_cues([Segment(0, 1, "x" * 200)])[0]["text"], "x" * 84)

    def test_clean_text_drops_control_and_unassigned_characters(self):
        self.assertEqual(clean_text("a\x00b\u2028c\ue000d"), "a b cd")


class SettingsTests(unittest.TestCase):
    def test_defaults_lenient_reading_and_strict_saving(self):
        self.assertEqual(settings.from_config({}), settings.AsrSettings())
        saved = settings.from_config({"asr_model": "../evil", "asr_beam_size": 99, "asr_device": "tpu",
                                      "asr_vad_filter": False, "asr_language": "zh"})
        self.assertEqual((saved.model, saved.beam_size, saved.device, saved.vad_filter, saved.language),
                         ("small", 5, "auto", False, "zh"))
        config = {"asr_model": "small"}
        for data in ({"asr_model": "a b"}, {"asr_beam_size": 0}, {"asr_beam_size": True}, {"asr_language": "Chinese"},
                     {"asr_model_dir": "relative/dir"}, {"subtitle_source": "both"}, {"asr_vad_filter": "yes"},
                     {"asr_model": "large-v3", "asr_compute_type": "int4"}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                settings.apply_update(config, data)
            self.assertEqual(config, {"asr_model": "small"})
        with tempfile.TemporaryDirectory() as directory:
            settings.apply_update(config, {"subtitle_source": "asr", "asr_model": directory, "asr_model_dir": directory,
                                           "asr_language": "", "asr_local_files_only": True})
            self.assertEqual(config["asr_model"], os.path.normpath(directory))
            self.assertEqual(settings.subtitle_source(config), "asr")
            view = settings.view(config)
        self.assertEqual(view["subtitle_source"], "asr")
        self.assertIs(view["asr_local_files_only"], True)
        self.assertIn("large-v3", view["models"])
        with self.assertRaises(ValueError):
            settings.validate_model(os.path.join(tempfile.gettempdir(), "no-such-model-dir-vietsub"))
        self.assertEqual(settings.validate_model("Systran/faster-whisper-small"), "Systran/faster-whisper-small")

    def test_ocr_languages_map_to_whisper_codes(self):
        self.assertEqual([settings.language_for_ocr(code) for code in ("ch", "en", "ja", "ko", "vi", "xx", None)],
                         ["zh", "en", "ja", "ko", "vi", "", ""])
        self.assertEqual(settings.subtitle_source({"subtitle_source": "nope"}), "ocr")


class WorkerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="asr-worker-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        fake = self.root / "site"
        (fake / "faster_whisper").mkdir(parents=True)
        (fake / "faster_whisper" / "__init__.py").write_text(FAKE_WHISPER, encoding="utf-8")
        (fake / "numpy.py").write_text(FAKE_NUMPY, encoding="utf-8")
        self.record = self.root / "record.jsonl"
        self.environment = {"PYTHONPATH": str(fake), "FAKE_WHISPER_RECORD": str(self.record), "FAKE_WHISPER_MODE": "ok"}
        self.audio = self.root / "speech.wav"
        write_wav(self.audio, seconds=4.0)

    def run_worker(self, mode="ok", cancel=None, **changes):
        events = []
        engine = faster_whisper.FasterWhisperProvider(settings=settings.AsrSettings(**changes), runtime_python=sys.executable)
        with patch.dict(os.environ, {**self.environment, "FAKE_WHISPER_MODE": mode}):
            result = engine.transcribe(str(self.audio), language="vi", cancel=cancel, progress=events.append, timeout=60)
        return result, events

    def records(self):
        return [json.loads(line) for line in self.record.read_text(encoding="utf-8").splitlines()]

    def test_segments_stream_back_with_progress_and_settings_reach_the_model(self):
        result, events = self.run_worker(model="medium", compute_type="int8", local_files_only=True,
                                         model_dir=str(self.root))
        self.assertEqual([(s.start, s.end, s.text) for s in result.segments], [(0.0, 1.5, " Xin chào"), (1.5, 3.25, " các bạn ")])
        self.assertEqual((result.language, result.language_probability, result.duration), ("vi", .97, 4.0))
        self.assertEqual(self.records(), [{"model": "medium", "device": "auto", "compute_type": "int8",
                                           "download_root": str(self.root), "local_files_only": True}])
        self.assertEqual([event["stage"] for event in events][:2], ["asr_model", "asr"])
        self.assertEqual([event["percent"] for event in events if event["stage"] == "asr"], [0, 37, 81])

    def test_a_gpu_without_cuda_libraries_falls_back_to_the_cpu_only_on_auto(self):
        result, _ = self.run_worker(mode="gpu")
        self.assertEqual(len(result.segments), 2)
        self.assertEqual([record["device"] for record in self.records()], ["auto", "cpu"])
        self.assertEqual(self.records()[1]["compute_type"], "int8")
        self.assertIn("CPU", result.warnings[0])
        with self.assertRaises(base.AsrError) as caught:
            self.run_worker(mode="gpu", device="cuda")
        self.assertIn("cublas64_12.dll", str(caught.exception))

    def test_failures_become_clear_errors(self):
        for mode, kind, words in (("import", base.AsrUnavailable, "pip install faster-whisper"),
                                  ("missing", base.AsrUnavailable, "chưa có trên máy"),
                                  ("size", base.AsrUnavailable, "không hợp lệ"),
                                  ("crash", base.AsrError, "mã 7")):
            with self.subTest(mode=mode), self.assertRaises(kind) as caught:
                self.run_worker(mode=mode)
            self.assertIn(words, str(caught.exception))

    def test_cancel_stops_the_worker_quickly(self):
        cancel = threading.Event()
        threading.Timer(1.0, cancel.set).start()
        started = time.monotonic()
        with self.assertRaises(base.AsrCancelled):
            self.run_worker(mode="slow", cancel=cancel)
        self.assertLess(time.monotonic() - started, 10)

    def test_availability_reports_whether_the_runtime_has_the_package(self):
        engine = faster_whisper.FasterWhisperProvider(settings=settings.AsrSettings(), runtime_python=sys.executable)
        with patch.dict(os.environ, self.environment):
            self.assertTrue(engine.availability()["available"])
        missing = faster_whisper.FasterWhisperProvider(settings=settings.AsrSettings(),
                                                       runtime_python=str(self.root / "no-python.exe"))
        self.assertFalse(missing.availability()["available"])
        with patch.object(sys, "frozen", True, create=True):
            self.assertIn("python.exe", faster_whisper.FasterWhisperProvider(settings=settings.AsrSettings()).availability()["reason"])
            with self.assertRaises(base.AsrUnavailable):
                faster_whisper.interpreter(None)

    def test_process_boundary_times_out_and_reports_missing_programs(self):
        with self.assertRaises(base.AsrTimeout):
            base.run_process([sys.executable, "-c", "import time; time.sleep(30)"], label="sleep", timeout=.5)
        with self.assertRaises(base.AsrUnavailable):
            base.run_process([str(self.root / "missing.exe")], label="missing")
        code, stderr = base.run_process([sys.executable, "-c", "import sys; sys.stderr.write('one\\ntwo\\n'); sys.exit(4)"],
                                        label="exit")
        self.assertEqual((code, base.last_line(stderr)), (4, "two"))


class FakeEngine:
    def __init__(self, segments=((0.2, 1.4, "Xin chào"), (1.6, 2.8, "Tạm biệt"))):
        self.segments, self.calls = segments, []

    def availability(self):
        return {"available": True}

    def transcribe(self, audio_path, *, language, cancel=None, progress=None, timeout=0):
        with wave.open(audio_path, "rb") as stream:
            self.calls.append({"language": language, "timeout": timeout, "format": (stream.getnchannels(),
                               stream.getframerate(), stream.getsampwidth()), "seconds": stream.getnframes() / stream.getframerate()})
        return Transcript(tuple(Segment(*segment) for segment in self.segments), language=language or "", duration=3.0)


@unittest.skipUnless(FFMPEG, "FFmpeg required")
class ServiceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="asr-service-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.media = self.root / "clip.wav"
        write_wav(self.media, seconds=3.0, rate=44100)

    def test_audio_is_decoded_to_16k_mono_and_the_srt_is_written(self):
        engine, events = FakeEngine(), []
        output = self.root / "clip.asr.srt"
        result = service.transcribe_media(self.media, output, ffmpeg=FFMPEG, settings=settings.AsrSettings(language="vi"),
                                          engine=engine, progress=events.append)
        self.assertEqual(engine.calls[0]["format"], (1, 16000, 2))
        self.assertAlmostEqual(engine.calls[0]["seconds"], 3.0, delta=.05)
        self.assertEqual(engine.calls[0]["language"], "vi")
        self.assertEqual(srt_utils.read_srt_file(output), [
            {"index": 1, "start_ms": 200, "end_ms": 1400, "text": "Xin chào"},
            {"index": 2, "start_ms": 1600, "end_ms": 2800, "text": "Tạm biệt"}])
        self.assertEqual((result["cues"], result["model"], result["provider"]), (2, "small", "faster_whisper"))
        self.assertEqual((events[0]["stage"], events[-1]["stage"]), ("asr_audio", "asr_done"))

    def test_no_audio_no_speech_and_bad_arguments_fail_without_writing(self):
        still = self.root / "still.png"
        subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=16x16",
                        "-frames:v", "1", str(still)], check=True, timeout=30)
        output = self.root / "out.srt"
        with self.assertRaises(base.AsrError) as caught:
            service.transcribe_media(still, output, ffmpeg=FFMPEG, settings=settings.AsrSettings(), engine=FakeEngine())
        self.assertIn("không có track âm thanh", str(caught.exception))
        with self.assertRaises(base.AsrError):
            service.transcribe_media(self.media, output, ffmpeg=FFMPEG, settings=settings.AsrSettings(),
                                     engine=FakeEngine(segments=((0.0, 1.0, "  "),)))
        self.assertFalse(output.exists())
        with self.assertRaises(ValueError):
            service.transcribe_media(self.media, self.root / "out.txt", ffmpeg=FFMPEG, settings=settings.AsrSettings())
        with self.assertRaises(base.AsrError):
            service.transcribe_media(self.root / "missing.mp4", output, ffmpeg=FFMPEG, settings=settings.AsrSettings())
        with self.assertRaises(base.AsrUnavailable):
            service.transcribe_media(self.media, output, ffmpeg=None, settings=settings.AsrSettings())

    def test_the_registry_builds_the_default_engine(self):
        engine = registry.ASR_PROVIDERS.create(registry.DEFAULT_PROVIDER, settings=settings.AsrSettings(), runtime_python="py")
        self.assertIsInstance(engine, faster_whisper.FasterWhisperProvider)
        self.assertEqual(registry.ASR_PROVIDERS.describe()[0]["local"], True)


if __name__ == "__main__":
    unittest.main()
