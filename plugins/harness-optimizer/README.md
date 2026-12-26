# Harness Optimizer (`harness-optimizer` v0.3.0)

Google Antigravity plugin packaging the full **Harness²** recursive harness optimization workflow across all 8 customization surfaces (`c1`..`c8`).

## Prerequisites (`uv`)

Install `harness2` in editable mode using `uv`:

```powershell
# Project .venv (recommended for development; used automatically by run_harness2.py)
uv pip install -e . --no-deps

# Or install globally as a uv tool so harness2-tune / harness2-inspect are on PATH everywhere
uv tool install --editable .
```

## Registration

Register this directory in `~/.gemini/config/plugins.json`:

```json
{
  "entries": [
    {
      "path": "D:\\Workspace\\Programing\\ai_tools\\harness2\\plugins\\harness-optimizer"
    }
  ]
}
```

## Portable Cross-Workspace Execution

The skill ships a stdlib-only launcher (`skills/harness-tune/scripts/run_harness2.py`) that works from **any** workspace directory without requiring global `PATH` activation:

```powershell
python <plugin_dir>/skills/harness-tune/scripts/run_harness2.py tune --help
python <plugin_dir>/skills/harness-tune/scripts/run_harness2.py inspect --workspace . --history 5 --json
```

Resolution order: `HARNESS2_BIN_DIR` → repo `.venv/Scripts` (or `.venv/bin`) → `PATH` → repo `.venv` Python `-m` → current Python with `PYTHONPATH`.

## Bundled Components

| Type | Path | Purpose |
| :--- | :--- | :--- |
| **Manifest** | `plugin.json` | Antigravity plugin manifest (`v0.3.0`) |
| **Logo** | `assets/logo.png` | Square plugin icon for Antigravity UI cards |
| **Skill** | `skills/harness-tune/SKILL.md` | Full Harness² workflow (`prepare`, `INV`/`DOM`, `compose`, `validate`, `probe`, `select`, `record`, `apply`, `run`) |
| **Launcher** | `skills/harness-tune/scripts/run_harness2.py` | Cross-workspace launcher supporting `uv` `.venv` and global installs |
| **Subagent** | `agents/harness-inv-proposer.md` | Procedure, tooling, scripts, subagents, MCP, and hooks (`INV`) |
| **Subagent** | `agents/harness-dom-proposer.md` | Domain knowledge, skills, triggers, and conditional rules (`DOM`) |
| **Subagent** | `agents/harness-composer.md` | Candidate composition (`MISSION_AGGREGATE.md`) and blind selection (`MISSION_SELECT.md`) |
| **Subagent** | `agents/harness-reflector.md` | Transferable experience extraction (`MISSION_EXPERIENCE.md`) |
| **Rule** | `rules/AGENTS.md` | Always-on cost hierarchy, `--approve-quota` gate, and scope rules |
| **Rule** | `rules/tune-triggers.md` | Conditional (`model_decision`) trigger rule for proactive recommendations |
