"""Unit tests for VocalSeparator (Chunked OLA, SHA-256 cache, fallback) and HybridBedBuilder."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.v4.audio._synth import write_sine_wav
from vietsub.v4.audio import (
    ChunkedOverlapAddProcessor,
    HybridBedBuilder,
    VocalSeparator,
    compute_gating_intervals,
    read_wav_pcm16,
)
from vietsub.v4.contracts.project import AudioConfig, CueV4
from vietsub.v4.interfaces.audio import IVocalIsolator


class VocalSeparationAndHybridBedTests(unittest.TestCase):
    def test_chunked_overlap_add_exact_reconstruction(self) -> None:
        ola = ChunkedOverlapAddProcessor(chunk_seconds=0.5, overlap_seconds=0.1)
        sr = 8_000
        total = 12_000  # 1.5 seconds -> multiple overlapping chunks
        signal = [0.6 * (1.0 if (i % 100) < 50 else -1.0) for i in range(total)]
        chunk_calls = [0]

        def identity_split(chunks: list[list[float]], sample_rate: int) -> tuple[list[list[float]], list[list[float]]]:
            _ = sample_rate
            chunk_calls[0] += 1
            voc = [[x * 0.3 for x in ch] for ch in chunks]
            inst = [[x * 0.7 for x in ch] for ch in chunks]
            return voc, inst

        vocals, inst = ola.process_channels([signal], sr, identity_split)
        self.assertGreaterEqual(chunk_calls[0], 3)
        self.assertEqual(len(vocals[0]), total)
        for orig, v_val, i_val in zip(signal, vocals[0], inst[0], strict=True):
            self.assertAlmostEqual(v_val + i_val, orig, places=5)

    def test_vocal_separator_fallback_warnings_and_sha256_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = write_sine_wav(root / "clip.wav", duration_ms=1000, freq_hz=440.0, sample_rate=16_000, channels=2)
            out_dir = root / "stems"
            cache_dir = root / "stem_cache"
            config = AudioConfig(vocal_isolation_enabled=True, model_name="UVR-MDX-NET-Inst_HQ_3.onnx")

            sep = VocalSeparator(cache_dir=cache_dir, enable_demucs=False)
            self.assertIsInstance(sep, IVocalIsolator)

            res1, meta1 = sep.isolate_with_metadata(str(src), str(out_dir), config)
            self.assertTrue(Path(res1.vocals_path).is_file())
            self.assertTrue(Path(res1.instrumental_path).is_file())
            self.assertEqual(Path(res1.vocals_path).name, "vocals.wav")
            self.assertEqual(Path(res1.instrumental_path).name, "instrumental_sfx.wav")
            self.assertFalse(meta1.cache_hit)
            self.assertTrue(meta1.warnings)
            self.assertGreaterEqual(res1.duration_ms, 950)

            # Second run with identical file hits SHA-256 cache cleanly.
            res2, meta2 = sep.isolate_with_metadata(str(src), str(out_dir), config)
            self.assertTrue(meta2.cache_hit)
            self.assertEqual(meta2.source_sha256, meta1.source_sha256)
            self.assertEqual(res2.instrumental_path, res1.instrumental_path)

    def test_hybrid_bed_preserves_original_outside_tts_and_crossfades_smoothly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sr = 16_000
            # Original audio: loud 440 Hz tone (represents dialogue + laughter + SFX).
            src = write_sine_wav(root / "orig.wav", duration_ms=6000, freq_hz=440.0, amplitude=0.7, sample_rate=sr)
            # Instrumental stem: silent (amplitude 0) so we can verify alpha cleanly!
            inst = write_sine_wav(root / "inst.wav", duration_ms=6000, freq_hz=440.0, amplitude=0.0, sample_rate=sr)

            # Cue 1 [1500, 2200], Cue 2 [2500, 3000] -> gap after padding is (2500-120) - (2200+180) = 0 <= 500 -> merged!
            # Cue 3 [4500, 5000] -> gap from 3180 to 4380 is 1200ms > 500ms -> returns to 100% original!
            cues = [
                CueV4(id="c1", index=1, start_ms=1500, end_ms=2200, translated_text="Câu một"),
                CueV4(id="c2", index=2, start_ms=2500, end_ms=3000, translated_text="Câu hai"),
                CueV4(id="c3", index=3, start_ms=4500, end_ms=5000, translated_text="Câu ba"),
            ]
            intervals = compute_gating_intervals(cues, 6000, pre_pad_ms=120, post_pad_ms=180, min_original_gap_ms=500)
            self.assertEqual(intervals, [(1380, 3180), (4380, 5180)])

            builder = HybridBedBuilder(pre_pad_ms=120, post_pad_ms=180, min_original_gap_ms=500, default_crossfade_ms=150)
            out_wav = root / "hybrid_bed.wav"
            result = builder.build_hybrid_bed(str(src), str(inst), cues, str(out_wav))
            self.assertTrue(result.used_hybrid_gating)
            self.assertEqual(result.crossfade_ms, 150)

            orig_wav = read_wav_pcm16(src)
            bed_wav = read_wav_pcm16(out_wav)
            self.assertEqual(len(bed_wav.samples), len(orig_wav.samples))

            def idx_at(ms: int) -> int:
                return round(ms * sr / 1000.0)

            # 1) Before Cue 1 (0..1300ms): 100% bit-exact original audio preserved!
            self.assertEqual(
                list(bed_wav.samples[idx_at(100) : idx_at(1300)]),
                list(orig_wav.samples[idx_at(100) : idx_at(1300)]),
            )
            # 2) Long gap between Cue 2 and Cue 3 (3300..4300ms): 100% bit-exact original preserved!
            self.assertEqual(
                list(bed_wav.samples[idx_at(3300) : idx_at(4300)]),
                list(orig_wav.samples[idx_at(3300) : idx_at(4300)]),
            )
            # 3) Deep inside merged TTS region (1700..2900ms): 100% instrumental (0)!
            inner_peak = max(abs(s) for s in bed_wav.samples[idx_at(1700) : idx_at(2900)])
            self.assertEqual(inner_peak, 0)

            # 4) Crossfade ramp [1380..1530ms]: amplitude drops smoothly from early ramp to late ramp.
            early_rms = sum(abs(s) for s in bed_wav.samples[idx_at(1385) : idx_at(1425)])
            mid_rms = sum(abs(s) for s in bed_wav.samples[idx_at(1440) : idx_at(1470)])
            late_rms = sum(abs(s) for s in bed_wav.samples[idx_at(1490) : idx_at(1525)])
            self.assertGreater(early_rms, mid_rms)
            self.assertGreater(mid_rms, late_rms)


if __name__ == "__main__":
    unittest.main()
