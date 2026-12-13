"""Tests for DynamicMaskGenerator (600-cue stress + hysteresis + fade + feather), GPU detection, and FFmpeg maskedmerge."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from threading import Event
from unittest import mock

from vietsub.v4.contracts.project import (
    AudioConfig,
    BlurZone,
    CueV4,
    KeywordHighlight,
    ProjectV4,
    SubtitleStylePreset,
    VideoMeta,
)
from vietsub.v4.ffmpeg_compat import (
    FILTER_COMPLEX_LEGACY_FLAG,
    FILTER_COMPLEX_MODERN_FLAG,
    clear_ffmpeg_compat_cache,
    filter_complex_file_flag,
)
from vietsub.v4.interfaces.visual import IDynamicMaskBuilder, ISubtitleRendererV4
from vietsub.v4.visual.mask_engine import (
    ENCODER_PRIORITY,
    DynamicMaskGenerator,
    FfmpegVisualFilterBuilder,
    HardwareEncoderDetector,
    MaskInterval,
    box_blur_gray_plane,
    compute_interval_alpha,
    compute_mask_dimensions,
)
from vietsub.v4.visual.ocr_tracker import PixelBox
from vietsub.v4.visual.renderer import (
    SubtitleRendererV4,
    parse_ffprobe_payload,
    probe_video_meta,
)

_FFMPEG_BIN = shutil.which("ffmpeg")
_FFPROBE_BIN = shutil.which("ffprobe")


def _make_600_cues() -> list[CueV4]:
    """Generate 600 cues with alternating short gaps (150ms < 350ms) and long gaps (600ms > 350ms)."""
    cues: list[CueV4] = []
    cursor_ms = 500
    for idx in range(1, 601):
        duration_ms = 900
        # Slight horizontal jitter simulating real OCR word bboxes.
        jitter_x = 320 + (idx % 5) * 18
        width_px = 1100 + (idx % 3) * 40
        cues.append(
            CueV4(
                id=f"cue_{idx:04d}",
                index=idx,
                start_ms=cursor_ms,
                end_ms=cursor_ms + duration_ms,
                translated_text=f"Câu thoại số {idx} trong trận chiến!",
                ocr_bboxes=[[jitter_x, 860, width_px, 76]],
            )
        )
        # Even pairs have 150ms gap (bridged by 350ms hysteresis); odd pairs have 600ms gap (unbridged).
        gap_ms = 150 if (idx % 2 == 1) else 600
        cursor_ms += duration_ms + gap_ms
    return cues


class DynamicMaskAndHysteresisTests(unittest.TestCase):
    def test_temporal_hysteresis_smooth_fade_and_edge_feathering(self) -> None:
        meta = VideoMeta(width=1920, height=1080, fps=30.0, duration_ms=10_000)
        zone = BlurZone(
            id="blur_main",
            x=0.06,
            y=0.77,
            w=0.88,
            h=0.18,
            mode="dynamic",
            mask_type="gaussian",
            feather_px=12,
            padding_px=12,
            hysteresis_ms=350,
            fade_ms=100,
            blur_sigma=14.0,
        )
        cues = [
            # Gap between cue 1 & 2 is 200ms (< 350ms) -> MUST be bridged with zero flicker.
            CueV4(id="cue_1", index=1, start_ms=1000, end_ms=3000, ocr_bboxes=[[400, 860, 900, 70]]),
            CueV4(id="cue_2", index=2, start_ms=3200, end_ms=5000, ocr_bboxes=[[420, 860, 860, 70]]),
            # Gap between cue 2 & 3 is 800ms (> 350ms) -> MUST stay separated (alpha == 0 in gap).
            CueV4(id="cue_3", index=3, start_ms=5800, end_ms=8000, ocr_bboxes=[[400, 860, 900, 70]]),
        ]
        gen = DynamicMaskGenerator(mask_fps=12.0, max_mask_dim=480)
        timeline = gen.build_timeline(meta, [zone], cues)
        self.assertEqual(len(timeline.layers), 1)
        self.assertGreaterEqual(timeline.hysteresis_bridge_count, 1)
        layer = timeline.layers[0]

        # Mid-point of bridged gap (3100ms) MUST stay opaque (no flicker).
        bridged_frame = gen.render_layer_frame(timeline, layer, 3100.0)
        cx = timeline.mask_width // 2
        cy = round(timeline.mask_height * 0.83)
        self.assertEqual(bridged_frame[cy * timeline.mask_width + cx], 255)

        # Mid-point of long unbridged gap (5400ms) MUST be completely black (alpha == 0).
        gap_frame = gen.render_layer_frame(timeline, layer, 5400.0)
        self.assertEqual(gap_frame[cy * timeline.mask_width + cx], 0)

        # Smooth fade-in at 1050ms (halfway through 100ms fade) MUST be strictly between 0 and 255.
        fade_in_frame = gen.render_layer_frame(timeline, layer, 1050.0)
        fade_in_val = fade_in_frame[cy * timeline.mask_width + cx]
        self.assertGreater(fade_in_val, 30)
        self.assertLess(fade_in_val, 230)

        # Smooth fade-out at 4950ms (halfway through 100ms fade-out) MUST be strictly between 0 and 255.
        fade_out_frame = gen.render_layer_frame(timeline, layer, 4950.0)
        fade_out_val = fade_out_frame[cy * timeline.mask_width + cx]
        self.assertGreater(fade_out_val, 30)
        self.assertLess(fade_out_val, 230)

        # Edge feathering: pixel at very edge of the box is softer than center pixel.
        steady_frame = gen.render_layer_frame(timeline, layer, 2000.0)
        scale_x = timeline.mask_width / 1920.0
        left_edge_x = max(1, round((400 - 12) * scale_x))
        edge_val = steady_frame[cy * timeline.mask_width + left_edge_x]
        center_val = steady_frame[cy * timeline.mask_width + cx]
        self.assertEqual(center_val, 255)
        self.assertLess(edge_val, center_val)

    def test_600_cues_mask_timeline_and_filtergraph_has_no_between_t(self) -> None:
        cues = _make_600_cues()
        total_ms = cues[-1].end_ms + 500
        meta = VideoMeta(width=1920, height=1080, fps=30.0, duration_ms=total_ms)
        zones = [
            BlurZone(
                id="blur_main",
                x=0.06,
                y=0.77,
                w=0.88,
                h=0.18,
                mode="dynamic",
                mask_type="gaussian",
                feather_px=10,
                padding_px=12,
                hysteresis_ms=350,
                fade_ms=100,
                blur_sigma=14.0,
            ),
            BlurZone(
                id="blur_logo",
                x=0.82,
                y=0.03,
                w=0.15,
                h=0.08,
                mode="static",
                mask_type="boxblur",
                feather_px=8,
                padding_px=4,
                blur_sigma=8.0,
            ),
        ]

        builder = FfmpegVisualFilterBuilder(mask_generator=DynamicMaskGenerator(mask_fps=10.0, max_mask_dim=320))
        self.assertIsInstance(builder, IDynamicMaskBuilder)

        t0 = time.monotonic()
        preview = builder.build_mask_filtergraph(meta, zones, cues)
        elapsed_timeline = time.monotonic() - t0
        self.assertLess(elapsed_timeline, 2.0)

        # Must NEVER emit mass enable='between(t,...)' chains; must use maskedmerge!
        self.assertNotIn("between(", preview.filtergraph)
        self.assertNotIn("enable=", preview.filtergraph)
        self.assertIn("maskedmerge", preview.filtergraph)
        self.assertIn("gblur=", preview.filtergraph)
        self.assertIn("boxblur=", preview.filtergraph)
        self.assertEqual(preview.active_zone_count, 2)
        self.assertEqual(preview.dynamic_zone_count, 1)

        # Even with 600 cues, filtergraph stays compact (< 2 KB, far below 32KB Windows CLI limit!).
        self.assertLess(len(preview.filtergraph), 2048)

        # If FFmpeg is available, encode the 600-cue mask video and verify it finishes in seconds!
        if _FFMPEG_BIN:
            timeline = builder.mask_generator.build_timeline(meta, zones, cues)
            self.assertEqual(timeline.hysteresis_bridge_count, 300)
            with tempfile.TemporaryDirectory() as tmp:
                t1 = time.monotonic()
                assets = builder.mask_generator.generate_mask_assets(timeline, tmp, ffmpeg_path=_FFMPEG_BIN)
                encode_seconds = time.monotonic() - t1
                self.assertEqual(len(assets), 2)
                dynamic_asset = next(a for a in assets if not a.is_static_image)
                static_asset = next(a for a in assets if a.is_static_image)
                self.assertTrue(dynamic_asset.path.is_file())
                self.assertGreater(dynamic_asset.path.stat().st_size, 1024)
                self.assertTrue(static_asset.path.is_file())
                self.assertTrue(static_asset.path.read_bytes().startswith(b"P5\n"))
                self.assertLess(encode_seconds, 20.0)

    def test_box_blur_gray_plane_and_interval_alpha_helpers(self) -> None:
        w, h = 24, 24
        plane = bytearray(w * h)
        for y in range(8, 16):
            for x in range(8, 16):
                plane[y * w + x] = 255
        blurred = box_blur_gray_plane(plane, w, h, radius=2)
        self.assertEqual(len(blurred), w * h)
        self.assertGreater(blurred[7 * w + 12], 0)
        self.assertLess(blurred[7 * w + 12], 255)
        self.assertEqual(box_blur_gray_plane(plane, w, h, radius=0), plane)

        iv = MaskInterval(zone_id="z", start_ms=1000, end_ms=2000, bbox=PixelBox(0, 0, 10, 10), fade_in_ms=100, fade_out_ms=100)
        self.assertEqual(compute_interval_alpha(iv, 999.0), 0)
        self.assertEqual(compute_interval_alpha(iv, 1500.0), 255)
        self.assertEqual(compute_interval_alpha(iv, 2001.0), 0)
        self.assertEqual(compute_mask_dimensions(1920, 1080, max_dim=480), (480, 270))
        self.assertEqual(compute_mask_dimensions(321, 181, max_dim=480), (322, 182))

    def test_hardware_encoder_priority_and_filter_script_command(self) -> None:
        self.assertEqual(ENCODER_PRIORITY, ("h264_nvenc", "h264_qsv", "h264_amf", "libx264"))

        # NVENC > QSV > AMF > libx264
        det_nvenc = HardwareEncoderDetector(probe_fn=lambda _bin, enc: enc in ("h264_nvenc", "h264_qsv", "libx264"))
        self.assertEqual(det_nvenc.select_best("ffmpeg").encoder, "h264_nvenc")

        det_qsv = HardwareEncoderDetector(probe_fn=lambda _bin, enc: enc in ("h264_qsv", "h264_amf", "libx264"))
        self.assertEqual(det_qsv.select_best("ffmpeg").encoder, "h264_qsv")

        det_amf = HardwareEncoderDetector(probe_fn=lambda _bin, enc: enc in ("h264_amf", "libx264"))
        self.assertEqual(det_amf.select_best("ffmpeg").encoder, "h264_amf")

        det_cpu = HardwareEncoderDetector(probe_fn=lambda _bin, enc: enc == "libx264")
        self.assertEqual(det_cpu.select_best("ffmpeg").encoder, "libx264")

        # Small frames skip GPU probe limits and use libx264 directly.
        self.assertEqual(det_nvenc.select_best("ffmpeg", width=160, height=120).encoder, "libx264")

        # Explicit unavailable preferred encoder emits warning and falls back.
        fallback = det_cpu.select_best("ffmpeg", preferred="h264_nvenc")
        self.assertEqual(fallback.encoder, "libx264")
        self.assertTrue(fallback.warnings)

        det_none = HardwareEncoderDetector(probe_fn=lambda _bin, _enc: False)
        with self.assertRaises(RuntimeError):
            det_none.select_best("ffmpeg")

        # Filtergraph supports solid_bar, static delogo, and dynamic delogo warning.
        builder = FfmpegVisualFilterBuilder(encoder_detector=det_cpu)
        meta = VideoMeta(width=1280, height=720, fps=25.0, duration_ms=5000)
        zones = [
            BlurZone(id="z_solid", x=0.1, y=0.8, w=0.8, h=0.15, mode="static", mask_type="solid_bar", solid_color="#111318", solid_opacity=0.8),
            BlurZone(id="z_delogo_static", x=0.8, y=0.05, w=0.15, h=0.1, mode="static", mask_type="delogo"),
            BlurZone(id="z_delogo_dyn", x=0.1, y=0.1, w=0.5, h=0.1, mode="dynamic", mask_type="delogo"),
        ]
        cues = [CueV4(id="c1", index=1, start_ms=500, end_ms=2500, ocr_bboxes=[[200, 90, 300, 40]])]
        spec = builder.build_full_filtergraph(meta, zones, cues, ass_path=r"C:\Phụ Đề Việt\sub 1.ass")
        self.assertIn("color=c=0x111318", spec.filtergraph)
        self.assertIn("delogo=", spec.filtergraph)
        self.assertIn("maskedmerge", spec.filtergraph)
        self.assertIn("subtitles=", spec.filtergraph)
        self.assertTrue(any("Dynamic delogo" in w for w in spec.warnings))

        # Also test odd-dimension video padding, no-blur-zone passthrough, and extra audio mapping.
        odd_meta = VideoMeta(width=641, height=361, fps=30.0, duration_ms=2000)
        no_blur_spec = builder.build_full_filtergraph(odd_meta, [], [])
        self.assertIn("null[vout]", no_blur_spec.filtergraph)
        ass_only_spec = builder.build_full_filtergraph(odd_meta, [], [], ass_path="sub.ass", fonts_dir="fonts")
        self.assertIn("pad=642:362:0:0", ass_only_spec.filtergraph)
        self.assertIn("fontsdir=", ass_only_spec.filtergraph)

        with tempfile.TemporaryDirectory() as tmp:
            script = builder.write_filter_script(spec.filtergraph, tmp)
            cmd = builder.build_ffmpeg_command(
                ffmpeg_path="ffmpeg",
                source_video_path="in.mp4",
                mask_assets=[],
                filter_script_path=script,
                output_path=Path(tmp) / "out.mp4",
                encoder_choice=det_cpu.select_best("ffmpeg"),
                extra_audio_path="mix.wav",
            )
            expected_flag = filter_complex_file_flag("ffmpeg")
            self.assertIn(expected_flag, {FILTER_COMPLEX_MODERN_FLAG, FILTER_COMPLEX_LEGACY_FLAG})
            self.assertIn(expected_flag, cmd)
            self.assertEqual(cmd[cmd.index(expected_flag) + 1], str(script))
            self.assertIn("aac", cmd)
            self.assertIn("-aac_coder", cmd)
            self.assertEqual(cmd[cmd.index("-aac_coder") + 1], "fast")

    def test_ffmpeg_compat_filter_complex_flag_modern_legacy_and_unresolvable(self) -> None:
        clear_ffmpeg_compat_cache()
        self.assertEqual(filter_complex_file_flag(None), FILTER_COMPLEX_MODERN_FLAG)
        self.assertEqual(
            filter_complex_file_flag("definitely_missing_ffmpeg_binary_xyz"),
            FILTER_COMPLEX_MODERN_FLAG,
        )

        with tempfile.TemporaryDirectory() as tmp:
            fake_bin = Path(tmp) / "ffmpeg.exe"
            fake_bin.write_bytes(b"stub")

            # Modern FFmpeg 7/8/9+ supports -/filter_complex directly.
            clear_ffmpeg_compat_cache()
            with mock.patch("vietsub.v4.ffmpeg_compat._probe_flag", side_effect=[True]) as probe_modern:
                self.assertEqual(filter_complex_file_flag(str(fake_bin)), FILTER_COMPLEX_MODERN_FLAG)
                # Second call must hit cache without re-probing.
                self.assertEqual(filter_complex_file_flag(str(fake_bin)), FILTER_COMPLEX_MODERN_FLAG)
                self.assertEqual(probe_modern.call_count, 1)

            # Older FFmpeg 5/6 rejects -/filter_complex and succeeds with -filter_complex_script.
            clear_ffmpeg_compat_cache()
            with mock.patch("vietsub.v4.ffmpeg_compat._probe_flag", side_effect=[False, True]) as probe_legacy:
                self.assertEqual(filter_complex_file_flag(str(fake_bin)), FILTER_COMPLEX_LEGACY_FLAG)
                self.assertEqual(filter_complex_file_flag(str(fake_bin)), FILTER_COMPLEX_LEGACY_FLAG)
                self.assertEqual(probe_legacy.call_count, 2)
        clear_ffmpeg_compat_cache()

    def test_hysteresis_bridge_different_widths_and_multi_box_frame_overlap(self) -> None:
        meta = VideoMeta(width=1920, height=1080, fps=30.0, duration_ms=8000)
        zones = [
            BlurZone(
                id="z_main",
                x=0.05,
                y=0.75,
                w=0.90,
                h=0.20,
                mode="dynamic",
                mask_type="gaussian",
                feather_px=10,
                padding_px=8,
                hysteresis_ms=350,
                fade_ms=100,
                blur_sigma=12.0,
            ),
            BlurZone(
                id="z_overlap",
                x=0.20,
                y=0.78,
                w=0.60,
                h=0.14,
                mode="static",
                mask_type="gaussian",
                feather_px=10,
                padding_px=8,
                blur_sigma=12.0,
            ),
        ]
        # Cue 1 narrow, Cue 2 very wide -> low IoU (< 0.80) but overlapping with gap 200ms < 350ms -> bridge interval!
        cues = [
            CueV4(id="c1", index=1, start_ms=1000, end_ms=2500, ocr_bboxes=[[700, 860, 220, 60]]),
            CueV4(id="c2", index=2, start_ms=2700, end_ms=4500, ocr_bboxes=[[300, 860, 1200, 60]]),
        ]
        gen = DynamicMaskGenerator(mask_fps=12.0, max_mask_dim=320)
        timeline = gen.build_timeline(meta, zones, cues)
        layer = timeline.layers[0]
        self.assertGreaterEqual(timeline.hysteresis_bridge_count, 1)
        self.assertTrue(any(iv.bridged_from_hysteresis for iv in layer.intervals))
        # At 2600ms both static z_overlap and bridged z_main overlap -> exercises multi-box max compositing!
        frame = gen.render_layer_frame(timeline, layer, 2600.0)
        self.assertGreater(max(frame), 200)

    def test_renderer_error_paths_and_probe_parsing(self) -> None:
        parsed_full = parse_ffprobe_payload(
            {
                "streams": [
                    {"codec_type": "video", "width": 1280, "height": 720, "avg_frame_rate": "30000/1001", "duration": "12.5"},
                    {"codec_type": "audio", "sample_rate": "44100"},
                ],
                "format": {"duration": "12.5"},
            }
        )
        self.assertEqual((parsed_full.width, parsed_full.height, parsed_full.audio_sample_rate), (1280, 720, 44100))
        self.assertAlmostEqual(parsed_full.fps, 30000 / 1001, places=2)
        self.assertEqual(parse_ffprobe_payload("invalid").width, 1920)
        self.assertEqual(
            parse_ffprobe_payload({"streams": [{"codec_type": "audio", "sample_rate": "4000"}]}).audio_sample_rate,
            48000,
        )

        project = ProjectV4(project_id="proj_err", source_video_path="nonexistent_file_xyz.mp4")
        renderer_no_bin = SubtitleRendererV4(ffmpeg_path="")
        # Missing source file returns error RenderState cleanly without raising.
        err_state = renderer_no_bin.render_video(project, "out.mp4")
        self.assertEqual(err_state.status, "error")
        self.assertTrue(bool(err_state.error))


@unittest.skipUnless(_FFMPEG_BIN and _FFPROBE_BIN, "Real FFmpeg/FFprobe required for integration render test.")
class RealFfmpegMaskedMergeIntegrationTests(unittest.TestCase):
    def test_real_ffmpeg_render_with_dynamic_maskedmerge_and_vietnamese_ass(self) -> None:
        assert _FFMPEG_BIN is not None
        assert _FFPROBE_BIN is not None

        with tempfile.TemporaryDirectory(prefix="vietsub-v4-test-") as tmp:
            # Include Vietnamese Unicode + spaces in directory path to verify Windows path escaping!
            work = Path(tmp) / "Thử Nghiệm Tiếng Việt"
            work.mkdir()
            src_video = work / "source clip.mp4"
            out_video = work / "output final.mp4"

            # Synthesize a 2-second 320x180 video with a high-contrast checkerboard-like white bar at bottom.
            gen_cmd = [
                _FFMPEG_BIN,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=c=#182438:s=320x180:r=24:d=2.0",
                "-vf",
                "drawbox=x=60:y=142:w=200:h=24:color=white:t=fill,drawbox=x=100:y=146:w=120:h=16:color=black:t=fill",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-pix_fmt",
                "yuv420p",
                str(src_video),
            ]
            res = subprocess.run(gen_cmd, capture_output=True, text=True, check=False)
            self.assertEqual(res.returncode, 0, msg=res.stderr)

            probed = probe_video_meta(src_video, ffprobe_path=_FFPROBE_BIN)
            self.assertEqual((probed.width, probed.height), (320, 180))

            project = ProjectV4(
                project_id="proj_real_ffmpeg",
                project_name="Test FFmpeg MaskedMerge",
                source_video_path=str(src_video),
                video_meta=VideoMeta(width=0, height=0, fps=0.0, duration_ms=0),
                blur_zones=[
                    BlurZone(
                        id="blur_main",
                        x=0.10,
                        y=0.72,
                        w=0.80,
                        h=0.24,
                        mode="dynamic",
                        mask_type="gaussian",
                        feather_px=8,
                        padding_px=8,
                        hysteresis_ms=350,
                        fade_ms=100,
                        blur_sigma=12.0,
                    ),
                    BlurZone(
                        id="blur_corner",
                        x=0.80,
                        y=0.04,
                        w=0.16,
                        h=0.12,
                        mode="static",
                        mask_type="boxblur",
                        feather_px=4,
                        padding_px=2,
                        blur_sigma=6.0,
                    ),
                ],
                cues=[
                    CueV4(
                        id="cue_0001",
                        index=1,
                        start_ms=400,
                        end_ms=1500,
                        translated_text="Ba mươi năm Hà Đông, đừng khinh thiếu niên nghèo!",
                        formatted_lines=["Ba mươi năm Hà Đông,", "đừng khinh thiếu niên nghèo!"],
                        keywords=[KeywordHighlight(word="Hà Đông", style_tag="emphasis", color="#ffd54a")],
                        ocr_bboxes=[[60, 142, 200, 24]],
                        speaker_id="SPK_01",
                    ),
                ],
                subtitle_style_preset=SubtitleStylePreset(
                    preset_id="test_style",
                    name="Test",
                    font="Arial",
                    size=20,
                    pop_in_animation="word_pop",
                ),
                audio_config=AudioConfig(audio_mode="mute"),
            )

            renderer = SubtitleRendererV4(
                ffmpeg_path=_FFMPEG_BIN,
                ffprobe_path=_FFPROBE_BIN,
                preferred_encoder="libx264",
            )
            self.assertIsInstance(renderer, ISubtitleRendererV4)

            progress_ticks: list[float] = []
            state = renderer.render_video(
                project,
                str(out_video),
                on_progress=lambda pct, _msg: progress_ticks.append(pct),
            )
            self.assertEqual(state.status, "success", msg=state.error)
            self.assertEqual(state.progress_pct, 100.0)
            self.assertEqual(state.encoder, "libx264")
            self.assertTrue(out_video.is_file())
            self.assertGreater(out_video.stat().st_size, 2048)
            self.assertEqual(progress_ticks[-1], 100.0)

            out_meta = probe_video_meta(out_video, ffprobe_path=_FFPROBE_BIN)
            self.assertEqual((out_meta.width, out_meta.height), (320, 180))

            # Verify cancellation returns cancelled RenderState immediately.
            cancel = Event()
            cancel.set()
            cancelled = renderer.render_video(project, str(out_video), cancel=cancel)
            self.assertEqual(cancelled.status, "cancelled")


if __name__ == "__main__":
    unittest.main()
