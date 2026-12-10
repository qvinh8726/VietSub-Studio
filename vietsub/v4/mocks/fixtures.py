"""Deterministic sample fixtures for v4 contracts and v3->v4 migration tests."""
from __future__ import annotations

from typing import Any

from vietsub.v4.contracts.project import (
    AudioConfig,
    BlurZone,
    CueTtsState,
    CueV4,
    KeywordHighlight,
    OcrZone,
    ProjectV4,
    QcIssue,
    QcReport,
    RenderState,
    SafeZone,
    SubtitleStylePreset,
    VideoMeta,
    VoiceCastEntry,
)
from vietsub.v4.contracts.series import (
    CharacterProfile,
    ContinuityMemory,
    EpisodeSummary,
    GlossaryTerm,
    PronounRule,
    SeriesProfileV4,
)
from vietsub.v4.contracts.style_preset import StylePresetFileV4


def sample_project_v4(project_id: str = "proj_demo_ep01") -> ProjectV4:
    """Realistic multi-zone, multi-voice Donghua episode fixture passing strict validation."""
    project = ProjectV4(
        project_id=project_id,
        series_profile_id="series_doupo",
        episode_number=1,
        source_video_path="C:/Videos/DouPo/ep01_raw.mp4",
        project_name="Đấu Phá Thương Khung - Tập 1",
        source_url="https://www.douyin.com/video/7400000000000000001",
        created_at="2026-12-01T10:00:00+00:00",
        updated_at="2026-12-01T10:15:00+00:00",
        video_meta=VideoMeta(width=1920, height=1080, fps=30.0, duration_ms=180_000, audio_sample_rate=48000),
        ocr_zones=[
            OcrZone(id="ocr_main", label="Phụ đề chính", x=0.08, y=0.78, w=0.84, h=0.16, lang="ch", priority=1),
            OcrZone(id="ocr_sign", label="Bảng chiêu thức", x=0.15, y=0.06, w=0.70, h=0.12, lang="ch", priority=2),
        ],
        blur_zones=[
            BlurZone(
                id="blur_main",
                label="Che sub gốc dưới",
                mode="dynamic",
                mask_type="gaussian",
                x=0.06,
                y=0.77,
                w=0.88,
                h=0.18,
                feather_px=14,
                padding_px=10,
                hysteresis_ms=250,
                fade_ms=120,
                blur_sigma=14.0,
            ),
            BlurZone(
                id="blur_watermark",
                label="Che logo góc trên",
                mode="static",
                mask_type="boxblur",
                x=0.82,
                y=0.03,
                w=0.15,
                h=0.08,
                feather_px=8,
                padding_px=4,
                hysteresis_ms=0,
                fade_ms=0,
                blur_sigma=10.0,
            ),
        ],
        cues=[
            CueV4(
                id="cue_0001",
                index=1,
                start_ms=1200,
                end_ms=4200,
                raw_text="三十年河东，三十年河西！",
                translated_text="Ba mươi năm Hà Đông, ba mươi năm Hà Tây!",
                formatted_lines=["Ba mươi năm Hà Đông,", "ba mươi năm Hà Tây!"],
                keywords=[KeywordHighlight(word="Hà Đông", style_tag="emphasis", color="#ffd54a", start_char=13, end_char=20)],
                ocr_bboxes=[[320, 860, 1280, 74]],
                speaker_id="SPK_01",
                character_name="Tiêu Viêm",
                tts=CueTtsState(
                    audio_path="C:/Videos/DouPo/.v4/tts/cue_0001.wav",
                    duration_ms=2650,
                    speed_ratio=1.0,
                    lane_index=0,
                    pitch_shift=0.0,
                    status="ready",
                    auto_shortened_count=0,
                ),
                qc_flags=[],
            ),
            CueV4(
                id="cue_0002",
                index=2,
                start_ms=4500,
                end_ms=7600,
                raw_text="莫欺少年穷！",
                translated_text="Đừng khinh thiếu niên nghèo!",
                formatted_lines=["Đừng khinh thiếu niên nghèo!"],
                keywords=[KeywordHighlight(word="thiếu niên nghèo", style_tag="warning", color="#ff5e5e")],
                ocr_bboxes=[[540, 865, 840, 72]],
                speaker_id="SPK_01",
                character_name="Tiêu Viêm",
                tts=CueTtsState(
                    audio_path="C:/Videos/DouPo/.v4/tts/cue_0002.wav",
                    duration_ms=2200,
                    speed_ratio=1.05,
                    lane_index=0,
                    pitch_shift=0.0,
                    status="ready",
                    auto_shortened_count=0,
                ),
                qc_flags=[],
            ),
            CueV4(
                id="cue_0003",
                index=3,
                start_ms=8000,
                end_ms=11500,
                raw_text="小家伙，别冲动。",
                translated_text="Tiểu gia hỏa, đừng nóng nảy.",
                formatted_lines=["Tiểu gia hỏa, đừng nóng nảy."],
                keywords=[],
                ocr_bboxes=[[500, 860, 920, 70]],
                speaker_id="SPK_02",
                character_name="Dược Lão",
                tts=CueTtsState(
                    audio_path="C:/Videos/DouPo/.v4/tts/cue_0003.wav",
                    duration_ms=2900,
                    speed_ratio=1.0,
                    lane_index=1,
                    pitch_shift=-1.5,
                    status="ready",
                    auto_shortened_count=0,
                ),
                qc_flags=[],
            ),
        ],
        voice_cast={
            "SPK_01": VoiceCastEntry(voice_id="vi-VN-NamMinhNeural", provider="edge_tts", pitch=0.0, rate=1.05, volume_db=0.0),
            "SPK_02": VoiceCastEntry(
                voice_id="duoc_lao_clone",
                provider="local_clone",
                pitch=-1.5,
                rate=0.95,
                volume_db=1.0,
                clone_ref_audio_path="C:/Voices/duoc_lao_ref.wav",
            ),
        },
        subtitle_style_preset=SubtitleStylePreset(
            preset_id="preset_donghua_gold",
            name="Donghua Vàng Kim",
            font="Anton",
            size=52,
            primary_color="#ffffff",
            secondary_color="#ffd54a",
            outline_color="#111111",
            shadow_color="#000000",
            back_color="#000000",
            outline=3.5,
            shadow=1.5,
            border_style="outline",
            alignment=2,
            margin_l=48,
            margin_r=48,
            margin_v=68,
            highlight_color="#ffd54a",
            pop_in_animation="word_pop",
            safe_zone=SafeZone(top_pct=0.08, bottom_pct=0.14, left_pct=0.05, right_pct=0.05),
        ),
        audio_config=AudioConfig(
            vocal_isolation_enabled=True,
            model_name="UVR-MDX-NET-Inst_HQ_3.onnx",
            hybrid_gating_enabled=True,
            gating_crossfade_ms=80,
            ducking_db=-12.0,
            target_lufs=-14.0,
            max_tts_speed=1.35,
            audio_mode="instrumental",
            bgm_volume=0.4,
            tts_enabled=True,
            diarization_enabled=True,
        ),
        qc_report=QcReport(
            score=96.5,
            passed=True,
            measured_lufs=-14.1,
            issues=[
                QcIssue(
                    id="qc_001",
                    severity="info",
                    code="READING_SPEED_NOTICE",
                    cue_id="cue_0001",
                    timestamp_ms=1200,
                    message="Tốc độ đọc hơi nhanh (18.5 ký tự/giây) nhưng trong ngưỡng cho phép.",
                    auto_fixable=False,
                ),
            ],
            checked_at="2026-12-01T10:15:00+00:00",
        ),
        render_state=RenderState(status="idle", progress_pct=0.0, output_path="", error=""),
    )
    project.validate()
    return project


def sample_series_profile_v4(profile_id: str = "series_doupo") -> SeriesProfileV4:
    """Realistic series profile with glossary, voice cast and continuity memory."""
    project = sample_project_v4()
    profile = SeriesProfileV4(
        profile_id=profile_id,
        series_name="Đấu Phá Thương Khung",
        output_name_template="{series}_Tap{ep}_{title}.mp4",
        ocr_zones=project.ocr_zones,
        blur_zones=project.blur_zones,
        subtitle_style_preset=project.subtitle_style_preset,
        glossary=[
            GlossaryTerm(source="萧炎", target="Tiêu Viêm", note="Nam chính", category="character"),
            GlossaryTerm(source="药老", target="Dược Lão", note="Sư phụ trong nhẫn", category="character"),
            GlossaryTerm(source="斗气", target="Đấu Khí", note="Hệ thống tu luyện", category="term"),
        ],
        voice_cast=project.voice_cast,
        audio_config=project.audio_config,
        continuity_memory=ContinuityMemory(
            characters=[
                CharacterProfile(
                    character_id="char_tieuvien",
                    name="Tiêu Viêm",
                    aliases=["Viêm nhi", "Tiêu gia tam thiếu gia"],
                    gender="male",
                    speaker_id="SPK_01",
                    role_note="Nam chính, kiên nghị, lễ phép với sư phụ.",
                ),
                CharacterProfile(
                    character_id="char_duoclao",
                    name="Dược Lão",
                    aliases=["Dược Trần"],
                    gender="male",
                    speaker_id="SPK_02",
                    role_note="Linh hồn luyện dược sư cổ đại.",
                ),
            ],
            pronoun_matrix=[
                PronounRule(
                    speaker="Tiêu Viêm",
                    listener="Dược Lão",
                    self_pronoun="đệ tử",
                    address_pronoun="sư phụ",
                    tone_note="Tôn kính",
                ),
                PronounRule(
                    speaker="Dược Lão",
                    listener="Tiêu Viêm",
                    self_pronoun="ta",
                    address_pronoun="ngươi",
                    tone_note="Thân mật nhưng uy nghiêm",
                ),
            ],
            episode_summaries=[
                EpisodeSummary(
                    episode_number=1,
                    title="Hẹn ước ba năm",
                    summary="Nạp Lan Yên Nhiên tới Tiêu gia từ hôn; Tiêu Viêm lập hẹn ước ba năm.",
                    key_events=["Từ hôn tại Tiêu gia", "Lập hẹn ước ba năm tại Vân Lam Tông"],
                    updated_at="2026-12-01T10:15:00+00:00",
                ),
            ],
        ),
        style_note="Văn phong tiên hiệp cổ trang gọn gàng, giàu khí thế.",
        created_at="2026-12-01T09:00:00+00:00",
        updated_at="2026-12-01T10:15:00+00:00",
    )
    profile.validate()
    return profile


def sample_style_preset_v4(preset_id: str = "preset_donghua_gold") -> StylePresetFileV4:
    """Exportable ``style_preset.json`` matching the sample project."""
    project = sample_project_v4()
    preset = StylePresetFileV4(
        preset_id=preset_id,
        name="Donghua Vàng Kim",
        description="Preset phụ đề tiên hiệp viền đậm, nhấn từ khóa vàng kim.",
        author="VietSub Studio",
        tags=["donghua", "tien-hiep", "word-pop"],
        style=project.subtitle_style_preset,
        blur_zone_template=project.blur_zones,
        exported_at="2026-12-01T10:15:00+00:00",
    )
    preset.validate()
    return preset


def sample_v3_manifest() -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """Realistic v3.3.0 ``<stem>.project.json`` plus paired raw and Vietnamese cues."""
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "project_id": "a1b2c3d4e5f60718",
        "project_name": "Review Donghua Ep1",
        "source": {
            "url": "https://www.douyin.com/video/741234567890",
            "video_id": "741234567890",
            "original_video": "C:/Videos/ep1.mp4",
        },
        "assets": {
            "video": "C:/Videos/ep1.mp4",
            "source_video": "C:/Videos/ep1.mp4",
            "raw_srt": "C:/Videos/ep1.raw.srt",
            "translated_srt": "C:/Videos/ep1.vi.srt",
            "thumbnail": "C:/Videos/ep1.jpg",
            "edited_video": "C:/Videos/ep1.edited.mp4",
            "tts_audio": "C:/Videos/ep1.tts.wav",
            "extracted_audio": "",
        },
        "crop_box": {"x": 0.05, "y": 0.78, "width": 0.90, "height": 0.16},
        "source_resolution": {"width": 1920, "height": 1080},
        "metadata": {"title": "Review Donghua Ep1", "description": "Mô tả", "hashtags": ["#donghua"]},
        "editor_options": {
            "mask_mode": "boxblur",
            "blur_strength": 10,
            "padding_px": 12,
            "solid_color": "#111318",
            "solid_opacity": 0.75,
            "subtitle_enabled": True,
            "subtitle_preset": "capcut",
            "font": "Be Vietnam Pro",
            "font_size": 50,
            "text_color": "#ffffff",
            "outline_color": "#101010",
            "outline": 4,
            "shadow": 2,
            "border_style": "outline",
            "case_mode": "original",
            "back_color": "#000000",
            "subtitle_position": "bottom",
            "subtitle_animation": "word_pop",
            "subtitle_highlight_color": "#ffd54a",
            "audio_mode": "instrumental",
            "bgm_volume": 0.35,
            "ducking_enabled": True,
            "tts_enabled": True,
            "tts_provider": "edge_tts",
            "tts_voice": "vi-VN-NamMinhNeural",
            "tts_speed": 1.1,
            "pitch_semitones": -1.0,
        },
        "stages": {
            "vietsub": {"status": "success", "error": ""},
            "editor": {"status": "success", "action": "render", "task_id": "1234567890abcdef1234567890abcdef",
                       "percent": 100, "output_path": "C:/Videos/ep1.edited.mp4", "error": ""},
            "uploader": {"status": "not_started"},
        },
        "updated_at": 1764584100,
    }
    raw_cues = [
        {"index": 1, "start_ms": 1000, "end_ms": 3500, "text": "你好世界"},
        {"index": 2, "start_ms": 4000, "end_ms": 7000, "text": "开始修炼"},
    ]
    translated_cues = [
        {"index": 1, "start_ms": 1000, "end_ms": 3500, "text": "Xin chào thế giới"},
        {"index": 2, "start_ms": 4000, "end_ms": 7000, "text": "Bắt đầu tu luyện\nngay bây giờ"},
    ]
    return manifest, raw_cues, translated_cues


__all__ = [
    "sample_project_v4",
    "sample_series_profile_v4",
    "sample_style_preset_v4",
    "sample_v3_manifest",
]
