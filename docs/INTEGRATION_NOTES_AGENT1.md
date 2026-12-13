# Integration Notes — Agent 1 (Visual Engine, `feat/v4-agent1-visual`)

## 1. Summary of Delivered Modules & Implemented Frozen ABCs

All production code resides exclusively under `vietsub/v4/visual/`, with tests under `tests/v4/visual/`. Zero mandatory runtime dependencies were added, and zero frozen files were modified.

| Module | Implemented Classes / Public Helpers | Frozen ABC / Role |
|---|---|---|
| `vietsub/v4/visual/paths.py` | `validate_safe_path`, `validate_input_file`, `validate_output_path`, `escape_ffmpeg_filter_path`, `atomic_write_text`, `atomic_write_bytes` | Symlink/junction/traversal path guards & atomic I/O (`refuse_links` + `vietsub.core.fsio`). |
| `vietsub/v4/visual/ocr_tracker.py` | `MultiZoneOcrEngine`, `OcrBBoxTracker`, `MultiZoneMaskResolver`, `PixelBox`, `OcrWordBox`, `ZoneOcrCueDetection`, `ResolvedZoneSpan`, `classify_zone_role`, `normalized_zone_to_pixel_box` | **`IMultiZoneOcrEngine`** + per-cue `ocr_bboxes` union/padding/clamp + 3-mode multi-zone resolution (`dynamic_ocr`, `time_gated`, `static`). |
| `vietsub/v4/visual/mask_engine.py` | `DynamicMaskGenerator`, `FfmpegVisualFilterBuilder`, `HardwareEncoderDetector`, `MaskTimeline`, `MaskLayerSpec`, `MaskInterval`, `GeneratedMaskAsset`, `EncoderChoice`, `FullFiltergraphSpec`, `apply_temporal_hysteresis`, `compute_interval_alpha`, `box_blur_gray_plane` | **`IDynamicMaskBuilder`** + zero-dep grayscale alpha mask video generator (10–15 fps, hysteresis 350ms, smooth fade 100ms, feather 10px) + FFmpeg `maskedmerge` + `-filter_complex_script` + Windows GPU auto-detection (`h264_nvenc` -> `h264_qsv` -> `h264_amf` -> `libx264`). |
| `vietsub/v4/visual/line_breaker.py` | `VietnameseLineBreaker`, `GlyphWidthEstimator` | **`ISemanticLineBreaker`** + optional short-cue merger (`merge_short_cues`, 2–3 words, same `speaker_id`, gap < 150ms) + Pillow/stdlib glyph width balance + Vietnamese phrase protection (honorifics, proper names, negation/aux + verb, number + unit, punctuation & clause connectors). |
| `vietsub/v4/visual/keyword_highlighter.py` | `KeywordHighlightExtractor`, `KeywordLlmProvider`, `LlmBatchCallable` | Injectable LLM batch keyword highlighter (30–50 cues/batch) + deterministic offline fallback (quoted/Title-Case skills, shocking numbers, punchlines), strictly capped at 1–2 highlights/cue. |
| `vietsub/v4/visual/ass_engine.py` | `AssSubtitleEngine`, `SafeZoneLayout`, `ScheduledCueSlot`, `hex_to_ass_bgr`, `hex_to_ass_style_color`, `escape_ass_text`, `compute_safe_zone_layout`, `CAPCUT_POP_IN_TAG` | UTF-8-BOM (`.ass`) CapCut engine: `#RRGGBB` -> `&H00BBGGRR&`, pop-in animation `{\fscx92\fscy92\t(0,90,\fscx103\fscy103)\t(90,150,\fscx100\fscy100)}`, automatic 16:9 & 9:16 safe zones, anti-overlap multi-speaker vertical stacking + subtle outline tint differentiation. |
| `vietsub/v4/visual/renderer.py` | `SubtitleRendererV4`, `probe_video_meta`, `parse_ffprobe_payload` | **`ISubtitleRendererV4`** orchestrating ASS generation, mask asset generation in `TemporaryDirectory`, `-filter_complex_script`, cancellable FFmpeg execution, and progress callbacks. |
| `vietsub/v4/visual/style_presets.py` | `StylePresetManager`, `WindowsFontChecker`, `FontCheckResult`, `PresetImportResult`, `builtin_style_presets`, `BUILTIN_PRESET_IDS` | **`IStylePresetRepository`** with 5 validated built-in presets (`anton_action_yellow`, `capcut_viral_pop`, `cinematic_clean`, `donghua_gold_glow`, `tiktok_9x16_safe`), CRUD, strict JSON Import/Export, and Windows font availability + fallback recommendations. |

---

## 2. Wiring Guide for Agent 5 (Integrator)

### 2.1 Replacing Mocks in `V4ServiceRegistry`

```python
from pathlib import Path
from vietsub.v4.visual import (
    AssSubtitleEngine,
    DynamicMaskGenerator,
    FfmpegVisualFilterBuilder,
    HardwareEncoderDetector,
    KeywordHighlightExtractor,
    MultiZoneOcrEngine,
    StylePresetManager,
    SubtitleRendererV4,
    VietnameseLineBreaker,
)

mask_generator = DynamicMaskGenerator(mask_fps=12.0, default_hysteresis_ms=350, default_fade_ms=100)
encoder_detector = HardwareEncoderDetector()
mask_builder = FfmpegVisualFilterBuilder(
    mask_generator=mask_generator,
    encoder_detector=encoder_detector,
)
ass_engine = AssSubtitleEngine()
keyword_extractor = KeywordHighlightExtractor(
    llm_provider=None,  # Optional: pass batch LLM adapter implementing KeywordLlmProvider
    batch_size=40,
    max_keywords_per_cue=2,
)

# Wire into V4ServiceRegistry:
registry_kwargs = {
    "ocr_engine": MultiZoneOcrEngine(
        zone_runner=v3_videocr_zone_adapter,       # Inject v3 VideOCR / EasyOCR adapter
        video_meta_provider=probe_video_meta,      # Optional FFprobe lookup
    ),
    "mask_builder": mask_builder,
    "line_breaker": VietnameseLineBreaker(
        keyword_extractor=keyword_extractor,
        enable_short_cue_merge=False,              # Keep False on format_cues() for 1:1 cue IDs
    ),
    "renderer": SubtitleRendererV4(
        ass_engine=ass_engine,
        mask_generator=mask_generator,
        filter_builder=mask_builder,
        encoder_detector=encoder_detector,
    ),
    "style_presets": StylePresetManager(
        storage_dir=Path(config_dir) / "v4" / "style_presets",
        seed_builtins=True,
    ),
}
```

### 2.2 Important Behavioral Notes for Integration

1. **Short-Cue Merging (`VietnameseLineBreaker.merge_short_cues`)**:
   - The frozen interface docstring on `ISemanticLineBreaker.format_cues()` specifies keeping cue timing and IDs unchanged. Therefore `VietnameseLineBreaker(enable_short_cue_merge=False)` is the default.
   - To expose optional short-cue merging (2–3 word fragments, same `speaker_id`, gap `< 150ms`) in the UI/API, call `line_breaker.merge_short_cues(project.cues)` before `format_cues()`, or instantiate with `enable_short_cue_merge=True` when the user enables that toggle.
2. **Audio Mix Integration During Final Render**:
   - `FfmpegVisualFilterBuilder.build_ffmpeg_command()` already accepts `extra_audio_path` (e.g., the normalized WAV emitted by Agent 2's `IHybridAudioMixer.mix_tracks()`). Agent 5 can pass that path when orchestrating full audio+visual render, or mux it after `SubtitleRendererV4.render_video()`.
3. **`pyproject.toml` Pyright Strict Include List**:
   - Add all `vietsub/v4/visual/*.py` modules to `[tool.pyright].include` in `pyproject.toml`; every file already passes `pyright --strict` with 0 errors and 0 warnings.
4. **FFmpeg 8+ Note on `-filter_complex_script`**:
   - Current FFmpeg prints a benign deprecation notice suggesting `-/filter_complex` while continuing to accept `-filter_complex_script` cleanly (exit code 0). Both are safe against the Windows 32KB CLI limit.

---

## 3. Contract Change Proposals (For Agent 5 Review)

## Proposal AGENT1-001: Support Explicit `time_gated` Mode on `BlurZone.mode`

- **Status:** PROPOSED
- **Target Contract / File:** `vietsub/v4/contracts/project.py` (`BlurMode`, `BLUR_MODES`, `BlurZone`) & `static/v4/contracts.{d.ts,js}`
- **Proposed Change:** Extend `BlurMode` from `Literal["static", "dynamic"]` to `Literal["static", "dynamic", "time_gated"]` (keeping `"dynamic"` as `"dynamic_ocr"` for backward compatibility).
- **Backward Compatibility:** Strictly additive enum value; existing `"static"` and `"dynamic"` JSON documents remain 100% valid; `migrate_v3_to_v4()` needs no change.
- **Affected Agents:** `agent1-visual` (consumer in `MultiZoneMaskResolver`), `agent3-ui` (optional 3-way dropdown selector per BlurZone).
- **Temporary Workaround Used Now:** `MultiZoneMaskResolver` accepts `zone_mode_overrides: Mapping[str, ZoneMaskMode]`, detects `[time_gated]` marker in `BlurZone.label`, and automatically falls back to `time_gated` when a `"dynamic"` zone has cues without per-cue `ocr_bboxes`.
- **Rationale:** Allows users to explicitly choose fixed zone-bounds time-gated masking even when per-word `ocr_bboxes` exist, without overloading `BlurZone.label`.

## Proposal AGENT1-002: Optional `rounded_box_bg` Flag on `SubtitleStylePreset`

- **Status:** PROPOSED
- **Target Contract / File:** `vietsub/v4/contracts/project.py` (`SubtitleStylePreset`) & `static/v4/contracts.{d.ts,js}`
- **Proposed Change:** Add optional `rounded_box_bg: bool = False` field to `SubtitleStylePreset` to toggle CapCut-style rounded-corner vector backdrops when `border_style == "box"`.
- **Backward Compatibility:** Optional boolean defaulting to `False`; existing presets deserialize unchanged.
- **Affected Agents:** `agent1-visual` (`AssSubtitleEngine`), `agent3-ui` (style editor toggle).
- **Temporary Workaround Used Now:** Constructor flag `AssSubtitleEngine(enable_rounded_box_bg=...)`.
- **Rationale:** Distinguishes standard rectangular ASS `BorderStyle=3` boxes from CapCut-style Layer-0 rounded pill backgrounds per preset.
