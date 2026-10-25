---
trigger: model_decision
description: Proactively recommend harness-tune when recurring tool errors, test regressions, repetitive agent loops, missed levers, or cross-session defect trends are detected.
---

# Harness Optimization Triggers

Apply this rule to identify diagnostic signals during interactive sessions and proactively recommend tuning the 8-component Antigravity harness (`c1`..`c8`).

## Trigger Conditions

Consider recommending `harness-tune` when any of the following symptoms arise:

1. **Cross-Session Recurring Defects (`is_cross_session_trend`)**:
   - The same defect pattern, tool error, or test failure recurs across multiple interactive sessions or task runs (`recurrence_count >= 2`).
   - Historical inspection reveals persistent issues that ad-hoc adjustments failed to resolve.

2. **Missed Levers (`missed_lever` — Neglected Available Skills, Subagents, or Tools)**:
   - An available skill, subagent, script, or MCP tool in the harness inventory (`c4_tools`, `c5_subagents`, `c6_skills`, `c7_scripts`) directly matches the task domain, but the agent attempted unguided execution without invoking it.

3. **Sequential Test Regressions**:
   - Unit or integration tests fail consecutively after repeated code edits, or the agent skips required verification protocols.

4. **User Interventions & Repeated Corrections**:
   - The user repeatedly intervenes to correct misunderstandings of repository structure, architectural boundaries, coding conventions, or testing workflows.

5. **Repeated Tool Execution Failures & Retries**:
   - Consecutive command or tool call errors (syntax errors, invalid path separators, malformed parameters) without strategy adjustment.

6. **Repetitive Loops & Context Drift**:
   - Re-inspecting the same files or retrying rejected hypotheses across multiple turns without progress.

---

## Recommended Action

When one or more trigger conditions are met:

1. **Pause and Acknowledge**:
   - State the observed friction pattern concisely to the user and halt repetitive retries.

2. **Propose Harness² Optimization**:
   - Recommend invoking the `harness-tune` skill (`harness2-tune prepare --workspace . --history 5 --json` or `harness2-inspect --json --history 5`) to build the Evidence Tree (`context/`), inspect the 8-component inventory (`c1`..`c8`) and Experience Library (`INDEX.md`), and run orthogonal `INV`/`DOM` decomposition.

3. **Validate & Resolve Scope**:
   - Validate candidate edits via `harness2-tune validate`, respect the quota gate (`--approve-quota`) before any optional `agy.exe` background probe, and resolve placement (`[P]` Project Scope vs `[G]` Global Scope) before running `harness2-tune apply`.
