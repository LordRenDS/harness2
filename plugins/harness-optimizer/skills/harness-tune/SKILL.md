---
name: harness-tune
description: Inspect agent trajectories, analyze multi-session defect patterns, correlate 8-component harness inventory, formulate targeted skill and rule remediation diffs, and tune project or global harness configurations.
---

# Harness Tune Skill

This skill guides the agent through inspecting execution transcripts across single or multiple sessions, analyzing defect patterns, evaluating the 8-component harness inventory (`c1`..`c8`), remediating missed levers and skill deficiencies, and presenting structured Markdown diffs with explicit placement options.

## When to Use

Activate this skill when:
- Recurring test failures, linter errors, or tool invocation mistakes are observed.
- Multi-session history reveals recurring defect trends (`is_cross_session_trend`).
- An agent neglected an available skill or tool suitable for the task (`missed_lever`).
- An active skill failed to prevent mistakes or lacked clear instructions (`skill_deficiency`).
- The user provides explicit feedback or corrections regarding agent behavior.
- You need to optimize and tune instructions, rules, or system prompts across project or global scopes.

---

## Operational Workflow

### Step 1: Execute Inspection Engine with History

Run the harness inspection tool to gather structured telemetry, scan recent transcripts, and catalog the harness inventory:

```bash
harness2-inspect --json --history 5
```

Or when running directly within the Python development environment:

```bash
python -m harness2.cli.inspect --json --history 5
```

#### Evaluating the 8-Component Inventory (`c1`..`c8`)

Inspect the returned JSON `inventory` object across all 8 Antigravity harness components:
- **`c1_prompt`**: System and workspace prompt instructions (`AGENTS.md`, `GEMINI.md`, global `~/.gemini/config/AGENTS.md`). Check for size limits (<= 24 KB), clarity, and consistency.
- **`c2_guardrails`**: Modular rules in `.agents/rules/*.md` and plugin rules (`trigger: model_decision`). Check for focused, single-responsibility operational bounds.
- **`c3_memory`**: Long-term persistent memory configurations (`LongTermMEMORY.md`).
- **`c4_tools`**: MCP server definitions and tool schemas (`.gemini/antigravity/mcp/`). Check parameter constraints and error modes.
- **`c5_subagents`**: Subagent persona specifications in `.agents/agents/*.md`.
- **`c6_skills`**: Reusable task workflows across workspace (`.agents/skills/`), plugins (`plugins/*/skills/`), global (`~/.gemini/config/skills/`), and builtin (`.gemini/antigravity/builtin/skills/`).
- **`c7_scripts`**: Deterministic Python and shell helper utilities in `scripts/` or skill `scripts/`.
- **`c8_plugins_hooks`**: Lifecycle event hooks in `hooks.json` (e.g. `PreToolUse`, `PostToolUse`) and installed plugin packages.

Also inspect:
- **`defects`**: Aggregated defect occurrences (`tool_error`, `user_correction`, `loop_repetition`, `test_failure`), each with `recurrence_count`, `sessions`, and `is_cross_session_trend`.
- **`suggested_levers`**: Correlated remediation candidates categorized by component and defect type.

---

### Step 2: Root Cause & Remediation Strategy

Analyze the diagnostic findings and map each failure mode to targeted remedies:

#### 1. Skill Deficiency (`skill_deficiency` / `skill_clarification`)
- **Condition**: An active skill was loaded during a defect or failed to provide sufficient guidance, leading to mistakes.
- **Remediation**:
  - Update the affected `SKILL.md` to add missing procedural steps, validation checklists, or explicit operational guardrails.
  - **Scope Resolution**:
    - If the skill is in the current workspace (`.agents/skills/<name>/SKILL.md`), propose an in-place edit.
    - If the skill is builtin, global, or from an external plugin, formulate a **local project override** by creating `.agents/skills/<name>/SKILL.md` in the workspace rather than mutating global configurations.

#### 2. Missed Lever (`missed_lever`)
- **Condition**: A suitable skill or tool existed in the harness inventory (`c6_skills` or `c4_tools`) that could have solved or prevented the problem, but the agent neglected it and performed ad-hoc or unguided actions.
- **Remediation**:
  - Add an explicit trigger line in `AGENTS.md` or `.agents/rules/<topic>.md`:
    ```markdown
    - When dealing with <topic>, read <skill-path> and follow it.
    ```
    *(Example: `- When dealing with test failures, read .agents/skills/systematic-debugging/SKILL.md and follow it.`)*
  - Alternatively, update the skill's YAML frontmatter `description:` to include missing trigger keywords and task contexts.

#### 3. Cross-Session Trends (`is_cross_session_trend`)
- **Condition**: A defect pattern occurs across multiple distinct sessions (`recurrence_count >= 2`, `is_cross_session_trend: true`).
- **Remediation**:
  - Prioritize cross-session defects over isolated one-off errors.
  - Implement durable system-level solutions:
    - Add a modular guardrail rule in `.agents/rules/<topic>.md` (`c2_guardrails`).
    - Add pre-execution parameter verification via `hooks.json` (`c8_plugins_hooks`).
    - Embed unambiguous constraints into `AGENTS.md` (`c1_prompt`).

#### 4. Tool Execution Errors & Test Regressions
- For repeated tool invocation failures: add parameter formatting instructions in `AGENTS.md` (`c1_prompt`) or a `PreToolUse` hook in `hooks.json` (`c8_plugins_hooks`).
- For test regressions: add mandatory verification steps (`python -m unittest ...`) before task completion in `.agents/rules/testing.md` (`c2_guardrails`).

---

### Step 3: Formulate Categorized Markdown Diff

Draft concise, unambiguous instructions that eliminate recurrence. Categorize every proposed change by its harness component (`c1`..`c8`):

````markdown
### Proposed Remediation Diff: [c6_skills] (Missed Lever Trigger)

```diff
--- a/AGENTS.md
+++ b/AGENTS.md
@@ -40,3 +40,5 @@
 ## Subsystem Guidelines
 - Keep all rule files below the 24 KB limit.
+- When debugging test failures or unexpected behavior, read .agents/skills/systematic-debugging/SKILL.md and follow it.
```

### Proposed Remediation Diff: [c2_guardrails] (Testing Guardrail)

```diff
--- a/.agents/rules/testing.md
+++ b/.agents/rules/testing.md
@@ -12,3 +12,6 @@
 # Verification Protocol
 - Before claiming task completion, always execute the relevant unit tests.
+- If tests fail consecutively, halt code edits and conduct root cause analysis.
```
````

**Diff Quality Principles**:
- **Component Tagging**: Always prefix proposals with component tags (`[c1_prompt]`, `[c2_guardrails]`, `[c6_skills]`, `[c8_plugins_hooks]`).
- **Conciseness**: Keep rules compact and actionable to respect the 24 KB per-file limit and token budgets.
- **Documentation Integrity**: Retain all existing unrelated instructions and formatting.

---

### Step 4: Placement Resolution (`[P]` vs `[G]`) & User Confirmation

Always present placement choices clearly and require explicit user approval before making any modifications:

- **`[P]` Project Scope (Recommended for repository conventions)**:
  - Path: `.agents/rules/<topic>.md`, `AGENTS.md`, or `.agents/skills/<name>/SKILL.md`.
  - Stored in repository version control, shared across team contributors.
  - Best for: Project-specific build commands, test workflows, architectural boundaries.

- **`[G]` Global Scope (Machine-local user conventions)**:
  - Path: `~/.gemini/config/rules/<topic>.md`, `~/.gemini/config/AGENTS.md`, or `~/.gemini/config/skills/<name>/SKILL.md`.
  - Machine-wide, applies across all repositories on this workstation.
  - Best for: Personal editor preferences, OS-specific path handling, global tooling shortcuts.

- **Skill Override vs In-Place**:
  - In-Place: Edit existing workspace skill directly.
  - Local Override: Copy a global or plugin skill into `.agents/skills/<name>/SKILL.md` to customize for this repository without altering external definitions.

**CRITICAL SAFEGUARD**: Never apply diffs or write files without explicit user consent. Present the diff, explain the placement options (`[P]` / `[G]`), and wait for confirmation.

---

### Step 5: Apply & Verify

1. Upon user confirmation, apply the diff to the selected path.
2. Verify that modified markdown files remain strictly below the 24,000-byte limit (`len(content.encode("utf-8")) < 24000`).
3. Ensure modular rules in `.agents/rules/*.md` include valid YAML frontmatter with `trigger: model_decision`.
4. Re-run `harness2-inspect --json` to verify that defect recommendations are resolved and the surface remains healthy.
