"""Tests for ContinuityMemoryService: multi-episode merge, deduplication, 10-ep cap & prompt packing."""
from __future__ import annotations

import json
import unittest

from vietsub.v4.contracts.project import CueV4, ProjectV4
from vietsub.v4.contracts.series import MAX_EPISODE_SUMMARIES
from vietsub.v4.interfaces.qc import IContinuityMemoryManager
from vietsub.v4.mocks.fixtures import sample_series_profile_v4
from vietsub.v4.qc_mcp.continuity import ContinuityMemoryService, cap_sentences
from vietsub.v4.qc_mcp.providers import CallableLlmProvider


def _episode_project(
    episode_number: int,
    title: str,
    cues: list[tuple[str, str, str]],
) -> ProjectV4:
    built: list[CueV4] = []
    for idx, (speaker_id, char_name, text) in enumerate(cues, start=1):
        built.append(
            CueV4(
                id=f"cue_{idx:04d}",
                index=idx,
                start_ms=idx * 3000,
                end_ms=idx * 3000 + 2500,
                raw_text="测试台词",
                translated_text=text,
                formatted_lines=[text],
                speaker_id=speaker_id,
                character_name=char_name,
            )
        )
    return ProjectV4(
        project_id=f"proj_ep{episode_number:02d}",
        series_profile_id="series_doupo",
        episode_number=episode_number,
        project_name=title,
        cues=built,
    )


class ContinuityMemoryServiceTests(unittest.TestCase):
    def test_merge_three_consecutive_episodes_preserves_old_data_and_deduplicates(self) -> None:
        profile = sample_series_profile_v4("series_doupo")
        # Initial seed already has Ep 1, 2 characters (Tiêu Viêm, Dược Lão), 2 pronoun rules.
        service = ContinuityMemoryService()
        self.assertIsInstance(service, IContinuityMemoryManager)

        ep2 = _episode_project(
            2,
            "Tập 2: Gặp Huân Nhi",
            [
                ("SPK_01", "Tiêu Viêm", "Huân Nhi, muội vẫn đợi ta ở hậu sơn sao?"),
                ("SPK_03", "Huân Nhi", "Muội luôn tin tưởng huynh mà, Tiêu Viêm ca ca."),
            ],
        )
        ep3 = _episode_project(
            3,
            "Tập 3: Vào Ma Thú Sơn Mạch",
            [
                ("SPK_02", "Dược Lão", "Tiểu tử, cẩn thận ma thú phía trước."),
                ("SPK_01", "Tiêu Viêm", "Đệ tử biết rồi, cảm ơn sư phụ đã nhắc nhở."),
                ("SPK_04", "Tiểu Y Tiên", "Tại hạ chỉ hái thuốc, xin các hạ đừng hiểu lầm."),
            ],
        )
        ep4 = _episode_project(
            4,
            "Tập 4: Dược Lão truyền công",
            [
                ("SPK_04", "Tiểu Y Tiên", "Nàng thấy sơn động này có linh thảo quý hiếm."),
                ("SPK_03", "Huân Nhi", "Muội chúc huynh tu luyện thuận lợi."),
            ],
        )

        p2 = service.update_memory_from_episode(profile, ep2)
        p3 = service.update_memory_from_episode(p2, ep3)
        p4 = service.update_memory_from_episode(p3, ep4)

        # Episodes 1, 2, 3, 4 all retained cleanly without losing Ep 1!
        ep_nums = [ep.episode_number for ep in p4.continuity_memory.episode_summaries]
        self.assertEqual(ep_nums, [1, 2, 3, 4])

        # Original characters preserved AND new characters added without duplicates
        char_names = [char.name for char in p4.continuity_memory.characters]
        self.assertIn("Tiêu Viêm", char_names)
        self.assertIn("Dược Lão", char_names)
        self.assertIn("Huân Nhi", char_names)
        self.assertIn("Tiểu Y Tiên", char_names)
        self.assertEqual(len(char_names), len(set(char_names)))

        # Original pronoun rules preserved AND new pair (Huân Nhi -> Tiêu Viêm) extracted
        pairs = {(r.speaker, r.listener) for r in p4.continuity_memory.pronoun_matrix}
        self.assertIn(("Tiêu Viêm", "Dược Lão"), pairs)
        self.assertIn(("Dược Lão", "Tiêu Viêm"), pairs)
        self.assertIn(("Huân Nhi", "Tiêu Viêm"), pairs)

        # Context builder includes Glossary, Characters, Pronouns, and strictly last 3 episodes (2, 3, 4)
        ctx = service.build_translation_context(p4, max_tokens=1500)
        self.assertIn("[GLOSSARY]", ctx)
        self.assertIn("[NHÂN VẬT]", ctx)
        self.assertIn("[MA TRẬN XƯNG HÔ]", ctx)
        self.assertIn("[TÓM TẮT 3 TẬP GẦN NHẤT]", ctx)
        self.assertIn("Tập 2", ctx)
        self.assertIn("Tập 3", ctx)
        self.assertIn("Tập 4", ctx)
        self.assertNotIn("Tập 1 (", ctx)

    def test_rolling_cap_strictly_enforces_max_10_episodes_and_5_sentence_limit(self) -> None:
        profile = sample_series_profile_v4("series_long")
        long_summary = "Câu một. Câu hai. Câu ba. Câu bốn. Câu năm. Câu sáu bị cắt. Câu bảy bị cắt."
        capped = cap_sentences(long_summary, max_sentences=5)
        self.assertNotIn("Câu sáu", capped)
        self.assertIn("Câu năm.", capped)

        def fake_llm(_sys: str, user_prompt: str) -> str:
            ep_num = json.loads(user_prompt)["episode_number"]
            return json.dumps(
                {
                    "characters": [
                        {
                            "character_id": "char_tieuvien",
                            "name": "Tiêu Viêm",
                            "aliases": ["Viêm Đế"],
                            "gender": "male",
                            "speaker_id": "SPK_01",
                            "role_note": "Nhân vật chính",
                        }
                    ],
                    "pronoun_matrix": [
                        {
                            "speaker": "Tiêu Viêm",
                            "listener": "Dược Lão",
                            "self_pronoun": "đệ tử",
                            "address_pronoun": "sư phụ",
                            "tone_note": "Tôn kính",
                        }
                    ],
                    "episode_summary": f"Tập {ep_num} mở đầu. Biến cố hai. Cao trào ba. Đột phá bốn. Kết thúc năm. Dư thừa sáu.",
                    "key_events": [f"Đột phá ở tập {ep_num}"],
                },
                ensure_ascii=False,
            )

        service = ContinuityMemoryService(llm_provider=CallableLlmProvider(fake_llm))
        current = profile
        for ep in range(2, 13):
            proj = _episode_project(ep, f"Tập {ep}", [("SPK_01", "Tiêu Viêm", f"Lời thoại tập {ep}.")])
            current = service.update_memory_from_episode(current, proj)

        summaries = current.continuity_memory.episode_summaries
        self.assertEqual(len(summaries), MAX_EPISODE_SUMMARIES)
        self.assertEqual([ep.episode_number for ep in summaries], list(range(3, 13)))
        self.assertNotIn("Dư thừa sáu", summaries[-1].summary)

        # Alias merged onto existing Tiêu Viêm without duplicating character record
        tieu_viem_records = [c for c in current.continuity_memory.characters if c.name == "Tiêu Viêm"]
        self.assertEqual(len(tieu_viem_records), 1)
        self.assertIn("Viêm Đế", tieu_viem_records[0].aliases)

        # Tight token budget stays bounded cleanly
        compact_ctx = service.build_translation_context(current, episode_number=13, max_tokens=120)
        self.assertLessEqual(len(compact_ctx), 120 * 4)
        self.assertIn("Tập 13", compact_ctx)


if __name__ == "__main__":
    unittest.main()
