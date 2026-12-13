# Integration Notes — Agent 4 (`vietsub/v4/qc_mcp/`)

> **Branch:** `feat/v4-agent4-qc-mcp`
> **Owner:** `agent4-qc-mcp`
> **Target Integrator:** `agent5-integrator`
> **Frozen Contracts Status:** 100% UNTOUCHED (`vietsub/v4/contracts/**`, `vietsub/v4/interfaces/**`, `vietsub/v4/mocks/**`, `app.py`, `pyproject.toml`, `requirements.txt`, and all v3 files remain unmodified).

---

## 1. Delivered Modules (`vietsub/v4/qc_mcp/`)

| Module | Public API | Implemented ABC / Responsibility |
|---|---|---|
| `providers.py` | `LlmProvider`, `CallableLlmProvider`, `MessagesLlmAdapter`, `VisualProvider`, `AudioProvider`, `RegistryVisualProvider`, `RegistryAudioProvider` | Injectable DI facades over frozen visual/audio ABCs + LLM completion protocol |
| `storage.py` | `V4ProjectStore`, `SeriesProfileStore`, `StylePresetStore`, `BatchCheckpointStore` | Implements `IProjectV4Repository`, `ISeriesProfileRepository`, `IStylePresetRepository` with atomic JSON writes (`contracts/common.py`), symlink/junction refusal, and non-destructive `migrate_v3_to_v4()` auto-upgrade |
| `loudness.py` | `FfmpegMediaProber`, `MediaMetrics`, `MediaProber`, `parse_loudnorm_stderr`, `parse_ebur128_stderr`, `parse_ffprobe_durations` | Stdlib + FFmpeg/FFprobe argv (`shell=False`) loudness (`loudnorm`/`ebur128`) & duration probe |
| `qc_rules.py` | Independent low-complexity validators for all 6 QC rule groups + `compute_qc_score` | `HANZI_LEAK`, `CJK_PUNCTUATION`, `TTS_SPEED_HIGH/CRITICAL`, `LOUDNESS_OUT_OF_RANGE`, `TRUE_PEAK_CLIPPING`, `CPS_TOO_HIGH`, `LINE_OVERFLOW`, `CUE_TOO_SHORT`, `TIMING_OVERLAP_SAME_SPEAKER`, `GLOSSARY_MISMATCH`, `MISSING_TTS_AUDIO`, `AUDIO_SUB_DRIFT` |
| `qc_guard.py` | `QcGuardEngine`, `QcReportV4` | Implements `IQcAnalyzer` |
| `auto_fixer.py` | `QcAutoFixer`, `AutoFixReport`, `normalize_cjk_punctuation` | Implements `IQcAutoFixer` + multi-round `auto_fix_qc()` with 1-batch LLM repair, deterministic fallback, Audio/Visual hooks, and before/after diff |
| `continuity.py` | `ContinuityMemoryService`, `cap_sentences` | Implements `IContinuityMemoryManager` + `update_memory_from_episode()` (dedup merge, max 5 sentences, strict rolling 10-episode cap) + token-budgeted `build_translation_context()` |
| `batch_orchestrator.py` | `BatchRenderOrchestrator`, `BatchJobCheckpoint`, `BatchItemState`, `BATCH_STAGES` | 6-stage (`ingest -> audio -> visual -> mux -> qc -> continuity`) crash-resilient batch queue with atomic checkpoints, resume, Windows-safe collision-free naming, and `V4EventBus` progress |
| `casting.py` | `cast_project_voices`, `DEFAULT_VOICE_POOL` | Diarization + `SeriesProfileV4` cast inheritance + LLM/fallback casting + overrides |
| `srt_reviewer.py` | `review_project_srt` | `report_only` / `apply_fixes` SRT QA combining `vietsub.core.srt_review`, CJK normalization, glossary checks, and `QcGuardEngine` |
| `tools_v4.py` + `_tools_crud.py` | `register_v4_tools`, `build_v4_runtime`, `create_v4_qc_mcp_registry`, `create_v4_mcp_server`, `V4McpRuntime` | Registers all 8 autopilot tools (`v4_manage_series_profile`, `v4_review_srt`, `v4_cast_voices`, `v4_qc_inspect`, `v4_auto_fix_qc`, `v4_batch_render`, `v4_get_job_status`, `v4_cancel_job`), 16 architecture §5.4 CRUD tools, and 4 `vietsub://v4/*` resources |
| `routes.py` | `create_qc_mcp_blueprint` | Ready-to-mount Flask `Blueprint` for `/api/v4/projects/<id>/qc/*`, `/api/v4/series-profiles/*`, `/api/v4/style-presets/*`, and `/api/v4/batch-jobs/*` |

---

## 2. Wiring Guide for Agent 5 (Integrator)

### 2.1 Wire Real `V4ServiceRegistry` in `app.py` (or dedicated v4 bootstrap module)

Replace mock repositories and mock QC/continuity engines with the real Agent 4 implementations alongside Agent 1 (`visual/`) and Agent 2 (`audio/`):

```python
from pathlib import Path
from vietsub.services.translate.api_client import request_translation_completion
from vietsub.v4.contracts.events import InMemoryEventBus
from vietsub.v4.mocks.providers import V4ServiceRegistry
from vietsub.v4.qc_mcp import (
    BatchCheckpointStore,
    ContinuityMemoryService,
    MessagesLlmAdapter,
    QcAutoFixer,
    QcGuardEngine,
    SeriesProfileStore,
    StylePresetStore,
    V4ProjectStore,
    build_v4_runtime,
    create_qc_mcp_blueprint,
)

def init_v4_runtime(config_dir: Path, visual_services, audio_services, llm_call_api=None):
    v4_root = config_dir / "v4"
    llm = MessagesLlmAdapter(llm_call_api) if llm_call_api is not None else None

    qc_analyzer = QcGuardEngine(verify_tts_files=True, probe_output_media=True)
    continuity = ContinuityMemoryService(llm_provider=llm)

    registry = V4ServiceRegistry(
        projects=V4ProjectStore(v4_root / "projects"),
        series_profiles=SeriesProfileStore(v4_root / "series_profiles"),
        style_presets=StylePresetStore(v4_root / "style_presets"),
        event_bus=InMemoryEventBus(),
        ocr_engine=visual_services.ocr_engine,
        mask_builder=visual_services.mask_builder,
        line_breaker=visual_services.line_breaker,
        renderer=visual_services.renderer,
        diarizer=audio_services.diarizer,
        vocal_isolator=audio_services.vocal_isolator,
        tts_engine=audio_services.tts_engine,
        audio_mixer=audio_services.audio_mixer,
        qc_analyzer=qc_analyzer,
        qc_fixer=QcAutoFixer(analyzer=qc_analyzer, llm_provider=llm, continuity_service=continuity),
        continuity_manager=continuity,
    )
    # Re-bind QcAutoFixer with full visual & audio providers from registry:
    registry.qc_fixer = QcAutoFixer.from_registry(
        registry,
        analyzer=qc_analyzer,
        llm_provider=llm,
        continuity_service=continuity,
    )
    runtime = build_v4_runtime(
        registry,
        llm_provider=llm,
        checkpoint_store=BatchCheckpointStore(v4_root / "batch_checkpoints"),
        verify_tts_files=True,
    )
    return runtime
```

### 2.2 Wire Flask Blueprint into `app.py`

Register `create_qc_mcp_blueprint(v4_runtime)` inside `app.py` behind the existing loopback `X-VietSub-Token` middleware:

```python
app.register_blueprint(create_qc_mcp_blueprint(v4_runtime))
```

Remember to also update `tests/test_services_layout.py` (`owners` set) and regenerate `docs/openapi.json` via `python tools/generate_openapi.py` once all v4 blueprints are mounted.

### 2.3 Wire v4 MCP Tools into v3 `vietsub/mcp/tools.py`

Inside `vietsub/mcp/tools.py::create_server(...)`, attach `register_v4_tools()` without breaking any existing v3 `vietsub_*` or `editor_*` tools:

```python
from vietsub.v4.qc_mcp.tools_v4 import register_v4_tools

def create_server(backend=None, *, version="4.0.0", v4_registry=None, v4_llm=None, v4_checkpoint_dir=None):
    # ... existing v3 tool & resource registration ...
    if v4_registry is not None:
        register_v4_tools(
            server,
            v4_registry,
            llm_provider=v4_llm,
            checkpoint_dir=v4_checkpoint_dir,
            verify_tts_files=True,
        )
    return server
```

Both `stdio` (`python -m vietsub.mcp`) and loopback Streamable HTTP (`vietsub/services/mcp_http.py` on `127.0.0.1:8765/mcp` with dedicated bearer token) automatically expose all `v4_*` tools and `vietsub://v4/*` resources with zero transport changes!

### 2.4 Update `pyproject.toml` `[tool.pyright]`

Add all files under `vietsub/v4/qc_mcp/` to `[tool.pyright] include` (already verified at **0 errors / 0 warnings** in `strict` mode):
- `vietsub/v4/qc_mcp/_tools_crud.py`
- `vietsub/v4/qc_mcp/auto_fixer.py`
- `vietsub/v4/qc_mcp/batch_orchestrator.py`
- `vietsub/v4/qc_mcp/casting.py`
- `vietsub/v4/qc_mcp/continuity.py`
- `vietsub/v4/qc_mcp/loudness.py`
- `vietsub/v4/qc_mcp/providers.py`
- `vietsub/v4/qc_mcp/qc_guard.py`
- `vietsub/v4/qc_mcp/qc_rules.py`
- `vietsub/v4/qc_mcp/routes.py`
- `vietsub/v4/qc_mcp/srt_reviewer.py`
- `vietsub/v4/qc_mcp/storage.py`
- `vietsub/v4/qc_mcp/tools_v4.py`

---

## 3. Contract & Interface Proposals for Agent 5

## Proposal AGENT4-001: Add Optional `true_peak_dbtp` Field on `QcReport`

- **Status:** PROPOSED
- **Target Contract / File:** `vietsub/v4/contracts/project.py` (`QcReport`) & `static/v4/contracts.d.ts` / `static/v4/contracts.js`
- **Proposed Change:** Add optional field `true_peak_dbtp: float | None = None` (validated within `[-100.0, 20.0]`) alongside `measured_lufs: float | None = None`.
- **Backward Compatibility:** Optional with default `None`; `QcReport.from_dict()` accepts existing v4 JSON without the key.
- **Affected Agents:** `agent4-qc-mcp` (producer), `agent2-audio` (optional producer during mix), `agent3-ui` (optional QC loudness badge).
- **Temporary Workaround Used Now:** `QcGuardEngine` evaluates `true_peak_dbtp` via `FfmpegMediaProber` / keyword argument and reports violations in `QcIssue(code="TRUE_PEAK_CLIPPING")`, while keeping `QcReport` strictly within the frozen schema.
- **Rationale:** Storing `true_peak_dbtp` directly alongside `measured_lufs` allows UI badges and subsequent QC checks to display true peak headroom even when no clipping error occurred.

## Proposal AGENT4-002: Add `v4.batch.progress` / `v4.batch.completed` Event Types

- **Status:** PROPOSED
- **Target Contract / File:** `vietsub/v4/contracts/events.py` (`EVENT_TYPES`) & `static/v4/contracts.d.ts` / `static/v4/contracts.js`
- **Proposed Change:** Add `"v4.batch.progress"` and `"v4.batch.completed"` to `EVENT_TYPES`.
- **Backward Compatibility:** Strictly additive tuple values; existing SSE listeners ignore unknown event names.
- **Affected Agents:** `agent4-qc-mcp` (producer), `agent3-ui` (optional batch progress drawer).
- **Temporary Workaround Used Now:** `BatchRenderOrchestrator` maps stage progress cleanly onto existing frozen event types (`v4.visual.progress`, `v4.audio.completed`, `v4.visual.completed`, `v4.render.progress`, `v4.qc.completed`, `v4.project.updated`, `v4.render.completed`, `v4.error`) with explicit `stage` and `task_id=job_id`.
- **Rationale:** Dedicated batch event names simplify SSE filtering when multiple tabs and an overnight folder batch run concurrently.
