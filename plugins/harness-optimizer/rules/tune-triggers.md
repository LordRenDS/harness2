---
trigger: model_decision
description: Proactively recommend harness-tune when recurring tool errors, test regressions, repetitive agent loops, missed levers, or cross-session defect trends are detected.
---

# Harness Optimization Triggers

Apply this rule to identify diagnostic signals during interactive sessions and proactively recommend tuning harness rules, skills, and configuration instructions.

## Trigger Conditions

Consider triggering a recommendation for `harness-tune` when any of the following symptoms arise:

1. **Cross-Session Recurring Defects (`is_cross_session_trend`)**:
   - The same defect pattern, tool error, or test failure recurs across multiple interactive sessions or task runs.
   - Historical inspection reveals persistent issues that single-turn ad-hoc adjustments failed to resolve.

2. **Missed Levers (Neglected Available Skills or Tools)**:
   - An available skill or tool in the harness inventory (`c6_skills` or `c4_tools`, such as `systematic-debugging`, `test-driven-development`, or specialized analyzers) directly matches the task domain, but the agent attempted ad-hoc, unguided execution without invoking it.
   - An agent struggles with a workflow for which a documented procedure or deterministic helper already exists in `inventory`.

3. **Sequential Test Regressions**:
   - Unit or integration tests fail consecutively after repeated code edits.
   - The agent claims task completion without running required verification tests, or repeatedly fails to follow project verification protocols.

4. **User Interventions & Repeated Corrections**:
   - The user repeatedly intervenes to correct misunderstandings of repository structure, architectural boundaries, coding conventions, or testing procedures.
   - The user reminds the agent of previously established constraints or workflows.

5. **Repeated Tool Execution Failures & Retries**:
   - Consecutive command or tool call errors (e.g. command not found, syntax errors, permission issues, invalid path separators).
   - Ineffective attempts to rerun failing commands without adjusting strategy or parameters.

6. **Repetitive Loops & Context Drift**:
   - Re-inspecting the same files or executing redundant exploratory commands across multiple turns without progress.
   - Cyclic reasoning loops where the same rejected hypothesis is retried.

---

## Recommended Action

When one or more trigger conditions are met:

1. **Pause and Acknowledge**:
   - State the observed friction pattern concisely to the user.
   - Avoid silently repeating the same flawed action or retry loop.

2. **Propose Harness Optimization**:
   - Recommend invoking the `harness-tune` skill or executing `harness2-inspect --json --history 5` to diagnose telemetry, detect multi-session defect trends, and correlate the 8-component inventory (`c1`..`c8`).
   - Example prompt to user:
     > "We have encountered recurring test/tool friction (or a missed lever) in this workflow. Would you like me to run `harness-tune` (`harness2-inspect --json --history 5`) to analyze execution history, catalog available skills/rules, and propose a targeted remediation diff?"

3. **Formulate Solution Diff**:
   - Use the `harness-tune` runbook to formulate structured, component-categorized diffs (`[c1_prompt]`, `[c2_guardrails]`, `[c6_skills]`, `[c8_plugins_hooks]`), addressing missed levers or skill deficiencies.
   - Resolve placement with the user (`[P]` Project Scope vs `[G]` Global Scope) and obtain explicit confirmation before applying.
