# Harness² Workspace Guidelines (`AGENTS.md`)

Harness² (`harness2`) is a plug-and-play framework for **recursive agent harnessing** across benchmark environments (JobBench, LAB, WorkBuddy-Bench) and live **Google Antigravity** workspaces. It optimizes the eight editable harness surfaces (`c1`..`c8`) around fixed-weight foundation models through task-level **Propose–Probe–Compose** recursion and harnessing-level **Experience Library** reflection.

---

## 1. Tech Stack & Environment

- **Language & Runtime**: Python 3.12+ (`>=3.12,<3.14`).
- **Build & Packaging**: `setuptools>=77`, configured in `pyproject.toml` with zero mandatory runtime dependencies (standard library core; optional `[render]` and `[bridge]` extras).
- **Code Style & Linting**: `ruff` (`target-version = "py312"`, `line-length = 100`, rules `E4`, `E7`, `E9`, `F`, `I`).
- **Editable Installation**:
  ```bash
  pip install -e . --no-deps
  ```

---

## 2. Repository Architecture

### `harness2/core/` — Recursive Harnessing Engine
- **`tree.py`**: Defines `Tree` (in-memory file map), `SurfaceSpec`, and `c1`..`c8` structural validators (`validate`, `check_rules`, `check_mcp_config`, `check_antigravity_hooks`, `check_antigravity_plugins`, `check_json_manifest`, `autotrigger_skills`, `diff_summary`).
- **`prompts.py`**: Renders structured mission prompts for `proposal` (`INV` task-invariant and `DOM` domain-specific channels), `composition`, and `reflection`, including `ANTIGRAVITY_LEVER_PALETTE` cost-hierarchy guidance.
- **`context.py`**: Builds the on-disk `ContextTree` (`harness/`, `task.md`, `runs/`, `history/`, `library/`) consumed by proposer and composer sessions.
- **`library.py`**: Manages persistent Experience Libraries (`INDEX.md`, `<case>/EXPERIENCE.md`, `<case>/harness/`, `adopted/harness/`), storing evidence-backed `Case`, `Cue`, `Edit`, `Verdict`, `Confidence`, `Lesson`, and `Evidence` records.
- **`proposer.py`**: Implements `Proposer` and `ChannelSpec`, executing harness editing, composition, and reflection sessions over OpenCode, Codex, or headless Antigravity (`agy_cli` via `agy.exe -p ... --mode auto`).
- **`recursion.py`**: Orchestrates task-level and harnessing-level Propose–Probe–Compose loops in both **parallel** (`run_parallel` / `agg`) and **sequential** (`run_sequential` / `seq`) modes.
- **`selection.py`**: Runs tournament / pairwise candidate selection (`run_selection` / `select`) across base and probed rollout trajectories.
- **`workspace_adapter.py`**: Provides `WorkspaceTaskAdapter`, `stage_merged_library`, and `record_workspace_experience` to adapt live Antigravity workspaces and merge the two-tier Experience Library (`.agents/library/<domain>/` + `~/.gemini/config/harness-library/<domain>/`).

### `harness2/substrate/` — Executor Substrates (`c1`..`c8`)
- **`opencode.py`**: OpenCode (`oc`) substrate and `OPENCODE_SURFACE`.
- **`codex.py`**: Codex (`cx`) substrate and `CODEX_SURFACE`.
- **`antigravity.py`**: Google Antigravity (`ag` / `agy` / `antigravity`) substrate (`AntigravitySubstrate`) and `ANTIGRAVITY_SURFACE` covering all 8 Antigravity customization surfaces (`AGENTS.md` / `GEMINI.md`, `.agents/rules/*.md`, `LongTermMEMORY.md`, `mcp_config.json`, `.agents/agents/*.md`, `.agents/skills/*/SKILL.md` + `skills.json`, `scripts/*.py`, `.agents/hooks.json`, and `plugins/*` + `plugins.json`), plus transcript discovery (`discover_transcripts`, `read_trajectory`) and full harness discovery (`discover_full_harness`).

### `harness2/cli/` — Command-Line Interfaces
- **`tune.py` (`harness2-tune`)**: Unified Antigravity tuning CLI supporting `prepare`, `validate`, `probe --approve-quota`, `record`, `select`, `apply`, and `run --approve-quota`.
- **`inspect.py` (`harness2-inspect`)**: Deterministic trajectory and multi-session (`--history N`) diagnostic tool that classifies tool failures, retry loops, and user corrections into `INV` and `DOM` levers.
- **`run.py` / `run_sweep.py` (`harness2`)**: Benchmark adaptation sweep runner, complemented by `judge.py` (`harness2-judge`), `report.py` (`harness2-report`), `setup.py` (`harness2-setup`), `check.py` (`harness2-check`), `demo.py` (`harness2-demo`), and `bridge.py` (`harness2-bridge`).

### `plugins/harness-optimizer/` — Antigravity Plugin (`v0.3.0`)
- Self-contained Antigravity plugin packaging `plugin.json`, `README.md`, `skills/harness-tune/SKILL.md`, `skills/harness-tune/scripts/run_harness2.py`, `agents/` (`harness-inv-proposer.md`, `harness-dom-proposer.md`, `harness-composer.md`, `harness-reflector.md`), `rules/AGENTS.md`, and `rules/tune-triggers.md`.

---

## 3. Verification & Testing

Always run the unit test suite and CLI smoke checks before claiming completion or committing changes:

```bash
python -m unittest discover tests -v
harness2-tune --help
harness2-inspect --json
```

All tests in `tests/` must pass with zero errors. Keep always-on rule files (`AGENTS.md`, `GEMINI.md`, `LongTermMEMORY.md`) strictly under the **24,000-byte** per-file limit enforced by `ANTIGRAVITY_SURFACE`.

---

## 4. Git & Commit Conventions

- **Branching Workflow**:
  - `main`: stable release branch.
  - `dev`: primary integration branch.
  - Feature/fix branches (`feat/*`, `fix/*`, `refactor/*`) branch from `dev` and merge back after full verification.
- **Commit Message Format**:
  - Language: **English**.
  - Style: Conventional Commits (`feat`, `fix`, `refactor`, `test`, `docs`, `chore`) where **every line begins with a leading hyphen and space (`- `)**:
    ```text
    - feat: implement Antigravity substrate and c1..c8 validators
    - test: add unit tests for harness2-tune CLI and workspace adapter
    - docs: document Antigravity integration in README.md and add workspace AGENTS.md
    ```
