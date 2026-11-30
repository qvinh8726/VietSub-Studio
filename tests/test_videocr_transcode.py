"""transcode_videocr_chunk with a real FFmpeg: the repair path VideOCR falls back to on a bad segment."""
import json
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import app

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
PROCESS_NAME = "FFmpeg sửa đoạn video"


def probe(path):
    result = subprocess.run([FFPROBE, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                            capture_output=True, text=True, encoding="utf-8", check=True, timeout=30)
    return json.loads(result.stdout)


class TranscodeChunkTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="vietsub-transcode-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        # A cancel flag or thread-local state left by another test must not leak in.
        self.cancel = self.enterContext(patch.object(app, "cancel_event", threading.Event()))
        self.enterContext(patch.object(app, "shutdown_event", threading.Event()))
        self.enterContext(patch.object(app, "workflow_context", threading.local()))
        self.output = self.root / "đoạn sửa.mp4"

    def source(self):
        path = self.root / "nguồn.mp4"
        subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
                        "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=2",
                        "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)],
                       check=True, timeout=60)
        return str(path)

    def transcode(self, video, start=0.5, end=1.5, **crop):
        options = {"normalized_crop": None, "pixel_crop": None, "resolution": None, **crop}
        return app.transcode_videocr_chunk(video, str(self.output), start, end, **options)

    def assert_no_process_left(self):
        with app.active_process_lock:
            self.assertNotIn(PROCESS_NAME, app.active_processes)

    @unittest.skipUnless(FFMPEG and FFPROBE, "needs ffmpeg and ffprobe")
    def test_a_segment_is_cut_and_normalized_to_h264_without_audio(self):
        self.assertEqual(self.transcode(self.source()), str(self.output))
        info = probe(self.output)
        self.assertEqual([stream["codec_type"] for stream in info["streams"]], ["video"])
        video = info["streams"][0]
        self.assertEqual((video["codec_name"], video["pix_fmt"], video["width"], video["height"]),
                         ("h264", "yuv420p", 320, 180))
        self.assertAlmostEqual(float(info["format"]["duration"]), 1.0, delta=0.15)
        self.assert_no_process_left()

    @unittest.skipUnless(FFMPEG and FFPROBE, "needs ffmpeg and ffprobe")
    def test_the_ocr_crop_is_applied_and_scaled_to_the_h264_aligned_size(self):
        resolution, pixel_crop = (320, 180), (80, 90, 161, 45)
        normalized = {"crop_x": 0.25, "crop_y": 0.5, "crop_width": 0.5, "crop_height": 0.25}
        _, _, width, height = app.align_crop_for_h264(pixel_crop, resolution)
        self.transcode(self.source(), normalized_crop=normalized, pixel_crop=pixel_crop, resolution=resolution)
        video = probe(self.output)["streams"][0]
        self.assertEqual((video["width"], video["height"]), (width, height))
        self.assertEqual((width % 2, height % 2), (0, 0))
        self.assertLess(width * height, 320 * 180)

    @unittest.skipUnless(FFMPEG, "needs ffmpeg")
    def test_cancelling_stops_ffmpeg_and_unregisters_the_process(self):
        self.cancel.set()
        with self.assertRaises(app.WorkflowCancelled):
            self.transcode(self.source())
        self.assert_no_process_left()

    @unittest.skipUnless(FFMPEG, "needs ffmpeg")
    def test_an_ffmpeg_failure_reports_the_exit_code_and_its_last_lines(self):
        with self.assertRaisesRegex(RuntimeError, r"mã -?\d+\)\. Chi tiết: .*không có.mp4"):
            self.transcode(str(self.root / "không có.mp4"))
        self.assertFalse(self.output.exists())
        self.assert_no_process_left()

    def test_without_ffmpeg_the_user_is_told_to_install_it(self):
        with patch.object(app, "resolve_ffmpeg_executable", return_value=None), \
                self.assertRaisesRegex(FileNotFoundError, "cài FFmpeg"):
            self.transcode(str(self.root / "bất kỳ.mp4"))


if __name__ == "__main__":
    unittest.main()
