---
name: harness-tune
description: Inspect agent trajectories, stage two-tier Experience Libraries, perform orthogonal INV/DOM Harness² decomposition across all 8 Antigravity components (c1..c8), validate surface schemas, run quota-gated agy.exe probes, and record transferable lessons.
---

# Harness Tune Skill (Harness² v0.2.0)

This skill guides the agent through the complete 5-phase **Harness²** optimization workflow for Google Antigravity: building the Evidence Tree (`context/`), staging the two-tier Experience Library (`INDEX.md` & `EXPERIENCE.md`), authoring orthogonal **INV** (Invariant) and **DOM** (Domain) improvements across all 8 Antigravity components (`c1`..`c8`), validating surface constraints via `HT.validate`, running optional quota-gated `agy.exe` probes, and applying edits to Project (`[P]`) or Global (`[G]`) scope.

## When to Use

Activate this skill when:
- Recurring test failures, linter errors, or tool invocation mistakes are observed.
- Multi-session history reveals recurring defect trends (`is_cross_session_trend`).
- An agent neglected an available skill, subagent, script, or MCP tool suitable for the task (`missed_lever`).
- An active skill failed to prevent mistakes or lacked clear procedural guardrails (`skill_deficiency` / `skill_clarification`).
- The user provides explicit feedback or corrections regarding agent behavior or asks to tune/optimize the harness.

---

## Mode Resolution: General vs. Specific User Requests

Before executing background processes, classify the user's request into **Mode A** or **Mode B**:

### Mode A: General Instruction (Default Zero-Extra-Quota Flow)
- **Examples**: *"Оптимизируй харнесс"*, *"/harness-tune"*, *"Analyze why the agent kept failing and tune instructions"*.
- **Routing**:
  1. Execute **Step 1 (`prepare`)**, **Step 2 (`INV` & `DOM` authoring on `context/harness/`)**, and **Step 3 (`validate`)** in-chat (zero extra `agy.exe` subprocesses).
  2. Present the validated, component-categorized Markdown diff (`[c1_prompt]`..`[c8_plugins_hooks]`).
  3. Ask the user whether to:
     - **(a) Apply immediately** to `[P]` Project (`.agents/`) or `[G]` Global (`~/.gemini/config/`) via `harness2-tune apply`, OR
     - **(b) Run an isolated `agy.exe` background probe first** (`harness2-tune probe --approve-quota`), stating the exact quota budget (`1 session`, `--effort medium`, `--timeout 300`).

### Mode B: Specific Instruction (Direct Execution Flow)
- **Examples**: *"Прогони с фоновым тестом"*, *"Run harness-tune with a background probe"*, *"Run full parallel recursion k=1"*, *"Только быстрый фикс в проект без пробы"*.
- **Routing**:
  - Execute the user's explicitly requested depth (`harness2-tune probe --approve-quota`, `harness2-tune run --approve-quota`, or direct `harness2-tune apply --scope project`) without redundant confirmation prompts.

---

## 5-Phase Operational Workflow

### Step 1: Prepare Evidence Tree & Experience Library (`harness2-tune prepare`)

Build the workspace Evidence Tree, run multi-session trajectory inspection, stage matching Experience Library entries, and generate the `INV` and `DOM` missions:

```bash
harness2-tune prepare --workspace . --history 5 --json
```

*(Or in development: `python -m harness2.cli.tune prepare --workspace . --history 5 --json`. For lightweight read-only diagnostics without staging a context directory, you may also run `harness2-inspect --json --history 5`.)*

#### Artifacts Produced in `<out_dir>` (default `.superpowers/harness2-tune/active`):
- **`context/task.md`**: Extracted task specification and user corrections.
- **`context/rollouts/base1.md` (`..baseN.md`)**: Normalized session trajectories (`[USER]`, `[THINK]`, `[ACTION]`, `[OBSERVATION]`, `[ERROR]`).
- **`context/deliverables/base1/`**: Workspace git status/diff summary and diagnostic outputs.
- **`context/harness/`**: Editable snapshot of the current 8-component Antigravity surface.
- **`context/library/INDEX.md`**: Staged Experience Library catalog merging Project (`.agents/library/<domain>/`) and Global (`~/.gemini/config/harness-library/<domain>/`) prior cases (`helped`, `hurt`, `no observed effect`, `confounded`).
- **`MISSION_INV.md` & `MISSION_DOM.md`**: Orthogonal Harness² authoring missions generated from `harness2/core/prompts.py`.

#### Evaluating the 8-Component Inventory (`c1`..`c8`)
Inspect `inspection.inventory`, `inspection.defects`, and `inspection.suggested_levers`:
- **`c1_prompt`**: Always-on workspace/global instructions (`AGENTS.md`, `GEMINI.md`, `.agents/AGENTS.md`, `.agents/GEMINI.md`). Cap: `<= 24,000` bytes per file.
- **`c2_guardrails`**: Modular rules in `.agents/rules/<name>.md` (`trigger: model_decision`). Cap: `<= 24,000` bytes.
- **`c3_memory`**: Persistent memory files (`LongTermMEMORY.md`, `.agents/LongTermMEMORY.md`).
- **`c4_tools`**: MCP server configurations (`mcp_config.json`, `.agents/mcp_config.json`) supporting Stdio (`command`, `args`, `env`) and Streamable HTTP (`url` / `serverUrl`).
- **`c5_subagents`**: Specialized subagents in `.agents/agents/<name>.md` (requires `description:` in YAML frontmatter).
- **`c6_skills`**: Progressive-disclosure workflows in `.agents/skills/<name>/SKILL.md` with supporting `scripts/`, `references/`, `resources/`, `examples/`, and `.agents/skills.json`.
- **`c7_scripts`**: Deterministic Python utilities in `scripts/<name>.py` and `.agents/skills/<name>/scripts/<name>.py`.
- **`c8_plugins_hooks`**: Lifecycle hooks in `.agents/hooks.json` or `hooks.json` (`PreToolUse`, `PostToolUse`, `PreInvocation`, `PostInvocation`, `SessionStart`, `Stop`) and plugin bundles in `plugins/<name>/` (where plugin hooks reside at `plugins/<name>/hooks.json`).

---

### Step 2: Orthogonal `INV` & `DOM` Authoring (`context/harness/`)

Read `MISSION_INV.md`, `MISSION_DOM.md`, and `context/library/INDEX.md`. Edit files inside `<out_dir>/context/harness/` (either directly or by delegating `MISSION_INV.md` and `MISSION_DOM.md` to parallel subagents and merging via `MISSION_AGGREGATE.md`):

1. **Invariant Axis (`MISSION_INV.md` — Procedure, Tooling, Subagents, Scripts & Hooks)**:
   - Offload fragile manual calculations or checks into deterministic Python scripts (`scripts/<name>.py`).
   - Isolate high-input search/audit work into subagents (`.agents/agents/<name>.md`).
   - Enforce mechanical invariants via `.agents/hooks.json` (`PreToolUse` to block/rewrite bad tool calls, `PostToolUse` to run linters/checks after edits, `PreInvocation` / `PostInvocation` for turn framing, `Stop` to prevent premature completion when verification is incomplete).
   - Configure or refine `.agents/mcp_config.json` for external tool servers.

2. **Domain Axis (`MISSION_DOM.md` — Practitioner Knowledge, Skills & Guardrails)**:
   - **Skill Deficiency (`skill_deficiency` / `skill_clarification`)**: Update `.agents/skills/<name>/SKILL.md` (or create a workspace override in `.agents/skills/<name>/SKILL.md` if the skill is global/builtin) with missing domain steps, `references/`, `resources/`, or `examples/`.
   - **Missed Lever (`missed_lever`)**: Add an explicit trigger line in `AGENTS.md` or `.agents/rules/<topic>.md`:
     ```markdown
     - When <condition>, read .agents/skills/<name>/SKILL.md and follow it.
     ```
   - **Cross-Session Trends (`is_cross_session_trend`)**: Codify durable domain guardrails in `.agents/rules/<name>.md` (`c2_guardrails`) with `trigger: model_decision`.

3. **Enforce the Harness² Cost Hierarchy**:
   - Prefer **Skill** (`.agents/skills/`) $\rightarrow$ **Script** (`scripts/`) $\rightarrow$ **Subagent** (`.agents/agents/`) $\rightarrow$ **Hook / MCP** (`.agents/hooks.json`, `.agents/mcp_config.json`) $\rightarrow$ **Modular Rule** (`.agents/rules/`) $\rightarrow$ **Always-On `AGENTS.md`** last.

---

### Step 3: Validate Proposed Harness (`harness2-tune validate`)

Validate all edits in `<out_dir>/context/harness/` against `ANTIGRAVITY_SURFACE` before proposing or applying them:

```bash
harness2-tune validate --context-dir <out_dir> --autotrigger --json
```

- Verifies 0 surface violations: `<= 24,000` bytes per rule/prompt file, valid YAML frontmatter on skills and `.agents/agents/*.md`, skill trigger presence (auto-injecting missing triggers with `--autotrigger`), Python syntax compilation for `scripts/*.py`, valid `hooks.json` and `mcp_config.json` schemas, and native plugin layout.
- Present the resulting diff to the user as a component-categorized Markdown diff (`[c1_prompt]`, `[c2_guardrails]`, `[c6_skills]`, `[c7_scripts]`, `[c8_plugins_hooks]`).

---

### Step 4: Quota-Gated Probe or Recursion (`probe` / `run`) & Scope Selection

- **Optional Single Rollout Probe (`1 session`)**:
  When requested by the user (Mode B) or approved after the Mode A prompt, run an isolated worktree probe via `agy.exe`:
  ```bash
  harness2-tune probe --context-dir <out_dir> --approve-quota --effort medium --timeout 300 --json
  ```
- **Optional Full Autonomous Recursion (`7*k sessions`)**:
  When the user explicitly requests a full autonomous multi-candidate recursion sweep (`4*k` solver + `3*k` improver sessions):
  ```bash
  harness2-tune run --workspace . --mode parallel --k 1 --approve-quota --effort medium --timeout 300 --json
  ```
- **Placement Resolution (`[P]` vs `[G]`)**:
  - **`[P]` Project Scope**: Writes to workspace (`.agents/rules/`, `.agents/skills/`, `.agents/agents/`, `.agents/hooks.json`, `AGENTS.md`) and Project Experience Library (`.agents/library/<domain>/`).
  - **`[G]` Global Scope**: Writes to `~/.gemini/config/` (`rules/`, `skills/`, `agents/`, `AGENTS.md`) and Global Experience Library (`~/.gemini/config/harness-library/<domain>/`).

---

### Step 5: Apply & Record to Experience Library (`harness2-tune apply`)

Once validated and approved for target scope (`project` or `global`), apply the harness changes and record the structured experience entry:

```bash
harness2-tune apply --context-dir <out_dir> --scope project --domain <domain> --cue "<situation pattern>" --lesson "<transferable operation>" --evidence "<trajectory contrast>" --verdict helped --json
```

- Materializes added/modified/removed files into the target scope (`[P]` or `[G]`).
- Writes `harnesses/<case_id>/EXPERIENCE.md` (`<edits>` table + `<experience>` block) and rebuilds `INDEX.md` in the corresponding Experience Library so future `harness2-tune prepare` runs automatically inherit the lesson.
