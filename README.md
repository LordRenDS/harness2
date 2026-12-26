<h3 align="center">
  <img src="assets/Harness2-wordmark.png" alt="Harness²" width="360"><br>
  Recursive Agent Harnessing for an Open World
</h3>

<p align="center">
  <a href="https://arxiv.org/pdf/2610.14224"><img src="https://img.shields.io/badge/Paper-arXiv-EA4335?logo=arxiv&logoColor=white" alt="Paper"></a>
  <a href="https://harness2.github.io"><img src="https://img.shields.io/badge/Website-harness2.github.io-4285F4?logo=googlechrome&logoColor=white" alt="Website"></a>
  <a href="docs/BENCHMARKS.md"><img src="https://img.shields.io/badge/Docs-Benchmark%20guides-FBBC04" alt="Benchmark guides"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache%202.0-34A853" alt="License"></a>
</p>

<p align="center">
  <a href="docs/BENCHMARKS.md#jobbench">
    <img src="assets/harness2-setup.gif" alt="Install, set up, and run JobBench: uv pip install -e '.[render]', harness2-setup jb, then harness2 --bench jb --k 1 --mode parallel. Click for prerequisites and commands." width="640">
  </a>
</p>

A **harness** is the system around a model that enables it to act as an agent:
prompts, tools, memory, skills, orchestration, and more. **Harnessing** is the
process of optimizing that system.

Harness² is a plug-and-play framework for **recursive agent harnessing** in an
open world, where agents encounter tasks unseen during harness design. It
connects two levels of recursion while keeping model weights fixed:

* **Task-level recursion** refines the execution harness for the current task
  through a contrastive **Propose–Probe–Compose** step: propose edits, probe
  their effects on the same task, and compose a refined harness from behavioral
  contrasts between executions, without ground-truth feedback.
* **Harnessing-level recursion** updates a persistent *improvement harness*
  with adopted harnesses and evidence-supported lessons from each task to guide
  future refinement.

<p align="center">
  <a href="assets/harness2_pipeline.png">
    <img src="assets/harness2_pipeline.png" alt="Harness² pipeline. Task-level recursion: an agent executor runs the initial harness, a harness editor proposes invariant and domain edits, candidate probes execute them, and a harness composer combines them into the final harness. Harnessing-level recursion: an experience reflector reflects on the step and updates the improvement harness used for the next task." width="100%">
  </a>
</p>

Across three professional benchmarks and four model–harness configurations, a
single Harness² step improves GLM-5 and Gemini 3.5 Flash over their base
harnesses, with gains of up to 11.5 points on WorkBuddy-Bench, 4.5 points on
JobBench, and 11.8 percentage points on LAB's partial pass rate. Increasing the
task-level recursion budget brings further gains.

The release supports **parallel and sequential recursion**, **OpenCode (`oc`),
Codex (`cx`), and Google Antigravity (`ag`) executors**, and **JobBench, LAB,
and WorkBuddy-Bench**.

## Video overview

https://github.com/user-attachments/assets/76b10548-b14b-4c8f-9aa5-a93662df4d56

## Contents

- [Video overview](#video-overview)
- [Harness components](#harness-components)
- [Install](#install)
- [Run a benchmark](#run-a-benchmark)
- [Experiments](#experiments)
- [Web access](#web-access)
- [Results and resume](#results-and-resume)
- [Google Antigravity Integration (harness2-tune)](#google-antigravity-integration-harness2-tune)
- [Citation](#citation)
- [Contributing](#contributing)
- [License](#license)
- [Disclaimer](#disclaimer)

## Harness components

Harness² exposes eight editable components around the model: **system prompt,
guardrails, memory, tool guidance, subagents, skills, scripts, and plugins**.
They control context construction, the tool interface, delegation, and behavior
inside the tool loop.

<p align="center">
  <a href="assets/components.png">
    <img src="assets/components.png" alt="Eight harness components grouped by runtime role: system prompt, guardrails, memory, and skills construct context; tool guidance and scripts define the tool interface; subagents orchestrate delegated work; plugins control middleware." width="100%">
  </a>
</p>

## Install

Use **Linux, Python 3.12, and [uv](https://docs.astral.sh/uv/getting-started/installation/)**.
From the repository root:

```bash
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install -e '.[render]'
harness2-demo --output runs/demo --k 2
```

The local demo runs both recursion modes with deterministic editors and real
Python executions. It requires no model credentials.

For model-backed benchmarks, install **Node.js 20+, the Google Cloud CLI**, and
the [benchmark dependencies](docs/SETUP.md#requirements). LAB needs Pandoc and
Poppler; WorkBuddy-Bench needs Docker. Then configure your models:

```bash
cp .env.example .env
# Edit .env with your Vertex AI project and model IDs.
gcloud auth application-default login
```

See the [setup guide](docs/SETUP.md) for model settings, authentication
alternatives, and the [Codex executor](docs/SETUP.md#codex-executor).

## Run a benchmark

The following example installs LAB and runs one task, then evaluates and reports
its result. Model-backed runs incur API costs; start with a small task selection.

```bash
harness2-setup lab
harness2-check --bench lab
harness2 --bench lab --k 1 --mode parallel \
  --only-domains antitrust-competition --max-tasks 1
harness2-judge --bench lab --k 1 --mode parallel
harness2-report --bench lab --k 1 --mode parallel
```

Sequential recursion runs the same commands with `--mode sequential`. `--k` is
the task-level recursion budget; see [Experiments](#experiments). Judging and
reporting must use the same benchmark, executor, subset, `--k`, `--mode`, and
seed as the refinement run. Add `--dry-run` to `harness2` to preview task
selection without model calls.

| Benchmark | Tasks | Install | Guide |
|---|---|---|---|
| JobBench | Professional work | `harness2-setup jb` | [JobBench](docs/BENCHMARKS.md#jobbench) |
| LAB | Legal work | `harness2-setup lab` | [LAB](docs/BENCHMARKS.md#lab) |
| WorkBuddy-Bench | Office, web, and code | `harness2-setup wb` | [WorkBuddy](docs/BENCHMARKS.md#workbuddy-bench) |

Choose one benchmark per command. WorkBuddy also takes `--subset office`,
`--subset web`, or `--subset code` on every command after setup. The
[benchmark guides](docs/BENCHMARKS.md) cover each one's data, domains, and
grading.

## Experiments

Scale task-level recursion in two ways: **parallel recursion** explores multiple
candidate harnesses and composes refinements from their execution evidence;
**sequential recursion** carries the refined harness and accumulated evidence
through successive Propose–Probe–Compose steps.

<p align="center">
  <a href="assets/harness2_recursion_modes.png">
    <img src="assets/harness2_recursion_modes.png" alt="Two ways to scale task-level recursion. Parallel: probe k general and k domain-specific candidate harnesses, then produce k compositions from the shared evidence. Sequential: carry the refined harness and accumulated evidence through k Propose–Probe–Compose steps." width="100%">
  </a>
</p>
<p align="center"><em>Parallel recursion explores wider; sequential recursion refines deeper.</em></p>

| Option | Behavior |
|---|---|
| `--k 1` | One Propose–Probe–Compose step |
| `--k K --mode parallel` | Probe `K` general and `K` domain-specific candidates, then produce `K` compositions |
| `--k K --mode sequential` | Refine the harness through `K` successive steps |
| `--substrate cx` | Use Codex instead of the default OpenCode (`oc`) executor |
| `--substrate ag` | Use the Google Antigravity (`ag` / `agy` / `antigravity`) substrate and ecosystem |

After each task, harnessing-level recursion retains the adopted harness and
evidence-supported lessons to guide future refinement. See the
[experiment guide](docs/EXPERIMENTS.md) for task selection, concurrency,
reproducibility, and baseline comparisons.

## Web access

Executor network access is unrestricted, and Codex runs with its sandbox
disabled. Public benchmark rubrics may be accessible online. Before evaluation,
configure [network restrictions](docs/EXPERIMENTS.md#web-access) to prevent
access to benchmark answers and grading criteria.

## Results and resume

Results are saved under `runs/`, organized by benchmark and subset where
applicable. They include task summaries, deliverables, adopted harnesses,
reflection notes, and evaluation results.

Repeat the same command to resume. Use a new `HARNESS2_RUNS_DIR` when changing
models or task selection. See [results and resume](docs/EXPERIMENTS.md#results-and-resume)
for details; each command also supports `--help`.

## Google Antigravity Integration (harness2-tune)

In addition to benchmark evaluation with OpenCode (`oc`) and Codex (`cx`), Harness² provides native support for the **Google Antigravity (`ag` / `agy` / `antigravity`)** substrate and live workspace tuning ecosystem.

### Eight Antigravity Customization Surfaces (`c1`..`c8`)

`ANTIGRAVITY_SURFACE` maps the 8 Harness² components directly to Antigravity's workspace and global configuration files (enforcing the 24,000-byte per-file cap on always-on files):

| Component | Role | Antigravity Surface Files |
|---|---|---|
| `c1` | System Prompt | `AGENTS.md`, `GEMINI.md`, `.agents/AGENTS.md`, `.agents/GEMINI.md` |
| `c2` | Guardrails & Rules | `.agents/rules/*.md` (YAML frontmatter: `trigger: always_on \| model_decision \| glob \| manual`) |
| `c3` | Memory | `LongTermMEMORY.md`, `.agents/LongTermMEMORY.md` |
| `c4` | Tool Guidance (MCP) | `mcp_config.json`, `.agents/mcp_config.json` (`mcpServers` schema) |
| `c5` | Subagents | `.agents/agents/*.md` (YAML frontmatter: `name`, `description`, `tools`, `model`) |
| `c6` | Skills | `.agents/skills/*/SKILL.md` (`description` required) + `skills.json` |
| `c7` | Helper Scripts | `scripts/*.py`, `.agents/skills/*/scripts/*.py` |
| `c8` | Hooks & Plugins | `.agents/hooks.json`, `hooks.json` (`PreToolUse`, `PostToolUse`, `PreInvocation`, `PostInvocation`, `SessionStart`, `SubagentStart`, `SubagentStop`, `UserPromptSubmit`, `PermissionRequest`, `Stop`), `plugins/*` (`plugin.json` manifest) + `plugins.json` |

### CLI Tools: `harness2-inspect` and `harness2-tune`

- **`harness2-inspect`**: Deterministic session trajectory and workspace diagnostic tool. Inspects single or multi-session (`--history N`) transcripts, detects tool failures, retry loops, user corrections, and cross-session defect trends, and recommends orthogonal **INV** (task-invariant) and **DOM** (domain-specific) levers.
  ```bash
  harness2-inspect --workspace . --history 5 --json
  ```
- **`harness2-tune`**: Unified 3-tier Antigravity workspace optimization CLI with strict quota governance:
  - `harness2-tune prepare`: Inspects workspace transcripts, stages the two-tier Experience Library, and builds an evidence `ContextTree` (`context/`) and `MISSION_INV.md` / `MISSION_DOM.md` briefs (0 headless sessions).
  - `harness2-tune validate`: Validates proposed `c1`..`c8` edits against `ANTIGRAVITY_SURFACE` schema/size constraints (`--autotrigger` injects missing skill triggers into `AGENTS.md`) and computes a unified diff.
  - `harness2-tune probe --approve-quota`: Runs an isolated Tier 3 probe rollout via headless `agy.exe -p ... --mode auto --output-format stream-json` (1 session; blocked unless `--approve-quota` is passed).
  - `harness2-tune record`: Records structured experience entries (including `hurt`, `no observed effect`, and `confounded` verdicts) into the Experience Library without modifying workspace or global config files.
  - `harness2-tune select`: Runs blind anonymized candidate selection (`--prepare-only` for zero-quota in-chat selection, or `--approve-quota` for headless `agy.exe`).
  - `harness2-tune apply`: Applies validated harness edits to `--scope project` (`.agents/`) or `--scope global` (`~/.gemini/config/`) (supports `--dry-run`) and records structured lessons into the Experience Library.
  - `harness2-tune run --approve-quota`: Executes the full multi-candidate `parallel` or `sequential` recursion loop (`7k` headless `agy.exe` sessions; requires `--approve-quota`) with selection, `reflect_adoption`, and library recording.

### Two-Tier Experience Library & `plugins/harness-optimizer` (`v0.3.0`)

- **Two-Tier Experience Library**: Stores adopted harness snapshots and structured `EXPERIENCE.md` / `INDEX.md` entries (`Case`, `Cue`, `Edit`, `Verdict`, `Confidence`, `Lesson`, `Evidence`) across:
  1. **Project Tier**: `<workspace>/.agents/library/<domain>/`
  2. **Global Tier**: `~/.gemini/config/harness-library/<domain>/`
  During `prepare` and `run`, both tiers are merged so project-specific adaptations override global defaults while cross-project lessons remain reusable.
- **Antigravity Plugin (`plugins/harness-optimizer` `v0.3.0`)**: Bundles `plugin.json`, `README.md`, the `skills/harness-tune/SKILL.md` workflow skill, portable `skills/harness-tune/scripts/run_harness2.py` launcher, 4 native subagents (`agents/`), always-on `rules/AGENTS.md` cost-hierarchy rules, and conditional `rules/tune-triggers.md` rules for in-session self-improvement.

## Citation

```bibtex
@article{xu2026harness2,
  title   = {Harness$^2$: Recursive Agent Harnessing for an Open World},
  author  = {Xu, Ruiyao and Chen, Yanfei and CuiZhu, Zhongying and Dalvi Mishra, Bhavana and Ming, Yifei and Yu, Han and Han, Rujun and Lee, Chen-Yu and Pfister, Tomas},
  journal = {arXiv preprint arXiv:2610.14224},
  year    = {2026},
  url     = {https://arxiv.org/abs/2610.14224}
}
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

Harness² is licensed under [Apache 2.0](LICENSE). Third-party code under
[`third_party/`](third_party/README.md), benchmarks, and datasets retain their
upstream licenses; see
[third-party notices](dependencies/README.md).

## Disclaimer

This is not an officially supported Google product. This project is not eligible
for the [Google Open Source Software Vulnerability Rewards Program](https://bughunters.google.com/open-source-security).
