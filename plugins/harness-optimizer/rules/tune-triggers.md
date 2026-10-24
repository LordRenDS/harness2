---
trigger: model_decision
description: Proactively recommend harness-tune when recurring tool errors, test failures, or repetitive agent loops are detected.
---

# Harness Optimization Triggers

Apply this rule to identify diagnostic signals during interactive sessions and proactively recommend tuning harness rules and instructions.

## Trigger Conditions

Consider triggering a recommendation for `harness-tune` when any of the following symptoms arise:

1. **Repeated Tool Execution Failures**:
   - Consecutive command or tool call errors (e.g. command not found, syntax errors, permission issues, invalid paths).
   - Ineffective attempts to rerun failing commands without adjusting strategy or parameters.

2. **Sequential Test Regressions**:
   - Unit or integration tests failing consecutively after repeated code edits.
   - Failure to follow project verification procedures prior to claiming completion.

3. **User Corrections**:
   - The user intervenes to correct misunderstandings of repository structure, architecture, coding style, or test suites.
   - The user reminds the agent of previously established constraints or workflows.

4. **Repetitive Loops**:
   - Re-inspecting the same files or executing redundant exploratory commands across multiple turns without progress.
   - Cyclic reasoning loops where the same rejected hypothesis is retried.

---

## Recommended Action

When one or more trigger conditions are met:

1. **Pause and Acknowledge**:
   - State the observed friction pattern concisely to the user.
   - Avoid silently repeating the same flawed action.

2. **Propose Harness Optimization**:
   - Recommend invoking the `harness-tune` skill or executing `harness2-inspect --json` to diagnose telemetry and surface health.
   - Example prompt to user:
     > "We have encountered recurring test/tool failures in this workflow. Would you like me to run `harness-tune` (`harness2-inspect --json`) to analyze recent execution patterns and propose a rule tuning diff?"

3. **Formulate Solution Diff**:
   - Use the `harness-tune` procedure to formulate structured rule diffs and resolve placement (`[P]` Project vs `[G]` Global).
