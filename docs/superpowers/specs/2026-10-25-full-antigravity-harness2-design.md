# Design Spec: Full-Potential Harness² Adaptation for Google Antigravity

**Date:** 2026-10-25  
**Status:** Ready for Approval  
**Authors:** Antigravity Agent & User  

---

## 1. Intent and The Why

The user needs **Harness²** to optimize their Google Antigravity agent setup when the agent stalls on tasks, repeats mistakes, ignores available tools/skills/MCP servers, or requires the user to give the same corrections repeatedly.

An audit of the initial adaptation (`2026-10-24`) revealed that while a basic transcript parser and regex-based CLI (`harness2-inspect`) were created, **the core engine of Harness² (`harness2/core/`) was completely bypassed**:
- `harness2/core/prompts.py` lacked an `antigravity` surface definition and raised `ValueError: no prompt surface for 'antigravity'`.
- The orthogonal **INV** (Invariant: procedure, tool use, scripts, subagents, lifecycle hooks) vs **DOM** (Domain: practitioner knowledge, skills, domain contracts) decomposition was not used.
- The Evidence Tree builder (`harness2/core/context.py`), strict proposal validator (`harness2/core/tree.py`), contrastive selection (`harness2/core/selection.py`), task-level recursion (`harness2/core/recursion.py`), and persistent Experience Library (`harness2/core/library.py`) were disconnected from Antigravity.
- Several Antigravity ecosystem primitives (`.agents/agents/*.md`, `.agents/hooks.json`, `PreInvocation`/`PostInvocation` hook events, `mcp_config.json`, skill `references/`/`resources/`/`examples/`, and `.agents/skills.json` / `.agents/plugins.json`) were missing or misconfigured on `ANTIGRAVITY_SURFACE`.

This design connects **100% of Harness²'s core methodology and capabilities** to the full **Antigravity customization ecosystem** (Plugins, Skills, Rules, Agents/Subagents, Hooks, Scripts, Memory, and MCP Servers), while giving the user full control over subscription quota across both **general requests** (analyze in-chat first, ask before running background `agy.exe` probes) and **specific instructions** (immediately execute the requested verification/recursion mode).

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
1. **Complete Antigravity Ecosystem Surface (`c1`..`c8`)**:
   Support reading, proposing, validating, diffing, and materializing all native Antigravity customization artifacts in `harness2/core/tree.py` and `harness2/substrate/antigravity.py`:
   - **Rules (`c1`, `c2`)**: `AGENTS.md`, `GEMINI.md`, `.agents/AGENTS.md`, `.agents/GEMINI.md`, `.agents/rules/<name>.md` (24,000-byte per-file cap, `trigger: model_decision` frontmatter support).
   - **Memory (`c3`)**: `LongTermMEMORY.md` and `.agents/LongTermMEMORY.md`.
   - **Tools & MCP (`c4`)**: `mcp_config.json`, `.agents/mcp_config.json`, `.agents/rules/tool_guidance.md` (validating Stdio `command`/`args`/`env` and Streamable HTTP `url` schemas).
   - **Agents / Subagents (`c5`)**: `.agents/agents/<name>.md` (validating YAML frontmatter `name`, `description`, `model`, `subagent: true`) as well as legacy `sub_agents/<name>/AGENT.md`.
   - **Skills (`c6`)**: `.agents/skills/<name>/SKILL.md` plus `scripts/*`, `references/*`, `resources/*`, `examples/*`, and `.agents/skills.json`.
   - **Scripts (`c7`)**: `scripts/<name>.py` and `.agents/skills/<name>/scripts/<name>.py` (validating Python compilation and reference integrity).
   - **Hooks & Plugins (`c8`)**: `.agents/hooks.json`, `hooks.json`, `plugins/<name>/...`, `.agents/plugins/<name>/...`, and `.agents/plugins.json` (validating official Antigravity hook events: `SessionStart`, `PreToolUse`, `PostToolUse`, `PreInvocation`, `PostInvocation`, `Stop`).
2. **Full Core Engine Integration (`prompts.py`, `context.py`, `library.py`, `recursion.py`, `selection.py`)**:
   - Add `_SURFACE_ANTIGRAVITY` and `_TTS_SURFACE_HEAD_ANTIGRAVITY` to `harness2/core/prompts.py`.
   - Build genuine `context/` evidence directories (`context/task.md`, `context/rollouts/`, `context/deliverables/`, `context/harness/`, `context/library/`, `MISSION.md`) from real Antigravity workspace sessions.
   - Maintain a persistent Experience Library (`harness2/core/library.py`) storing `INDEX.md`, adopted `harness/` snapshots, and `EXPERIENCE.md` (`<edits>` with verdicts `helped|hurt|no observed effect|confounded` and `<experience>` with `cue`, `lesson`, `evidence`, `confidence`).
3. **Dual-Control Execution & Quota Governance**:
   - Support **general user prompts** (default to zero-extra-process in-chat/subagent analysis using `context/` + `INV`/`DOM` prompts + `HT.validate`, then ask the user with an explicit step/timeout estimate before running background `agy.exe` probes).
   - Support **specific user prompts** (immediately run the user-specified tier: analytical only, local test verification, or headless `agy.exe` probe / `k`-round recursion without redundant confirmation).
4. **Headless `agy.exe` Integration (`proposer.py` & `antigravity.py`)**:
   - Add an `agy_cli` channel to `harness2/core/proposer.py` and implement `agy.exe` rollout execution in `AntigravitySubstrate.execute()` using isolated git worktrees / temporary workspaces.

### Non-Goals
- Modifying LLM weights or replacing the Antigravity IDE binary.
- Requiring external paid API keys (Vertex/OpenAI) when the user's local Antigravity subscription (`agy.exe` or active chat session) is available.

### Anti-Goals
- Running background `agy.exe` rollouts without either (a) an explicit user instruction requesting a probe/sweep or (b) interactive user confirmation of the quota budget.
- Mutating global `~/.gemini/config/` files without explicit user approval of scope (`[P]` Project vs `[G]` Global).

---

## 3. Constraints

- **OS & Shell**: Windows (PowerShell / `agy.exe`) and POSIX (`agy`) compatibility; all internal harness relative paths normalized to forward slashes (`/`).
- **Antigravity Limits**:
  - `AGENTS.md`, `GEMINI.md`, and `.agents/rules/*.md` files must each be $\le 24,000$ bytes.
  - Native plugins must place `hooks.json` at `<plugin_dir>/hooks.json` (not `<plugin_dir>/hooks/hooks.json`).
  - Hook commands must use `type: "command"` and valid PascalCase event names (`SessionStart`, `PreToolUse`, `PostToolUse`, `PreInvocation`, `PostInvocation`, `Stop`).
- **Python**: Python 3.12+ standard library compatibility (`unittest` / `pytest`).

---

## 4. Approaches Considered

1. **Approach 1 (Selected): Hybrid Core Engine (`harness2-tune`) — Step-by-Step In-Chat + Full `agy.exe` Recursion**
   - Connect all `harness2/core/` modules to `ANTIGRAVITY_SURFACE` and expose a multi-stage CLI (`harness2-tune prepare | validate | probe | record | run`) driven by the `harness-tune` skill.
   - *Trade-off*: Slightly richer CLI surface, but unlocks 100% of Harness² capabilities while supporting both zero-background-quota interactive tuning and full background `agy.exe` probing on demand.
2. **Approach 2: Pure Headless `agy.exe` Subprocess Sweep Only**
   - Always spawn $4k + 3k$ background `agy.exe` processes for every tuning request.
   - *Trade-off*: Rejected because it burns heavy subscription quota even on simple user corrections.
3. **Approach 3: In-Chat Prompt Templates Only (No `agy.exe` Runner)**
   - Use `prompts.py` and `library.py` in chat, leaving `execute()` and `proposer.py` as stubs.
   - *Trade-off*: Rejected because it cannot run real isolated probes or contrastive candidate selection when requested.

---

## 5. Technical Architecture & Component Specifications

### 5.1 Editable Surface & Validation (`harness2/core/tree.py`, `harness2/substrate/antigravity.py`)

Update `ANTIGRAVITY_SURFACE` and `_res()` in `harness2/core/tree.py` to support the complete Antigravity layout:

| Lever | Component Role | Allowed Relative Paths on `ANTIGRAVITY_SURFACE` | Validation Rules (`HT.validate`) |
| :--- | :--- | :--- | :--- |
| **`c1`** | System / Workspace Prompt | `AGENTS.md`, `GEMINI.md`, `.agents/AGENTS.md`, `.agents/GEMINI.md` | Each file $\le 24,000$ bytes; total always-on prose $\le 24,000$ chars. |
| **`c2`** | Guardrails / Modular Rules | `.agents/rules/<name>.md` | Each file $\le 24,000$ bytes; optional YAML frontmatter (`trigger: model_decision` or `always_on`, `description`). |
| **`c3`** | Persistent Memory | `LongTermMEMORY.md`, `.agents/LongTermMEMORY.md` | Included in always-on budget check ($\le 24,000$ chars). |
| **`c4`** | Tool Guidance & MCP | `mcp_config.json`, `.agents/mcp_config.json`, `.agents/rules/tool_guidance.md` | `mcp_config.json` must be valid JSON with top-level `"mcpServers"` object; each server entry must specify either `"command"` (str, optional `"args"` list, `"env"` dict) or `"url"` / `"serverUrl"` (HTTP/HTTPS str). |
| **`c5`** | Subagents / Agents | `.agents/agents/<name>.md`, `sub_agents/<name>/AGENT.md` | Valid YAML frontmatter with non-empty `description:` (and optional `name:`, `model:`, `subagent:`). |
| **`c6`** | Skills | `.agents/skills/<name>/SKILL.md`, `.agents/skills/<name>/{scripts,references,resources,examples}/*`, `.agents/skills.json` | `SKILL.md` requires `description:` frontmatter; if `name:` is present it must match `<name>`; skill must be referenced in always-on text/rules OR have a self-contained trigger description; `.agents/skills.json` validated for `entries`/`inherits` schema. |
| **`c7`** | Scripts | `scripts/<name>.py`, `.agents/skills/<name>/scripts/<name>.py` | Must compile via `compile(src, rel, "exec")`; every script referenced via `python`/`python3` in rules, skills, or hooks must exist in the tree or workspace. |
| **`c8`** | Hooks & Plugins | `hooks.json`, `.agents/hooks.json`, `plugins/<name>/**`, `.agents/plugins/<name>/**`, `.agents/plugins.json` | `hooks.json` validated against `SessionStart`, `PreToolUse`, `PostToolUse`, `PreInvocation`, `PostInvocation`, `Stop` (plus compatibility aliases); plugin manifests (`plugin.json`) and bundled `hooks.json` / `mcp_config.json` validated; native plugins must not place `hooks.json` inside `hooks/hooks.json`. |

### 5.2 Authoring & Reflection Prompts (`harness2/core/prompts.py`)

Add `_SURFACE_ANTIGRAVITY` and `_TTS_SURFACE_HEAD_ANTIGRAVITY` to `_build_surface_texts()` in `harness2/core/prompts.py`:
- Teaches the proposer the exact Antigravity component table (`c1`..`c8`) and cost hierarchy:
  1. **Skill (`.agents/skills/<name>/SKILL.md`)** for recognizable workflows and domain procedures (progressive disclosure: only `name` + `description` in context until activated).
  2. **Script (`scripts/<name>.py` or `.agents/skills/<name>/scripts/<name>.py`)** for deterministic operations, verification checks, or parsers the agent fumbled by hand.
  3. **Subagent (`.agents/agents/<name>.md`)** for bounded high-input / small-output investigations via `invoke_subagent`.
  4. **Lifecycle Hook (`.agents/hooks.json`)** for mechanical loop enforcement that prose cannot guarantee:
     - `PreToolUse`: block known-bad tool calls (`"decision": "deny"` / `"ask"`) or rewrite arguments (`"overwrite"`).
     - `PostToolUse`: run deterministic post-checks or linters after `write_file`/`edit_file`/`run_command`.
     - `PreInvocation`: inject `ephemeralMessage` or `systemMessage` reminders.
     - `Stop`: prevent premature termination (`"decision": "continue"`, `"reason": "..."`) when tests/deliverables are incomplete.
  5. **MCP Config (`.agents/mcp_config.json`)** or tool guidance rule when external tool servers or parameter constraints are needed.
  6. **Modular Rule (`.agents/rules/<name>.md` with `trigger: model_decision`)** for conditional guardrails.
  7. **Always-On Text (`AGENTS.md`)** last, strictly for universal rules that apply to every turn, respecting the 24,000-byte cap.

### 5.3 Evidence Tree & Workspace Adapter (`harness2/core/context.py`, `harness2/cli/tune.py`)

Create a `WorkspaceTaskAdapter` (implementing the `BenchmarkAdapter` interface for live Antigravity workspaces) so `context.build()` works seamlessly on real user sessions without needing JobBench/LAB:
- `context/task.md`: Extracted from the user's initial request and follow-up corrections in the target session(s), or provided explicitly via `--task`.
- `context/rollouts/base1.md` (..`baseN.md`): Full trajectories rendered via `AntigravitySubstrate.read_trajectory()` from the discovered `transcript.jsonl` / `transcript_full.jsonl` files.
- `context/deliverables/base1/`: Summary of modified files (`git status` / `git diff --stat`) and test/diagnostic outputs from the session.
- `context/harness/`: The current `c1`..`c8` editable tree read from the workspace via `HT.read_tree(ANTIGRAVITY_SURFACE, workspace)`.
- `context/library/`: Symlinked or copied from the active Experience Library (`Library.context_dir()`) for the detected domain (`python`, `git`, `l10n`, `reverse`, `web`, `general`, etc.).
- `MISSION.md`: Generated via `prompts.propose(bp, dim="INV"|"DOM", surface=ANTIGRAVITY_SURFACE)`, `prompts.aggregate(...)`, `prompts.compose_round(...)`, or `prompts.experience(...)`.

### 5.4 Persistent Experience Library (`harness2/core/library.py`)

Adapt `Library` usage for Antigravity with two storage scopes:
- **Project Library**: `<workspace>/.agents/library/<domain>/`
- **Global Library**: `~/.gemini/config/harness-library/<domain>/`
- Each recorded optimization creates:
  - `INDEX.md`: Auto-rebuilt catalog of all past optimization cases in that domain (`cue`, `lesson`, `evidence`).
  - `harnesses/<case_id>/harness/`: Full snapshot of the validated harness tree adopted for that case.
  - `harnesses/<case_id>/EXPERIENCE.md`: Structured `<edits>` table (`component`, `change`, `observed`, `verdict: helped|hurt|no observed effect|confounded`) and transferable `<experience>` (`cue`, `lesson`, `evidence`, `confidence`).
- During `harness2-tune prepare`, relevant entries from both Global and Project libraries for the active domain are staged into `context/library/` so the proposer reuses proven components and avoids repeating past failed edits (`hurt` / `confounded`).

### 5.5 Headless `agy.exe` Runner & Quota Gate (`harness2/core/proposer.py`, `harness2/substrate/antigravity.py`)

1. **`AntigravitySubstrate.execute()`**:
   - When `probe` / `execute` is invoked without a custom benchmark launcher, creates an isolated temporary git worktree (or temp copy if not a git repo), materializes the candidate `Install` tree into it, and runs:
     ```bash
     agy -p "<task_prompt>" --dangerously-skip-permissions --mode auto --output-format stream-json --effort <effort> --print-timeout <timeout>s
     ```
   - Captures the NDJSON event stream into `<run_dir>/transcript.jsonl` so `read_trajectory()` parses it identically to IDE sessions.
   - Optionally runs `--test-cmd` (Tier 2 oracle) inside the worktree after `agy` finishes and records the pass/fail result.
2. **`Proposer` (`agy_cli` channel in `harness2/core/proposer.py`)**:
   - Supports `ChannelSpec(kind="agy_cli", model=..., effort=..., timeout=...)` so standalone CLI runs (`harness2-tune run`) can use `agy.exe -p` as the Proposer/Aggregator/Selector/Reflector without requiring Vertex AI credentials.
3. **Explicit Quota Gate**:
   - Any command that spawns `agy.exe` (`harness2-tune probe` or `harness2-tune run`) calculates the exact number of `agy.exe` sessions to be launched (e.g., `1 probe session` or `4k rollout + 3k improver sessions`), displays the budget summary (`sessions`, `effort`, `timeout`), and requires either `--approve-quota` (passed by the agent only after user confirmation or explicit user command) or interactive confirmation.

### 5.6 Unified CLI (`harness2-tune`) & Antigravity Plugin (`plugins/harness-optimizer`)

Register `harness2-tune = "harness2.cli.tune:main"` in `pyproject.toml` with subcommands:
1. `harness2-tune prepare [--workspace PATH] [--session-id ID] [--history N] [--domain DOMAIN] [--out-dir PATH] [--json]`:
   - Runs diagnostic inspection (`harness2-inspect`), discovers the full 8-component inventory, builds the `context/` directory with `task.md`, `rollouts/`, `harness/`, `library/`, and writes `MISSION_INV.md`, `MISSION_DOM.md`, `MISSION_AGGREGATE.md`, and `MISSION_EXPERIENCE.md`.
2. `harness2-tune validate --context-dir PATH [--test-cmd CMD] [--json]`:
   - Runs `HT.validate(ANTIGRAVITY_SURFACE, tree)` on the edited `context/harness/`, computes `HT.diff_summary(ANTIGRAVITY_SURFACE, base_tree, proposed_tree)`, optionally runs `--test-cmd`, and outputs structured validation & diff results.
3. `harness2-tune probe --context-dir PATH --approve-quota [--task-prompt TEXT] [--test-cmd CMD] [--effort low|medium|high] [--timeout SEC] [--json]`:
   - Materializes `context/harness/` into an isolated git worktree, runs a headless `agy.exe` probe + optional `--test-cmd`, and compares base vs candidate trajectories.
4. `harness2-tune apply --context-dir PATH --scope project|global [--case-id ID] [--cue TEXT] [--lesson TEXT] [--evidence TEXT] [--verdict helped|hurt|no_effect|confounded] [--json]`:
   - Applies the validated changes to the workspace (`.` / `.agents/`) or global config (`~/.gemini/config/`) and records the `EXPERIENCE.md` + harness snapshot into `Library`.
5. `harness2-tune run` (Full automated `recursion.py` loop for users who explicitly request a full autonomous `agg`/`seq` pass with `--approve-quota`).

Update `plugins/harness-optimizer/` (and sync to `~/.gemini/config/plugins/harness-optimizer/`):
- `skills/harness-tune/SKILL.md`: Updated workflow teaching the Antigravity agent to use `harness2-tune prepare`, run `INV` + `DOM` analysis (in-chat or via `invoke_subagent`), validate via `harness2-tune validate`, respect the user's requested mode (general = ask before `probe`; specific = execute requested mode directly), and persist lessons via `harness2-tune apply`.
- `rules/AGENTS.md` & `rules/tune-triggers.md`: Updated to follow Antigravity plugin best practices.

---

## 6. What's Left to the Builder

- Exact CLI flag defaults for `--timeout` (default `300s` for probes) and `--effort` (default `medium`).
- Helper function in `harness2/substrate/antigravity.py` to convert `agy --output-format stream-json` NDJSON lines into the same normalized event structure read by `read_trajectory()`.
- Unit test fixtures in `tests/` covering `_SURFACE_ANTIGRAVITY` prompts, `HT.validate` on all 8 Antigravity component types (including `.agents/agents/*.md`, `.agents/hooks.json`, `mcp_config.json`), `WorkspaceTaskAdapter` context building, `Library` experience recording, and mocked `agy.exe` probe execution.
