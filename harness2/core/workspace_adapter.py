# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""WorkspaceTaskAdapter, Evidence Tree Builder & Two-Tier Experience Library for Antigravity."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

from ..substrate.antigravity import (
    ANTIGRAVITY_SURFACE,
    AntigravitySubstrate,
    _text_of,
    discover_transcripts,
    read_trajectory,
)
from . import spec as _spec
from . import tree as HT
from .context import ContextTree, build as build_context_tree
from .library import Library, has_experience
from .spec import BenchmarkAdapter, BenchPrompts, BenchSpec, ChannelSpec, RunView
from .tree import SurfaceSpec, Tree, diff_summary, read_tree, write_tree

for _mode in ("antigravity_workspace", "antigravity_root"):
    if _mode not in _spec.INSTALL_MODES:
        _spec.INSTALL_MODES = (*_spec.INSTALL_MODES, _mode)

if "agy_cli" not in _spec.CHANNELS:
    _spec.CHANNELS = (*_spec.CHANNELS, "agy_cli")


@dataclass(frozen=True)
class BenchmarkSpec(BenchSpec):
    """BenchSpec extension carrying optional base_harness_dir for workspace adapters."""

    channels: dict[str, ChannelSpec] = field(
        default_factory=lambda: {
            "proposer": ChannelSpec("agy_cli", "auto", effort="medium"),
            "selector": ChannelSpec("agy_cli", "auto", effort="medium"),
        }
    )
    base_harness_dir: Path | None = None


setattr(_spec, "BenchmarkSpec", BenchmarkSpec)


WORKSPACE_PROMPTS = BenchPrompts(
    work=(
        "Software engineering and agentic task execution in a Google Antigravity workspace. "
        "The agent inspects repository code, configuration, and user requests, runs tools and "
        "verification commands, and delivers working code changes, scripts, or structured "
        "artifacts that satisfy all user requirements and pass automated verification."
    ),
    domain_word="workspace",
    deliverable_word="solution",
    inv_levers=(
        "- trace tool call failures, command errors, and repetitive retries in the trajectory\n"
        "- extract deterministic checks or repetitive shell operations into `scripts/<name>.py`\n"
        "- use `.agents/hooks.json` or `hooks.json` for lifecycle guards that must run inside "
        "the tool loop without bloating always-on context\n"
        "- delegate high-input, small-output investigations to `.agents/agents/<name>.md`"
    ),
    dom_levers=(
        "- encode recurring domain workflows and file-type procedures as `.agents/skills/<name>/SKILL.md` "
        "with clear trigger lines in `AGENTS.md` or `.agents/rules/`\n"
        "- place targeted subsystem or conditional guardrails in `.agents/rules/<name>.md` "
        "using `trigger: model_decision` to preserve the 24,000-byte per-file cap\n"
        "- record verified repository architecture facts and conventions concisely"
    ),
    yardstick=(
        "Did the run follow workspace conventions, invoke the relevant skills and helper scripts, "
        "avoid repeated tool errors or user corrections, and verify the final solution with tests?"
    ),
    selection_checks=(
        "Prefer the solution that satisfies every requirement stated in the user request, passes "
        "verification commands cleanly, avoids regressions, and leaves the workspace consistent."
    ),
)


_USER_REQ_RX = re.compile(r"<USER_REQUEST>(.*?)</USER_REQUEST>", re.S | re.I)


def _resolve_transcript_file(path_or_dir: Path) -> Path:
    p = Path(path_or_dir)
    if p.is_file():
        return p
    if p.is_dir():
        for cand in (
            p / "transcript.jsonl",
            p / ".system_generated" / "logs" / "transcript.jsonl",
            p / "transcript_full.jsonl",
            p / ".system_generated" / "logs" / "transcript_full.jsonl",
        ):
            if cand.is_file():
                return cand
    return p / "transcript.jsonl"


def _extract_user_messages(transcript_path: Path) -> list[str]:
    t_file = _resolve_transcript_file(transcript_path)
    if not t_file.is_file():
        return []
    messages: list[str] = []
    try:
        raw = t_file.read_text(encoding="utf-8", errors="replace").replace("\x00", "")
    except OSError:
        return []

    for line in raw.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        ev_type = str(obj.get("type", ""))
        source = str(obj.get("source", ""))
        if ev_type == "SYSTEM_MESSAGE" or source == "SYSTEM":
            continue
        if ev_type == "USER_INPUT" or source in ("USER", "USER_EXPLICIT"):
            text = _text_of(obj.get("content") or obj.get("text") or obj.get("message")).strip()
            if not text:
                continue
            req_matches = [m.strip() for m in _USER_REQ_RX.findall(text) if m.strip()]
            if req_matches:
                messages.extend(req_matches)
            else:
                messages.append(text)
    return messages


def _extract_transcript_files_and_summary(transcript_path: Path) -> tuple[list[str], str]:
    t_file = _resolve_transcript_file(transcript_path)
    if not t_file.is_file():
        return [], ""
    touched: list[str] = []
    seen: set[str] = set()
    last_summary = ""
    try:
        raw = t_file.read_text(encoding="utf-8", errors="replace").replace("\x00", "")
    except OSError:
        return [], ""

    for line in raw.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue

        tool_calls: list[dict[str, Any]] = []
        if isinstance(obj.get("tool_calls"), list):
            tool_calls.extend(tc for tc in obj["tool_calls"] if isinstance(tc, dict))
        elif obj.get("type") in ("TOOL_CALL", "tool_call", "CALL_TOOL"):
            tool_calls.append(obj)

        for tc in tool_calls:
            tname = str(tc.get("name") or tc.get("tool") or "")
            args = tc.get("args") if "args" in tc else tc.get("arguments")
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except Exception:
                    args = {}
            if not isinstance(args, dict):
                continue
            if tname in ("write_file", "edit_file", "create_or_update_file", "replace_file_content", "multi_replace_file_content"):
                p_val = args.get("Path") or args.get("TargetFile") or args.get("path") or args.get("file_path")
                if isinstance(p_val, str) and p_val.strip():
                    norm = p_val.strip().replace("\\", "/")
                    if norm not in seen:
                        seen.add(norm)
                        touched.append(norm)

        ev_type = str(obj.get("type", ""))
        if ev_type == "PLANNER_RESPONSE" or obj.get("role") == "assistant":
            c_txt = _text_of(obj.get("content") or obj.get("text") or obj.get("thinking")).strip()
            if c_txt:
                last_summary = c_txt

    return touched, last_summary


def _workspace_git_summary(workspace: Path) -> str:
    """Return concise Markdown with git status --short and git diff --stat if in a git repo."""
    if not (workspace / ".git").exists():
        return ""
    sections: list[str] = []
    try:
        st = subprocess.run(
            ["git", "status", "--short"],
            cwd=str(workspace),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if st.returncode == 0 and st.stdout.strip():
            sections.append("```text\n" + st.stdout.strip() + "\n```")
    except Exception:
        pass
    try:
        df = subprocess.run(
            ["git", "diff", "--stat"],
            cwd=str(workspace),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if df.returncode == 0 and df.stdout.strip():
            sections.append("```text\n" + df.stdout.strip() + "\n```")
    except Exception:
        pass
    if not sections:
        return ""
    return "## Workspace Git Status\n" + "\n\n".join(sections)


class WorkspaceTaskAdapter:
    """BenchmarkAdapter bridging a live Antigravity workspace and session transcripts."""

    def __init__(
        self,
        workspace: Path | str,
        *,
        session_paths: Sequence[Path | str] = (),
        domain: str = "general",
        task_id: str = "workspace-task",
        task_text: str = "",
        test_cmd: str = "",
        runs_root: Path | str | None = None,
        run_agy: bool = False,
        brain_dir: Path | str | None = None,
        effort: str = "medium",
        timeout: int = 300,
    ) -> None:
        self.workspace = Path(workspace).resolve()
        self.session_paths: list[Path] = [Path(p) for p in session_paths]
        self.domain = domain or "general"
        self.task_id = task_id or "workspace-task"
        self.task_text = task_text or ""
        self.test_cmd = test_cmd or ""
        self.run_agy = bool(run_agy)
        self.brain_dir = Path(brain_dir).resolve() if brain_dir is not None else None
        self.effort = effort or "medium"
        self.timeout = int(timeout)
        self.runs_root = (
            Path(runs_root).resolve()
            if runs_root is not None
            else (self.workspace / ".superpowers" / "harness2-runs")
        )

        self.substrate = AntigravitySubstrate(
            runs_root=self.runs_root,
            run_agy=self.run_agy,
            workspace_root=self.workspace,
            effort=self.effort,
        )
        channel = ChannelSpec(
            kind="agy_cli",
            model="auto",
            effort=self.effort,
            timeout=self.timeout,
        )
        self.spec = BenchmarkSpec(
            name="antigravity_workspace",
            runs_root=self.runs_root,
            install_mode="antigravity_workspace",
            prompts=WORKSPACE_PROMPTS,
            channels={"proposer": channel, "selector": channel},
            domain_word="workspace",
            allow_subagents=True,
            state_deliverable=True,
            base_harness_dir=self.workspace,
        )

    def _effective_session_paths(self) -> list[Path]:
        if self.session_paths:
            return list(self.session_paths)
        return discover_transcripts(brain_dir=self.brain_dir, workspace_path=self.workspace)

    def tasks(self, split: str | None = None) -> dict[str, list[str]] | list[str]:
        if split is None:
            return {self.domain: [self.task_id]}
        return [self.task_id]

    def domain_of(self, task_id: str) -> str:
        return self.domain

    def task_prompt(self, task_id: str = "") -> str:
        if self.task_text.strip():
            return self.task_text
        extracted: list[str] = []
        for idx, sp in enumerate(self._effective_session_paths(), 1):
            msgs = _extract_user_messages(sp)
            if msgs:
                header = f"### Session {idx}\n" if len(self.session_paths) > 1 else ""
                body = "\n\n".join(msgs)
                extracted.append(f"{header}{body}")
        if extracted:
            return "\n\n---\n\n".join(extracted)
        return (
            f"Optimize the Antigravity workspace harness for domain '{self.domain}' "
            f"(task '{task_id or self.task_id}')."
        )

    def task_files(self, task_id: str = "") -> Path | None:
        return None

    def base_tree(self, domain: str | None = None) -> Tree:
        del domain
        tree = read_tree(ANTIGRAVITY_SURFACE, self.workspace)
        if "AGENTS.md" not in tree:
            tree["AGENTS.md"] = ""
        return tree

    def base_harness(self) -> Path:
        dest = self.runs_root / "_base_harness"
        write_tree(ANTIGRAVITY_SURFACE, self.base_tree(), dest, stubs=False)
        return dest

    def validate_tree(self, tree: dict[str, str]) -> None:
        HT.validate(
            ANTIGRAVITY_SURFACE,
            tree,
            allow_subagents=self.spec.allow_subagents,
            reserved_scripts=HT.RESERVED_SCRIPTS | self.spec.reserved_scripts,
        )

    def execute(
        self,
        task_id: str,
        harness: Tree | Path | None = None,
        run_ids: list[str] | tuple[str, ...] | str = ("run1",),
        *,
        label: str = "",
        timeout: int | None = None,
        task_prompt: str | None = None,
        test_cmd: str | None = None,
        effort: str | None = None,
    ) -> list[RunView] | Path:
        single_mode = isinstance(run_ids, str)
        rid_list = [run_ids] if isinstance(run_ids, str) else list(run_ids)

        tmp_stage: Path | None = None
        try:
            if isinstance(harness, Mapping):
                tmp_stage = Path(tempfile.mkdtemp(prefix="ws-adapter-tree-"))
                write_tree(ANTIGRAVITY_SURFACE, dict(harness), tmp_stage, stubs=False)
                tree_dir = tmp_stage
            elif isinstance(harness, (str, Path)):
                tree_dir = Path(harness)
                if not (tree_dir / "AGENTS.md").exists() and not (tree_dir / ".agents").is_dir():
                    (tree_dir / "AGENTS.md").parent.mkdir(parents=True, exist_ok=True)
                    (tree_dir / "AGENTS.md").write_text("", encoding="utf-8")
            else:
                tmp_stage = Path(tempfile.mkdtemp(prefix="ws-adapter-base-"))
                write_tree(ANTIGRAVITY_SURFACE, self.base_tree(), tmp_stage, stubs=False)
                tree_dir = tmp_stage

            ctx: dict[str, str] = {
                "effort": effort or self.effort,
            }
            resolved_prompt = (
                task_prompt if task_prompt is not None else self.task_prompt(task_id)
            )
            eff_test_cmd = test_cmd if test_cmd is not None else self.test_cmd
            if self.run_agy or task_prompt is not None:
                ctx["task_prompt"] = resolved_prompt
                ctx["run_agy"] = "1"
            if eff_test_cmd:
                ctx["test_cmd"] = eff_test_cmd

            install = self.substrate.materialise(tree_dir, self.spec, ctx)
            try:
                dirs = self.substrate.execute(
                    task_id,
                    install,
                    rid_list,
                    timeout=int(timeout or self.timeout),
                )
            finally:
                shutil.rmtree(install.staging_dir, ignore_errors=True)

            if not self.run_agy and task_prompt is None:
                for rdir in dirs:
                    t_file = rdir / "transcript.jsonl"
                    if not t_file.is_file():
                        steps = [
                            {"step_index": 0, "type": "USER_INPUT", "content": resolved_prompt},
                            {
                                "step_index": 1,
                                "type": "PLANNER_RESPONSE",
                                "content": "Staged workspace harness in dry-run mode.",
                            },
                        ]
                        t_file.write_text(
                            "\n".join(json.dumps(s, ensure_ascii=False) for s in steps) + "\n",
                            encoding="utf-8",
                        )
        finally:
            if tmp_stage is not None:
                shutil.rmtree(tmp_stage, ignore_errors=True)

        if single_mode:
            return dirs[0]
        return [
            self.inspect_run(task_id, rdir, label=label or rid)
            for rid, rdir in zip(rid_list, dirs)
        ]

    def produced_files(self, run_dir: Path) -> list[str]:
        run_path = Path(run_dir)
        files, _ = _extract_transcript_files_and_summary(run_path)
        seen = set(files)
        if run_path.is_dir() and (run_path / "test_result.json").is_file():
            if "test_result.json" not in seen:
                files.append("test_result.json")
        return files

    def render_deliverable(self, run_dir: Path) -> str:
        run_path = Path(run_dir)
        parts: list[str] = []

        if run_path.is_dir() and (run_path / "test_result.json").is_file():
            try:
                tr = json.loads((run_path / "test_result.json").read_text(encoding="utf-8", errors="replace"))
                if isinstance(tr, dict):
                    parts.append(
                        "## Test Result\n"
                        f"- ok: {tr.get('ok')}\n"
                        f"- returncode: {tr.get('returncode')}\n"
                        f"- stdout: {str(tr.get('stdout') or '').strip()}\n"
                        f"- stderr: {str(tr.get('stderr') or '').strip()}"
                    )
            except Exception:
                pass

        touched, last_summary = _extract_transcript_files_and_summary(run_path)
        if touched:
            parts.append("## Produced Files\n" + "\n".join(f"- `{p}`" for p in touched))
        if last_summary:
            parts.append("## Deliverable Summary\n" + last_summary)

        git_summary = _workspace_git_summary(self.workspace)
        if git_summary:
            parts.append(git_summary)

        if not parts:
            traj = self.trajectory(run_path, obs_trunc=10_000)
            if traj and not traj.startswith("(failed to read"):
                parts.append("## Trajectory Summary\n" + traj[:4000])

        return "\n\n".join(parts).strip() or "(no deliverable produced)"

    def deliverable_text(self, run_dir: Path) -> str:
        return self.render_deliverable(Path(run_dir))

    def deliverable_files(self, run_dir: Path) -> dict[str, str]:
        del run_dir
        return {}

    def delivered(self, run_dir: Path) -> bool:
        p = Path(run_dir)
        stream_path = _resolve_transcript_file(p)
        if stream_path.is_file():
            return True
        if p.is_dir() and (p / "test_result.json").is_file():
            return True
        return bool(self.produced_files(p))

    def trajectory(self, run_dir: Path, *, obs_trunc: int = 50_000) -> str:
        return read_trajectory(
            _resolve_transcript_file(Path(run_dir)),
            obs_trunc=obs_trunc,
            max_chars=max(obs_trunc, self.spec.obs_trunc),
        )

    def score(self, run_dir: Path, task_id: str = "") -> dict | None:
        del task_id
        tr_file = Path(run_dir) / "test_result.json"
        if not tr_file.is_file():
            return None
        try:
            tr = json.loads(tr_file.read_text(encoding="utf-8", errors="replace"))
            ok = bool(tr.get("ok"))
            return {"n_passed": 1 if ok else 0, "n_criteria": 1, "all_pass": ok}
        except Exception:
            return None

    def inspect_run(self, task_id: str, run_dir: Path | str, *, label: str = "") -> RunView:
        del task_id
        rpath = Path(run_dir)
        stream_path = _resolve_transcript_file(rpath)
        prod_files = self.produced_files(rpath)
        ok = rpath.exists() or stream_path.is_file()
        error = ""
        if rpath.is_dir() and (rpath / "test_result.json").is_file():
            try:
                tr = json.loads((rpath / "test_result.json").read_text(encoding="utf-8", errors="replace"))
                if isinstance(tr, dict) and not tr.get("ok", True):
                    error = str(tr.get("stderr") or f"test failed (rc={tr.get('returncode')})")[:400]
            except Exception:
                pass

        eff_label = label or rpath.name
        rv = RunView(
            label=eff_label,
            run_id=eff_label,
            run_dir=rpath,
            ok=ok,
            delivered=self.delivered(rpath),
            error=error,
        )
        rv.stream_path = stream_path  # type: ignore[attr-defined]
        rv.produced_files = prod_files  # type: ignore[attr-defined]
        rv.render_deliverable = lambda _rp=rpath: self.render_deliverable(_rp)  # type: ignore[attr-defined]
        return rv

    def build_evidence_context(
        self,
        dest: Path | str,
        *,
        library_dir: Path | None = None,
        pool: Sequence[tuple[str, Path, RunView | None]] = (),
        decisions: Mapping[str, str] | None = None,
    ) -> ContextTree:
        sess_paths = self._effective_session_paths()
        base_rollouts = [
            self.inspect_run(self.task_id, sp, label=f"base{i}")
            for i, sp in enumerate(sess_paths, 1)
        ]
        staged_harness_dir = Path(tempfile.mkdtemp(prefix="ws-evidence-harness-"))
        try:
            write_tree(ANTIGRAVITY_SURFACE, self.base_tree(), staged_harness_dir, stubs=False)
            return build_context_tree(
                dest,
                self,
                self.task_id,
                rollouts=base_rollouts,
                harness_dir=staged_harness_dir,
                library_dir=library_dir,
                pool=pool,
                decisions=decisions,
            )
        finally:
            shutil.rmtree(staged_harness_dir, ignore_errors=True)


def _format_edits_block(
    surface: SurfaceSpec,
    base_tree: Tree,
    adopted_tree: Tree,
    *,
    evidence: str,
    verdict: str,
) -> str:
    diff = diff_summary(surface, base_tree, adopted_tree)
    entries: list[str] = []
    for rel in diff["added"]:
        entries.append(
            f"component: {rel}\n"
            f"change: added ({len(adopted_tree.get(rel, ''))} chars)\n"
            f"observed: {evidence}\n"
            f"verdict: {verdict}"
        )
    for rel in diff["modified"]:
        entries.append(
            f"component: {rel}\n"
            f"change: modified ({len(base_tree.get(rel, ''))} -> {len(adopted_tree.get(rel, ''))} chars)\n"
            f"observed: {evidence}\n"
            f"verdict: {verdict}"
        )
    for rel in diff["removed"]:
        entries.append(
            f"component: {rel}\n"
            f"change: removed\n"
            f"observed: {evidence}\n"
            f"verdict: {verdict}"
        )
    if not entries:
        entries.append(
            f"component: (none)\n"
            f"change: no file changes\n"
            f"observed: {evidence}\n"
            f"verdict: {verdict}"
        )
    return "\n\n".join(entries)


def record_workspace_experience(
    surface: SurfaceSpec,
    library_root: Path | str,
    domain: str,
    case_id: str,
    base_tree: Tree,
    adopted_tree: Tree,
    *,
    cue: str,
    lesson: str,
    evidence: str,
    verdict: str = "helped",
    confidence: str = "high",
    why: str = "",
) -> Path | None:
    """Record an adopted workspace harness and its transferable lesson into a Library."""
    exp_dict = {
        "cue": cue,
        "lesson": lesson,
        "evidence": evidence,
        "confidence": confidence,
    }
    if not has_experience(exp_dict):
        return None
    exp_dict["edits"] = _format_edits_block(
        surface,
        base_tree,
        adopted_tree,
        evidence=evidence,
        verdict=verdict,
    )
    lib = Library(root=Path(library_root), domain=domain, surface=surface)
    return lib.add(
        case_id,
        adopted_tree,
        why=why or lesson,
        label="adopted",
        run_id=case_id,
        experience=exp_dict,
    )


def stage_merged_library(
    surface: SurfaceSpec,
    domain: str,
    project_lib_root: Path | str,
    global_lib_root: Path | str,
    staging_root: Path | str,
) -> Path | None:
    """Merge global and project Experience Libraries for `domain` into `staging_root`.

    Project entries override global entries on `case_id` collision. Returns None when both
    libraries have no entries for `domain`.
    """
    global_lib = Library(root=Path(global_lib_root), domain=domain, surface=surface)
    project_lib = Library(root=Path(project_lib_root), domain=domain, surface=surface)

    global_entries = global_lib.entries()
    project_entries = project_lib.entries()
    if not global_entries and not project_entries:
        return None

    staging_lib = Library(root=Path(staging_root), domain=domain, surface=surface)
    shutil.rmtree(staging_lib.dir, ignore_errors=True)
    harnesses_dst = staging_lib.dir / "harnesses"
    harnesses_dst.mkdir(parents=True, exist_ok=True)

    for entry_name in global_entries:
        src = global_lib.dir / "harnesses" / entry_name
        dst = harnesses_dst / entry_name
        if src.is_dir():
            shutil.copytree(src, dst, dirs_exist_ok=True)

    for entry_name in project_entries:
        src = project_lib.dir / "harnesses" / entry_name
        dst = harnesses_dst / entry_name
        if src.is_dir():
            if dst.exists():
                shutil.rmtree(dst, ignore_errors=True)
            shutil.copytree(src, dst, dirs_exist_ok=True)

    staging_lib.rebuild_index()
    return staging_lib.context_dir()


__all__ = [
    "BenchmarkSpec",
    "WORKSPACE_PROMPTS",
    "WorkspaceTaskAdapter",
    "record_workspace_experience",
    "stage_merged_library",
]
