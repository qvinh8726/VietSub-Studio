"""Tests for VietnameseLineBreaker (20 tricky Vietnamese sentences + merging) and KeywordHighlightExtractor."""
from __future__ import annotations

import unittest
from collections.abc import Mapping, Sequence

from vietsub.v4.contracts.project import CueV4, KeywordHighlight, SubtitleStylePreset
from vietsub.v4.contracts.series import GlossaryTerm
from vietsub.v4.interfaces.visual import ISemanticLineBreaker
from vietsub.v4.visual.keyword_highlighter import KeywordHighlightExtractor
from vietsub.v4.visual.line_breaker import GlyphWidthEstimator, VietnameseLineBreaker


def _contains_intact(lines: Sequence[str], phrase: str) -> bool:
    return any(phrase in line for line in lines)


class VietnameseLineBreaker20CasesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.style = SubtitleStylePreset(
            preset_id="test_lb",
            name="Test LineBreaker",
            font="Montserrat",
            size=48,
            max_chars_per_line=36,
            max_lines=2,
        )
        self.breaker = VietnameseLineBreaker(width_estimator=GlyphWidthEstimator(use_pillow=False))
        self.assertIsInstance(self.breaker, ISemanticLineBreaker)

    def test_20_tricky_vietnamese_sentences_preserve_protected_phrases(self) -> None:
        # Each tuple: (sentence, phrases that MUST remain intact on a single line, glossary_terms)
        cases: list[tuple[str, tuple[str, ...], tuple[str, ...]]] = [
            (
                "Hôm nay Anh Nam sẽ dẫn mọi người tới kho báu cổ đại bí mật.",
                ("Anh Nam",),
                (),
            ),
            (
                "Đừng nói cho Sếp Tổng biết chuyện hợp đồng bị lộ ra ngoài.",
                ("Sếp Tổng", "bị lộ"),
                (),
            ),
            (
                "Tôi hoàn toàn không thể tin nổi sức mạnh đáng sợ của hắn ta!",
                ("không thể tin",),
                (),
            ),
            (
                "Dù bị bao vây tứ phía nhưng cậu ấy chẳng hề sợ hãi chút nào.",
                ("chẳng hề sợ",),
                (),
            ),
            (
                "Bọn sát thủ đang chạy trốn về phía cánh rừng phía bắc rồi kìa.",
                ("đang chạy",),
                (),
            ),
            (
                "Chỉ cần đúng 3 giây nữa thôi là trận pháp này sẽ nổ tung hết!",
                ("3 giây",),
                (),
            ),
            (
                "Hắn đã bỏ ra tới 500 vạn lượng vàng để mua đan dược cực phẩm.",
                ("500 vạn",),
                (),
            ),
            (
                "Ba mươi năm Hà Đông, ba mươi năm Hà Tây, đừng khinh thiếu niên nghèo!",
                ("Hà Đông", "Hà Tây"),
                (),
            ),
            (
                "Tên phản đồ Nguyễn Văn An cuối cùng cũng đã lộ rõ bộ mặt thật.",
                ("Nguyễn Văn An",),
                (),
            ),
            (
                "Hôm qua Chị Lan vừa bị đánh gục ngay trước cổng học viện lớn.",
                ("Chị Lan", "bị đánh"),
                (),
            ),
            (
                "Tôi rất muốn cứu hắn nhưng thực lực hiện tại vẫn chưa đủ mạnh.",
                ("chưa đủ",),
                (),
            ),
            (
                "Nếu ngươi không mau lùi lại thì đừng trách ta ra tay vô tình.",
                ("không mau", "đừng trách"),
                (),
            ),
            (
                "Trời bắt đầu đổ mưa lớn nên đoàn thám hiểm phải dừng chân nghỉ.",
                ("phải dừng",),
                (),
            ),
            (
                "Hắn chấp nhận đánh đổi tuổi thọ vì muốn đột phá cảnh giới mới.",
                ("muốn đột",),
                (),
            ),
            (
                "Trận chiến giữa Tiêu Viêm và Vân Lam Tông chấn động cả đại lục.",
                ("Tiêu Viêm", "Vân Lam Tông"),
                ("Tiêu Viêm", "Vân Lam Tông"),
            ),
            (
                "Thưa Sư phụ, đệ tử tuyệt đối không bao giờ phản bội lời thề đâu.",
                ("Sư phụ", "không bao giờ"),
                (),
            ),
            (
                "Thanh cổ kiếm này đã ngủ yên hơn 10.000 năm dưới đáy vực sâu.",
                ("10.000 năm",),
                (),
            ),
            (
                "Một kích Phật Nộ Hỏa Liên đủ sức san bằng toàn bộ ngọn núi này!",
                ("Phật Nộ Hỏa Liên",),
                ("Phật Nộ Hỏa Liên",),
            ),
            (
                "Cả hai người họ đã từng hợp tác mà giờ lại trở thành kẻ thù.",
                ("đã từng",),
                (),
            ),
            (
                "Bác sĩ Minh cảnh báo bệnh nhân không nên vận động quá sức nữa.",
                ("Bác sĩ Minh", "không nên"),
                (),
            ),
        ]
        self.assertEqual(len(cases), 20)

        for sentence, must_keep, glossary in cases:
            with self.subTest(sentence=sentence):
                lines = self.breaker.break_text(sentence, self.style, glossary_phrases=glossary)
                self.assertGreaterEqual(len(lines), 1)
                self.assertLessEqual(len(lines), 2)
                self.assertEqual(" ".join(lines), sentence)
                for phrase in must_keep:
                    self.assertTrue(
                        _contains_intact(lines, phrase),
                        msg=f"Phrase {phrase!r} was broken across lines: {lines}",
                    )

    def test_short_line_stays_single_and_long_text_supports_3_lines(self) -> None:
        short = self.breaker.break_text("Đừng khinh thiếu niên nghèo!", self.style)
        self.assertEqual(short, ["Đừng khinh thiếu niên nghèo!"])

        style_3 = SubtitleStylePreset(max_chars_per_line=24, max_lines=3)
        long_text = (
            "Hôm nay Tiêu Viêm quyết tâm bước lên đỉnh Vân Lam Tông "
            "để hoàn thành hẹn ước ba năm trước toàn thể trưởng lão."
        )
        lines = self.breaker.break_text(long_text, style_3, glossary_phrases=("Tiêu Viêm", "Vân Lam Tông"))
        self.assertGreaterEqual(len(lines), 2)
        self.assertLessEqual(len(lines), 3)
        self.assertEqual(" ".join(lines), long_text)

    def test_glyph_width_estimator_pillow_and_stdlib_both_work(self) -> None:
        stdlib_est = GlyphWidthEstimator(use_pillow=False)
        pil_est = GlyphWidthEstimator(use_pillow=True)
        narrow = stdlib_est.measure("iiiiii", "Montserrat", 48)
        wide = stdlib_est.measure("WWWWWW", "Montserrat", 48)
        self.assertLess(narrow, wide)
        self.assertGreater(pil_est.measure("Tiếng Việt đắt giá", "Arial", 48), 0.0)
        self.assertEqual(stdlib_est.measure("", "Anton", 48), 0.0)

    def test_merge_short_cues_and_format_cues_contract(self) -> None:
        cues = [
            CueV4(id="cue_1", index=1, start_ms=1000, end_ms=1600, translated_text="Anh Nam,", speaker_id="SPK_01", ocr_bboxes=[[100, 800, 200, 50]]),
            CueV4(id="cue_2", index=2, start_ms=1700, end_ms=2500, translated_text="chạy mau đi!", speaker_id="SPK_01", ocr_bboxes=[[310, 800, 250, 50]]),
            # Different speaker with tiny gap -> MUST NOT merge.
            CueV4(id="cue_3", index=3, start_ms=2550, end_ms=3200, translated_text="Không được!", speaker_id="SPK_02"),
            # Same speaker but gap >= 150ms -> MUST NOT merge.
            CueV4(id="cue_4", index=4, start_ms=3500, end_ms=4200, translated_text="Quá muộn rồi.", speaker_id="SPK_02"),
        ]
        # Default format_cues strictly preserves 1:1 cue count, IDs, and timing!
        formatted_default = self.breaker.format_cues(cues, self.style)
        self.assertEqual([c.id for c in formatted_default], ["cue_1", "cue_2", "cue_3", "cue_4"])
        self.assertEqual([c.start_ms for c in formatted_default], [1000, 1700, 2550, 3500])

        # Explicit short-cue merge combines cue_1 + cue_2 only.
        merged = self.breaker.merge_short_cues(cues)
        self.assertEqual(len(merged), 3)
        self.assertEqual(merged[0].translated_text, "Anh Nam, chạy mau đi!")
        self.assertEqual((merged[0].start_ms, merged[0].end_ms), (1000, 2500))
        self.assertEqual(len(merged[0].ocr_bboxes), 2)
        self.assertEqual([c.index for c in merged], [1, 2, 3])

        # Also works when enabled on instance.
        merging_breaker = VietnameseLineBreaker(enable_short_cue_merge=True)
        formatted_merged = merging_breaker.format_cues(cues, self.style)
        self.assertEqual(len(formatted_merged), 3)


class KeywordHighlightExtractorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.style = SubtitleStylePreset(highlight_color="#ffd54a")

    def test_offline_rules_detect_skills_numbers_punchlines_and_cap_to_two(self) -> None:
        extractor = KeywordHighlightExtractor(max_keywords_per_cue=2)
        glossary = [GlossaryTerm(source="佛怒火莲", target="Phật Nộ Hỏa Liên", category="skill")]

        # Bracketed skill + shocking number + punchline -> strictly capped at 2!
        text = "Không thể nào! Chiêu 「Phật Nộ Hỏa Liên」 gây sát thương 500 vạn điểm hủy diệt!"
        hits = extractor.extract_offline(text, self.style, glossary=glossary)
        self.assertLessEqual(len(hits), 2)
        self.assertGreaterEqual(len(hits), 1)
        words = [h.word for h in hits]
        self.assertIn("Phật Nộ Hỏa Liên", words)
        for kw in hits:
            self.assertIsNotNone(kw.start_char)
            self.assertIsNotNone(kw.end_char)
            if kw.start_char is not None and kw.end_char is not None:
                self.assertEqual(text[kw.start_char : kw.end_char], kw.word)

        # Shocking number + exclamation punchline.
        hits_num = extractor.extract_offline("Chỉ mất đúng 3 giây để lật kèo!", self.style)
        self.assertEqual(len(hits_num), 2)
        self.assertIn("3 giây", [h.word for h in hits_num])
        self.assertIn("lật kèo", [h.word for h in hits_num])

        # Exclamation tail fallback when no dictionary keyword present.
        hits_tail = extractor.extract_offline("Mọi thứ đã kết thúc thật rồi!", self.style)
        self.assertEqual(len(hits_tail), 1)

        # Empty text -> empty list.
        self.assertEqual(extractor.extract_offline("   ", self.style), [])

    def test_injectable_llm_provider_batching_and_fallback(self) -> None:
        batch_sizes_seen: list[int] = []

        class MockLlm:
            def extract_batch(
                self,
                cues: Sequence[CueV4],
                *,
                max_per_cue: int = 2,
            ) -> Mapping[str, Sequence[KeywordHighlight]]:
                _ = max_per_cue
                batch_sizes_seen.append(len(cues))
                out: dict[str, list[KeywordHighlight]] = {}
                for cue in cues:
                    out[cue.id] = [
                        KeywordHighlight(word="500 vạn", style_tag="number", color="#ffd54a"),
                        KeywordHighlight(word="HALLUCINATED_WORD", style_tag="emphasis", color="#ff0000"),
                    ]
                return out

        cues = [
            CueV4(
                id=f"cue_{i:03d}",
                index=i,
                start_ms=i * 1000,
                end_ms=i * 1000 + 800,
                translated_text=f"Cảnh giới tăng vọt 500 vạn lần ở tập {i}!",
            )
            for i in range(1, 96)
        ]
        extractor = KeywordHighlightExtractor(llm_provider=MockLlm(), batch_size=40, max_keywords_per_cue=2)
        result = extractor.extract_for_cues(cues, self.style)

        # 95 cues at batch_size=40 -> 3 batches: 40, 40, 15.
        self.assertEqual(batch_sizes_seen, [40, 40, 15])
        self.assertEqual(len(result), 95)
        # Hallucinated LLM word must be dropped, valid word kept with exact offsets.
        self.assertEqual([kw.word for kw in result["cue_001"]], ["500 vạn"])

        # Failing LLM provider falls back seamlessly to offline rule-based extractor.
        def broken_llm(_batch: Sequence[CueV4]) -> Mapping[str, Sequence[KeywordHighlight]]:
            raise RuntimeError("API timeout")

        fallback_extractor = KeywordHighlightExtractor(llm_provider=broken_llm, batch_size=30)
        fallback_result = fallback_extractor.extract_for_cues(cues[:3], self.style)
        self.assertEqual(len(fallback_result), 3)
        self.assertTrue(all(len(v) >= 1 for v in fallback_result.values()))


if __name__ == "__main__":
    unittest.main()
