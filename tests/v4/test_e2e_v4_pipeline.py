"""Real End-to-End VietSub Studio v4.0 pipeline, live Flask API, MCP v3+v4, and v3 hook tests."""
from __future__ import annotations

import math
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

try:
    from .. import _isolation
except ImportError:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import _isolation
assert _isolation is not None

import app
from vietsub.services.translate import prompts as translate_prompts
from vietsub.services.workflow import runner as workflow_runner
from vietsub.v4 import pipeline_hooks
from vietsub.v4.audio import (
    AudioModelManager,
    EdgeTtsAdapter,
    HybridAudioMixer,
    HybridBedBuilder,
    MultiVoiceTtsEngine,
    SpeakerDiarizer,
    VocalSeparator,
    VoiceCaster,
)
from vietsub.v4.audio._dsp import write_wav_pcm16
from vietsub.v4.audio.tts_engine import ShortenRequestItem
from vietsub.v4.contracts.project import (
    AudioConfig,
    BlurZone,
    OcrZone,
    ProjectV4,
    SubtitleStylePreset,
    VoiceCastEntry,
)
from vietsub.v4.contracts.series import (
    CharacterProfile,
    ContinuityMemory,
    GlossaryTerm,
    PronounRule,
    SeriesProfileV4,
)
from vietsub.v4.qc_mcp import (
    ContinuityMemoryService,
    FfmpegMediaProber,
    QcGuardEngine,
    SeriesProfileStore,
)
from vietsub.v4.visual import (
    AssSubtitleEngine,
    DynamicMaskGenerator,
    FfmpegVisualFilterBuilder,
    HardwareEncoderDetector,
    KeywordHighlightExtractor,
    MultiZoneOcrEngine,
    PixelBox,
    SubtitleRendererV4,
    VietnameseLineBreaker,
    ZoneOcrCueDetection,
    probe_video_meta,
)

FFMPEG_BIN = shutil.which("ffmpeg")
FFPROBE_BIN = shutil.which("ffprobe")


def _synthesize_harmonic_voice(
    sample_rate: int,
    duration_s: float,
    *,
    f0_hz: float,
    amplitude: float = 0.45,
) -> list[float]:
    """Generate a rich voice-like periodic harmonic signal with syllable-like AM envelope."""
    total = max(1, round(sample_rate * duration_s))
    samples: list[float] = [0.0] * total
    fade = max(1, int(sample_rate * 0.015))
    two_pi = 2.0 * math.pi
    for idx in range(total):
        t = idx / float(sample_rate)
        # 4.2 Hz syllable modulation + first 4 voice harmonics for reliable autocorrelation F0 detection.
        syllable = 0.65 + 0.35 * math.sin(two_pi * 4.2 * t)
        wave = (
            0.55 * math.sin(two_pi * f0_hz * t)
            + 0.25 * math.sin(two_pi * (2.0 * f0_hz) * t)
            + 0.12 * math.sin(two_pi * (3.0 * f0_hz) * t)
            + 0.08 * math.sin(two_pi * (4.0 * f0_hz) * t)
        )
        env = 1.0
        if idx < fade:
            env = idx / float(fade)
        elif idx > total - fade:
            env = max(0.0, (total - idx) / float(fade))
        samples[idx] = max(-0.95, min(0.95, amplitude * syllable * env * wave))
    return samples


def _build_synthetic_16s_video(work_dir: Path) -> Path:
    """Create a real 16s 1280x720@24fps MP4 with stereo BGM, 2 distinct-pitch overlapping speakers, and hardsubs."""
    assert FFMPEG_BIN is not None
    sr = 48_000
    duration_s = 16.0
    total = int(sr * duration_s)
    two_pi = 2.0 * math.pi

    left = [0.0] * total
    right = [0.0] * total
    # Gentle stereo musical bed (different L/R phase so center-channel vocal separation preserves stereo BGM).
    for idx in range(total):
        t = idx / float(sr)
        chord_l = 0.10 * math.sin(two_pi * 220.0 * t) + 0.06 * math.sin(two_pi * 329.63 * t)
        chord_r = 0.10 * math.sin(two_pi * 220.0 * t + 1.1) + 0.06 * math.sin(two_pi * 440.0 * t + 0.7)
        left[idx] = chord_l
        right[idx] = chord_r

    def _overlay_voice(start_s: float, end_s: float, f0_hz: float) -> None:
        voice = _synthesize_harmonic_voice(sr, end_s - start_s, f0_hz=f0_hz, amplitude=0.42)
        offset = int(start_s * sr)
        for i, sample in enumerate(voice):
            pos = offset + i
            if 0 <= pos < total:
                left[pos] = max(-0.98, min(0.98, left[pos] + sample))
                right[pos] = max(-0.98, min(0.98, right[pos] + sample))

    # Speaker 1 (male ~120 Hz): 1.0–4.0s, 4.5–7.0s, 11.2–14.8s
    # Speaker 2 (female ~260 Hz): 6.4–9.4s (overlaps Speaker 1 at 6.4–7.0s!), 9.6–11.0s
    _overlay_voice(1.0, 4.0, 120.0)
    _overlay_voice(4.5, 7.0, 122.0)
    _overlay_voice(6.4, 9.4, 260.0)
    _overlay_voice(9.6, 11.0, 255.0)
    _overlay_voice(11.2, 14.8, 118.0)

    interleaved: list[int] = []
    for l_val, r_val in zip(left, right, strict=True):
        interleaved.append(max(-32767, min(32767, round(l_val * 32767.0))))
        interleaved.append(max(-32767, min(32767, round(r_val * 32767.0))))
    work_dir.mkdir(parents=True, exist_ok=True)
    wav_path = work_dir / "source_audio.wav"
    write_wav_pcm16(wav_path, interleaved, sr, channels=2)

    mp4_path = work_dir / "test_episode_16s.mp4"
    # Burn a bottom hardsub bar (y=590..660) + top-right corner annotation box (x=960..1240, y=30..100).
    vf = (
        "drawbox=x=240:y=590:w=800:h=70:color=white@0.85:t=fill:enable='between(t,1,15)',"
        "drawbox=x=960:y=30:w=280:h=68:color=yellow@0.85:t=fill"
    )
    cmd = [
        FFMPEG_BIN,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=1280x720:rate=24:duration=16",
        "-i",
        str(wav_path),
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-aac_coder",
        "fast",
        "-b:a",
        "192k",
        "-shortest",
        str(mp4_path),
    ]
    completed = subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if completed.returncode != 0 or not mp4_path.is_file():
        raise RuntimeError(f"Failed generating synthetic test video: {completed.stderr}")
    return mp4_path


def _offline_tts_edge_runner(text: str, voice_id: str, raw_out: Path, _cancel: object) -> Path:
    """Deterministic offline WAV generator proportional to Vietnamese syllable count."""
    sr = 24_000
    words = [w for w in text.strip().split() if w]
    # ~0.28s per Vietnamese word so a 16-word sentence inside a 2.5s slot (~4.5s raw) triggers Auto-Shorten!
    duration_s = max(0.55, len(words) * 0.28)
    f0 = 240.0 if "HoaiMy" in voice_id else 135.0
    mono = _synthesize_harmonic_voice(sr, duration_s, f0_hz=f0, amplitude=0.52)
    pcm = [max(-32767, min(32767, round(v * 32767.0))) for v in mono]
    wav_path = raw_out.with_suffix(".wav")
    write_wav_pcm16(wav_path, pcm, sr, channels=1)
    return wav_path


def _batch_shorten_stub(items: list[ShortenRequestItem]) -> dict[str, str]:
    """Simulate 1-batch LLM Vietnamese condensation targeting syllable_budget."""
    shortened: dict[str, str] = {}
    for item in items:
        words = item.original_text.split()
        target = max(4, min(len(words) - 2, item.syllable_budget))
        shortened[item.cue_id] = " ".join(words[:target]).rstrip(",;:") + "!"
    return shortened


@unittest.skipUnless(FFMPEG_BIN and FFPROBE_BIN, "FFmpeg and FFprobe are required for E2E v4 tests")
class EndToEndV4PipelineTests(unittest.TestCase):
    def test_full_v4_pipeline_end_to_end_16s_video(self) -> None:
        t0 = time.perf_counter()
        with tempfile.TemporaryDirectory(prefix="v4-e2e-") as tmp:
            root = Path(tmp)
            source_mp4 = _build_synthetic_16s_video(root / "src")
            meta = probe_video_meta(source_mp4, ffprobe_path=FFPROBE_BIN)
            self.assertEqual((meta.width, meta.height), (1280, 720))
            self.assertGreaterEqual(meta.duration_ms, 15_500)

            # 1. Series Profile (2 OCR zones, 2 Blur zones, glossary, voice cast, -14 LUFS audio config)
            ocr_zones = [
                OcrZone(id="ocr_bottom", x=0.15, y=0.78, w=0.70, h=0.16, label="Hardsub đáy", lang="ch", priority=1),
                OcrZone(id="ocr_top", x=0.72, y=0.02, w=0.26, h=0.14, label="Chú thích góc trên", lang="ch", priority=2),
            ]
            blur_zones = [
                BlurZone(
                    id="blur_bottom",
                    x=0.14,
                    y=0.77,
                    w=0.72,
                    h=0.18,
                    mode="dynamic",
                    mask_type="gaussian",
                    feather_px=10,
                    padding_px=8,
                    hysteresis_ms=350,
                    fade_ms=100,
                    blur_sigma=12.0,
                    label="Che sub gốc đáy",
                ),
                BlurZone(
                    id="blur_top_note",
                    x=0.72,
                    y=0.02,
                    w=0.26,
                    h=0.14,
                    mode="static",
                    mask_type="boxblur",
                    feather_px=6,
                    padding_px=4,
                    hysteresis_ms=0,
                    fade_ms=0,
                    blur_sigma=10.0,
                    label="Che chú thích góc trên",
                ),
            ]
            profile = SeriesProfileV4(
                profile_id="series_e2e_doupo",
                series_name="Đấu Phá Thương Khung",
                ocr_zones=ocr_zones,
                blur_zones=blur_zones,
                subtitle_style_preset=SubtitleStylePreset(
                    preset_id="capcut_viral_pop",
                    name="CapCut Viral Pop",
                    font="Be Vietnam Pro",
                    size=44,
                    primary_color="#ffffff",
                    highlight_color="#ffd54a",
                    pop_in_animation="word_pop",
                    rounded_box_bg=True,
                    border_style="box",
                ),
                glossary=[
                    GlossaryTerm(source="萧炎", target="Tiêu Viêm", note="Nam chính", category="character"),
                    GlossaryTerm(source="薰儿", target="Huân Nhi", note="Nữ chính", category="character"),
                ],
                voice_cast={
                    "SPK_01": VoiceCastEntry(voice_id="vi-VN-NamMinhNeural", provider="edge_tts", pitch=0.0, rate=1.0),
                    "SPK_02": VoiceCastEntry(voice_id="vi-VN-HoaiMyNeural", provider="edge_tts", pitch=1.0, rate=1.0),
                },
                audio_config=AudioConfig(
                    vocal_isolation_enabled=True,
                    hybrid_gating_enabled=True,
                    gating_crossfade_ms=150,
                    ducking_db=-12.0,
                    target_lufs=-14.0,
                    max_tts_speed=1.35,
                    audio_mode="instrumental",
                    bgm_volume=0.45,
                    tts_enabled=True,
                    diarization_enabled=True,
                    auto_shorten_enabled=True,
                ),
                continuity_memory=ContinuityMemory(
                    characters=[
                        CharacterProfile(character_id="c1", name="Tiêu Viêm", gender="male", speaker_id="SPK_01"),
                        CharacterProfile(character_id="c2", name="Huân Nhi", gender="female", speaker_id="SPK_02"),
                    ],
                    pronoun_matrix=[
                        PronounRule(
                            speaker="Huân Nhi",
                            listener="Tiêu Viêm",
                            self_pronoun="muội",
                            address_pronoun="Tiêu Viêm ca ca",
                        )
                    ],
                ),
            )
            profile.validate()

            # 2. Multi-Zone OCR + BBox tracking
            def fake_zone_ocr(_video: str, zone: OcrZone, _cancel: object) -> list[ZoneOcrCueDetection]:
                if zone.id == "ocr_bottom":
                    return [
                        ZoneOcrCueDetection(
                            start_ms=1000,
                            end_ms=4000,
                            text="萧炎，三十年河东！",
                            word_bboxes=(PixelBox(280, 595, 720, 62),),
                            zone_id=zone.id,
                        ),
                        ZoneOcrCueDetection(
                            start_ms=4500,
                            end_ms=7000,
                            text="今日我必突破斗师境界！",
                            word_bboxes=(PixelBox(260, 595, 760, 62),),
                            zone_id=zone.id,
                        ),
                        ZoneOcrCueDetection(
                            start_ms=6400,
                            end_ms=9400,
                            text="薰儿前来相助萧炎哥哥！",
                            word_bboxes=(PixelBox(300, 595, 680, 62),),
                            zone_id=zone.id,
                        ),
                        ZoneOcrCueDetection(
                            start_ms=9600,
                            end_ms=11000,
                            text="快看绝招！",
                            word_bboxes=(PixelBox(440, 595, 400, 62),),
                            zone_id=zone.id,
                        ),
                        ZoneOcrCueDetection(
                            start_ms=11200,
                            end_ms=14800,
                            text="三年之后，我必上云岚宗！",
                            word_bboxes=(PixelBox(290, 595, 700, 62),),
                            zone_id=zone.id,
                        ),
                    ]
                return []

            ocr_engine = MultiZoneOcrEngine(
                zone_runner=fake_zone_ocr,
                video_meta_provider=lambda p: probe_video_meta(p, ffprobe_path=FFPROBE_BIN),
            )
            cues = ocr_engine.extract_cues(str(source_mp4), profile.ocr_zones)
            self.assertEqual(len(cues), 5)
            self.assertTrue(all(len(cue.ocr_bboxes) >= 1 for cue in cues))

            # Assign Vietnamese translations (cue #2 intentionally long to trigger Auto-Shorten!)
            translations = [
                "Tiêu Viêm, ba mươi năm Hà Đông!",
                "Hôm nay ta thực sự nhất định phải lập tức đột phá cảnh giới Đấu Sư để cho toàn tộc thấy rõ!",
                "Huân Nhi tới giúp Tiêu Viêm ca ca ngay đây!",
                "Cẩn thận chiêu 'Phần Quyết'!",
                "Ba năm sau, ta nhất định lên Vân Lam Tông!",
            ]
            for cue, vi_text in zip(cues, translations, strict=True):
                cue.translated_text = vi_text

            project = ProjectV4(
                project_id="proj_e2e_ep01",
                series_profile_id=profile.profile_id,
                episode_number=1,
                source_video_path=str(source_mp4),
                video_meta=meta,
                ocr_zones=profile.ocr_zones,
                blur_zones=profile.blur_zones,
                cues=cues,
                voice_cast=dict(profile.voice_cast),
                subtitle_style_preset=profile.subtitle_style_preset,
                audio_config=profile.audio_config,
                project_name="Đấu Phá Thương Khung - Tập 1",
            )

            # 3. Speaker Diarization & Multi-Voice Casting
            model_mgr = AudioModelManager(root / "models")
            diarizer = SpeakerDiarizer(model_manager=model_mgr, ffmpeg_path=FFMPEG_BIN)
            diar_result = diarizer.diarize_with_profiles(str(source_mp4), project.cues)
            self.assertGreaterEqual(len(diar_result.profiles), 2)
            cast_result = VoiceCaster().cast_speakers(
                diar_result.profiles,
                diar_result.cues,
                series_profile=profile,
                existing_voice_cast=project.voice_cast,
            )
            project.cues = cast_result.cues
            project.voice_cast = cast_result.voice_cast
            # Ensure overlapping cues #2 and #3 belong to distinct speakers for multi-lane mixing.
            self.assertNotEqual(project.cues[1].speaker_id, project.cues[2].speaker_id)

            # 4. Vocal Isolation + Hybrid Gating stems
            separator = VocalSeparator(
                model_manager=model_mgr,
                cache_dir=root / "stem_cache",
                ffmpeg_path=FFMPEG_BIN,
            )
            stems, _meta = separator.isolate_with_metadata(
                str(source_mp4),
                str(root / "stems"),
                project.audio_config,
            )
            self.assertTrue(Path(stems.vocals_path).is_file())
            self.assertTrue(Path(stems.instrumental_path).is_file())

            # 5. Multi-Voice TTS + Auto-Shorten + Multi-Lane
            offline_adapter = EdgeTtsAdapter(
                ffmpeg_path=FFMPEG_BIN,
                trim_silence=False,
                edge_runner=_offline_tts_edge_runner,
            )
            tts_engine = MultiVoiceTtsEngine(
                adapters={"edge_tts": offline_adapter},
                cache_dir=root / "tts_cache",
                ffmpeg_path=FFMPEG_BIN,
                batch_shorten_callback=_batch_shorten_stub,
            )
            project.cues = tts_engine.synthesize_cues(
                project.cues,
                project.voice_cast,
                project.audio_config,
                str(root / "tts"),
            )
            self.assertTrue(all(cue.tts.status == "ready" and Path(cue.tts.audio_path).is_file() for cue in project.cues))
            self.assertGreaterEqual(project.cues[1].tts.auto_shortened_count, 1)
            self.assertNotEqual(project.cues[1].tts.lane_index, project.cues[2].tts.lane_index)

            # 6. Hybrid Audio Mixer (Hybrid Gating + Sidechain Ducking + 2-pass -14 LUFS loudnorm)
            bed_builder = HybridBedBuilder(ffmpeg_path=FFMPEG_BIN)
            mixer = HybridAudioMixer(bed_builder=bed_builder, ffmpeg_path=FFMPEG_BIN)
            mixed_wav = root / "mix" / "master.wav"
            mix_result = mixer.mix_tracks(
                str(source_mp4),
                stems.instrumental_path,
                project.cues,
                project.audio_config,
                str(mixed_wav),
            )
            self.assertTrue(Path(mix_result.output_path).is_file())
            self.assertAlmostEqual(mix_result.measured_lufs, -14.0, delta=1.0)

            # 7. Semantic Vietnamese Line-Breaking + Keyword Highlight + Dynamic maskedmerge Blur + ASS Render
            line_breaker = VietnameseLineBreaker(keyword_extractor=KeywordHighlightExtractor())
            project.cues = line_breaker.format_cues(
                project.cues,
                project.subtitle_style_preset,
                glossary=profile.glossary,
            )
            self.assertTrue(all(len(cue.formatted_lines) >= 1 for cue in project.cues))
            self.assertTrue(any(len(cue.keywords) >= 1 for cue in project.cues))

            mask_gen = DynamicMaskGenerator(mask_fps=12.0, default_hysteresis_ms=350, default_fade_ms=100)
            enc_det = HardwareEncoderDetector()
            filter_builder = FfmpegVisualFilterBuilder(mask_generator=mask_gen, encoder_detector=enc_det)
            mask_preview = filter_builder.build_mask_filtergraph(project.video_meta, project.blur_zones, project.cues)
            self.assertIn("maskedmerge", mask_preview.filtergraph)

            fonts_dir = Path(app.RESOURCE_DIR) / "static" / "fonts"
            renderer = SubtitleRendererV4(
                ass_engine=AssSubtitleEngine(),
                mask_generator=mask_gen,
                filter_builder=filter_builder,
                encoder_detector=enc_det,
                ffmpeg_path=FFMPEG_BIN,
                ffprobe_path=FFPROBE_BIN,
                fonts_dir=fonts_dir if fonts_dir.is_dir() else None,
                preferred_encoder="libx264",
            )
            export_dir = root / "exports"
            export_dir.mkdir(parents=True, exist_ok=True)
            output_mp4 = export_dir / profile.render_output_filename(1, "Hẹn ước ba năm")
            render_state = renderer.render_video(
                project,
                str(output_mp4),
                extra_audio_path=mix_result.output_path,
            )
            self.assertEqual(render_state.status, "success", render_state.error)
            self.assertTrue(output_mp4.is_file())
            self.assertGreater(output_mp4.stat().st_size, 20_000)
            project.render_state = render_state

            # Verify zero leaked temporary files in export_dir
            export_files = [p.name for p in export_dir.iterdir()]
            self.assertEqual(export_files, [output_mp4.name])

            # Probe final MP4 streams and real integrated loudness (-14 ± 1.0 LUFS)
            final_meta = probe_video_meta(output_mp4, ffprobe_path=FFPROBE_BIN)
            self.assertEqual((final_meta.width, final_meta.height), (1280, 720))
            self.assertGreaterEqual(final_meta.duration_ms, 15_000)
            self.assertGreaterEqual(final_meta.audio_sample_rate, 24_000)

            prober = FfmpegMediaProber(ffmpeg_bin=FFMPEG_BIN, ffprobe_bin=FFPROBE_BIN)
            metrics = prober.probe(output_mp4)
            self.assertIsNotNone(metrics.measured_lufs)
            assert metrics.measured_lufs is not None
            self.assertGreaterEqual(metrics.measured_lufs, -15.0)
            self.assertLessEqual(metrics.measured_lufs, -13.0)

            # 8. Pre-Publish QC Guard on rendered MP4
            qc_engine = QcGuardEngine(media_prober=prober, verify_tts_files=True, probe_output_media=True)
            qc_report = qc_engine.analyze(project, series_profile=profile)
            project.qc_report = qc_report
            self.assertTrue(qc_report.passed, f"QC failed with issues: {qc_report.issues}")
            self.assertGreaterEqual(qc_report.score, 85.0)
            self.assertIsNotNone(qc_report.measured_lufs)
            self.assertIsNotNone(qc_report.true_peak_dbtp)

            # 9. Continuity Memory Extraction
            continuity_svc = ContinuityMemoryService()
            updated_profile = continuity_svc.update_memory_from_episode(profile, project)
            self.assertEqual(len(updated_profile.continuity_memory.episode_summaries), 1)
            self.assertEqual(updated_profile.continuity_memory.episode_summaries[0].episode_number, 1)
            ctx_prompt = continuity_svc.build_translation_context(updated_profile, max_tokens=1500)
            self.assertIn("Tiêu Viêm", ctx_prompt)
            self.assertIn("Huân Nhi", ctx_prompt)

            # Persist and reload project.vss.json cleanly
            vss_path = export_dir / "project.vss.json"
            project.save(vss_path)
            self.assertEqual(ProjectV4.load(vss_path), project)

            elapsed = time.perf_counter() - t0
            self.assertLess(elapsed, 120.0)


class LiveFlaskMcpAndHooksIntegrationTests(unittest.TestCase):
    def test_live_flask_v4_api_sse_and_static_assets(self) -> None:
        with (
            tempfile.TemporaryDirectory(prefix="v4-flask-") as tmp,
            patch.object(app, "CONFIG_DIR", tmp),
            patch.dict(app.app.config, TESTING=True),
        ):
            assert app.v4_api is not None
            app.v4_api.manager.reset()
            client = app.app.test_client()

            # Root page & v4 static assets served cleanly
            home = client.get("/")
            self.assertEqual(home.status_code, 200)
            self.assertIn(b"/static/v4/ui/v4-host-bridge.js", home.data)
            self.assertIn(b"editor-v4-mode-btn", home.data)
            with client.get("/static/v4/contracts.js") as asset_a:
                self.assertEqual(asset_a.status_code, 200)
            with client.get("/static/v4/ui/v4-host-bridge.js") as asset_b:
                self.assertEqual(asset_b.status_code, 200)
            with client.get("/static/v4/ui/v4-studio.css") as asset_c:
                self.assertEqual(asset_c.status_code, 200)

            # Live v4 health & built-in style presets
            health = client.get("/api/v4/health")
            self.assertEqual(health.status_code, 200)
            self.assertEqual(health.get_json()["mode"], "live")

            presets = client.get("/api/v4/style-presets")
            self.assertEqual(presets.status_code, 200)
            self.assertGreaterEqual(presets.get_json()["total"], 5)

            models = client.get("/api/v4/audio/models")
            self.assertEqual(models.status_code, 200)
            self.assertIn("active_provider", models.get_json())

            # Create Series Profile & Project, apply series, shorten cue, analyze QC, read SSE
            sp_res = client.post(
                "/api/v4/series-profiles",
                json={"profile_id": "sp_live", "series_name": "Test Series", "version": "4.0"},
            )
            self.assertEqual(sp_res.status_code, 201)

            proj_payload = {
                "project_id": "proj_live_1",
                "version": "4.0",
                "project_name": "Tap 1",
                "cues": [
                    {
                        "id": "cue_0001",
                        "index": 1,
                        "start_ms": 500,
                        "end_ms": 2500,
                        "raw_text": "你好世界",
                        "translated_text": "Hôm nay thực sự rất là vui khi gặp tất cả mọi người ở đây!",
                        "tts": {"speed_ratio": 1.6},
                    }
                ],
            }
            p_res = client.post("/api/v4/projects", json=proj_payload)
            self.assertEqual(p_res.status_code, 201)

            apply_res = client.post("/api/v4/series-profiles/sp_live/apply/proj_live_1", json={})
            self.assertEqual(apply_res.status_code, 200)
            self.assertEqual(apply_res.get_json()["project"]["series_profile_id"], "sp_live")

            short_res = client.post("/api/v4/projects/proj_live_1/cues/cue_0001/shorten", json={})
            self.assertEqual(short_res.status_code, 200)
            self.assertTrue(short_res.get_json()["shortened"])
            self.assertEqual(short_res.get_json()["cue"]["tts"]["auto_shortened_count"], 1)

            qc_res = client.post("/api/v4/projects/proj_live_1/qc/analyze", json={})
            self.assertEqual(qc_res.status_code, 200)
            self.assertIn("score", qc_res.get_json()["qc_report"])

            sse_res = client.get("/api/v4/events?once=1&project_id=proj_live_1")
            self.assertEqual(sse_res.status_code, 200)
            sse_text = sse_res.get_data(as_text=True)
            self.assertIn("event: v4.hello", sse_text)
            self.assertIn("event: v4.qc.completed", sse_text)

            # Cleanly delete project
            del_res = client.delete("/api/v4/projects/proj_live_1", json={})
            self.assertEqual(del_res.status_code, 200)
            self.assertTrue(del_res.get_json()["deleted"])

    def test_live_mcp_server_exposes_v3_and_v4_tools_and_resources(self) -> None:
        with (
            tempfile.TemporaryDirectory(prefix="v4-mcp-") as tmp,
            patch.object(app, "CONFIG_DIR", tmp),
        ):
            assert app.v4_api is not None
            app.v4_api.manager.reset()
            server = app._create_live_mcp_server()
            tools_resp = server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
            assert tools_resp is not None
            tool_names = {tool["name"] for tool in tools_resp["result"]["tools"]}
            self.assertEqual(len(tool_names), 46)
            for expected_v4 in (
                "v4_manage_series_profile",
                "v4_review_srt",
                "v4_cast_voices",
                "v4_qc_inspect",
                "v4_auto_fix_qc",
                "v4_batch_render",
                "v4_get_job_status",
                "v4_cancel_job",
            ):
                self.assertIn(expected_v4, tool_names)

            res_resp = server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "resources/list"})
            assert res_resp is not None
            uris = {item["uri"] for item in res_resp["result"]["resources"]}
            self.assertIn("vietsub://status", uris)
            self.assertIn("vietsub://v4/series-profiles", uris)

            create_call = server.handle_message({
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "v4_manage_series_profile",
                    "arguments": {
                        "action": "create",
                        "profile": {
                            "profile_id": "mcp_series_1",
                            "series_name": "Tiên Nghịch",
                            "version": "4.0",
                        },
                    },
                },
            })
            assert create_call is not None
            self.assertFalse(create_call["result"]["isError"])
            self.assertEqual(create_call["result"]["structuredContent"]["series_profile"]["profile_id"], "mcp_series_1")

    def test_v3_pipeline_continuity_memory_and_ocr_bbox_hooks(self) -> None:
        with tempfile.TemporaryDirectory(prefix="v4-hooks-") as tmp:
            root = Path(tmp)
            proj_dir = root / "ep1"
            proj_dir.mkdir()
            raw_srt = proj_dir / "ep1.raw.srt"
            vi_srt = proj_dir / "ep1.vi.srt"
            raw_srt.write_text("1\n00:00:01,000 --> 00:00:03,000\n萧炎你好\n", encoding="utf-8")
            vi_srt.write_text("1\n00:00:01,000 --> 00:00:03,000\nXin chào Tiêu Viêm!\n", encoding="utf-8")

            profile_store = SeriesProfileStore(root / "v4" / "series_profiles")
            profile_store.save(
                SeriesProfileV4(
                    profile_id="sp_hook",
                    series_name="Đấu Phá",
                    continuity_memory=ContinuityMemory(
                        characters=[CharacterProfile(character_id="c1", name="Tiêu Viêm", gender="male")],
                    ),
                )
            )

            ctx = pipeline_hooks.build_series_translation_context(root, "sp_hook")
            self.assertIn("Tiêu Viêm", ctx)
            prompt = translate_prompts.build_translation_prompt("1\n00:00:01,000 --> 00:00:03,000\n你好", continuity_context=ctx)
            self.assertIn("Tiêu Viêm", prompt)

            project_dict: dict[str, Any] = {
                "project_name": "Đấu Phá Tập 1",
                "project_dir": str(proj_dir),
                "video": str(proj_dir / "ep1.mp4"),
                "source_resolution": {"width": 1280, "height": 720},
                "crop_box": {"x": 0.1, "y": 0.8, "width": 0.8, "height": 0.15},
            }
            after_ocr = pipeline_hooks.sync_v4_project_after_ocr(
                project_dict,
                raw_srt,
                config_dir=root,
                ocr_bboxes_by_index={1: [[200, 600, 880, 64]]},
                series_profile_id="sp_hook",
            )
            self.assertIsNotNone(after_ocr)
            assert after_ocr is not None
            self.assertEqual(after_ocr.cues[0].ocr_bboxes, [[200, 600, 880, 64]])
            self.assertTrue((proj_dir / "project.vss.json").is_file())

            after_tr = pipeline_hooks.sync_v4_project_and_continuity_after_translate(
                project_dict,
                vi_srt,
                config_dir=root,
                series_profile_id="sp_hook",
            )
            self.assertIsNotNone(after_tr)
            reloaded_profile = profile_store.get("sp_hook")
            self.assertIsNotNone(reloaded_profile)
            assert reloaded_profile is not None
            self.assertEqual(len(reloaded_profile.continuity_memory.episode_summaries), 1)

            # Verify workflow_runner._translation_setup injects continuity_context when active_series_profile_id is set
            with (
                patch.object(app, "CONFIG_DIR", str(root)),
                patch.object(
                    app,
                    "get_translation_runtime_config",
                    return_value={"provider": "deepseek", "label": "DeepSeek", "model": "deepseek-chat"},
                ),
            ):
                runtime_cfg = workflow_runner._translation_setup(
                    {"active_series_profile_id": "sp_hook"},
                    "",
                    False,
                )
            self.assertIn("Tiêu Viêm", runtime_cfg.get("continuity_context", ""))
            self.assertEqual(runtime_cfg.get("series_profile_id"), "sp_hook")


if __name__ == "__main__":
    unittest.main()
