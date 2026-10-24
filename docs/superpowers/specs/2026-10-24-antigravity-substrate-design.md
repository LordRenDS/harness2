# Design Doc: Antigravity Substrate & Harness Optimizer for Harness²

**Date:** 2026-10-24  
**Status:** Ready for Approval  
**Authors:** Antigravity Team & Pair Programmer  

---

## 1. Intent and The Why

In complex software engineering tasks, agents often encounter edge cases or systematic shortcomings. When a user observes defects during testing and asks the agent to correct them, standard conversational feedback frequently fails to produce permanent behavioral improvements: the model forgets the instruction in subsequent turns or repeats similar anti-patterns across tasks.

**Harness²** solves this through recursive agent harnessing (Propose–Probe–Compose and Experience Reflection). By optimizing the harness components around the model (prompts, rules, skills, scripts, hooks, plugins) rather than relying on transient conversational memory, behavioral improvements become persistent.

This project adapts Harness² to the **Google Antigravity** environment, enabling developers to iteratively calibrate and optimize their project and global agent harnesses both on-demand and through proactive session reflection, while strictly respecting token quotas.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
- **Antigravity Substrate**: Implement `AntigravitySubstrate` in Harness² satisfying the `Substrate` protocol (`SurfaceSpec`, `materialise`, `execute`, `read_trajectory`, `preflight`).
- **Component Mapping**: Map Antigravity's customization structure (`AGENTS.md`, `.agents/rules/*.md`, `.agents/skills/*/SKILL.md`, `scripts/*.py`, `plugins/`, `hooks.json`) directly into Harness²'s 8 harness levers (`c1`..`c8`).
- **Dual Trigger Modes**:
  1. *On-Demand Tuning*: A command or skill invocation to diagnose and fix recurring defects after a failed task or review.
  2. *Proactive Session Reflection*: Batch or periodic analysis of session transcripts (`transcript.jsonl`) to detect repeated user corrections and suggest preventative harness updates.
- **Budget-Aware Multi-Tier Verification**:
  - *Tier 1 (Analytical Diff)*: 0 extra model execution tokens. Proposes targeted diffs directly from trajectory inspection.
  - *Tier 2 (Deterministic Test Probe)*: 0 model execution tokens. Runs existing project tests/linters or generated verification scripts.
  - *Tier 3 (Deep Probe Rollout)*: Optional, isolated probe rollouts with strict step limits, executed only upon explicit user opt-in (`--probe`).
- **Smart Location Rules**:
  - Modifications to existing components occur in-place where they are registered.
  - New components prompt for scope (project-local in `.agents/` vs global in `~/.gemini/config/`).
- **Native Antigravity Bridge**: Provide a lightweight skill (`.agents/skills/harness-tune`) or slash command allowing users to trigger optimization directly from within the Antigravity chat.

### Non-Goals
- Fine-tuning or modifying LLM weights.
- Unprompted background processes that consume API tokens without user visibility.
- Replacing standard Antigravity runtime or altering its core execution binary.

### Anti-Goals
- Draining user API token quotas on speculative probe runs.
- Silently overwriting project rules without user review and confirmation.
- Introducing fragile, undocumented file formats outside standard Antigravity specifications.

---

## 3. Constraints

- **Platform**: Windows & Linux compatibility (handling path separators, Powershell/Bash commands, and `agy` CLI / Python SDK differences).
- **File Limits**: Adhere to Antigravity guidelines (e.g. `AGENTS.md` limit <= 24 KB, strict YAML frontmatter on skills and rules).
- **Execution Sandboxing**: Probing rollouts must run in temporary workspaces or isolated git worktrees to prevent dirtying the active project working tree.
- **Python Compatibility**: Python 3.12+ (aligned with Harness² dependencies and modern packaging).

---

## 4. Approaches Considered

### Approach 1: Standalone CLI Only (External Substrate)
- Implement `AntigravitySubstrate` purely as a CLI runner within Harness² (`harness2 --substrate agy ...`).
- **Pros**: Minimal deviation from original Harness² codebase.
- **Cons**: High friction for daily interactive workflows. User must leave Antigravity IDE and run separate terminal commands.

### Approach 2: Pure In-Chat Antigravity Plugin / Skill
- Implement the optimizer purely as an Antigravity skill using an LLM prompt and bash scripts.
- **Pros**: Completely contained in Antigravity.
- **Cons**: Loses the mathematical foundations, contrastive selection, and persistent library mechanisms developed in Harness². Difficult to scale for benchmark suites.

### Approach 3: Modular Core (`AntigravitySubstrate`) + Native Bridge Skill (Selected)
- Implement `AntigravitySubstrate` and CLI commands (`harness2-tune`, `harness2-reflect`) in the `harness2` package.
- Provide a native Antigravity skill (`.agents/skills/harness-tune`) that bridges the chat environment to the Harness² core.
- **Pros**: Combines rigorous Harness² algorithms with seamless developer experience in Antigravity, full quota protection, and dual-mode triggers.
- **Cons**: Requires initial installation of `harness2` in the developer's Python environment.

---

## 5. Architectural Specification

### 5.1 Substrate & Execution Architecture (`harness2/substrate/antigravity.py`)

`AntigravitySubstrate` implements `harness2.substrate.base.Substrate`:
- **Model Channel / Proposer Execution (Interactive In-Chat)**:
  - The reasoning engine is powered directly by the **active Antigravity agent** in the chat session via `.agents/skills/harness-tune`.
  - No external model API keys or `.env` configurations are required.
  - `harness2` acts as a high-performance deterministic engine and CLI (`harness2-inspect` / `harness2-tune --json`) that parses trajectories, validates candidate components, runs Tier 2 test suites, and generates structured diagnostic context.
- **Surface Specification (`ANTIGRAVITY_SURFACE`)**:
  - `always_on`: `("AGENTS.md",)` (workspace root) with support for modular rule files in `.agents/rules/*.md`.
  - `always_on_max`: 24,000 bytes.
  - `skill_dir`: `.agents/skills`.
  - `hooks_file`: `hooks.json` (validating Antigravity's lifecycle hook schema).
  - `plugin_dir`: `plugins`.
  - `scripts`: `scripts/`.
- **Session Discovery & Trajectory Ingestion**:
  - Auto-discovers transcripts in Antigravity's brain store (`~/.gemini/antigravity/brain/<id>/.system_generated/logs/transcript.jsonl`) filtered by matching workspace path in metadata.
  - Supports explicit overrides via `--session-id <id>` or `--transcript <path>`.
  - Parses tool calls and agent thoughts into standard Harness² trajectory syntax: `[ACTION] ... [OBSERVATION] ... [ERROR]`.
- **Materialization (`materialise`)**:
  - Writes staged components into the target workspace root or `.agents/` structure.
- **Execution & Probing (`execute`)**:
  - Primary focus: Interactive workspace optimization.
  - Probes (Tier 3) execute in an isolated git worktree or temporary directory using `agy` headless mode. The oracle is the project's Tier 2 verification command (test suite or validation script).
- **Non-Interactive Machine Protocol**:
  - `harness2-tune` supports a `--json` / `--machine` output mode, emitting structured diffs and diagnostics so the Antigravity in-chat agent or UI can present them cleanly without hanging on terminal stdin.

### 5.2 Quota-Aware Recursion Flow

```mermaid
flowchart TD
    A["User Feedback / Test Failure / Session Transcript"] --> B["Diagnostic Proposer (Analyze Trajectory)"]
    B --> C["Generate Harness Patch (c1..c8)"]
    C --> D{"Verification Mode"}
    D -->|Tier 1: Analytical| E["Produce Markdown Diff & Explanation (0 tokens)"]
    D -->|Tier 2: Test Script| F["Run Local Pytest / Linter on Artifacts (0 tokens)"]
    D -->|Tier 3: Explicit Probe| G["Run Isolated Agent Rollout with max_steps cap (Oracle: Tier 2 test)"]
    E --> H["User Approval & Placement (In-place / Project vs Global)"]
    F --> H
    G --> H
    H --> I["Commit to Harness & Update Experience Library"]
```

### 5.3 Antigravity Plugin & Bridge Architecture

The bridge between Harness² and Antigravity is packaged as a unified **Antigravity Plugin** (`plugins/harness-optimizer/`):
- **Manifest (`plugin.json`)**: Identifies the plugin metadata, version, and dependencies.
- **Skill (`skills/harness-tune/SKILL.md`)**: The primary on-demand operational workflow invoked by user requests (or slash command). Instructs the agent how to run `harness2-inspect --json`, evaluate trajectory diagnostics, propose harness adjustments, and present diffs.
- **Trigger Rule (`rules/tune-triggers.md`)**: Context-aware rule (`trigger: model_decision`) that guides the agent to proactively suggest harness tuning when repeated corrections or recurring failure patterns are detected during testing.
- **Bridge CLI (`harness2/cli/inspect.py`)**: A deterministic entrypoint (`harness2-inspect`) returning structured JSON of recent trajectory events, detected defects, and candidate leverage points.

### 5.4 Location & Placement Logic
1. **Existing Component**: When a patch touches a component that already exists (e.g. `~/.gemini/config/skills/foo/SKILL.md` or `./AGENTS.md`), the patch targets that exact file path.
2. **New Component**:
   - The proposer classifies the component as *Domain-Specific* (tied to project tech stack, repo conventions) or *Universal* (general coding safety, verification before completion).
   - The UI/CLI presents a choice to the user:
     - `[P]` Save to project workspace (`./.agents/...` or `./AGENTS.md`).
     - `[G]` Save to global configuration (`~/.gemini/config/...`).

---

## 6. What's Left to the Builder

- The exact CLI argument syntax for `harness2-tune` (e.g., `--session-id`, `--last-run`, `--tier`).
- Concrete parsing rules for handling Windows path escapes in `transcript.jsonl`.
- Initial template and prompts for the `.agents/skills/harness-tune/SKILL.md` bridge.
- Packaging hooks in `pyproject.toml` for the new entrypoints.
