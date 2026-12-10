"""Unit tests for SpeakerDiarizer (120 Hz vs 280 Hz clustering) and VoiceCaster."""
from __future__ import annotations

import tempfile
import unittest
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from tests.v4.audio._synth import write_segmented_wav
from vietsub.v4.audio import SpeakerDiarizer, VoiceCaster, classify_voice_trait
from vietsub.v4.contracts.project import CueV4, VoiceCastEntry
from vietsub.v4.interfaces.audio import ISpeakerDiarizer
from vietsub.v4.mocks.fixtures import sample_series_profile_v4


class SpeakerDiarizerAndCastingTests(unittest.TestCase):
    def test_diarizer_separates_120hz_deep_voice_and_280hz_high_voice(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wav_path = Path(tmp) / "dialogue.wav"
            # 4 alternating cues: deep (120Hz), high (280Hz), deep (125Hz), high (275Hz)
            write_segmented_wav(
                wav_path,
                [
                    (1000, 120.0, 0.55),
                    (200, 0.0, 0.0),
                    (1000, 280.0, 0.55),
                    (200, 0.0, 0.0),
                    (1000, 125.0, 0.55),
                    (200, 0.0, 0.0),
                    (1000, 275.0, 0.55),
                ],
                sample_rate=16_000,
                channels=1,
            )
            cues = [
                CueV4(id="cue_1", index=1, start_ms=0, end_ms=1000, translated_text="Ta là Tiêu Viêm."),
                CueV4(id="cue_2", index=2, start_ms=1200, end_ms=2200, translated_text="Huynh trưởng cẩn thận!"),
                CueV4(id="cue_3", index=3, start_ms=2400, end_ms=3400, translated_text="Không sao đâu."),
                CueV4(id="cue_4", index=4, start_ms=3600, end_ms=4600, translated_text="Mau đi thôi!"),
            ]

            diarizer = SpeakerDiarizer()
            self.assertIsInstance(diarizer, ISpeakerDiarizer)
            result = diarizer.diarize_with_profiles(str(wav_path), cues)

            self.assertEqual(result.backend, "stdlib_dsp_f0")
            self.assertEqual(len(result.profiles), 2)
            # Cues 1 & 3 belong to deep speaker SPK_01; cues 2 & 4 belong to high speaker SPK_02.
            self.assertEqual(result.cues[0].speaker_id, "SPK_01")
            self.assertEqual(result.cues[2].speaker_id, "SPK_01")
            self.assertEqual(result.cues[1].speaker_id, "SPK_02")
            self.assertEqual(result.cues[3].speaker_id, "SPK_02")

            p1 = result.profiles["SPK_01"]
            p2 = result.profiles["SPK_02"]
            self.assertAlmostEqual(p1.median_f0_hz, 122.5, delta=8.0)
            self.assertAlmostEqual(p2.median_f0_hz, 277.5, delta=12.0)
            self.assertEqual(p1.voice_trait, "male_deep")
            self.assertEqual(p2.voice_trait, "child_chibi")
            self.assertEqual(classify_voice_trait(210.0), "female")

            # Frozen ABC method returns identical speaker IDs.
            abc_cues = diarizer.diarize(str(wav_path), cues)
            self.assertEqual([c.speaker_id for c in abc_cues], ["SPK_01", "SPK_02", "SPK_01", "SPK_02"])

    def test_diarizer_cosine_embedding_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wav_path = Path(tmp) / "emb.wav"
            write_segmented_wav(wav_path, [(500, 150.0, 0.4), (500, 150.0, 0.4), (500, 150.0, 0.4)])
            cues = [
                CueV4(id="c1", index=1, start_ms=0, end_ms=500, translated_text="A"),
                CueV4(id="c2", index=2, start_ms=500, end_ms=1000, translated_text="B"),
                CueV4(id="c3", index=3, start_ms=1000, end_ms=1500, translated_text="A2"),
            ]
            vectors = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.99, 0.05, 0.0]]
            idx_box = [0]

            def fake_embed(samples: Sequence[float], sample_rate: int) -> Sequence[float]:
                _ = (samples, sample_rate)
                vec = vectors[idx_box[0]]
                idx_box[0] += 1
                return vec

            diarizer = SpeakerDiarizer(extract_embedding_fn=fake_embed, cosine_threshold=0.8)
            result = diarizer.diarize_with_profiles(str(wav_path), cues)
            self.assertEqual(result.backend, "custom_embedding")
            self.assertEqual([c.speaker_id for c in result.cues], ["SPK_01", "SPK_02", "SPK_01"])

    def test_voice_caster_inherits_series_lock_uses_llm_and_falls_back_offline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wav_path = Path(tmp) / "three_speakers.wav"
            write_segmented_wav(
                wav_path,
                [(800, 115.0, 0.5), (800, 210.0, 0.5), (800, 310.0, 0.5)],
                sample_rate=16_000,
            )
            cues = [
                CueV4(id="c1", index=1, start_ms=0, end_ms=800, translated_text="Xin chào sư phụ."),
                CueV4(id="c2", index=2, start_ms=800, end_ms=1600, translated_text="Ngươi chuẩn bị xong chưa?"),
                CueV4(id="c3", index=3, start_ms=1600, end_ms=2400, translated_text="Hihi vui quá!"),
            ]
            diar = SpeakerDiarizer().diarize_with_profiles(str(wav_path), cues)
            self.assertEqual(len(diar.profiles), 3)

            series = sample_series_profile_v4()
            # Series already locks SPK_01 (Tiêu Viêm -> NamMinh) and SPK_02 (Dược Lão -> duoc_lao_clone).
            llm_calls: list[Mapping[str, Any]] = []

            def fake_llm(prompt: str, payload: Mapping[str, Any]) -> dict[str, Any]:
                _ = prompt
                llm_calls.append(payload)
                return {
                    "SPK_03": {
                        "character_name": "Tiểu Y Tiên",
                        "voice_id": "vi-VN-HoaiMyNeural",
                        "provider": "edge_tts",
                        "pitch": 2.5,
                        "rate": 1.08,
                    }
                }

            caster = VoiceCaster()
            casted = caster.cast_speakers(
                diar.profiles,
                diar.cues,
                series_profile=series,
                script_context="Tập 2 luyện đan",
                llm_provider=fake_llm,
            )
            # SPK_01 & SPK_02 were locked from series_profile -> only SPK_03 sent to LLM!
            self.assertEqual(len(llm_calls), 1)
            self.assertEqual([s["speaker_id"] for s in llm_calls[0]["speakers"]], ["SPK_03"])
            self.assertEqual(casted.assignments["SPK_01"].source, "series_inherited")
            self.assertEqual(casted.assignments["SPK_02"].source, "series_inherited")
            self.assertEqual(casted.assignments["SPK_03"].source, "llm")
            self.assertEqual(casted.voice_cast["SPK_01"].voice_id, "vi-VN-NamMinhNeural")
            self.assertEqual(casted.voice_cast["SPK_02"].voice_id, "duoc_lao_clone")
            self.assertEqual(casted.speaker_characters["SPK_03"], "Tiểu Y Tiên")
            self.assertEqual(casted.cues[2].character_name, "Tiểu Y Tiên")

            # Offline heuristic fallback (no LLM, no series profile) maps deep -> male, high -> female/chibi.
            offline = caster.cast_speakers(diar.profiles, diar.cues)
            self.assertEqual(offline.assignments["SPK_01"].source, "heuristic")
            self.assertEqual(offline.voice_cast["SPK_01"].voice_id, "vi-VN-NamMinhNeural")
            self.assertEqual(offline.voice_cast["SPK_02"].voice_id, "vi-VN-HoaiMyNeural")
            self.assertEqual(offline.voice_cast["SPK_03"].voice_id, "vi-VN-HoaiMyNeural")
            self.assertIsInstance(offline.voice_cast["SPK_03"], VoiceCastEntry)
            self.assertGreater(offline.voice_cast["SPK_03"].pitch, offline.voice_cast["SPK_02"].pitch)


if __name__ == "__main__":
    unittest.main()
