"""Unit tests for OCR BBox Tracker, Multi-Zone Mask Resolver, MultiZoneOcrEngine, and path guards."""
from __future__ import annotations

import ctypes
import os
import tempfile
import unittest
from pathlib import Path
from threading import Event

from vietsub.v4.contracts.common import ContractValidationError
from vietsub.v4.contracts.project import BlurZone, CueV4, OcrZone, VideoMeta
from vietsub.v4.interfaces.visual import IMultiZoneOcrEngine
from vietsub.v4.visual.ocr_tracker import (
    DEFAULT_PADDING_PX,
    MultiZoneMaskResolver,
    MultiZoneOcrEngine,
    OcrBBoxTracker,
    PixelBox,
    ZoneOcrCueDetection,
    classify_zone_role,
    normalized_zone_to_pixel_box,
)
from vietsub.v4.visual.paths import (
    escape_ffmpeg_filter_path,
    validate_input_file,
    validate_output_path,
    validate_safe_path,
)


class PathGuardTests(unittest.TestCase):
    def test_validate_paths_rejects_traversal_control_chars_and_empty(self) -> None:
        with self.assertRaises(ContractValidationError):
            validate_safe_path("")
        with self.assertRaises(ContractValidationError):
            validate_safe_path("foo\x00bar.mp4")
        with self.assertRaises(ContractValidationError):
            validate_safe_path("../outside.json")

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "sandbox"
            base.mkdir()
            inside = base / "ok.json"
            self.assertEqual(validate_safe_path(inside, base_dir=base), inside.resolve())
            outside = Path(tmp) / "other.json"
            with self.assertRaises(ContractValidationError):
                validate_safe_path(outside, base_dir=base)
            with self.assertRaises(FileNotFoundError):
                validate_input_file(inside)
            with self.assertRaises(ContractValidationError):
                validate_output_path(base)

    def test_validate_safe_path_canonicalizes_windows_short_paths(self) -> None:
        if os.name != "nt":
            self.skipTest("Windows 8.3 short paths only apply on Windows.")
        with tempfile.TemporaryDirectory(prefix="vietsub-long-sandbox-") as tmp:
            base = Path(tmp) / "sandbox"
            base.mkdir()
            buf = ctypes.create_unicode_buffer(1024)
            short_len = ctypes.windll.kernel32.GetShortPathNameW(str(base), buf, 1024)
            short_base = Path(buf.value) if short_len else base
            inside_short = short_base / "ok.json"
            inside_long = base.resolve() / "ok.json"
            self.assertEqual(validate_safe_path(inside_short, base_dir=base), inside_long)
            self.assertEqual(validate_safe_path(inside_long, base_dir=short_base), inside_long)

    def test_escape_ffmpeg_filter_path_handles_vietnamese_and_spaces(self) -> None:
        raw = r"C:\Video Tiếng Việt\Thử Nghiệm [1]\phụ đề's.ass"
        escaped = escape_ffmpeg_filter_path(raw)
        self.assertIn("Tiếng", escaped)
        self.assertNotIn("C:/", escaped)  # colon must be escaped for FFmpeg filter parser
        self.assertIn("\\:", escaped)
        self.assertIn("\\[", escaped)
        self.assertIn("\\]", escaped)

    def test_refuses_symlink_when_supported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            real_file = Path(tmp) / "real.mp4"
            real_file.write_bytes(b"fake")
            link_path = Path(tmp) / "link.mp4"
            try:
                os.symlink(real_file, link_path)
            except OSError:
                self.skipTest("Symlink creation requires elevated privileges on this Windows host.")
            with self.assertRaises(ContractValidationError):
                validate_input_file(link_path)


class OcrTrackerAndResolverTests(unittest.TestCase):
    def test_pixel_box_union_padding_and_border_clamping(self) -> None:
        tracker = OcrBBoxTracker(default_padding_px=DEFAULT_PADDING_PX)
        # Word boxes near frame edge should clamp safely inside (0..1920, 0..1080).
        union = tracker.compute_union_bbox(
            [[4, 1020, 120, 56], [140, 1010, 1775, 65]],
            frame_width=1920,
            frame_height=1080,
        )
        self.assertIsNotNone(union)
        if union is None:
            self.fail("Expected union PixelBox")
        self.assertEqual(union.x, 0)
        self.assertEqual(union.y, 1010 - DEFAULT_PADDING_PX)
        self.assertEqual(union.right, 1920)
        self.assertEqual(union.bottom, 1080)
        self.assertIsNone(tracker.compute_union_bbox([], 1920, 1080))

        b1 = PixelBox(100, 100, 50, 50)
        b2 = PixelBox(125, 100, 50, 50)
        self.assertGreater(b1.iou(b2), 0.3)
        self.assertEqual(b1.edge_distance(b2), 0.0)
        self.assertAlmostEqual(b1.edge_distance(PixelBox(160, 100, 20, 50)), 10.0)
        with self.assertRaises(ValueError):
            PixelBox.from_list([1, 2, 3])
        with self.assertRaises(ValueError):
            PixelBox.from_list([1, 2, 0, 10])

    def test_classify_zone_roles_and_multi_zone_assignment(self) -> None:
        main_zone = BlurZone(id="blur_main", x=0.06, y=0.77, w=0.88, h=0.18, mode="dynamic", padding_px=12)
        top_note = BlurZone(id="blur_top", x=0.15, y=0.05, w=0.70, h=0.12, mode="dynamic", padding_px=10)
        corner_logo = BlurZone(id="blur_logo", x=0.82, y=0.03, w=0.15, h=0.08, mode="static", padding_px=4)
        mid_custom = BlurZone(id="blur_mid", x=0.30, y=0.42, w=0.40, h=0.12, mode="static")

        self.assertEqual(classify_zone_role(main_zone), "main_subtitle")
        self.assertEqual(classify_zone_role(top_note), "top_annotation")
        self.assertEqual(classify_zone_role(corner_logo), "corner_overlay")
        self.assertEqual(classify_zone_role(mid_custom), "custom")

        cue = CueV4(
            id="cue_0001",
            index=1,
            start_ms=1000,
            end_ms=4000,
            translated_text="Tiêu Viêm xuất chiêu",
            ocr_bboxes=[
                [400, 870, 200, 50],
                [620, 872, 260, 48],
                [500, 75, 420, 54],
            ],
        )
        tracker = OcrBBoxTracker()
        unions = tracker.build_cue_zone_unions(cue, [main_zone, top_note, corner_logo], 1920, 1080)
        self.assertIn("blur_main", unions)
        self.assertIn("blur_top", unions)
        self.assertNotIn("blur_logo", unions)
        # Main zone union covers [400..880] + 12px padding on each side.
        self.assertEqual(unions["blur_main"].x, 388)
        self.assertEqual(unions["blur_main"].right, 892)
        # Top zone union covers [500..920] + 10px padding.
        self.assertEqual(unions["blur_top"].x, 490)
        self.assertEqual(unions["blur_top"].right, 930)

        clamped = tracker.normalize_cue_bboxes(cue, 1920, 1080, padding_px=4)
        self.assertEqual(len(clamped), 3)

    def test_resolver_supports_dynamic_ocr_time_gated_and_static_modes(self) -> None:
        meta = VideoMeta(width=1920, height=1080, fps=30.0, duration_ms=15_000)
        zones = [
            BlurZone(id="z_dyn", x=0.06, y=0.77, w=0.88, h=0.18, mode="dynamic", padding_px=12),
            BlurZone(id="z_gated", x=0.15, y=0.05, w=0.70, h=0.12, mode="dynamic", label="Ghi chú [time_gated]", padding_px=8),
            BlurZone(id="z_static", x=0.82, y=0.03, w=0.15, h=0.08, mode="static", padding_px=4),
            BlurZone(id="z_disabled", x=0.02, y=0.02, w=0.10, h=0.10, mode="static", enabled=False),
        ]
        cues = [
            CueV4(id="cue_1", index=1, start_ms=1000, end_ms=3000, ocr_bboxes=[[400, 880, 500, 60], [500, 70, 300, 50]]),
            CueV4(id="cue_2", index=2, start_ms=5000, end_ms=7000, ocr_bboxes=[[450, 880, 400, 60]]),
        ]
        resolver = MultiZoneMaskResolver()
        spans, warnings = resolver.resolve(meta, zones, cues)
        self.assertEqual(warnings, [])

        by_zone: dict[str, list[str]] = {}
        for span in spans:
            by_zone.setdefault(span.zone_id, []).append(span.mode)

        self.assertEqual(by_zone["z_dyn"], ["dynamic_ocr", "dynamic_ocr"])
        self.assertEqual(by_zone["z_gated"], ["time_gated"])
        self.assertEqual(by_zone["z_static"], ["static"])
        self.assertNotIn("z_disabled", by_zone)

        # Static span runs across full video duration.
        static_span = next(s for s in spans if s.zone_id == "z_static")
        self.assertEqual((static_span.start_ms, static_span.end_ms), (0, 15_000))

        # time_gated span uses full zone pixel box rather than tight word bbox.
        gated_span = next(s for s in spans if s.zone_id == "z_gated")
        expected_zone_box = normalized_zone_to_pixel_box(0.15, 0.05, 0.70, 0.12, 1920, 1080, padding_px=8)
        self.assertEqual(gated_span.bbox, expected_zone_box)

        # Explicit mode override switches z_dyn to time_gated cleanly.
        spans_override, _ = resolver.resolve(meta, zones, cues, zone_mode_overrides={"z_dyn": "time_gated"})
        dyn_override_modes = [s.mode for s in spans_override if s.zone_id == "z_dyn"]
        self.assertEqual(dyn_override_modes, ["time_gated", "time_gated"])

    def test_resolver_warns_when_dynamic_zone_missing_bboxes_or_cues(self) -> None:
        meta = VideoMeta(width=1280, height=720, fps=25.0, duration_ms=10_000)
        zone = BlurZone(id="z_dyn", x=0.1, y=0.8, w=0.8, h=0.15, mode="dynamic")
        resolver = MultiZoneMaskResolver()

        spans_no_cues, warns_no_cues = resolver.resolve(meta, [zone], [])
        self.assertEqual(spans_no_cues, [])
        self.assertEqual(len(warns_no_cues), 1)

        cue_no_box = CueV4(id="cue_1", index=1, start_ms=1000, end_ms=3000, translated_text="Hello")
        spans_fallback, warns_fallback = resolver.resolve(meta, [zone], [cue_no_box])
        self.assertEqual(len(spans_fallback), 1)
        self.assertEqual(spans_fallback[0].mode, "time_gated")
        self.assertEqual(len(warns_fallback), 1)

    def test_multi_zone_ocr_engine_extracts_orders_deduplicates_and_cancels(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "clip.mp4"
            video.write_bytes(b"mock-video")

            def fake_runner(_path: str, zone: OcrZone, _cancel: Event | None) -> list[ZoneOcrCueDetection]:
                if zone.id == "ocr_main":
                    return [
                        ZoneOcrCueDetection(
                            start_ms=1000,
                            end_ms=3000,
                            text="三十年河东",
                            word_bboxes=(PixelBox(300, 860, 200, 60), PixelBox(520, 860, 200, 60)),
                            zone_id=zone.id,
                        ),
                        ZoneOcrCueDetection(
                            start_ms=5000,
                            end_ms=7000,
                            text="莫欺少年穷",
                            word_bboxes=(),
                            zone_id=zone.id,
                        ),
                    ]
                return [
                    # Duplicate overlapping text across secondary zone should merge word boxes.
                    ZoneOcrCueDetection(
                        start_ms=1100,
                        end_ms=3050,
                        text="三十年河东",
                        word_bboxes=(PixelBox(730, 860, 100, 60),),
                        zone_id=zone.id,
                    ),
                    ZoneOcrCueDetection(
                        start_ms=2000,
                        end_ms=4000,
                        text="佛怒火莲",
                        word_bboxes=(PixelBox(500, 80, 320, 64),),
                        zone_id=zone.id,
                    ),
                ]

            engine = MultiZoneOcrEngine(
                zone_runner=fake_runner,
                video_meta_provider=lambda _p: VideoMeta(width=1920, height=1080, fps=30.0, duration_ms=10_000),
            )
            self.assertIsInstance(engine, IMultiZoneOcrEngine)

            progress_events: list[float] = []
            zones = [
                OcrZone(id="ocr_sign", x=0.15, y=0.06, w=0.70, h=0.12, priority=2),
                OcrZone(id="ocr_main", x=0.08, y=0.78, w=0.84, h=0.16, priority=1),
                OcrZone(id="ocr_off", x=0.1, y=0.1, w=0.2, h=0.1, enabled=False),
            ]
            cues = engine.extract_cues(
                str(video),
                zones,
                on_progress=lambda pct, _msg: progress_events.append(pct),
            )
            self.assertEqual(len(cues), 3)
            self.assertEqual([c.index for c in cues], [1, 2, 3])
            self.assertEqual(cues[0].raw_text, "三十年河东")
            self.assertEqual(cues[0].end_ms, 3050)
            self.assertEqual(len(cues[0].ocr_bboxes), 3)
            self.assertEqual(cues[1].raw_text, "佛怒火莲")
            self.assertEqual(len(cues[2].ocr_bboxes), 1)
            self.assertEqual(progress_events[-1], 100.0)

            cancel = Event()
            cancel.set()
            self.assertEqual(engine.extract_cues(str(video), zones, cancel=cancel), [])
            self.assertEqual(engine.extract_cues(str(video), [zones[2]]), [])

            unconfigured = MultiZoneOcrEngine()
            with self.assertRaises(RuntimeError):
                unconfigured.extract_cues(str(video), [zones[1]])


if __name__ == "__main__":
    unittest.main()
