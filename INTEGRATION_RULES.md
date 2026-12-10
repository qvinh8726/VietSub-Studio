# VietSub Studio v4.0 — Multi-Agent Integration Rules

This document governs all parallel development across the 4 agent worktrees branched from `v4-foundation`:
- `agent1-visual` (`v4/agent1-visual`)
- `agent2-audio` (`v4/agent2-audio`)
- `agent3-ui` (`v4/agent3-ui`)
- `agent4-qc-mcp` (`v4/agent4-qc-mcp`)

---

## 1. Golden Rule: Frozen Contracts Are STRICTLY READ-ONLY

The following files are **FROZEN** in `v4-foundation` and MUST NEVER be modified by Agents 1–4:
- `vietsub/v4/__init__.py`
- `vietsub/v4/contracts/**` (`project.py`, `series.py`, `style_preset.py`, `events.py`, `migration.py`, `common.py`, `__init__.py`)
- `vietsub/v4/interfaces/**` (`visual.py`, `audio.py`, `qc.py`, `storage.py`, `__init__.py`)
- `vietsub/v4/mocks/**` (`fixtures.py`, `providers.py`, `server.py`, `__init__.py`)
- `static/v4/contracts.d.ts` and `static/v4/contracts.js`
- `docs/V4_ARCHITECTURE.md` and `INTEGRATION_RULES.md`
- `pyproject.toml`, `app.py`, `templates/index.html`, `docs/openapi.json`, and **all v3.3.0 files** (`vietsub/{api,core,desktop,editor,mcp,plugins,services,sources,uploader}/**`, `static/*.{js,css}`, `static/locales/*`, `tests/test_*.py`, `tests/frontend/*`).

**ABSOLUTE PROHIBITION:** Even if you only want to add "one optional field", rename one enum value, or tweak one endpoint URL, **DO NOT EDIT ANY FROZEN CONTRACT FILE**. Editing frozen contracts in parallel worktrees breaks other agents' type checks, tests, and causes merge conflicts.

---

## 2. How to Propose a Contract or Interface Change

If your implementation genuinely needs a new field, enum value, interface method, event type, IPC dialog, or endpoint parameter:

1. **DO NOT edit the contract.** Keep your own module compiling and passing tests against the current frozen contract (use internal module-private structures or local adapter helpers if needed temporarily).
2. **Record the proposal** in your agent's dedicated integration notes file:
   - `agent1-visual` → `docs/INTEGRATION_NOTES_AGENT1_VISUAL.md`
   - `agent2-audio` → `docs/INTEGRATION_NOTES_AGENT2_AUDIO.md`
   - `agent3-ui` → `docs/INTEGRATION_NOTES_AGENT3_UI.md`
   - `agent4-qc-mcp` → `docs/INTEGRATION_NOTES_AGENT4_QC_MCP.md`
3. Use the **exact template below** so **Agent 5 (Integrator)** can synthesize all proposals deterministically:

```markdown
## Proposal <AGENT>-001: <Short Imperative Title>

- **Status:** PROPOSED
- **Target Contract / File:** e.g. `vietsub/v4/contracts/project.py` (`BlurZone`) & `static/v4/contracts.d.ts`
- **Proposed Change:** Add optional field `tracking_confidence_min: float = 0.6` (`0.0..1.0`)
- **Backward Compatibility:** Optional with default `0.6`; `migrate_v3_to_v4()` uses default; existing JSON remains valid.
- **Affected Agents:** `agent1-visual` (producer), `agent3-ui` (optional slider)
- **Temporary Workaround Used Now:** Hardcoded constant `DEFAULT_TRACKING_CONFIDENCE_MIN = 0.6` inside `vietsub/v4/visual/mask_builder.py`.
- **Rationale:** Explain why existing contract fields cannot express this cleanly.
```

4. **Agent 5 (Integrator)** will review all `docs/INTEGRATION_NOTES_*.md` after the 4 worktrees complete, apply approved contract changes once in both Python and JS/TS contracts, update `migrate_v3_to_v4()`, and wire every module together.

---

## 3. Strict Directory Ownership Boundaries

Each agent may ONLY create, edit, or delete files inside its assigned directories:

| Agent | Exclusive Read-Write Paths |
|---|---|
| `agent1-visual` | `vietsub/v4/visual/**`, `tests/v4/visual/**`, `docs/INTEGRATION_NOTES_AGENT1_VISUAL.md` |
| `agent2-audio` | `vietsub/v4/audio/**`, `tests/v4/audio/**`, `docs/INTEGRATION_NOTES_AGENT2_AUDIO.md` |
| `agent3-ui` | `static/v4/ui/**`, `tests/v4/ui/**`, `docs/INTEGRATION_NOTES_AGENT3_UI.md` |
| `agent4-qc-mcp` | `vietsub/v4/qc_mcp/**`, `tests/v4/qc_mcp/**`, `docs/INTEGRATION_NOTES_AGENT4_QC_MCP.md` |

### Ownership Self-Check (Mandatory Before Commit)
Before finishing your branch, run:
```powershell
git diff --name-only v4-foundation
```
Verify that **100% of listed files** fall strictly inside your row of the table above. Revert any accidental edits outside your boundary.

---

## 4. Git Worktree Hygiene
- Always branch directly from `v4-foundation`: never branch from `main` or another agent's branch.
- Never force-push or rebase shared `v4-foundation`.
- Never commit runtime artifacts (`app_config.json`, `jobs.sqlite3*`, `.coverage`, `*.log`, downloaded videos, model binaries).
- Use conventional commit prefixes scoped to your domain:
  - `feat(v4-visual): ...`
  - `feat(v4-audio): ...`
  - `feat(v4-ui): ...`
  - `feat(v4-qc-mcp): ...`

---

## 5. Mandatory Quality Gates Before Hand-Off to Agent 5

Every agent branch MUST pass ALL of the following before reporting ready:

1. **Zero v3.3.0 regressions:**
   ```powershell
   python -m unittest discover -s tests -v
   node --test tests/*.js tests/frontend/*.test.mjs
   ```
2. **Own v4 tests pass 100%:**
   - Backend agents: `python -m unittest discover -s tests/v4 -v`
   - UI agent (`agent3-ui`): `node --check static/v4/ui/*.js` and `node --test tests/v4/ui/*.test.mjs`
3. **Zero new static-analysis / security findings:**
   ```powershell
   $env:PYTHONUTF8 = "1"
   python tools/lint_baseline.py
   python tools/complexity_gate.py
   ```
   - Never run `tools/lint_baseline.py --update` to hide warnings in new v4 code.
   - Never use `assert` inside `vietsub/` application code (Bandit `B101`).
   - Never bind network sockets to `0.0.0.0` (Bandit `B104`); loopback `127.0.0.1` only.
   - Never add inline `<script>` / `style="..."` / `on*=` attributes in UI code (strict CSP `'self'`).
4. **Strict type checking:**
   ```powershell
   python -m pyright vietsub/v4/<your_module>
   ```
   Must exit with `0 errors`.
5. **No new mandatory runtime dependencies:**
   Do NOT modify `requirements.txt`. Heavy optional AI libraries (diarization, vocal separation, local voice clone, etc.) MUST run behind an external Python runtime subprocess boundary (matching v3.3.0 `vietsub/editor/separation.py` and `vietsub/services/asr/faster_whisper.py`).
