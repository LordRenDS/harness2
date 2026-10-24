# Antigravity Substrate & Harness Optimizer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Adapt Harness² to Google Antigravity by implementing `AntigravitySubstrate`, a deterministic inspection/diagnostic CLI (`harness2-inspect`), and an Antigravity plugin bridge (`plugins/harness-optimizer/`) for interactive in-chat harness tuning.

**Architecture:** A modular architecture where the `harness2` Python package provides cross-platform surface validation, trajectory parsing from Antigravity `transcript.jsonl`, and deterministic diagnostics (`harness2-inspect --json`). The developer interface is packaged as a standard Antigravity plugin (`plugins/harness-optimizer/`) housing the `harness-tune` skill and triggers, allowing the active Antigravity in-chat agent to drive the reasoning and patch placement interactively with 0 extra model tokens.

**Tech Stack:** Python 3.12+, `unittest` / `pytest`, Antigravity Customization System (Plugins, Skills, Rules).

**Spec:** [docs/superpowers/specs/2026-10-24-antigravity-substrate-design.md](file:///d:/Workspace/Programing/ai_tools/harness2/docs/superpowers/specs/2026-10-24-antigravity-substrate-design.md)

## Global Constraints

- Python 3.12+ cross-platform compatibility (Windows and POSIX). No unhandled POSIX-only imports (such as bare `import fcntl`).
- Antigravity rule and skill caps: `AGENTS.md` <= 24,000 bytes; strict YAML frontmatter on skills (`name`, `description`).
- Non-blocking machine protocol: CLI tools must support `--json` and not block on interactive `stdin`.
- Commits must use English Conventional Commits with a leading dash `-`.

## Review Focus

1. **Windows Path Separators**: JSON transcripts contain Windows-style backslashes (`C:\\Users\\...`). The trajectory parser and surface validator must normalize paths using forward slashes and reject traversal escapes (`..`).
2. **Missing `fcntl` on Windows**: Ensure `harness2/core/schedule.py` uses portable file locking (fallback to `msvcrt` on Windows or lockfile context manager) so existing test suites and executors function on Windows.
3. **Truncated Transcripts**: In Antigravity's `transcript.jsonl`, large outputs trigger `truncated_fields: ["content"]`. The parser must inspect `transcript_full.jsonl` when available or gracefully handle truncated payloads.
4. **Hook Schema Validation**: Antigravity lifecycle hooks (`hooks.json`) use an event format distinct from Codex. Surface validation must accept valid Antigravity hook schemas.
5. **Zero-Token Fallback**: When no test command is supplied, `harness2-inspect` must output structured diagnostic hints and candidate components based purely on transcript inspection.

---

### Task 1: Cross-Platform File Locking in Core Scheduler

**Files:**
- Modify: `harness2/core/schedule.py`
- Test: `tests/test_workflow.py`

**Interfaces:**
- Consumes: Standard Python `msvcrt` on Windows, `fcntl` on POSIX.
- Produces: `file_lock(filepath)` context manager that safely locks files across platforms.

- [ ] **Step 1: Write unit test for portable file locking**

Create test case in `tests/test_lock.py` verifying that concurrent lock acquisition respects mutual exclusion without `ModuleNotFoundError: No module named 'fcntl'`.

- [ ] **Step 2: Run test to verify it fails on Windows**

Run: `python -m unittest tests/test_lock.py`
Expected: FAIL with `ModuleNotFoundError: No module named 'fcntl'` or missing helper.

- [ ] **Step 3: Implement cross-platform file locking in `harness2/core/schedule.py`**

Replace direct `import fcntl` with a cross-platform lock helper:
```python
import sys
if sys.platform == "win32":
    import msvcrt
    # implement Windows file locking using msvcrt.locking
else:
    import fcntl
    # use fcntl.flock
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests/test_lock.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add harness2/core/schedule.py tests/test_lock.py
git commit -m "- fix: add cross-platform file locking support for Windows"
```

---

### Task 2: Antigravity Surface Specification & Schema Validators

**Files:**
- Create: `harness2/substrate/antigravity.py`
- Modify: `harness2/core/tree.py`
- Test: `tests/test_antigravity_surface.py`

**Interfaces:**
- Consumes: `harness2.core.tree.SurfaceSpec`
- Produces: `ANTIGRAVITY_SURFACE: SurfaceSpec`, validator functions for Antigravity rules and `hooks.json`.

- [ ] **Step 1: Write failing test for `ANTIGRAVITY_SURFACE`**

Test verifying that `ANTIGRAVITY_SURFACE` allows `AGENTS.md`, `.agents/rules/*.md`, `.agents/skills/*/SKILL.md`, `scripts/*.py`, and `hooks.json`, while rejecting disallowed files and verifying the 24,000-byte cap.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests/test_antigravity_surface.py`
Expected: FAIL with `ModuleNotFoundError` or `AttributeError: ANTIGRAVITY_SURFACE not found`.

- [ ] **Step 3: Implement `ANTIGRAVITY_SURFACE` in `harness2/substrate/antigravity.py` and hook validators in `harness2/core/tree.py`**

Define `ANTIGRAVITY_SURFACE = SurfaceSpec(...)`:
- `name="antigravity"`
- `always_on=("AGENTS.md",)`
- `always_on_max=24_000`
- `skill_dir=".agents/skills"`
- `hooks_file="hooks.json"`
- `plugin_dir="plugins"`

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests/test_antigravity_surface.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add harness2/substrate/antigravity.py harness2/core/tree.py tests/test_antigravity_surface.py
git commit -m "- feat: implement Antigravity SurfaceSpec and hook validation"
```

---

### Task 3: Antigravity Trajectory & Transcript Parser

**Files:**
- Modify: `harness2/substrate/antigravity.py`
- Test: `tests/test_antigravity_trajectory.py`

**Interfaces:**
- Consumes: `Path` to `transcript.jsonl` / `transcript_full.jsonl`
- Produces: `read_trajectory(stream_path: Path, *, obs_trunc: int, max_chars: int, args_trunc: int) -> str` and `discover_transcripts(brain_dir: Path, workspace_path: Path) -> list[Path]`.

- [ ] **Step 1: Write failing test with mock `transcript.jsonl`**

Write test verifying parsing of user prompts, assistant thoughts, tool calls (`run_command`, `write_file`, `edit_file`), and tool error observations into `[ACTION] ... [OBSERVATION] ... [ERROR]` format, including handling of Windows paths.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests/test_antigravity_trajectory.py`
Expected: FAIL with `read_trajectory` not implemented for Antigravity.

- [ ] **Step 3: Implement `read_trajectory` and `discover_transcripts` in `harness2/substrate/antigravity.py`**

Parse Antigravity JSONL structure:
- Extract `USER_INPUT`, `PLANNER_RESPONSE`, `tool_calls`.
- Reconstruct trajectory lines adhering to Harness² grammar.
- Truncate observations per `obs_trunc` and args per `args_trunc`.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests/test_antigravity_trajectory.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add harness2/substrate/antigravity.py tests/test_antigravity_trajectory.py
git commit -m "- feat: add Antigravity transcript parser and trajectory extractor"
```

---

### Task 4: Substrate Materialization & Substrate Protocol Implementation

**Files:**
- Modify: `harness2/substrate/antigravity.py`
- Modify: `harness2/substrate/__init__.py`
- Test: `tests/test_antigravity_substrate.py`

**Interfaces:**
- Consumes: `harness2.substrate.base.Substrate`, `harness2.substrate.base.Install`
- Produces: `class AntigravitySubstrate(Substrate)` registered in `harness2.substrate`.

- [ ] **Step 1: Write failing test for `AntigravitySubstrate` protocol adherence**

Verify that `AntigravitySubstrate` satisfies `isinstance(sub, Substrate)`, correctly materializes an editable tree into workspace files (`AGENTS.md`, `.agents/skills`, `.agents/rules`), and provides working `preflight()`.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests/test_antigravity_substrate.py`
Expected: FAIL with `AntigravitySubstrate` missing required methods.

- [ ] **Step 3: Implement `AntigravitySubstrate` methods**

Implement `surface()`, `materialise()`, `execute()` (worktree isolation runner for Tier 3), `read_trajectory()`, and `preflight()`. Export `AntigravitySubstrate` in `harness2/substrate/__init__.py`.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests/test_antigravity_substrate.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add harness2/substrate/antigravity.py harness2/substrate/__init__.py tests/test_antigravity_substrate.py
git commit -m "- feat: implement full AntigravitySubstrate protocol"
```

---

### Task 5: Deterministic Inspection & Diagnostic CLI (`harness2-inspect`)

**Files:**
- Create: `harness2/cli/inspect.py`
- Modify: `pyproject.toml`
- Test: `tests/test_cli_inspect.py`

**Interfaces:**
- Consumes: `--workspace`, `--session-id`, `--transcript`, `--tier`, `--test-cmd`, `--json`
- Produces: Exit code 0 on success, JSON stdout payload with diagnostic events, tool error counts, and candidate harness levers.

- [ ] **Step 1: Write failing test for `harness2-inspect` CLI**

Test verifying that `harness2-inspect --workspace <path> --json` parses mock session data, executes test commands if provided, and emits valid structured JSON diagnostics.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests/test_cli_inspect.py`
Expected: FAIL with `ModuleNotFoundError: harness2.cli.inspect`.

- [ ] **Step 3: Implement `harness2/cli/inspect.py` and register entrypoint in `pyproject.toml`**

Add argument parser:
- Discover or load transcript from `--transcript` or `discover_transcripts()`.
- Extract trajectory via `read_trajectory`.
- If `--test-cmd` provided (Tier 2), execute via `subprocess.run` and capture stdout/stderr/exitcode.
- Output JSON schema containing: `{"ok": bool, "session_id": str, "defects": [...], "suggested_levers": [...]}`.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests/test_cli_inspect.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add harness2/cli/inspect.py pyproject.toml tests/test_cli_inspect.py
git commit -m "- feat: add harness2-inspect CLI tool with JSON output"
```

---

### Task 6: Antigravity Plugin & Skill Bridge Packaging

**Files:**
- Create: `plugins/harness-optimizer/plugin.json`
- Create: `plugins/harness-optimizer/skills/harness-tune/SKILL.md`
- Create: `plugins/harness-optimizer/rules/tune-triggers.md`
- Test: `tests/test_plugin_structure.py`

**Interfaces:**
- Consumes: `harness2-inspect --json` CLI output.
- Produces: Antigravity Plugin directory compliant with Antigravity Customization System.

- [ ] **Step 1: Write failing test for plugin structure validation**

Test verifying that `plugin.json` has valid JSON schema, `SKILL.md` contains proper frontmatter (`name: harness-tune`, `description`), and `tune-triggers.md` has valid YAML frontmatter (`trigger: model_decision`).

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests/test_plugin_structure.py`
Expected: FAIL with missing plugin files.

- [ ] **Step 3: Create plugin files**

Create:
1. `plugins/harness-optimizer/plugin.json`:
   ```json
   {
     "name": "harness-optimizer",
     "version": "0.1.0",
     "description": "Adaptive harness calibration and rule optimizer using Harness²"
   }
   ```
2. `plugins/harness-optimizer/skills/harness-tune/SKILL.md`:
   Clear procedural instructions for the agent on executing `harness2-inspect --json`, presenting diffs, and applying changes to project (`.agents/`) or global (`~/.gemini/config/`) locations.
3. `plugins/harness-optimizer/rules/tune-triggers.md`:
   Rule guiding proactive recommendations when user repeats corrections in testing.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests/test_plugin_structure.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add plugins/ tests/test_plugin_structure.py
git commit -m "- feat: package harness-optimizer Antigravity plugin and skill bridge"
```
