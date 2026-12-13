"""Unit tests for HybridAudioMixer (multi-lane, sidechain ducking, 2-pass -14 LUFS), WaveformPeakExtractor, and routes."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from flask import Flask

from tests.v4.audio._synth import write_segmented_wav, write_sine_wav
from vietsub.v4.audio import (
    QC_FLAG_SAME_SPEAKER_OVERLAP,
    HybridAudioMixer,
    WaveformPeakExtractor,
    assign_multi_lane_cues,
    build_sidechain_mix_filter_script,
    create_audio_blueprint,
    create_default_audio_services,
    measure_loudness_ffmpeg,
    read_wav_pcm16,
)
from vietsub.v4.audio._dsp import (
    resolve_ffmpeg,
    rms_energy,
    slice_mono_ms,
    to_mono_floats,
)
from vietsub.v4.contracts.events import InMemoryEventBus
from vietsub.v4.contracts.project import (
    AudioConfig,
    CueTtsState,
    CueV4,
    ProjectV4,
    VoiceCastEntry,
)
from vietsub.v4.interfaces.audio import IHybridAudioMixer
from vietsub.v4.mocks.providers import InMemoryProjectRepository


class MixerLoudnormAndWaveformTests(unittest.TestCase):
    def test_multi_lane_assignment_separates_different_speakers_and_handles_same_speaker(self) -> None:
        cues = [
            # SPK_01 [0..2000] -> lane 0
            CueV4(
                id="c1",
                index=1,
                start_ms=0,
                end_ms=2000,
                speaker_id="SPK_01",
                translated_text="A",
                tts=CueTtsState(audio_path="a.wav", duration_ms=2000, status="ready"),
            ),
            # SPK_02 [800..2500] overlaps SPK_01 -> lane 1
            CueV4(
                id="c2",
                index=2,
                start_ms=800,
                end_ms=2500,
                speaker_id="SPK_02",
                translated_text="B",
                tts=CueTtsState(audio_path="b.wav", duration_ms=1700, status="ready"),
            ),
            # SPK_03 [1000..2200] overlaps SPK_01 & SPK_02 -> lane 2
            CueV4(
                id="c3",
                index=3,
                start_ms=1000,
                end_ms=2200,
                speaker_id="SPK_03",
                translated_text="C",
                tts=CueTtsState(audio_path="c.wav", duration_ms=1200, status="ready"),
            ),
            # SPK_01 [1900..3000] slightly overlaps SPK_01 (100ms <= 200ms) -> nudged cleanly!
            CueV4(
                id="c4",
                index=4,
                start_ms=1900,
                end_ms=3000,
                speaker_id="SPK_01",
                translated_text="A2",
                tts=CueTtsState(audio_path="a2.wav", duration_ms=1100, status="ready"),
            ),
            # SPK_02 [1600..3200] heavily overlaps SPK_02 (900ms > 200ms) -> flagged SAME_SPEAKER_OVERLAP!
            CueV4(
                id="c5",
                index=5,
                start_ms=1600,
                end_ms=3200,
                speaker_id="SPK_02",
                translated_text="B2",
                tts=CueTtsState(audio_path="b2.wav", duration_ms=1600, status="ready"),
            ),
        ]
        plan = assign_multi_lane_cues(cues)
        by_id = {c.id: c for c in plan.cues}
        placements = {p.cue_id: p for p in plan.placements}

        self.assertEqual(by_id["c1"].tts.lane_index, 0)
        self.assertEqual(by_id["c2"].tts.lane_index, 1)
        self.assertEqual(by_id["c3"].tts.lane_index, 2)
        self.assertGreaterEqual(plan.lane_count, 3)

        # c4 was gently nudged past c1's end (2000 + 20 = 2020) without overlap flag.
        self.assertEqual(placements["c4"].play_start_ms, 2020)
        self.assertNotIn(QC_FLAG_SAME_SPEAKER_OVERLAP, by_id["c4"].qc_flags)

        # c5 had heavy same-speaker overlap -> flagged cleanly.
        self.assertIn(QC_FLAG_SAME_SPEAKER_OVERLAP, by_id["c5"].qc_flags)
        self.assertIn("c5", plan.same_speaker_overlaps)

    def test_sidechain_filter_script_contains_eq_and_compression_parameters(self) -> None:
        config = AudioConfig(ducking_db=-12.0, bgm_volume=0.5, audio_mode="instrumental")
        script = build_sidechain_mix_filter_script(2, config)
        self.assertIn("amix=inputs=2", script)
        self.assertIn("highpass=f=85", script)
        self.assertIn("equalizer=f=3500", script)
        self.assertIn("sidechaincompress=", script)
        self.assertIn("attack=25", script)
        self.assertIn("release=220", script)
        self.assertIn("ratio=4", script)

    def test_hybrid_audio_mixer_2pass_loudnorm_target_minus_14_lufs(self) -> None:
        ffmpeg = resolve_ffmpeg()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 6-second stereo background track + instrumental track
            src_wav = write_sine_wav(
                root / "source.wav", duration_ms=6000, freq_hz=220.0, amplitude=0.25, sample_rate=48_000, channels=2
            )
            inst_wav = write_sine_wav(
                root / "inst.wav", duration_ms=6000, freq_hz=180.0, amplitude=0.20, sample_rate=48_000, channels=2
            )
            # Two overlapping multi-speaker TTS cues (lane 0 & lane 1)
            tts1 = write_sine_wav(
                root / "tts1.wav", duration_ms=1600, freq_hz=320.0, amplitude=0.35, sample_rate=24_000, channels=1
            )
            tts2 = write_sine_wav(
                root / "tts2.wav", duration_ms=1600, freq_hz=480.0, amplitude=0.30, sample_rate=24_000, channels=1
            )
            cues = [
                CueV4(
                    id="cue_1",
                    index=1,
                    start_ms=1000,
                    end_ms=2600,
                    speaker_id="SPK_01",
                    translated_text="Tiêu Viêm xuất chiêu!",
                    tts=CueTtsState(audio_path=str(tts1), duration_ms=1600, status="ready"),
                ),
                CueV4(
                    id="cue_2",
                    index=2,
                    start_ms=1800,
                    end_ms=3400,
                    speaker_id="SPK_02",
                    translated_text="Cẩn thận phía sau!",
                    tts=CueTtsState(audio_path=str(tts2), duration_ms=1600, status="ready"),
                ),
            ]
            config = AudioConfig(
                vocal_isolation_enabled=True,
                hybrid_gating_enabled=True,
                gating_crossfade_ms=150,
                ducking_db=-12.0,
                target_lufs=-14.0,
                audio_mode="instrumental",
                bgm_volume=0.5,
                tts_enabled=True,
            )
            out_wav = root / "master.wav"
            mixer = HybridAudioMixer()
            self.assertIsInstance(mixer, IHybridAudioMixer)
            result = mixer.mix_tracks(str(src_wav), str(inst_wav), cues, config, str(out_wav))

            self.assertTrue(out_wav.is_file())
            self.assertGreaterEqual(result.duration_ms, 5900)
            self.assertIsNotNone(mixer.last_stats)
            stats = mixer.last_stats
            if stats is not None:
                self.assertEqual(stats.lane_count, 2)

            if ffmpeg:
                # Verify real 2-pass FFmpeg loudnorm hits [-15.0, -13.0] LUFS!
                self.assertGreaterEqual(result.measured_lufs, -15.0)
                self.assertLessEqual(result.measured_lufs, -13.0)
                self.assertLessEqual(result.peak_dbfs, -0.5)
                # Independently verify mastered WAV with EBU R128 Pass 1 analysis.
                verified = measure_loudness_ffmpeg(out_wav, ffmpeg, target_lufs=-14.0)
                self.assertIsNotNone(verified)
                if verified is not None:
                    actual_lufs = float(verified["input_i"])
                    self.assertGreaterEqual(actual_lufs, -15.0)
                    self.assertLessEqual(actual_lufs, -13.0)

            # Also test pure-stdlib fallback when FFmpeg is absent.
            out_fallback = root / "master_stdlib.wav"
            with mock.patch("vietsub.v4.audio.mixer.resolve_ffmpeg", return_value=None):
                fb_result = mixer.mix_tracks(str(src_wav), str(inst_wav), cues, config, str(out_fallback))
            self.assertTrue(out_fallback.is_file())
            self.assertGreaterEqual(fb_result.duration_ms, 5900)

    def test_waveform_peak_extractor_single_and_dual_tracks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 2 seconds: 1s silence + 1s loud 440Hz tone (0.8 amplitude)
            src = write_segmented_wav(
                root / "src.wav",
                [(1000, 0.0, 0.0), (1000, 440.0, 0.8)],
                sample_rate=16_000,
                channels=1,
            )
            tts = write_segmented_wav(
                root / "tts.wav",
                [(1000, 300.0, 0.5), (1000, 0.0, 0.0)],
                sample_rate=16_000,
                channels=1,
            )
            extractor = WaveformPeakExtractor()

            peaks_50 = extractor.extract_peaks(str(src), peaks_per_second=50)
            self.assertEqual(len(peaks_50.peaks), 100)
            self.assertTrue(all(0.0 <= p <= 1.0 for p in peaks_50.peaks))
            self.assertLess(max(peaks_50.peaks[:45]), 0.01)
            self.assertGreater(min(peaks_50.peaks[55:]), 0.7)

            dual_100 = extractor.extract_dual_tracks(str(src), str(tts), peaks_per_second=100)
            self.assertEqual(len(dual_100.source.peaks), 200)
            self.assertIsNotNone(dual_100.tts)
            if dual_100.tts is not None:
                self.assertEqual(len(dual_100.tts.peaks), 200)
                self.assertGreater(max(dual_100.tts.peaks[:90]), 0.45)
                self.assertLess(max(dual_100.tts.peaks[110:]), 0.01)

    def test_audio_blueprint_routes_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = write_segmented_wav(
                root / "ep01.wav",
                [(1000, 120.0, 0.5), (1000, 280.0, 0.5)],
                sample_rate=16_000,
            )
            repo = InMemoryProjectRepository()
            bus = InMemoryEventBus()
            project = ProjectV4(
                project_id="proj_rt",
                source_video_path=str(src),
                cues=[
                    CueV4(id="c1", index=1, start_ms=0, end_ms=1000, translated_text="Một"),
                    CueV4(id="c2", index=2, start_ms=1000, end_ms=2000, translated_text="Hai"),
                ],
                voice_cast={
                    "SPK_01": VoiceCastEntry(voice_id="vi-VN-NamMinhNeural", provider="edge_tts"),
                },
            )
            repo.save(project)
            services = create_default_audio_services(repo, bus, root / "work")
            app = Flask(__name__)
            app.register_blueprint(create_audio_blueprint(services))
            client = app.test_client()

            models_resp = client.get("/api/v4/audio/models")
            self.assertEqual(models_resp.status_code, 200)
            self.assertGreaterEqual(len(models_resp.get_json()["models"]), 4)

            diar_resp = client.post("/api/v4/projects/proj_rt/audio/diarize", json={})
            self.assertEqual(diar_resp.status_code, 202)
            self.assertEqual(len(diar_resp.get_json()["profiles"]), 2)

            iso_resp = client.post("/api/v4/projects/proj_rt/audio/isolate-vocals", json={})
            self.assertEqual(iso_resp.status_code, 202)
            self.assertTrue(Path(iso_resp.get_json()["instrumental_path"]).is_file())

            wf_resp = client.post("/api/v4/projects/proj_rt/audio/waveform", json={"peaks_per_second": 50})
            self.assertEqual(wf_resp.status_code, 200)
            self.assertEqual(wf_resp.get_json()["source"]["count"], 100)

    def test_sidechain_ducking_attenuates_bed_under_speech(self) -> None:
        ffmpeg = resolve_ffmpeg()
        if not ffmpeg:
            self.skipTest("FFmpeg not on PATH")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            duck_src = write_sine_wav(
                root / "duck_bed.wav", duration_ms=4000, freq_hz=200.0, amplitude=0.35, sample_rate=48_000, channels=2
            )
            duck_tts = write_sine_wav(
                root / "duck_tts.wav", duration_ms=1500, freq_hz=450.0, amplitude=0.45, sample_rate=24_000, channels=1
            )
            duck_cues = [
                CueV4(
                    id="dk_1",
                    index=1,
                    start_ms=1200,
                    end_ms=2700,
                    speaker_id="SPK_01",
                    translated_text="Kiểm tra nén nền tự động",
                    tts=CueTtsState(audio_path=str(duck_tts), duration_ms=1500, status="ready"),
                )
            ]
            mixer = HybridAudioMixer(ffmpeg_path=ffmpeg)
            out_ducked = root / "ducked.wav"
            out_noduck = root / "noduck.wav"
            duck_cfg = AudioConfig(
                hybrid_gating_enabled=False, ducking_db=-12.0, target_lufs=-14.0, audio_mode="original", bgm_volume=0.8
            )
            noduck_cfg = AudioConfig(
                hybrid_gating_enabled=False, ducking_db=0.0, target_lufs=-14.0, audio_mode="original", bgm_volume=0.8
            )
            mixer.mix_tracks(str(duck_src), None, duck_cues, duck_cfg, str(out_ducked))
            mixer.mix_tracks(str(duck_src), None, duck_cues, noduck_cfg, str(out_noduck))
            d_mono = to_mono_floats(read_wav_pcm16(out_ducked))
            n_mono = to_mono_floats(read_wav_pcm16(out_noduck))
            # With sidechain ducking active, speech-window energy relative to unducked bed is lower
            # because the 200Hz bed is compressed under the 450Hz voice.
            d_ratio = rms_energy(slice_mono_ms(d_mono, 48_000, 1400, 2500)) / max(
                1e-6, rms_energy(slice_mono_ms(d_mono, 48_000, 100, 900))
            )
            n_ratio = rms_energy(slice_mono_ms(n_mono, 48_000, 1400, 2500)) / max(
                1e-6, rms_energy(slice_mono_ms(n_mono, 48_000, 100, 900))
            )
            self.assertLess(d_ratio, n_ratio)


if __name__ == "__main__":
    unittest.main()
