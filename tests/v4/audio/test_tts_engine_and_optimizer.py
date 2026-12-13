"""Unit tests for MultiVoiceTtsEngine, TtsTimingOptimizer Auto-Shorten loop, adapters, and proxy cache."""
from __future__ import annotations

import math
import tempfile
import unittest
from collections.abc import Mapping, Sequence
from pathlib import Path
from threading import Event

from tests.v4.audio._synth import write_segmented_wav, write_sine_wav
from vietsub.v4.audio import (
    QC_FLAG_TTS_SPEED_CRITICAL,
    AudioPipelineError,
    EdgeTtsAdapter,
    HttpTtsAdapter,
    ITtsProviderAdapter,
    LocalVoiceCloneAdapter,
    MultiVoiceTtsEngine,
    ShortenRequestItem,
    TtsSynthesisOutput,
    TtsSynthesisRequest,
    atempo_chain_safe,
    compute_available_slot_ms,
    compute_syllable_budget,
)
from vietsub.v4.contracts.project import AudioConfig, CueV4, VoiceCastEntry
from vietsub.v4.interfaces.audio import IMultiVoiceTtsEngine


class _WordProportionalFakeTtsAdapter(ITtsProviderAdapter):
    """Deterministic offline TTS adapter: each word renders 320 ms of sine wave."""

    provider_name = "edge_tts"

    def __init__(self, ms_per_word: int = 320) -> None:
        self.ms_per_word = ms_per_word
        self.calls: list[tuple[str, str, str]] = []

    def synthesize(self, request: TtsSynthesisRequest) -> TtsSynthesisOutput:
        words = max(1, len(request.text.split()))
        duration_ms = words * self.ms_per_word
        self.calls.append((request.cue_id, request.voice_entry.voice_id, request.text))
        write_sine_wav(
            request.output_path,
            duration_ms=duration_ms,
            freq_hz=220.0,
            amplitude=0.45,
            sample_rate=24_000,
            channels=1,
        )
        return TtsSynthesisOutput(
            audio_path=request.output_path,
            duration_ms=duration_ms,
            provider=self.provider_name,
            voice_id=request.voice_entry.voice_id,
        )


class TtsEngineAndOptimizerTests(unittest.TestCase):
    def test_slot_borrowing_syllable_budget_and_safe_atempo_chain(self) -> None:
        cues = [
            CueV4(id="c1", index=1, start_ms=0, end_ms=1000, translated_text="A"),
            CueV4(id="c2", index=2, start_ms=1150, end_ms=2150, translated_text="B"),
            CueV4(id="c3", index=3, start_ms=3000, end_ms=4000, translated_text="C"),
        ]
        # Gap between c1 and c2 is 150ms (< 300ms) -> borrow 150ms -> 1150ms.
        self.assertEqual(compute_available_slot_ms(cues, 0), 1150)
        # Gap between c2 and c3 is 850ms (> 300ms) -> capped borrow 300ms -> 1300ms.
        self.assertEqual(compute_available_slot_ms(cues, 1), 1300)
        # Last cue -> borrow 300ms -> 1300ms.
        self.assertEqual(compute_available_slot_ms(cues, 2), 1300)
        # floor(2.0 * 4.5) = 9
        self.assertEqual(compute_syllable_budget(2000), math.floor(2.0 * 4.5))

        # Extreme atempo factors decompose cleanly into [0.5, 2.0] stages.
        fast_chain = atempo_chain_safe(3.2)
        self.assertTrue(fast_chain.startswith("atempo=2,atempo="))
        slow_chain = atempo_chain_safe(0.3)
        self.assertTrue(slow_chain.startswith("atempo=0.5,atempo="))

    def test_auto_shorten_batch_loop_max_two_rounds_and_critical_qc_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            adapter = _WordProportionalFakeTtsAdapter(ms_per_word=350)
            batch_rounds: list[list[ShortenRequestItem]] = []

            def mock_batch_llm(items: Sequence[ShortenRequestItem]) -> Mapping[str, str]:
                batch_rounds.append(list(items))
                out: dict[str, str] = {}
                for item in items:
                    words = item.original_text.split()
                    if item.cue_id == "cue_fixable":
                        # Round 1 trims slightly (still > 1.35x); Round 2 fits within budget!
                        target_words = max(2, len(words) - 3)
                        out[item.cue_id] = " ".join(words[:target_words])
                    elif item.cue_id == "cue_stubborn":
                        # Trims only 1 word per round -> still stays > 1.65x after 2 rounds!
                        out[item.cue_id] = " ".join(words[:-1])
                return out

            engine = MultiVoiceTtsEngine(
                adapters={"edge_tts": adapter},
                batch_shorten_callback=mock_batch_llm,
                prefer_rubberband=False,
            )
            self.assertIsInstance(engine, IMultiVoiceTtsEngine)

            cues = [
                # Fast cue: 3 words = 1050ms <= 1300ms (with 300ms borrow) -> NOT sent to LLM
                CueV4(
                    id="cue_ok",
                    index=1,
                    start_ms=0,
                    end_ms=1000,
                    speaker_id="SPK_01",
                    translated_text="Chào sư phụ",
                ),
                # Slow cue: 10 words = 3500ms in 1000+300=1300ms slot -> 2.69x -> needs 2 rounds
                CueV4(
                    id="cue_fixable",
                    index=2,
                    start_ms=1500,
                    end_ms=2500,
                    speaker_id="SPK_01",
                    translated_text="Một hai ba bốn năm sáu bảy tám chín mười",
                ),
                # Stubborn cue: 12 words = 4200ms in 1000+300=1300ms -> stays > 1.65x after 2 rounds!
                CueV4(
                    id="cue_stubborn",
                    index=3,
                    start_ms=3000,
                    end_ms=4000,
                    speaker_id="SPK_02",
                    translated_text="Một hai ba bốn năm sáu bảy tám chín mười mười-một mười-hai",
                ),
            ]
            voice_cast = {
                "SPK_01": VoiceCastEntry(voice_id="vi-VN-NamMinhNeural", provider="edge_tts"),
                "SPK_02": VoiceCastEntry(voice_id="vi-VN-HoaiMyNeural", provider="edge_tts"),
            }
            config = AudioConfig(max_tts_speed=1.35, tts_enabled=True)

            out_cues = engine.synthesize_cues(cues, voice_cast, config, str(Path(tmp) / "tts"))
            by_id = {c.id: c for c in out_cues}

            # Exactly 2 batch rounds executed, and cue_ok was never included in batch.
            self.assertEqual(len(batch_rounds), 2)
            self.assertEqual({item.cue_id for item in batch_rounds[0]}, {"cue_fixable", "cue_stubborn"})
            self.assertEqual(by_id["cue_ok"].tts.auto_shortened_count, 0)
            self.assertEqual(by_id["cue_fixable"].tts.auto_shortened_count, 2)
            self.assertLessEqual(by_id["cue_fixable"].tts.speed_ratio, 1.35)
            self.assertNotIn(QC_FLAG_TTS_SPEED_CRITICAL, by_id["cue_fixable"].qc_flags)

            # Stubborn cue still > 1.65x -> marked with critical QC flag!
            self.assertEqual(by_id["cue_stubborn"].tts.auto_shortened_count, 2)
            self.assertGreater(by_id["cue_stubborn"].tts.speed_ratio, 1.65)
            self.assertIn(QC_FLAG_TTS_SPEED_CRITICAL, by_id["cue_stubborn"].qc_flags)
            self.assertTrue(Path(by_id["cue_stubborn"].tts.audio_path).is_file())

    def test_synthesize_single_cue_proxy_cache_hit_and_invalidation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            adapter = _WordProportionalFakeTtsAdapter(ms_per_word=250)
            engine = MultiVoiceTtsEngine(
                adapters={"edge_tts": adapter},
                cache_dir=Path(tmp) / "proxy_cache",
                prefer_rubberband=False,
            )
            cue = CueV4(id="cue_p1", index=1, start_ms=0, end_ms=1000, translated_text="Xin chào đại ca")
            voice = VoiceCastEntry(voice_id="vi-VN-NamMinhNeural", provider="edge_tts", pitch=0.0, rate=1.0)

            first = engine.synthesize_single_cue(cue, voice, tmp)
            self.assertFalse(first.cache_hit)
            self.assertTrue(Path(first.audio_path).is_file())
            self.assertEqual(len(adapter.calls), 1)

            second = engine.synthesize_single_cue(cue, voice, tmp)
            self.assertTrue(second.cache_hit)
            self.assertEqual(second.audio_path, first.audio_path)
            self.assertEqual(second.duration_ms, first.duration_ms)
            self.assertEqual(len(adapter.calls), 1)

            # Changing pitch invalidates proxy cache key.
            higher_voice = VoiceCastEntry(voice_id="vi-VN-NamMinhNeural", provider="edge_tts", pitch=2.0, rate=1.0)
            third = engine.synthesize_single_cue(cue, higher_voice, tmp)
            self.assertFalse(third.cache_hit)
            self.assertNotEqual(third.audio_path, first.audio_path)
            self.assertEqual(len(adapter.calls), 2)

    def test_edge_silence_trim_voice_clone_and_http_adapters(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # 1) EdgeTtsAdapter trims leading 300ms and trailing 300ms silence cleanly.
            def fake_edge_runner(text: str, voice_id: str, out_path: Path, cancel: Event | None) -> Path:
                _ = (text, voice_id, cancel)
                wav_path = out_path.with_suffix(".wav")
                write_segmented_wav(
                    wav_path,
                    [(300, 0.0, 0.0), (400, 260.0, 0.5), (300, 0.0, 0.0)],
                    sample_rate=24_000,
                )
                return wav_path

            edge = EdgeTtsAdapter(edge_runner=fake_edge_runner, trim_silence=True)
            edge_out = edge.synthesize(
                TtsSynthesisRequest(
                    text="Kiểm tra cắt khoảng lặng",
                    voice_entry=VoiceCastEntry(voice_id="vi-VN-HoaiMyNeural", provider="edge_tts"),
                    output_path=root / "edge_trimmed.wav",
                )
            )
            self.assertGreaterEqual(edge_out.trimmed_leading_ms, 240)
            self.assertGreaterEqual(edge_out.trimmed_trailing_ms, 240)
            self.assertLess(edge_out.duration_ms, 550)

            # 2) LocalVoiceCloneAdapter validates clone_ref_audio_path.
            ref_wav = write_sine_wav(root / "ref.wav", duration_ms=500, freq_hz=180.0, sample_rate=24_000)
            clone_missing = LocalVoiceCloneAdapter(backend="f5_tts")
            with self.assertRaises(AudioPipelineError):
                clone_missing.synthesize(
                    TtsSynthesisRequest(
                        text="Test",
                        voice_entry=VoiceCastEntry(voice_id="clone1", provider="local_voice_clone", clone_ref_audio_path=""),
                        output_path=root / "bad_clone.wav",
                    )
                )

            def fake_clone(text: str, entry: VoiceCastEntry, out_path: Path, cancel: Event | None) -> Path:
                _ = (text, entry, cancel)
                return write_sine_wav(out_path, duration_ms=400, freq_hz=190.0, sample_rate=24_000)

            clone_ok = LocalVoiceCloneAdapter(backend="cosyvoice", clone_runner=fake_clone, trim_silence=False)
            clone_out = clone_ok.synthesize(
                TtsSynthesisRequest(
                    text="Giọng nhân bản",
                    voice_entry=VoiceCastEntry(
                        voice_id="duoc_lao",
                        provider="local_voice_clone",
                        clone_ref_audio_path=str(ref_wav),
                    ),
                    output_path=root / "clone_ok.wav",
                )
            )
            self.assertTrue(clone_out.audio_path.is_file())
            self.assertAlmostEqual(clone_out.duration_ms, 400, delta=20)

            # 3) HttpTtsAdapter uses injectable transport and refuses insecure non-loopback HTTP.
            with self.assertRaises(ValueError):
                HttpTtsAdapter("http://example.com/tts")

            sample_wav_bytes = ref_wav.read_bytes()

            def fake_transport(url: str, headers: Mapping[str, str], body: bytes, timeout: float) -> tuple[int, bytes]:
                _ = (url, headers, body, timeout)
                return 200, sample_wav_bytes

            http_adapter = HttpTtsAdapter(
                "https://tts.example.invalid/v1/speech",
                transport=fake_transport,
                trim_silence=False,
            )
            http_out = http_adapter.synthesize(
                TtsSynthesisRequest(
                    text="Xin chào",
                    voice_entry=VoiceCastEntry(voice_id="voice_ext", provider="http_api"),
                    output_path=root / "http_ok.wav",
                )
            )
            self.assertTrue(http_out.audio_path.is_file())
            self.assertAlmostEqual(http_out.duration_ms, 500, delta=20)

    def test_frozen_per_cue_shorten_callback_and_cancellation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            adapter = _WordProportionalFakeTtsAdapter(ms_per_word=400)
            engine = MultiVoiceTtsEngine(adapters={"edge_tts": adapter}, prefer_rubberband=False)
            cues = [
                CueV4(
                    id="c1",
                    index=1,
                    start_ms=0,
                    end_ms=1000,
                    speaker_id="SPK_01",
                    translated_text="Một hai ba bốn năm sáu bảy",
                ),
            ]
            cast_map = {"SPK_01": VoiceCastEntry(voice_id="vi-VN-NamMinhNeural", provider="edge_tts")}
            cfg = AudioConfig(max_tts_speed=1.35, tts_enabled=True)

            def per_cue_shorten(cue: CueV4, max_speed: float) -> str:
                _ = max_speed
                return " ".join(cue.translated_text.split()[:3])

            out = engine.synthesize_cues(cues, cast_map, cfg, str(Path(tmp) / "out"), shorten_callback=per_cue_shorten)
            self.assertEqual(out[0].tts.auto_shortened_count, 1)
            self.assertLessEqual(out[0].tts.speed_ratio, 1.35)

            cancel = Event()
            cancel.set()
            with self.assertRaises(AudioPipelineError):
                engine.synthesize_cues(cues, cast_map, cfg, str(Path(tmp) / "out2"), cancel=cancel)


if __name__ == "__main__":
    unittest.main()
