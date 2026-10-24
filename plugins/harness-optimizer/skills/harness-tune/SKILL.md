---
name: harness-tune
description: Inspect agent trajectories, analyze defect patterns, propose rule diffs, and tune project or global harness configurations.
---

# Harness Tune Skill

This skill guides the agent through inspecting recent execution transcripts, extracting defect patterns, synthesizing rule or prompt adjustments, and presenting structured diffs with explicit placement options.

## When to Use

Activate this skill when:
- Recurring test failures, linter errors, or tool invocation mistakes are observed.
- The user provides explicit feedback or corrections regarding agent behavior.
- The agent gets stuck in retry loops or misinterprets project constraints.
- You need to optimize and tune instructions, rules, or system prompts across project or global scopes.

---

## Operational Workflow

### Step 1: Execute Inspection Engine

Run the harness inspection tool to gather structured telemetry and surface audit metrics:

```bash
harness2-inspect --json
```

Or when running directly within a Python development environment:

```bash
python -m harness2.cli.inspect --json
```

Inspect the returned JSON payload for:
- `defects`: Categorized occurrences of `TOOL_ERROR`, `USER_CORRECTION`, `LOOP_REPETITION`, `OUTPUT_PARSE_FAILURE`, and `TIMEOUT_LATENCY`.
- `surface`: Status of workspace configuration, rule file sizes against the 24 KB limit, and missing rule components.
- `recommendations`: Machine-generated remediation guidance for detected failure modes.

---

### Step 2: Root Cause Analysis

Synthesize the failure patterns from the diagnostic output:
1. **Tooling Failures**: Did tools fail due to missing dependencies, improper flags, wrong paths, or Windows/POSIX command differences?
2. **Context Drift**: Did the agent violate workspace conventions or repeat previously corrected mistakes?
3. **Instruction Gaps**: Are project conventions undocumented, ambiguous, or dispersed across too many disjoint files?

Determine whether the remediation requires:
- A new or updated rule in `.agents/rules/*.md` or `AGENTS.md`.
- A specialized skill under `.agents/skills/<skill-name>/SKILL.md`.
- Tool configuration or environment setup adjustments.

---

### Step 3: Formulate Instruction Diff

Draft concise, unambiguous instructions that directly prevent recurrence of the defect.
Always present proposed changes to the user as a clean Markdown diff:

````markdown
```diff
--- a/.agents/rules/testing.md
+++ b/.agents/rules/testing.md
@@ -10,3 +10,6 @@
 # Test Verification Guidelines
 - Always run tests using the project virtual environment.
+- Before claiming task completion, execute `python -m unittest tests/test_<name>.py`.
+- If a test fails, analyze the full traceback before modifying implementation code.
```
````

**Diff Quality Principles**:
- **Conciseness**: Keep rules compact and actionable to respect the 20,000-token rules budget.
- **Precision**: State exact commands, file locations, and behavioral criteria.
- **Preservation**: Retain existing unrelated instructions and documentation integrity.

---

### Step 4: Placement Resolution (`[P]` vs `[G]`)

Always prompt the user to confirm where the new instruction or rule should reside:

- **`[P]` Project Scope (Recommended for repository-specific conventions)**
  - File path: `.agents/rules/<topic>.md` or `AGENTS.md` in repository root or subsystem.
  - Scope: Checked into VCS and shared across all contributors working on this codebase.
  - Best for: Project build commands, language-specific linting rules, architectural constraints.

- **`[G]` Global Scope (Machine-local user preferences)**
  - File path: `~/.gemini/config/rules/<topic>.md` or `~/.gemini/config/AGENTS.md`.
  - Scope: Machine-wide, applies across all repositories and workspaces.
  - Best for: Personal workflow preferences, default shell behaviors, cross-project coding style.

Never apply changes without explicit user approval or confirmation of the chosen placement (`[P]` or `[G]`).

---

### Step 5: Apply & Verify

1. Write or edit the approved rule or configuration file at the selected scope (`[P]` or `[G]`).
2. Verify that the file remains below the 24 KB limit and has valid YAML frontmatter if placed under `rules/*.md`.
3. Confirm the update with the user and verify that subsequent commands adhere to the updated guidance.
