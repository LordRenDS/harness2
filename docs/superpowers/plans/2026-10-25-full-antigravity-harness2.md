# Full-Potential Harness² for Antigravity Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Connect 100% of Harness²'s core methodology (`prompts.py`, `context.py`, `tree.py`, `library.py`, `proposer.py`, `recursion.py`, `selection.py`) to the complete Google Antigravity customization ecosystem (`c1`..`c8`) with dual-mode interactive and `agy.exe` headless execution under strict quota control.

**Architecture:** We extend `ANTIGRAVITY_SURFACE` and `tree.py` to validate all native Antigravity artifacts (rules, memory, MCP configs, `.agents/agents/*.md`, skills with subdirs/`skills.json`, scripts, `.agents/hooks.json` with all 6 official events, and plugins). We add `_SURFACE_ANTIGRAVITY` to `prompts.py`, implement `WorkspaceTaskAdapter` to build genuine `context/` evidence trees and manage two-tier (`project` + `global`) Experience Libraries (`library.py`), wire `agy.exe` headless execution into `AntigravitySubstrate.execute()` and `Proposer` (`agy_cli`), and expose the unified `harness2-tune` CLI (`prepare`, `validate`, `probe`, `apply`, `run`) paired with the upgraded `harness-optimizer` plugin.

**Tech Stack:** Python 3.12+, `unittest`, Google Antigravity CLI (`agy.exe`), Antigravity Customization System (`AGENTS.md`, `.agents/`, `hooks.json`, `mcp_config.json`, `plugin.json`).

**Spec:** [docs/superpowers/specs/2026-10-25-full-antigravity-harness2-design.md](file:///d:/Workspace/Programing/ai_tools/harness2/docs/superpowers/specs/2026-10-25-full-antigravity-harness2-design.md)

## Global Constraints

- Python 3.12+ standard library compatibility across Windows and POSIX; all internal harness relative paths normalized to forward slashes (`/`).
- Per-file byte cap of `24,000` bytes on `AGENTS.md`, `GEMINI.md`, `.agents/AGENTS.md`, `.agents/GEMINI.md`, and `.agents/rules/*.md`.
- Native Antigravity plugins must place `hooks.json` at `<plugin_dir>/hooks.json` (never `<plugin_dir>/hooks/hooks.json`).
- Any command launching headless `agy.exe` (`probe` or `run`) must calculate the session budget upfront and block unless `--approve-quota` is explicitly supplied.
- Git commits must use English Conventional Commits with a leading dash (`- feat: ...`, `- fix: ...`, `- test: ...`, `- docs: ...`).

## Review Focus

1. **Antigravity Subagents Path vs Legacy Path**: `.agents/agents/<name>.md` is the native Antigravity subagent path, whereas `sub_agents/<name>/AGENT.md` is the legacy OpenCode/Codex path; `HT.is_allowed`, `HT.subagent_names`, and `HT.validate` must accept both and validate `description:` in frontmatter.
2. **Native Plugin Hook Location**: If a proposal places `hooks.json` at `plugins/<name>/hooks/hooks.json` instead of `plugins/<name>/hooks.json`, `HT.validate` must reject it with a clear diagnostic message explaining that native Antigravity plugins load `hooks.json` only from the plugin root.
3. **MCP Config Transport Validation**: `mcp_config.json` and `.agents/mcp_config.json` must reject entries that lack both `"command"` (Stdio) and `"url"` / `"serverUrl"` (Streamable HTTP), or that point `"url"` to a legacy `/sse` endpoint without a stdio bridge.
4. **Unapproved Quota Rejection**: Calling `harness2-tune probe` or `harness2-tune run` without `--approve-quota` must exit with non-zero status (or `"ok": false, "quota_gate_blocked": true` in `--json` mode) and report the exact number of `agy.exe` sessions that would have run, without spawning any subprocess.
5. **Skill Progressive Disclosure & Trigger Validation**: In Antigravity, a skill in `.agents/skills/<name>/SKILL.md` is valid if its name is referenced in always-on text/rules OR if its frontmatter `description:` is non-empty and `name:` matches `<name>`, while accompanying files in `references/`, `resources/`, `examples/`, and `scripts/` must be preserved by `read_tree` and `write_tree`.

---

### Task 1: Complete Antigravity Surface & Ecosystem Validators (`c1`..`c8`)

**Files:**
- Modify: `harness2/core/tree.py`
- Modify: `harness2/substrate/antigravity.py`
- Test: `tests/test_antigravity_surface.py`

**Interfaces:**
- Consumes: `harness2.core.tree.SurfaceSpec`
- Produces:
  - `check_mcp_config(rel: str, src: str, errs: list[str]) -> None` in `harness2/core/tree.py`
  - `check_json_manifest(rel: str, src: str, errs: list[str]) -> None` in `harness2/core/tree.py`
  - `check_antigravity_plugins(tree: Tree, errs: list[str]) -> None` in `harness2/core/tree.py`
  - Expanded `ANTIGRAVITY_SURFACE` in `harness2/substrate/antigravity.py` supporting:
    - `c1`/`c3`: `AGENTS.md`, `GEMINI.md`, `.agents/AGENTS.md`, `.agents/GEMINI.md`, `LongTermMEMORY.md`, `.agents/LongTermMEMORY.md`
    - `c2`: `.agents/rules/<name>.md`
    - `c4`: `mcp_config.json`, `.agents/mcp_config.json`, `plugins/<name>/mcp_config.json`, `.agents/plugins/<name>/mcp_config.json`
    - `c5`: `.agents/agents/<name>.md`, `plugins/<name>/agents/<name>.md`, `sub_agents/<name>/AGENT.md`
    - `c6`: `.agents/skills/<name>/SKILL.md`, `.agents/skills/<name>/{scripts,references,resources,examples}/*`, `.agents/skills.json`
    - `c7`: `scripts/<name>.py`, `.agents/skills/<name>/scripts/<name>.py`
    - `c8`: `hooks.json`, `.agents/hooks.json`, `plugins/<name>/**`, `.agents/plugins/<name>/**`, `.agents/plugins.json` with `hook_events` including `PreInvocation` and `PostInvocation`.

- [ ] **Step 1: Write failing tests in `tests/test_antigravity_surface.py` for full ecosystem paths and validators**

Add test methods in `tests/test_antigravity_surface.py`:
- `test_allows_all_antigravity_ecosystem_paths`: verifies `HT.is_allowed(ANTIGRAVITY_SURFACE, p)` is `True` for `.agents/agents/python-pro.md`, `.agents/hooks.json`, `.agents/mcp_config.json`, `mcp_config.json`, `.agents/skills/my-skill/references/guide.md`, `.agents/skills/my-skill/resources/template.json`, `.agents/skills/my-skill/examples/demo.py`, `.agents/skills.json`, `.agents/plugins.json`, `.agents/plugins/my-plug/plugin.json`, `GEMINI.md`, `.agents/AGENTS.md`, `LongTermMEMORY.md`.
- `test_validates_pre_and_post_invocation_hooks`: verifies `.agents/hooks.json` with `PreInvocation` and `PostInvocation` passes `HT.validate(ANTIGRAVITY_SURFACE, tree)`.
- `test_rejects_nested_hooks_dir_in_native_plugin`: verifies `plugins/my-plug/hooks/hooks.json` raises `ValueError` in `HT.validate` mentioning `<plugin_dir>/hooks.json`.
- `test_validates_mcp_config_stdio_and_http_and_rejects_invalid`: verifies valid Stdio and Streamable HTTP `mcp_config.json` pass, while missing `command`/`url` or legacy `/sse` URL fails `HT.validate`.
- `test_validates_antigravity_subagents_in_dot_agents`: verifies `.agents/agents/reviewer.md` with `description:` passes `HT.validate` and is counted in `sub_agents`, and fails if `description:` is missing.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests/test_antigravity_surface.py -v`
Expected: FAIL on the new ecosystem path and validator tests.

- [ ] **Step 3: Implement expanded `ANTIGRAVITY_SURFACE` and ecosystem validators in `harness2/core/tree.py` and `harness2/substrate/antigravity.py`**

Update `ANTIGRAVITY_SURFACE` in `harness2/substrate/antigravity.py` and update `_res()`, `is_allowed()`, `subagent_names()`, `_check_subagents()`, `check_antigravity_hooks()`, `check_mcp_config()`, `check_antigravity_plugins()`, and `validate()` in `harness2/core/tree.py`. Also update `ANTIGRAVITY_ROOT_ENTRIES` in `harness2/substrate/antigravity.py` to include `("AGENTS.md", "GEMINI.md", "LongTermMEMORY.md", ".agents", "scripts", "hooks.json", "mcp_config.json", "plugins")`.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests/test_antigravity_surface.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add harness2/core/tree.py harness2/substrate/antigravity.py tests/test_antigravity_surface.py
git commit -m "- feat: expand ANTIGRAVITY_SURFACE and validators to full Antigravity ecosystem"
```

---

### Task 2: Antigravity Authoring, Composition & Reflection Prompts (`harness2/core/prompts.py`)

**Files:**
- Modify: `harness2/core/prompts.py`
- Create: `tests/test_antigravity_prompts.py`

**Interfaces:**
- Consumes: `ANTIGRAVITY_SURFACE` from `harness2.substrate.antigravity`, `BenchPrompts` from `harness2.core.spec`
- Produces:
  - `_SURFACE_ANTIGRAVITY: str` and `_TTS_SURFACE_HEAD_ANTIGRAVITY: str` in `harness2/core/prompts.py`
  - `"antigravity"` entry in `_SURFACE_TEXTS` so `propose()`, `aggregate()`, `compose_round()`, `select()`, and `experience()` work with `ANTIGRAVITY_SURFACE` or `"antigravity"`.

- [ ] **Step 1: Write failing test in `tests/test_antigravity_prompts.py`**

Create `tests/test_antigravity_prompts.py` testing:
- `propose(bp, "INV", ANTIGRAVITY_SURFACE, k=2, index=1)` and `propose(bp, "DOM", ANTIGRAVITY_SURFACE, k=2, index=1)` (both default and `prompt_pack="tts"`).
- `aggregate(bp, ANTIGRAVITY_SURFACE, k=2, index=1)` and `compose_round(bp, ANTIGRAVITY_SURFACE, t=1, k=2)`.
- `select(bp, n=2)` and `experience(bp)`.
- Assertions that rendered prompts contain `.agents/skills/<name>/SKILL.md`, `.agents/rules/<name>.md`, `.agents/agents/<name>.md`, `.agents/hooks.json`, `.agents/mcp_config.json`, `scripts/<name>.py`, `PreToolUse`, `PostToolUse`, `Stop`, and cost-order guidance.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests/test_antigravity_prompts.py -v`
Expected: FAIL with `ValueError: no prompt surface for 'antigravity'`.

- [ ] **Step 3: Implement `_SURFACE_ANTIGRAVITY` and `_TTS_SURFACE_HEAD_ANTIGRAVITY` in `harness2/core/prompts.py`**

Add `_SURFACE_ANTIGRAVITY` and `_TTS_SURFACE_HEAD_ANTIGRAVITY` detailing all 8 Antigravity levers (`AGENTS.md`, `.agents/rules/<name>.md`, `LongTermMEMORY.md`, `.agents/mcp_config.json`, `.agents/agents/<name>.md`, `.agents/skills/<name>/SKILL.md`, `scripts/<name>.py`, `.agents/hooks.json` & `plugins/<name>/`), progressive disclosure rules, hook contracts (`PreToolUse`, `PostToolUse`, `PreInvocation`, `PostInvocation`, `Stop`), and register `"antigravity"` in `_build_surface_texts()`.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests/test_antigravity_prompts.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add harness2/core/prompts.py tests/test_antigravity_prompts.py
git commit -m "- feat: add Antigravity surface prompts for INV/DOM propose, compose, and reflect"
```

---

### Task 3: Headless `agy.exe` Runner in `AntigravitySubstrate` & `Proposer` (`agy_cli` Channel)

**Files:**
- Modify: `harness2/substrate/antigravity.py`
- Modify: `harness2/core/proposer.py`
- Modify: `harness2/cli/_common.py`
- Modify: `tests/test_antigravity_substrate.py`

**Interfaces:**
- Consumes: `Install`, `RunRequest`, `ChannelSpec`
- Produces:
  - `find_agy_bin() -> str | None` in `harness2/substrate/antigravity.py`
  - `parse_agy_stream_output(raw_output: str, prompt: str = "") -> list[dict[str, Any]]` in `harness2/substrate/antigravity.py`
  - Updated `AntigravitySubstrate.execute(task_ref, install, run_ids, timeout=3600)` that runs headless `agy` when `install.extras.get("run_agy") == "1"` or `self._run_agy` is enabled, creating an isolated git worktree (or temp copy), executing `agy -p <prompt> --dangerously-skip-permissions --mode auto --output-format stream-json --effort <effort> --print-timeout <timeout>s`, saving `transcript.jsonl`, and running optional `test_cmd`.
  - `kind == "agy_cli"` support in `Proposer` (`harness2/core/proposer.py`) that invokes `agy -p` inside the staged context workspace without requiring Vertex AI env vars.
  - `SUBSTRATES = ("oc", "cx", "agy", "antigravity")` in `harness2/cli/_common.py`.

- [ ] **Step 1: Write failing tests in `tests/test_antigravity_substrate.py` for headless `agy` execution and `Proposer(kind="agy_cli")`**

Add tests in `tests/test_antigravity_substrate.py` using `unittest.mock.patch("subprocess.run")`:
- `test_execute_runs_headless_agy_and_writes_transcript`: verifies `AntigravitySubstrate(run_agy=True).execute(...)` invokes `agy` with `-p`, `--dangerously-skip-permissions`, `--output-format`, `stream-json`, writes `transcript.jsonl` readable by `read_trajectory()`, and executes optional `test_cmd`.
- `test_proposer_agy_cli_channel_harvests_edited_harness`: verifies `Proposer(ChannelSpec(kind="agy_cli", model="auto", effort="medium", timeout=60))` runs `agy -p` in the staged context dir, harvests `context/harness/`, and returns a valid `Reply`.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests/test_antigravity_substrate.py -v`
Expected: FAIL on the new `agy` execution and `Proposer` tests.

- [ ] **Step 3: Implement `agy` runner in `harness2/substrate/antigravity.py`, `agy_cli` in `harness2/core/proposer.py`, and update `harness2/cli/_common.py`**

Implement `find_agy_bin()`, `parse_agy_stream_output()`, worktree/temp isolation and `agy` subprocess execution in `AntigravitySubstrate.execute()`, and `_run_agy_cli()` in `harness2/core/proposer.py`.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests/test_antigravity_substrate.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add harness2/substrate/antigravity.py harness2/core/proposer.py harness2/cli/_common.py tests/test_antigravity_substrate.py
git commit -m "- feat: wire headless agy CLI runner into AntigravitySubstrate and Proposer"
```

---

### Task 4: Workspace Task Adapter, Evidence Tree & Two-Tier Experience Library (`harness2/core/workspace_adapter.py`)

**Files:**
- Create: `harness2/core/workspace_adapter.py`
- Create: `tests/test_workspace_adapter.py`

**Interfaces:**
- Consumes: `BenchmarkAdapter`, `BenchmarkSpec`, `BenchPrompts`, `RunView` from `harness2.core.spec`; `Library` from `harness2.core.library`; `context.build` from `harness2.core.context`; `AntigravitySubstrate` from `harness2.substrate.antigravity`.
- Produces:
  - `WorkspaceTaskAdapter(BenchmarkAdapter)` in `harness2/core/workspace_adapter.py`:
    - `__init__(self, workspace: Path, *, session_paths: Sequence[Path] = (), domain: str = "general", task_text: str = "", test_cmd: str = "", runs_root: Path | None = None, run_agy: bool = False)`
    - `build_context(self, dest: Path, *, library_dirs: Sequence[Path] = ()) -> ContextTree`
  - `stage_merged_library(surface: SurfaceSpec, domain: str, project_lib_root: Path, global_lib_root: Path, staging_root: Path) -> Path | None`
  - `record_workspace_experience(surface: SurfaceSpec, library_root: Path, domain: str, case_id: str, base_tree: Tree, adopted_tree: Tree, *, cue: str, lesson: str, evidence: str, verdict: str = "helped", confidence: str = "high", why: str = "") -> Path | None`

- [ ] **Step 1: Write failing tests in `tests/test_workspace_adapter.py`**

Create `tests/test_workspace_adapter.py` testing:
- `test_workspace_adapter_builds_full_context_tree`: verifies `WorkspaceTaskAdapter` builds `context/task.md`, `context/rollouts/base1.md`, `context/deliverables/base1/`, and `context/harness/` from a mock Antigravity workspace and session transcript.
- `test_two_tier_library_records_and_merges_experiences`: verifies `record_workspace_experience` writes `INDEX.md`, `harnesses/<case_id>/EXPERIENCE.md`, and `harnesses/<case_id>/harness/`, and `stage_merged_library` combines project and global library entries into `context/library/`.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests/test_workspace_adapter.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'harness2.core.workspace_adapter'`.

- [ ] **Step 3: Implement `harness2/core/workspace_adapter.py`**

Implement `WorkspaceTaskAdapter`, `stage_merged_library`, and `record_workspace_experience` using `harness2.core.spec`, `harness2.core.context`, `harness2.core.library`, and `harness2.core.prompts`.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests/test_workspace_adapter.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add harness2/core/workspace_adapter.py tests/test_workspace_adapter.py
git commit -m "- feat: add WorkspaceTaskAdapter and two-tier Experience Library for Antigravity"
```

---

### Task 5: Unified `harness2-tune` CLI & Quota Gate (`harness2/cli/tune.py`)

**Files:**
- Create: `harness2/cli/tune.py`
- Modify: `pyproject.toml`
- Create: `tests/test_cli_tune.py`

**Interfaces:**
- Consumes: `WorkspaceTaskAdapter`, `stage_merged_library`, `record_workspace_experience`, `HT.validate`, `HT.diff_summary`, `prompts`, `recursion`, `selection`, `inspect_workspace`
- Produces:
  - `main(argv: list[str] | None = None) -> int` in `harness2/cli/tune.py`
  - Entrypoint `harness2-tune = "harness2.cli.tune:main"` in `pyproject.toml`
  - Subcommands:
    - `prepare`: builds `context/` + `MISSION_INV.md`, `MISSION_DOM.md`, `MISSION_AGGREGATE.md`, `MISSION_EXPERIENCE.md`, and outputs JSON summary of diagnostics, 8-component inventory, library entries, and paths.
    - `validate`: validates `context/harness/` via `HT.validate(ANTIGRAVITY_SURFACE, ...)`, computes `HT.diff_summary`, runs optional `--test-cmd`, and returns JSON.
    - `probe`: checks `--approve-quota` (blocking and returning `quota_gate_blocked: True` + `estimated_sessions` if omitted), runs isolated `AntigravitySubstrate.execute()` probe + `--test-cmd`, and returns trajectory comparison JSON.
    - `apply`: validates and copies modified/added files from `context/harness/` into `--scope project` (workspace) or `--scope global` (`~/.gemini/config/`), deletes removed surface files if requested, and calls `record_workspace_experience()` to update the Experience Library.
    - `run`: checks `--approve-quota` (calculating `4*k` solver + `3*k` improver sessions), then runs `recursion.run_parallel` / `recursion.run_sequential` + `selection` on the workspace task.

- [ ] **Step 1: Write failing tests in `tests/test_cli_tune.py`**

Create `tests/test_cli_tune.py` testing:
- `test_prepare_creates_context_and_mission_files`: verifies `prepare --workspace ... --out-dir ... --json` creates `context/task.md`, `context/harness/`, `MISSION_INV.md`, `MISSION_DOM.md`, `MISSION_AGGREGATE.md`, `MISSION_EXPERIENCE.md`.
- `test_validate_checks_edited_harness_and_runs_test_cmd`: verifies `validate --context-dir ... --json` catches invalid edits (e.g. broken Python script or >24KB `AGENTS.md`) and passes valid edits with `diff_summary`.
- `test_probe_and_run_block_without_approve_quota`: verifies `probe` and `run` without `--approve-quota` return `"ok": false, "quota_gate_blocked": true` and `estimated_sessions` without calling `agy`.
- `test_probe_with_approve_quota_executes_isolated_rollout`: verifies `probe --approve-quota` runs the mocked `agy` rollout and returns trajectory comparison.
- `test_apply_writes_components_and_records_experience_library`: verifies `apply --context-dir ... --scope project --cue ... --lesson ... --evidence ...` writes updated components to the workspace and creates `EXPERIENCE.md` + `INDEX.md` in `.agents/library/<domain>/`.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests/test_cli_tune.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'harness2.cli.tune'`.

- [ ] **Step 3: Implement `harness2/cli/tune.py` and register `harness2-tune` in `pyproject.toml`**

Implement `prepare`, `validate`, `probe`, `apply`, and `run` subcommands in `harness2/cli/tune.py` and add `harness2-tune = "harness2.cli.tune:main"` to `[project.scripts]` in `pyproject.toml`.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests/test_cli_tune.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add harness2/cli/tune.py pyproject.toml tests/test_cli_tune.py
git commit -m "- feat: add unified harness2-tune CLI with quota gate and library recording"
```

---

### Task 6: Upgrade `harness-optimizer` Antigravity Plugin, Docs & Global Sync

**Files:**
- Modify: `plugins/harness-optimizer/plugin.json`
- Create: `plugins/harness-optimizer/rules/AGENTS.md`
- Modify: `plugins/harness-optimizer/rules/tune-triggers.md`
- Modify: `plugins/harness-optimizer/skills/harness-tune/SKILL.md`
- Modify: `docs/superpowers/plans/2026-10-24-antigravity-substrate.md`
- Modify: `tests/test_plugin_structure.py`

**Interfaces:**
- Consumes: `harness2-tune` (`prepare`, `validate`, `probe`, `apply`, `run`) and `harness2-inspect`
- Produces:
  - Updated `plugins/harness-optimizer/` bundle with `plugin.json` (`v0.2.0`), `rules/AGENTS.md`, `rules/tune-triggers.md`, and `skills/harness-tune/SKILL.md` covering all 8 Antigravity levers (`c1`..`c8`), `INV`+`DOM` decomposition, `HT.validate` gate, dual-mode quota control (general request = ask before `probe`; specific request = run requested tier directly), and `Library` experience recording.
  - Synchronized copy in `~/.gemini/config/plugins/harness-optimizer/`.

- [ ] **Step 1: Write failing tests in `tests/test_plugin_structure.py` for v0.2.0 plugin and `harness2-tune` workflow**

Update `tests/test_plugin_structure.py` to verify:
- `rules/AGENTS.md` exists alongside `rules/tune-triggers.md`.
- `skills/harness-tune/SKILL.md` documents `harness2-tune prepare`, `harness2-tune validate`, `harness2-tune probe --approve-quota`, `harness2-tune apply`, `MISSION_INV.md`, `MISSION_DOM.md`, `EXPERIENCE.md`, and all 6 Antigravity ecosystem surfaces (Rules, Skills, Agents, Hooks, Plugins, MCP).
- The plugin directory passes `HT.validate(ANTIGRAVITY_SURFACE, ...)`.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests/test_plugin_structure.py -v`
Expected: FAIL on missing `rules/AGENTS.md` and `harness2-tune` subcommand documentation.

- [ ] **Step 3: Update `plugins/harness-optimizer/` files, sync to `~/.gemini/config/plugins/harness-optimizer/`, and mark checkboxes in `2026-10-24-antigravity-substrate.md`**

Update `plugin.json`, `rules/AGENTS.md`, `rules/tune-triggers.md`, `skills/harness-tune/SKILL.md`, sync to `~/.gemini/config/plugins/harness-optimizer/`, and reinstall editable package (`pip install -e . --no-build-isolation` or entrypoint refresh) if needed.

- [ ] **Step 4: Run full test suite to verify everything passes**

Run: `python -m unittest discover tests -v`
Expected: PASS (all existing and new unit tests pass).

- [ ] **Step 5: Commit**

```bash
git add plugins/ docs/superpowers/plans/2026-10-24-antigravity-substrate.md tests/test_plugin_structure.py
git commit -m "- feat: upgrade harness-optimizer plugin to full Harness2 core workflow"
```
