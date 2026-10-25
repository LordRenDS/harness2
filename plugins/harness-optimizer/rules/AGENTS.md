# Harness² Optimization Rules for Antigravity

When tuning, auditing, or upgrading an Antigravity agent harness (`c1`..`c8`), adhere strictly to these operational invariants:

1. **Delegate Workflow to `harness-tune`**:
   - When the user asks to optimize the harness, fix recurring agent mistakes, or run `harness-tune`, read and follow the `harness-tune` skill (`skills/harness-tune/SKILL.md`).
2. **Harness² Cost Hierarchy (Progressive Disclosure First)**:
   - Prefer lower-context-cost components before expanding always-on prompts:
     1. **Skill** (`.agents/skills/<name>/SKILL.md` + `references/`, `resources/`, `examples/`, `scripts/`)
     2. **Script** (`scripts/<name>.py` or `.agents/skills/<name>/scripts/<name>.py`)
     3. **Subagent** (`.agents/agents/<name>.md`)
     4. **Lifecycle Hook / MCP** (`.agents/hooks.json`, `.agents/mcp_config.json`)
     5. **Modular Rule** (`.agents/rules/<name>.md` with `trigger: model_decision`)
     6. **Always-On Prompt** (`AGENTS.md`, `GEMINI.md`, `LongTermMEMORY.md` — strictly `<= 24,000` bytes per file)
3. **Strict Quota Gate (`--approve-quota`)**:
   - Never spawn headless `agy.exe` background sessions (`harness2-tune probe` or `harness2-tune run`) without either (a) an explicit user instruction requesting a background probe/recursion pass, or (b) asking the user first with the exact session count, effort, and timeout budget before passing `--approve-quota`.
4. **Explicit Scope Confirmation (`[P]` vs `[G]`)**:
   - Always resolve target scope (`[P]` Project workspace `.agents/` vs `[G]` Global `~/.gemini/config/`) and record transferable lessons (`EXPERIENCE.md` and `INDEX.md`) via `harness2-tune apply`.
