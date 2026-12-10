# `vietsub/v4/qc_mcp/` — Owned by `agent4-qc-mcp`

## Responsibilities
Implement the frozen interfaces in `vietsub/v4/interfaces/qc.py` and the v4 MCP tool/resource extensions:
- `IQcAnalyzer` — automated quality auditing (CPS, overlapping timing, untranslated CJK, TTS speed violations, loudness bounds, pronoun consistency, safe-zone overflow) producing `QcReport`.
- `IQcAutoFixer` — deterministic/AI auto-repair for `auto_fixable` issues.
- `IContinuityMemoryManager` — cross-episode character tracking, pronoun matrix enforcement, and rolling 10-episode `episode_summaries`.
- `tools_v4.py` — exports `register_v4_tools(server, registry)` adding all `v4_*` tools and `vietsub://v4/*` resources without touching v3 `vietsub/mcp/tools.py` (Agent 5 wires registration).
- Optional `routes.py` exporting a Flask `Blueprint` for QC, Series Profiles, and Style Preset endpoints.

## Testing Independently
Test against `vietsub.v4.mocks.create_mock_registry()` and `create_mock_app()` without waiting for Agents 1 or 2.

## Ownership & Rules
- **READ-WRITE**: `vietsub/v4/qc_mcp/**`, `tests/v4/qc_mcp/**`, and `docs/INTEGRATION_NOTES_AGENT4_QC_MCP.md`.
- **READ-ONLY**: `vietsub/v4/contracts/**`, `vietsub/v4/interfaces/**`, `vietsub/v4/mocks/**`, all v3.3.0 files, and other agents' directories.
- See `INTEGRATION_RULES.md` and `docs/V4_ARCHITECTURE.md`.
