"""A sample SRT through the single reader and the real renderer; the encoded video is measured.

Every render is compared, frame by frame, with a lossless render of the same filter graph.
libx264 is measured everywhere; NVENC is measured where an NVIDIA encoder works and must not
score below libx264 (the renderer's -cq setting is what this guards).
"""
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from vietsub.core import srt_utils
from vietsub.editor import renderer
from vietsub.editor.options import normalize

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nvenc_quality  # the scoring used to choose the setting is the scoring used here

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
#: Written by FFmpeg's SRT muxer from a WebVTT file: three cues in nine seconds, markup, a two-line cue.
SAMPLE_SRT = ROOT / "tests" / "fixtures" / "srt" / "ffmpeg-from-webvtt.srt"
WIDTH, HEIGHT, FPS, SECONDS = 540, 960, 25, 9.2
LOSSLESS = ["-c:v", "libx264", "-preset", "ultrafast", "-qp", "0"]


def frame_psnr(first, second, frame):
    """PSNR between frame number ``frame`` of two videos; ``inf`` when the frames are identical."""
    graph = f"[0:v]select='eq(n,{frame})'[a];[1:v]select='eq(n,{frame})'[b];[a][b]psnr"
    result = subprocess.run([FFMPEG, "-hide_banner", "-i", str(first), "-i", str(second), "-lavfi", graph,
                             "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                            check=True, timeout=120)
    value = result.stderr.rsplit("average:", 1)[1].split()[0]
    return float(value)


@unittest.skipUnless(FFMPEG and FFPROBE, "FFmpeg/FFprobe not installed")
class RenderQualityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix="vietsub-render-quality-")
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.source = cls.root / "clip.mp4"
        subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        f"testsrc2=s={WIDTH}x{HEIGHT}:r={FPS}:d={SECONDS}", "-f", "lavfi", "-i",
                        f"sine=frequency=440:duration={SECONDS}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "12",
                        "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(cls.source)],
                       check=True, timeout=120, capture_output=True)
        cls.srt = cls.root / "clip.vi.srt"
        shutil.copyfile(SAMPLE_SRT, cls.srt)
        cls.cues = srt_utils.parse_cues(cls.srt.read_bytes().decode("utf-8-sig"))
        cls.project = {"project_dir": str(cls.root), "crop_box": {"x": .04, "y": .65, "width": .92, "height": .3},
                       "assets": {"video": str(cls.source), "translated_srt": str(cls.srt)}}
        cls.nvenc = bool(renderer.detect_encoders(FFMPEG).get("h264_nvenc"))
        with patch.object(renderer, "_encoder_args", return_value=LOSSLESS):
            cls.reference = cls.render("1" * 32, encoder="libx264")
            cls.without_subtitles = cls.render("2" * 32, encoder="libx264", subtitle_enabled=False)
        cls.x264 = cls.render("3" * 32, encoder="libx264")
        cls.gpu = cls.render("4" * 32, encoder="h264_nvenc") if cls.nvenc else None

    @classmethod
    def render(cls, identifier, **options):
        options = normalize({"font_size": 40, "mask_mode": "none", **options}, inherited_crop=cls.project["crop_box"])
        return renderer.execute(identifier, cls.project, options, "render", ffmpeg=FFMPEG, ffprobe=FFPROBE,
                                fonts_dir=str(ROOT / "static" / "fonts"), cancel=threading.Event(),
                                update=lambda **value: None)

    def measured(self, result):
        return nvenc_quality.score(FFMPEG, result["output_path"], self.reference["output_path"], with_vmaf=False)

    def test_the_sample_is_read_by_the_single_reader_and_shown_only_while_its_cues_last(self):
        self.assertEqual([(cue["start_ms"], cue["end_ms"]) for cue in self.cues],
                         [(1000, 3500), (3200, 6000), (6500, 9000)])
        with_subtitles, plain = self.reference["output_path"], self.without_subtitles["output_path"]
        for seconds, shown in ((0.4, False), (2.0, True), (5.0, True), (6.24, False), (8.0, True), (9.12, False)):
            with self.subTest(seconds=seconds):
                difference = frame_psnr(with_subtitles, plain, round(seconds * FPS))
                if shown:
                    self.assertLess(difference, 40, "the cue is burnt into the frame")
                else:
                    self.assertEqual(difference, float("inf"), "no cue, so the frame is untouched")

    def test_every_render_is_a_complete_playable_video(self):
        for result, encoder in ((self.x264, "libx264"), (self.gpu, "h264_nvenc")):
            if result is None:
                continue
            with self.subTest(encoder=encoder):
                metadata = renderer.probe_media(result["output_path"], FFPROBE)
                self.assertEqual((result["encoder"], metadata["width"], metadata["height"]), (encoder, WIDTH, HEIGHT))
                self.assertAlmostEqual(metadata["duration"], SECONDS, delta=0.15)
                self.assertTrue(metadata["has_audio"])
                self.assertEqual(result["warnings"], [])

    def test_the_cpu_encode_stays_close_to_the_lossless_render(self):
        quality = self.measured(self.x264)
        self.assertGreaterEqual(quality["ssim"], 0.985, quality)
        self.assertGreaterEqual(quality["psnr"], 38.0, quality)

    def test_the_nvenc_encode_is_not_below_the_cpu_encode(self):
        if self.gpu is None:
            self.skipTest("No working NVENC encoder on this machine")
        gpu, cpu = self.measured(self.gpu), self.measured(self.x264)
        for metric, margin in (("ssim", nvenc_quality.TOLERANCE["ssim"]), ("psnr", nvenc_quality.TOLERANCE["psnr"])):
            self.assertGreaterEqual(gpu[metric], cpu[metric] - margin,
                                    f"NVENC -cq {renderer.NVENC_CQ}: {metric} {gpu[metric]} vs libx264 {cpu[metric]}")


if __name__ == "__main__":
    unittest.main()
