---
name: harness-tune
description: Inspect agent trajectories, stage two-tier Experience Libraries, perform orthogonal INV/DOM Harness² decomposition across all 8 Antigravity components (c1..c8), compose and blindly select candidates, validate surface schemas, run quota-gated agy.exe probes, and record transferable lessons.
---

# Harness Tune Skill (Harness² v0.3.0)

This skill guides the agent through the complete **Harness²** optimization workflow for Google Antigravity across all 8 customization surfaces (`c1`..`c8`), including orthogonal **INV**/**DOM** authoring, composition (`MISSION_AGGREGATE.md`), blind candidate selection (`select`), reflection (`MISSION_EXPERIENCE.md`), negative/positive experience recording (`record`), quota-gated `agy.exe` probing (`probe` / `run`), and scoped materialization (`apply`).

## Portable Execution (`uv` / Cross-Workspace)

When `harness2-tune` / `harness2-inspect` are not on `PATH` (for example, installed via `uv pip install -e .` inside the repo `.venv`), invoke them through the bundled stdlib launcher relative to this `SKILL.md`:

```powershell
python <plugin_dir>/skills/harness-tune/scripts/run_harness2.py tune <subcommand> [args...]
python <plugin_dir>/skills/harness-tune/scripts/run_harness2.py inspect --workspace . --history 5 --json
```

*(If `harness2-tune` is installed globally via `uv tool install --editable .` or the `.venv` is active, you can call `harness2-tune` and `harness2-inspect` directly.)*

## When to Use

Activate this skill when:
- Recurring test failures, linter errors, or tool invocation mistakes are observed.
- Multi-session history reveals recurring defect trends (`is_cross_session_trend`).
- An agent neglected an available skill, subagent, script, or MCP tool (`missed_lever`).
- An active skill failed to prevent mistakes (`skill_deficiency` / `skill_clarification`).
- The user provides explicit corrections or asks to tune/optimize the harness.

---

## Mode Resolution: General vs. Specific User Requests

- **Mode A: General Instruction (Default Zero-Extra-Quota Flow)** — e.g., *"Оптимизируй харнесс"*, *"/harness-tune"*:
  1. Execute **Step 1 (`prepare`)**, **Step 2 (`INV` & `DOM` authoring + optional `MISSION_AGGREGATE.md` composition)**, and **Step 3 (`validate`)** in-chat (zero extra `agy.exe` subprocesses).
  2. Present the validated, component-categorized Markdown diff (`[c1_prompt]`..`[c8_plugins_hooks]`).
  3. Ask whether to **(a) Apply immediately** (`[P]` Project or `[G]` Global via `apply`), **(b) Preview** (`apply --dry-run`), or **(c) Run an isolated `agy.exe` background probe** (`probe --approve-quota`, stating `1 session`, `--effort medium`, `--timeout 300`).
- **Mode B: Specific Instruction (Direct Execution Flow)** — e.g., *"Прогони с фоновым тестом"*, *"Run parallel recursion k=1"*, *"Run sequential recursion k=2"*:
  - Execute the explicitly requested depth (`probe --approve-quota`, `select --approve-quota`, `run --approve-quota`, or `apply --scope project`) without redundant confirmation prompts.

---

## Bundled Native Subagents

Delegate cleanly when isolating contexts (zero extra `agy.exe` quota when invoked via `invoke_subagent`):
- `harness-inv-proposer` — owns `MISSION_INV.md` (procedure, scripts, subagents, MCP, hooks).
- `harness-dom-proposer` — owns `MISSION_DOM.md` (domain knowledge, skills, trigger lines, conditional rules).
- `harness-composer` — owns `MISSION_AGGREGATE.md` (merging candidates) and `MISSION_SELECT.md` (blind selection).
- `harness-reflector` — owns `MISSION_EXPERIENCE.md` (verdicts and transferable `cue`/`lesson`/`evidence`).

---

## 5-Phase Operational Workflow

### Step 1: Prepare Evidence Tree & Experience Library (`harness2-tune prepare`)

```bash
harness2-tune prepare --workspace . --history 5 --json
```

*(Lightweight read-only diagnostics: `harness2-inspect --json --history 5`.)*

Artifacts written to `<out_dir>` (default `.superpowers/harness2-tune/active`):
- **`context/task.md`**: Extracted task specification and user corrections.
- **`context/rollouts/base1.md` (`..baseN.md`)**: Normalized session trajectories.
- **`context/deliverables/base1.md`**: Transcript-derived deliverable summary (touched files and final planner summary) plus workspace `git status --short` and `git diff --stat` when inside a git repository.
- **`context/harness/`**: Editable snapshot of the current 8-component Antigravity surface.
- **`context/library/INDEX.md`**: Merged Project (`.agents/library/<domain>/`) and Global (`~/.gemini/config/harness-library/<domain>/`) prior cases.
- **`MISSION_INV.md`**, **`MISSION_DOM.md`**, **`MISSION_AGGREGATE.md`**, **`MISSION_EXPERIENCE.md`**: Official Harness² authoring, composition, and reflection briefs.

#### 8-Component Inventory (`c1`..`c8`)
- **`c1_prompt`**: `AGENTS.md`, `GEMINI.md`, `.agents/AGENTS.md`, `.agents/GEMINI.md` (`<= 24,000` bytes each).
- **`c2_guardrails`**: `.agents/rules/<name>.md` (`trigger: model_decision`, `<= 24,000` bytes).
- **`c3_memory`**: `LongTermMEMORY.md`, `.agents/LongTermMEMORY.md`.
- **`c4_tools`**: `mcp_config.json`, `.agents/mcp_config.json` (Stdio / Streamable HTTP).
- **`c5_subagents`**: `.agents/agents/<name>.md` (`description:` required in YAML frontmatter).
- **`c6_skills`**: `.agents/skills/<name>/SKILL.md` (+ `scripts/`, `references/`, `resources/`, `examples/`, `.agents/skills.json`).
- **`c7_scripts`**: `scripts/<name>.py` and `.agents/skills/<name>/scripts/<name>.py`.
- **`c8_plugins_hooks`**: `.agents/hooks.json` / `hooks.json` and `plugins/<name>/` (native plugin hooks at `plugins/<name>/hooks.json`).
  - Grouped schema (`{matcher, hooks: [...]}`): `PreToolUse`, `PostToolUse`.
  - Flat handler list (`[{type: "command", command: "..."}]`): `SessionStart`, `PreInvocation`, `PostInvocation`, `Stop`.

---

### Step 2: Orthogonal `INV` & `DOM` Authoring & Composition

1. Read `MISSION_INV.md`, `MISSION_DOM.md`, and `context/library/INDEX.md`.
2. Author edits in `<out_dir>/context/harness/` directly or via parallel subagents (`harness-inv-proposer` and `harness-dom-proposer`), then synthesize with `harness-composer` using `MISSION_AGGREGATE.md`.
3. **Invariant Axis (`INV`)**: deterministic `scripts/*.py`, `.agents/agents/*.md`, `.agents/mcp_config.json`, and `.agents/hooks.json`.
4. **Domain Axis (`DOM`)**: fix `skill_deficiency` / `skill_clarification` in `.agents/skills/<name>/SKILL.md`, add trigger lines for `missed_lever`, and codify `is_cross_session_trend` guardrails in `.agents/rules/<name>.md`.
5. **Cost Hierarchy**: Skill → Script → Subagent → Hook / MCP → Modular Rule (`model_decision`) → Always-On `AGENTS.md`.

---

### Step 3: Validate Proposed Harness (`harness2-tune validate`)

```bash
harness2-tune validate --context-dir <out_dir> --autotrigger --json
```

Verifies 0 surface violations (`<= 24,000` bytes, YAML frontmatter, skill triggers, Python syntax, Antigravity flat-vs-grouped `hooks.json`, `mcp_config.json`, native plugin layout, and zero off-surface files).

---

### Step 4: Quota-Gated Probe, Blind Selection, or Full Recursion

- **Single Isolated Probe (`1 session`)** — creates a unique timestamped run dir and cleans up temporary git worktrees automatically:
  ```bash
  harness2-tune probe --context-dir <out_dir> --approve-quota --effort medium --timeout 300 --json
  ```
- **Blind Candidate Selection (`select`)**:
  - Zero-quota in-chat prep (writes `selection/candidates/<id>.md`, `id_map.json`, and `MISSION_SELECT.md` for `harness-composer`):
    ```bash
    harness2-tune select --context-dir <out_dir> --prepare-only --json
    ```
  - Headless selector (`1 session`, requires `--approve-quota`):
    ```bash
    harness2-tune select --context-dir <out_dir> --approve-quota --effort medium --timeout 300 --json
    ```
- **Full Autonomous Recursion (`7*k sessions`)** — supports `--mode parallel` (explore wider) and `--mode sequential` (refine deeper), automatically running selection, `reflect_adoption`, and Experience Library recording (add `--apply-winner` to apply or `--no-reflect` to skip reflection):
  ```bash
  harness2-tune run --workspace . --mode parallel --k 1 --approve-quota --effort medium --timeout 300 --json
  harness2-tune run --workspace . --mode sequential --k 2 --approve-quota --effort medium --timeout 300 --json
  ```

---

### Step 5: Record, Preview & Apply (`record` / `apply`)

- **Record Experience Without Applying** (essential when a probe shows `hurt`, `no observed effect`, or `confounded`):
  ```bash
  harness2-tune record --context-dir <out_dir> --scope project --domain <domain> --cue "<pattern>" --lesson "<lesson>" --evidence "<contrast>" --verdict hurt --confidence high --json
  ```
- **Preview Before Applying** (warns if `scripts/` is targeted at `--scope global`):
  ```bash
  harness2-tune apply --context-dir <out_dir> --scope project --dry-run --json
  ```
- **Apply & Record** to `[P]` Project (`.agents/`) or `[G]` Global (`~/.gemini/config/`):
  ```bash
  harness2-tune apply --context-dir <out_dir> --scope project --domain <domain> --cue "<pattern>" --lesson "<lesson>" --evidence "<contrast>" --verdict helped --json
  ```
  Writes `harnesses/<case_id>/EXPERIENCE.md` and rebuilds `INDEX.md` in the corresponding Experience Library.
