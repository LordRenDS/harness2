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

"""Unified harness2-tune CLI for Antigravity workspace harness adaptation and quota gating."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from ..cli import inspect as _inspect_cli
from ..core import context, prompts, recursion, selection
from ..core import tree as HT
from ..core.library import Library, has_experience
from ..core.proposer import ChannelSpec, Proposer
from ..core.spec import RunView
from ..core.workspace_adapter import (
    WORKSPACE_PROMPTS,
    WorkspaceTaskAdapter,
    record_workspace_experience,
    stage_merged_library,
)
from ..substrate.antigravity import (
    ANTIGRAVITY_SURFACE,
    AntigravitySubstrate,
    discover_full_harness,
    discover_transcripts,
    read_trajectory,
)

inspect_workspace = getattr(_inspect_cli, "inspect_workspace", _inspect_cli.inspect_session)
run_select = getattr(selection, "select", selection.run_selection)
_DOMAIN_KEYWORD_MAP = getattr(_inspect_cli, "_DOMAIN_KEYWORD_MAP", {})


def _infer_domain(inspection: dict[str, Any], task_text: str = "") -> str:
    """Auto-detect domain from inspection defects, trajectory, and task text."""
    scores: dict[str, int] = {}

    defect_chunks: list[str] = []
    for d in inspection.get("defects", []):
        if not isinstance(d, dict) or d.get("type") == "missing_transcript":
            continue
        defect_chunks.append(
            " ".join(
                str(d.get(k) or "")
                for k in ("type", "tool", "message", "matched_pattern", "stderr", "stdout")
            )
        )
        t_args = d.get("tool_args")
        if t_args:
            defect_chunks.append(
                json.dumps(t_args) if isinstance(t_args, dict) else str(t_args)
            )

    defect_text = " ".join(defect_chunks).lower()
    traj_text = (
        str(inspection.get("trajectory_summary", {}).get("trajectory") or "")
        + " "
        + (task_text or "")
    ).lower()

    defect_tokens = set(re.findall(r"[a-z0-9_.-]+", defect_text))
    traj_tokens = set(re.findall(r"[a-z0-9_.-]+", traj_text))

    for domain, keywords in _DOMAIN_KEYWORD_MAP.items():
        score = 0
        for kw in keywords:
            kw_low = kw.lower()
            if " " in kw_low:
                if kw_low in defect_text:
                    score += 3
                elif kw_low in traj_text:
                    score += 1
            else:
                if kw_low in defect_tokens or kw_low in defect_text:
                    score += 3
                elif kw_low in traj_tokens:
                    score += 1
        if score > 0:
            scores[domain] = score

    if not scores:
        return "general"
    return max(scores.items(), key=lambda item: item[1])[0]


def _resolve_tune_dirs(context_dir_arg: str | Path) -> tuple[Path, Path, Path, Path]:
    """Resolve (out_dir, context_dir, base_harness_dir, harness_dir) from --context-dir."""
    p = Path(context_dir_arg).expanduser().resolve()
    if (p / "context" / "harness").is_dir() or (p / "base_harness").is_dir():
        out_dir = p
        ctx_dir = p / "context"
        base_dir = p / "base_harness"
        harness_dir = ctx_dir / "harness"
    elif p.name == "context" or (p / "harness").is_dir():
        out_dir = p.parent
        ctx_dir = p
        base_dir = out_dir / "base_harness"
        harness_dir = ctx_dir / "harness"
    elif p.name == "harness" and p.parent.name == "context":
        ctx_dir = p.parent
        out_dir = ctx_dir.parent
        base_dir = out_dir / "base_harness"
        harness_dir = p
    else:
        out_dir = p
        ctx_dir = p / "context"
        base_dir = p / "base_harness"
        harness_dir = ctx_dir / "harness" if (ctx_dir / "harness").is_dir() else p
    return out_dir, ctx_dir, base_dir, harness_dir


def _map_rel_for_scope(rel: str, scope: str) -> str:
    """Map an Antigravity workspace-relative path to target scope ('project' or 'global')."""
    norm = HT.normalize_rel(rel)
    if scope == "global" and norm.startswith(".agents/"):
        return norm[len(".agents/") :]
    return norm


def _emit(payload: dict[str, Any], as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, indent=2, default=str))
        return
    status = "OK" if payload.get("ok") else "BLOCKED/FAILED"
    print(f"=== harness2-tune [{status}] ===")
    if payload.get("quota_gate_blocked"):
        print(f"Quota Gate: BLOCKED (estimated sessions: {payload.get('estimated_sessions')})")
        print(f"Message:    {payload.get('message')}")
        return
    if "error" in payload and payload["error"]:
        print(f"Error: {payload['error']}")
    for key in ("out_dir", "context_dir", "domain", "scope", "target_root", "experience_dir", "run_dir"):
        if key in payload and payload[key] is not None:
            print(f"{key}: {payload[key]}")
    if "missions" in payload and isinstance(payload["missions"], dict):
        print("Missions:")
        for m_name, m_path in payload["missions"].items():
            print(f"  - {m_name}: {m_path}")
    if "diff" in payload and isinstance(payload["diff"], dict):
        d = payload["diff"]
        print(
            f"Diff: +{len(d.get('added', []))} added, "
            f"~{len(d.get('modified', []))} modified, "
            f"-{len(d.get('removed', []))} removed"
        )


def cmd_prepare(args: argparse.Namespace) -> int:
    ws_path = Path(args.workspace).expanduser().resolve()
    out_dir = (
        Path(args.out_dir).expanduser().resolve()
        if args.out_dir
        else (ws_path / ".superpowers" / "harness2-tune" / "active")
    )
    project_lib = (
        Path(args.project_lib).expanduser().resolve()
        if args.project_lib
        else (ws_path / ".agents" / "library")
    )
    global_lib = (
        Path(args.global_lib).expanduser().resolve()
        if args.global_lib
        else (Path.home() / ".gemini" / "config" / "harness-library")
    )

    inspection = inspect_workspace(
        workspace=ws_path,
        session_id=args.session_id,
        transcript=args.transcript,
        history=args.history,
        test_cmd=args.test_cmd,
        brain_dir=args.brain_dir,
    )

    domain = (
        args.domain.strip()
        if (args.domain and args.domain.strip())
        else _infer_domain(inspection, args.task or "")
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    staged_lib_dir = stage_merged_library(
        ANTIGRAVITY_SURFACE,
        domain,
        project_lib,
        global_lib,
        out_dir / "_staged_library",
    )
    library_entries: list[str] = []
    if staged_lib_dir is not None and (staged_lib_dir / "harnesses").is_dir():
        library_entries = sorted(
            p.name for p in (staged_lib_dir / "harnesses").iterdir() if p.is_dir()
        )

    session_paths = [
        Path(s["transcript_path"])
        for s in inspection.get("sessions", [])
        if isinstance(s, dict) and s.get("transcript_path")
    ]

    adapter = WorkspaceTaskAdapter(
        ws_path,
        session_paths=session_paths,
        domain=domain,
        task_text=args.task or "",
        test_cmd=args.test_cmd or "",
        runs_root=out_dir / "runs",
        brain_dir=args.brain_dir,
    )

    base_harness_dir = out_dir / "base_harness"
    shutil.rmtree(base_harness_dir, ignore_errors=True)
    HT.write_tree(ANTIGRAVITY_SURFACE, adapter.base_tree(), base_harness_dir, stubs=False)

    context_dir = out_dir / "context"
    ctx_tree = adapter.build_evidence_context(context_dir, library_dir=staged_lib_dir)

    missions_map = {
        "INV": (
            out_dir / "MISSION_INV.md",
            context.mission(
                ctx_tree,
                job=prompts.propose(adapter.spec.prompts, "INV", ANTIGRAVITY_SURFACE),
            ),
        ),
        "DOM": (
            out_dir / "MISSION_DOM.md",
            context.mission(
                ctx_tree,
                job=prompts.propose(adapter.spec.prompts, "DOM", ANTIGRAVITY_SURFACE),
            ),
        ),
        "AGGREGATE": (
            out_dir / "MISSION_AGGREGATE.md",
            context.mission(
                ctx_tree,
                job=prompts.aggregate(adapter.spec.prompts, ANTIGRAVITY_SURFACE),
            ),
        ),
        "EXPERIENCE": (
            out_dir / "MISSION_EXPERIENCE.md",
            context.mission(
                ctx_tree,
                job=prompts.experience(adapter.spec.prompts),
            ),
        ),
    }

    missions_out: dict[str, str] = {}
    for m_key, (m_path, m_body) in missions_map.items():
        m_path.write_text(m_body, encoding="utf-8")
        missions_out[m_key] = str(m_path)

    (out_dir / "tune_meta.json").write_text(
        json.dumps(
            {
                "domain": domain,
                "workspace": str(ws_path),
                "session_id": inspection.get("session_id"),
                "library_entries": library_entries,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    payload = {
        "ok": True,
        "out_dir": str(out_dir),
        "context_dir": str(context_dir),
        "base_harness_dir": str(base_harness_dir),
        "domain": domain,
        "missions": missions_out,
        "inspection": inspection,
        "library_entries": library_entries,
    }
    _emit(payload, args.json)
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    ws_path = Path(args.workspace).expanduser().resolve()
    out_dir, _ctx_dir, base_dir, harness_dir = _resolve_tune_dirs(args.context_dir)

    base_tree = (
        HT.read_tree(ANTIGRAVITY_SURFACE, base_dir)
        if base_dir.is_dir()
        else HT.read_tree(ANTIGRAVITY_SURFACE, ws_path)
    )
    rejected: list[str] = []
    proposed_tree = HT.read_tree(ANTIGRAVITY_SURFACE, harness_dir, rejected=rejected)

    autotriggered: list[str] = []
    if args.autotrigger:
        autotriggered = HT.autotrigger(ANTIGRAVITY_SURFACE, proposed_tree)
        if autotriggered:
            HT.write_tree(ANTIGRAVITY_SURFACE, proposed_tree, harness_dir, stubs=False)

    validation_ok = True
    validation_info: dict[str, Any] = {}
    try:
        census = HT.validate(ANTIGRAVITY_SURFACE, proposed_tree)
        if rejected:
            raise ValueError(
                f"Off-surface files present in harness directory: {', '.join(sorted(rejected))}"
            )
        validation_info = dict(census)
    except ValueError as exc:
        validation_ok = False
        validation_info = {
            "errors": [e.strip() for e in str(exc).split("|") if e.strip()],
            "message": str(exc),
        }

    diff = HT.diff_summary(ANTIGRAVITY_SURFACE, base_tree, proposed_tree)

    test_ok = True
    test_result: dict[str, Any] | None = None
    if args.test_cmd:
        try:
            proc = subprocess.run(
                args.test_cmd,
                shell=True,
                cwd=str(ws_path),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=120,
            )
            test_ok = proc.returncode == 0
            test_result = {
                "cmd": args.test_cmd,
                "exit_code": proc.returncode,
                "returncode": proc.returncode,
                "stdout": proc.stdout,
                "stderr": proc.stderr,
                "passed": test_ok,
                "ok": test_ok,
            }
        except subprocess.TimeoutExpired as exc:
            test_ok = False
            test_result = {
                "cmd": args.test_cmd,
                "exit_code": -1,
                "returncode": -1,
                "stdout": exc.stdout or "",
                "stderr": f"Command timed out after {exc.timeout}s",
                "passed": False,
                "ok": False,
            }
        except Exception as exc:
            test_ok = False
            test_result = {
                "cmd": args.test_cmd,
                "exit_code": -1,
                "returncode": -1,
                "stdout": "",
                "stderr": str(exc),
                "passed": False,
                "ok": False,
            }

    overall_ok = validation_ok and test_ok
    payload = {
        "ok": overall_ok,
        "validation": validation_info,
        "diff": diff,
        "test_result": test_result,
        "autotriggered": autotriggered,
        "out_dir": str(out_dir),
    }
    _emit(payload, args.json)
    return 0 if overall_ok else 1


def cmd_probe(args: argparse.Namespace) -> int:
    if not args.approve_quota:
        payload = {
            "ok": False,
            "quota_gate_blocked": True,
            "estimated_sessions": 1,
            "effort": args.effort,
            "timeout": args.timeout,
            "message": (
                "Background agy.exe probe requires explicit user confirmation. "
                "Ask the user and re-run with --approve-quota."
            ),
        }
        _emit(payload, args.json)
        return 2

    ws_path = Path(args.workspace).expanduser().resolve()
    out_dir, ctx_dir, base_dir, harness_dir = _resolve_tune_dirs(args.context_dir)
    base_tree = (
        HT.read_tree(ANTIGRAVITY_SURFACE, base_dir)
        if base_dir.is_dir()
        else HT.read_tree(ANTIGRAVITY_SURFACE, ws_path)
    )
    rejected: list[str] = []
    proposed_tree = HT.read_tree(ANTIGRAVITY_SURFACE, harness_dir, rejected=rejected)

    try:
        HT.validate(ANTIGRAVITY_SURFACE, proposed_tree)
        if rejected:
            raise ValueError(
                f"Off-surface files present in harness directory: {', '.join(sorted(rejected))}"
            )
    except ValueError as exc:
        payload = {
            "ok": False,
            "quota_gate_blocked": False,
            "error": str(exc),
        }
        _emit(payload, args.json)
        return 1

    task_prompt = args.task_prompt
    if not task_prompt:
        task_md = ctx_dir / "task.md"
        if task_md.is_file():
            task_prompt = task_md.read_text(encoding="utf-8", errors="replace").strip()
        else:
            task_prompt = "Execute the workspace task and verify all requirements."

    adapter = WorkspaceTaskAdapter(
        ws_path,
        task_id="probe",
        task_text=task_prompt,
        test_cmd=args.test_cmd or "",
        runs_root=out_dir / "probe_runs",
        run_agy=True,
        effort=args.effort,
        timeout=args.timeout,
    )

    probe_id = getattr(args, "run_id", None) or f"probe-{int(time.time() * 1000)}"
    exec_res = adapter.execute(
        "probe",
        proposed_tree,
        [probe_id],
        label=probe_id,
        timeout=args.timeout,
        task_prompt=task_prompt,
        test_cmd=args.test_cmd,
        effort=args.effort,
    )
    if isinstance(exec_res, list) and exec_res:
        first = exec_res[0]
        run_dir = Path(first.run_dir) if isinstance(first, RunView) else Path(first)
    elif isinstance(exec_res, RunView):
        run_dir = Path(exec_res.run_dir)
    else:
        run_dir = Path(exec_res)

    t_file = run_dir / "transcript.jsonl" if (run_dir / "transcript.jsonl").is_file() else run_dir
    traj = read_trajectory(t_file)

    test_result: dict[str, Any] | None = None
    tr_path = run_dir / "test_result.json"
    if tr_path.is_file():
        try:
            test_result = json.loads(tr_path.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            test_result = None

    diff = HT.diff_summary(ANTIGRAVITY_SURFACE, base_tree, proposed_tree)
    payload = {
        "ok": True,
        "quota_gate_blocked": False,
        "sessions_used": 1,
        "run_dir": str(run_dir),
        "trajectory": traj,
        "test_result": test_result,
        "diff": diff,
    }
    _emit(payload, args.json)
    return 0


def _resolve_domain(args: argparse.Namespace, out_dir: Path) -> str:
    domain = getattr(args, "domain", None)
    if domain:
        return domain
    meta_file = out_dir / "tune_meta.json"
    if meta_file.is_file():
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8", errors="replace"))
            domain = meta.get("domain")
        except Exception:
            pass
    return domain or "general"


def cmd_apply(args: argparse.Namespace) -> int:
    ws_path = Path(args.workspace).expanduser().resolve()
    out_dir, _ctx_dir, base_dir, harness_dir = _resolve_tune_dirs(args.context_dir)

    base_tree = (
        HT.read_tree(ANTIGRAVITY_SURFACE, base_dir)
        if base_dir.is_dir()
        else HT.read_tree(ANTIGRAVITY_SURFACE, ws_path)
    )
    rejected: list[str] = []
    proposed_tree = HT.read_tree(ANTIGRAVITY_SURFACE, harness_dir, rejected=rejected)

    try:
        HT.validate(ANTIGRAVITY_SURFACE, proposed_tree)
        if rejected:
            raise ValueError(
                f"Off-surface files present in harness directory: {', '.join(sorted(rejected))}"
            )
    except ValueError as exc:
        payload = {"ok": False, "error": str(exc)}
        _emit(payload, args.json)
        return 1

    diff = HT.diff_summary(ANTIGRAVITY_SURFACE, base_tree, proposed_tree)

    if args.scope == "project":
        target_root = ws_path
    else:
        target_root = Path(args.global_config_dir).expanduser().resolve()

    warnings: list[str] = []
    if args.scope == "global":
        global_scripts = [
            rel for rel in (diff["added"] + diff["modified"]) if rel.startswith("scripts/")
        ]
        if global_scripts:
            warnings.append(
                "Antigravity does not auto-load scripts/ from global config; consider placing "
                f"them under skills/<name>/scripts/: {', '.join(global_scripts)}"
            )

    target_paths = [
        str(target_root / _map_rel_for_scope(rel, args.scope))
        for rel in (diff["added"] + diff["modified"])
    ]
    if getattr(args, "dry_run", False):
        payload = {
            "ok": True,
            "dry_run": True,
            "scope": args.scope,
            "target_root": str(target_root),
            "target_paths": target_paths,
            "diff": diff,
            "warnings": warnings,
            "experience_dir": None,
        }
        _emit(payload, args.json)
        return 0

    target_root.mkdir(parents=True, exist_ok=True)

    for rel in diff["added"] + diff["modified"]:
        mapped = _map_rel_for_scope(rel, args.scope)
        dst = target_root / mapped
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(proposed_tree[rel], encoding="utf-8")

    for rel in diff["removed"]:
        mapped = _map_rel_for_scope(rel, args.scope)
        dst = target_root / mapped
        if dst.is_file():
            dst.unlink()

    domain = _resolve_domain(args, out_dir)
    case_id = args.case_id or f"tune-{int(time.time())}"
    exp_dir: Path | None = None
    if args.cue and args.lesson and args.evidence:
        lib_root = (
            (
                Path(args.project_lib).expanduser().resolve()
                if args.project_lib
                else (ws_path / ".agents" / "library")
            )
            if args.scope == "project"
            else Path(args.global_lib).expanduser().resolve()
        )
        exp_dir = record_workspace_experience(
            ANTIGRAVITY_SURFACE,
            lib_root,
            domain,
            case_id,
            base_tree,
            proposed_tree,
            cue=args.cue,
            lesson=args.lesson,
            evidence=args.evidence,
            verdict=args.verdict,
            confidence=args.confidence,
            why=args.why or "",
        )

    payload = {
        "ok": True,
        "dry_run": False,
        "scope": args.scope,
        "target_root": str(target_root),
        "target_paths": target_paths,
        "diff": diff,
        "warnings": warnings,
        "experience_dir": str(exp_dir) if exp_dir else None,
    }
    _emit(payload, args.json)
    return 0


def cmd_record(args: argparse.Namespace) -> int:
    ws_path = Path(args.workspace).expanduser().resolve()
    out_dir, _ctx_dir, base_dir, harness_dir = _resolve_tune_dirs(args.context_dir)

    if not (args.cue.strip() and args.lesson.strip() and args.evidence.strip()):
        payload = {
            "ok": False,
            "error": "record requires non-empty --cue, --lesson, and --evidence.",
        }
        _emit(payload, args.json)
        return 1

    base_tree = (
        HT.read_tree(ANTIGRAVITY_SURFACE, base_dir)
        if base_dir.is_dir()
        else HT.read_tree(ANTIGRAVITY_SURFACE, ws_path)
    )
    rejected: list[str] = []
    proposed_tree = HT.read_tree(ANTIGRAVITY_SURFACE, harness_dir, rejected=rejected)
    try:
        HT.validate(ANTIGRAVITY_SURFACE, proposed_tree)
        if rejected:
            raise ValueError(
                f"Off-surface files present in harness directory: {', '.join(sorted(rejected))}"
            )
    except ValueError as exc:
        payload = {"ok": False, "error": str(exc)}
        _emit(payload, args.json)
        return 1

    domain = _resolve_domain(args, out_dir)
    case_id = args.case_id or f"record-{int(time.time())}"
    lib_root = (
        (
            Path(args.project_lib).expanduser().resolve()
            if args.project_lib
            else (ws_path / ".agents" / "library")
        )
        if args.scope == "project"
        else Path(args.global_lib).expanduser().resolve()
    )
    exp_dir = record_workspace_experience(
        ANTIGRAVITY_SURFACE,
        lib_root,
        domain,
        case_id,
        base_tree,
        proposed_tree,
        cue=args.cue.strip(),
        lesson=args.lesson.strip(),
        evidence=args.evidence.strip(),
        verdict=args.verdict,
        confidence=args.confidence,
        why=args.why or "",
    )
    payload = {
        "ok": True,
        "scope": args.scope,
        "domain": domain,
        "case_id": case_id,
        "verdict": args.verdict,
        "experience_dir": str(exp_dir) if exp_dir else None,
    }
    _emit(payload, args.json)
    return 0


def _collect_select_candidates(
    args: argparse.Namespace,
    out_dir: Path,
    adapter: WorkspaceTaskAdapter,
) -> dict[str, RunView]:
    candidates: dict[str, RunView] = {}
    raw_items: list[str] = []
    for entry in getattr(args, "candidates", None) or []:
        raw_items.extend(part.strip() for part in str(entry).split(",") if part.strip())

    if raw_items:
        for item in raw_items:
            if "=" in item:
                label, p_str = item.split("=", 1)
                label = label.strip()
                p = Path(p_str.strip()).expanduser().resolve()
            else:
                p = Path(item).expanduser().resolve()
                label = p.name
            candidates[label] = adapter.inspect_run("probe", p, label=label)
        return candidates

    probe_root = out_dir / "probe_runs" / "probe"
    if probe_root.is_dir():
        for child in sorted(probe_root.iterdir()):
            if child.is_dir():
                candidates[child.name] = adapter.inspect_run("probe", child, label=child.name)
    return candidates


def cmd_select(args: argparse.Namespace) -> int:
    ws_path = Path(args.workspace).expanduser().resolve()
    out_dir, ctx_dir, _base_dir, _harness_dir = _resolve_tune_dirs(args.context_dir)
    mode_tok = "agg" if args.mode in ("parallel", "agg") else "seq"

    task_md = ctx_dir / "task.md"
    task_text = (
        task_md.read_text(encoding="utf-8", errors="replace").strip()
        if task_md.is_file()
        else "Execute the workspace task and verify all requirements."
    )
    adapter = WorkspaceTaskAdapter(
        ws_path,
        task_id="probe",
        task_text=task_text,
        runs_root=out_dir / "probe_runs",
    )
    candidates = _collect_select_candidates(args, out_dir, adapter)
    if not candidates:
        payload = {
            "ok": False,
            "error": "No candidate run directories found for selection.",
        }
        _emit(payload, args.json)
        return 1

    if args.prepare_only:
        sel_dir = out_dir / "selection"
        cand_dir = sel_dir / "candidates"
        shutil.rmtree(sel_dir, ignore_errors=True)
        cand_dir.mkdir(parents=True, exist_ok=True)

        id_map = selection.assign_ids(
            list(candidates.keys()), task_id="probe", k=int(args.k), mode=mode_tok
        )
        (sel_dir / "task.md").write_text(task_text, encoding="utf-8")
        (sel_dir / "id_map.json").write_text(json.dumps(id_map, indent=2), encoding="utf-8")
        for anon, lbl in id_map.items():
            rv = candidates[lbl]
            rendered = adapter.deliverable_text(rv.run_dir)
            (cand_dir / f"{anon}.md").write_text(rendered, encoding="utf-8")

        ids_str = ", ".join(sorted(id_map))
        mission_body = "\n\n".join(
            [
                prompts.select(WORKSPACE_PROMPTS, len(id_map), pool_kind="mixed"),
                "# YOUR EVIDENCE\n\n"
                "context/task.md                 the instructions\n"
                f"context/candidates/<id>.md      one file per candidate: {ids_str}\n\n"
                f"Choose exactly one of: {ids_str}.",
            ]
        )
        mission_path = sel_dir / "MISSION_SELECT.md"
        mission_path.write_text(mission_body, encoding="utf-8")

        payload = {
            "ok": True,
            "mode": "prepare-only",
            "selection_dir": str(sel_dir),
            "mission": str(mission_path),
            "id_map": id_map,
            "candidates": sorted(candidates.keys()),
        }
        _emit(payload, args.json)
        return 0

    if not args.approve_quota:
        payload = {
            "ok": False,
            "quota_gate_blocked": True,
            "estimated_sessions": 1,
            "effort": args.effort,
            "timeout": args.timeout,
            "message": (
                "Blind candidate selection via agy.exe requires explicit user confirmation. "
                "Use --prepare-only for zero-quota in-chat selection, or re-run with --approve-quota."
            ),
        }
        _emit(payload, args.json)
        return 2

    prop = Proposer(
        ChannelSpec(
            kind="agy_cli",
            model="auto",
            effort=args.effort,
            timeout=args.timeout,
        ),
        audit_dir=out_dir / "selection" / "audit",
    )
    sel = selection.run_selection(
        "probe",
        int(args.k),
        mode_tok,
        candidates,
        adapter=adapter,
        prop=prop,
        work_dir=out_dir,
        pool_kind="mixed",
    )
    out = sel.to_dict()
    out["quota_gate_blocked"] = False
    _emit(out, args.json)
    return 0 if sel.ok else 1


def cmd_run(args: argparse.Namespace) -> int:
    k = int(args.k)
    solver_sessions = 4 * k
    improver_sessions = 3 * k
    estimated_sessions = 7 * k

    if not args.approve_quota:
        payload = {
            "ok": False,
            "quota_gate_blocked": True,
            "estimated_sessions": estimated_sessions,
            "solver_sessions": solver_sessions,
            "improver_sessions": improver_sessions,
            "mode": args.mode,
            "k": k,
            "effort": args.effort,
            "timeout": args.timeout,
            "message": (
                f"Headless Harness2 recursion (mode={args.mode}, k={k}) requires "
                f"{estimated_sessions} agy.exe sessions ({solver_sessions} solver + "
                f"{improver_sessions} improver). Ask the user for explicit confirmation "
                "and re-run with --approve-quota."
            ),
        }
        _emit(payload, args.json)
        return 2

    ws_path = Path(args.workspace).expanduser().resolve()
    work_dir = (
        Path(args.work_dir).expanduser().resolve()
        if args.work_dir
        else (ws_path / ".superpowers" / "harness2-tune" / "run")
    )
    project_lib = (
        Path(args.project_lib).expanduser().resolve()
        if args.project_lib
        else (ws_path / ".agents" / "library")
    )
    global_lib = (
        Path(args.global_lib).expanduser().resolve()
        if args.global_lib
        else (Path.home() / ".gemini" / "config" / "harness-library")
    )

    domain = args.domain.strip() if (args.domain and args.domain.strip()) else ""
    if not domain:
        inspection = inspect_workspace(
            workspace=ws_path,
            transcript=getattr(args, "transcript", None),
            brain_dir=getattr(args, "brain_dir", None),
            test_cmd=args.test_cmd or None,
        )
        domain = _infer_domain(inspection, args.task or "")

    staged_lib = stage_merged_library(
        ANTIGRAVITY_SURFACE,
        domain,
        project_lib,
        global_lib,
        work_dir / "_staged_library",
    )

    session_paths: list[Path] = []
    if getattr(args, "transcript", None):
        session_paths.append(Path(args.transcript).expanduser().resolve())

    task_id = "workspace-task"
    adapter = WorkspaceTaskAdapter(
        ws_path,
        session_paths=session_paths,
        domain=domain,
        task_id=task_id,
        task_text=args.task or "",
        test_cmd=args.test_cmd or "",
        runs_root=work_dir / "runs",
        run_agy=True,
        brain_dir=getattr(args, "brain_dir", None),
        effort=args.effort,
        timeout=args.timeout,
    )
    prop = Proposer(
        ChannelSpec(
            kind="agy_cli",
            model="auto",
            effort=args.effort,
            timeout=args.timeout,
        ),
        audit_dir=work_dir / "audit",
    )

    sess_paths = adapter._effective_session_paths()
    base_rollouts: list[RunView] = []
    for i in range(1, k + 1):
        lbl = f"base{i}"
        if i <= len(sess_paths):
            base_rollouts.append(adapter.inspect_run(task_id, sess_paths[i - 1], label=lbl))
        else:
            rdir = adapter.execute(task_id, adapter.base_tree(), lbl, label=lbl)
            base_rollouts.append(adapter.inspect_run(task_id, rdir, label=lbl))

    mode_tok = "agg" if args.mode in ("parallel", "agg") else "seq"
    run_fn = recursion.run_parallel if mode_tok == "agg" else recursion.run_sequential
    base_tree = adapter.base_tree()
    mode_res = run_fn(
        task_id,
        k,
        base_rollouts,
        adapter=adapter,
        prop=prop,
        work_dir=work_dir,
        run_id_of=lambda lbl: f"{task_id}-{lbl}",
        base_tree=base_tree,
        library_dir=staged_lib,
    )

    out_dict = mode_res.to_dict()
    out_dict["quota_gate_blocked"] = False
    out_dict["domain"] = domain

    if (
        mode_res.ok
        and hasattr(mode_res, "rollouts")
        and hasattr(mode_res, "trees")
        and hasattr(mode_res, "stages")
    ):
        candidates = selection.selection_pool(mode_tok, k, mode_res.rollouts, base_rollouts)
        if candidates:
            if k == 1 and len(candidates) == 1:
                sel = selection.trivial_selection(
                    task_id, k, mode_tok, candidates, adapter=adapter, work_dir=work_dir
                )
            else:
                sel = selection.run_selection(
                    task_id,
                    k,
                    mode_tok,
                    candidates,
                    adapter=adapter,
                    prop=prop,
                    work_dir=work_dir,
                    pool_kind="finals",
                )
            if sel.ok and not getattr(args, "no_reflect", False):
                selection.reflect_adoption(
                    task_id,
                    sel,
                    mode_res.rollouts,
                    adapter=adapter,
                    prop=prop,
                    work_dir=work_dir,
                    decisions={stage.label: stage.notes or stage.error for stage in mode_res.stages},
                )
            out_dict["selection"] = sel.to_dict()
            if sel.chosen_label:
                out_dict["adopted_harness_dir"] = str(work_dir / "harnesses" / sel.chosen_label)
            if sel.ok and has_experience(sel.experience):
                scope = getattr(args, "scope", "project")
                lib_root = project_lib if scope == "project" else global_lib
                lib = Library(root=lib_root, domain=domain, surface=ANTIGRAVITY_SURFACE)
                chosen_tree = mode_res.trees.get(sel.chosen_label, base_tree)
                exp_dir = lib.add(
                    f"run-{int(time.time())}",
                    chosen_tree,
                    why=sel.why,
                    label=sel.chosen_label,
                    run_id=sel.chosen_run_id,
                    experience=sel.experience,
                )
                out_dict["experience_dir"] = str(exp_dir) if exp_dir else None
            if (
                getattr(args, "apply_winner", False)
                and sel.ok
                and sel.chosen_label in mode_res.trees
            ):
                scope = getattr(args, "scope", "project")
                chosen_tree = mode_res.trees[sel.chosen_label]
                diff = HT.diff_summary(ANTIGRAVITY_SURFACE, base_tree, chosen_tree)
                target_root = (
                    ws_path
                    if scope == "project"
                    else Path(args.global_config_dir).expanduser().resolve()
                )
                for rel in diff["added"] + diff["modified"]:
                    dst = target_root / _map_rel_for_scope(rel, scope)
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_text(chosen_tree[rel], encoding="utf-8")
                out_dict["applied_to"] = str(target_root)

    _emit(out_dict, args.json)
    return 0 if mode_res.ok else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="harness2-tune",
        description="Unified Antigravity Harness2 tuning CLI with quota gating.",
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    # 1. prepare
    p_prep = sub.add_parser("prepare", help="Inspect workspace, stage library, and build evidence tree + missions.")
    p_prep.add_argument("--workspace", default=".", help="Workspace path (default: .)")
    p_prep.add_argument("--session-id", default=None, help="Session ID to inspect")
    p_prep.add_argument("--transcript", default=None, help="Explicit transcript path")
    p_prep.add_argument("--history", type=int, default=5, help="Number of recent sessions to inspect (default: 5)")
    p_prep.add_argument("--domain", default=None, help="Domain name (auto-detected if omitted)")
    p_prep.add_argument("--task", default=None, help="Explicit task description")
    p_prep.add_argument("--test-cmd", default=None, help="Verification test command")
    p_prep.add_argument("--out-dir", default=None, help="Output directory (default: <workspace>/.superpowers/harness2-tune/active)")
    p_prep.add_argument("--project-lib", default=None, help="Project library root (default: <workspace>/.agents/library)")
    p_prep.add_argument("--global-lib", default=None, help="Global library root (default: ~/.gemini/config/harness-library)")
    p_prep.add_argument("--brain-dir", default=None, help="Override Antigravity brain directory")
    p_prep.add_argument("--json", action="store_true", help="Output JSON")
    p_prep.set_defaults(func=cmd_prepare)

    # 2. validate
    p_val = sub.add_parser("validate", help="Validate proposed context/harness tree and compute diff.")
    p_val.add_argument("--context-dir", required=True, help="Path to prepare out-dir or its context/ subdir")
    p_val.add_argument("--autotrigger", action="store_true", help="Auto-inject missing skill triggers into AGENTS.md before validating")
    p_val.add_argument("--test-cmd", default=None, help="Optional test command to run in workspace")
    p_val.add_argument("--workspace", default=".", help="Workspace path (default: .)")
    p_val.add_argument("--json", action="store_true", help="Output JSON")
    p_val.set_defaults(func=cmd_validate)

    # 3. probe
    p_probe = sub.add_parser("probe", help="Run isolated Tier 3 probe rollout (requires --approve-quota).")
    p_probe.add_argument("--context-dir", required=True, help="Path to prepare out-dir or its context/ subdir")
    p_probe.add_argument("--workspace", default=".", help="Workspace path (default: .)")
    p_probe.add_argument("--task-prompt", default=None, help="Override task prompt (defaults to context/task.md)")
    p_probe.add_argument("--test-cmd", default=None, help="Optional test command to run in probe")
    p_probe.add_argument("--effort", choices=("low", "medium", "high", "xhigh", "max"), default="medium", help="Model effort level")
    p_probe.add_argument("--timeout", type=int, default=300, help="Probe timeout in seconds (default: 300)")
    p_probe.add_argument("--run-id", default=None, help="Explicit probe run identifier (default: timestamped)")
    p_probe.add_argument("--approve-quota", action="store_true", help="Explicit user approval to spawn background agy.exe session")
    p_probe.add_argument("--json", action="store_true", help="Output JSON")
    p_probe.set_defaults(func=cmd_probe)

    # 4. apply
    p_apply = sub.add_parser("apply", help="Apply validated harness edits to project or global scope and record experience.")
    p_apply.add_argument("--context-dir", required=True, help="Path to prepare out-dir or its context/ subdir")
    p_apply.add_argument("--workspace", default=".", help="Workspace path (default: .)")
    p_apply.add_argument("--scope", choices=("project", "global"), default="project", help="Target scope: project or global")
    p_apply.add_argument("--dry-run", action="store_true", help="Preview target paths and diff without writing files")
    p_apply.add_argument("--global-config-dir", default=str(Path.home() / ".gemini" / "config"), help="Global config directory")
    p_apply.add_argument("--project-lib", default=None, help="Project library root (default: <workspace>/.agents/library)")
    p_apply.add_argument("--global-lib", default=str(Path.home() / ".gemini" / "config" / "harness-library"), help="Global library root")
    p_apply.add_argument("--domain", default=None, help="Domain name for experience library")
    p_apply.add_argument("--case-id", default=None, help="Case identifier for experience library entry")
    p_apply.add_argument("--cue", default="", help="Transferable experience cue")
    p_apply.add_argument("--lesson", default="", help="Transferable experience lesson")
    p_apply.add_argument("--evidence", default="", help="Transferable experience evidence")
    p_apply.add_argument("--verdict", choices=("helped", "hurt", "no observed effect", "confounded"), default="helped", help="Edit verdict")
    p_apply.add_argument("--confidence", choices=("high", "medium", "low"), default="high", help="Lesson confidence")
    p_apply.add_argument("--why", default="", help="Adoption rationale")
    p_apply.add_argument("--json", action="store_true", help="Output JSON")
    p_apply.set_defaults(func=cmd_apply)

    # 5. record (record experience without applying edits)
    p_rec = sub.add_parser("record", help="Record an experience entry (including hurt/no_effect/confounded) without applying edits.")
    p_rec.add_argument("--context-dir", required=True, help="Path to prepare out-dir or its context/ subdir")
    p_rec.add_argument("--workspace", default=".", help="Workspace path (default: .)")
    p_rec.add_argument("--scope", choices=("project", "global"), default="project", help="Target library scope")
    p_rec.add_argument("--project-lib", default=None, help="Project library root (default: <workspace>/.agents/library)")
    p_rec.add_argument("--global-lib", default=str(Path.home() / ".gemini" / "config" / "harness-library"), help="Global library root")
    p_rec.add_argument("--domain", default=None, help="Domain name for experience library")
    p_rec.add_argument("--case-id", default=None, help="Case identifier for experience library entry")
    p_rec.add_argument("--cue", default="", help="Transferable experience cue")
    p_rec.add_argument("--lesson", default="", help="Transferable experience lesson")
    p_rec.add_argument("--evidence", default="", help="Transferable experience evidence")
    p_rec.add_argument("--verdict", choices=("helped", "hurt", "no observed effect", "confounded"), default="helped", help="Edit verdict")
    p_rec.add_argument("--confidence", choices=("high", "medium", "low"), default="high", help="Lesson confidence")
    p_rec.add_argument("--why", default="", help="Rationale")
    p_rec.add_argument("--json", action="store_true", help="Output JSON")
    p_rec.set_defaults(func=cmd_record)

    # 6. select (blind anonymized candidate selection)
    p_sel = sub.add_parser("select", help="Run anonymized candidate selection (--prepare-only or --approve-quota).")
    p_sel.add_argument("--context-dir", required=True, help="Path to prepare out-dir or its context/ subdir")
    p_sel.add_argument("--workspace", default=".", help="Workspace path (default: .)")
    p_sel.add_argument("--candidates", action="append", default=None, help="Candidate label=path entries (auto-discovered if omitted)")
    p_sel.add_argument("--mode", choices=("parallel", "sequential", "agg", "seq"), default="parallel", help="Selection mode token")
    p_sel.add_argument("--k", type=int, default=1, help="Scale parameter k (default: 1)")
    p_sel.add_argument("--effort", choices=("low", "medium", "high", "xhigh", "max"), default="medium", help="Model effort level")
    p_sel.add_argument("--timeout", type=int, default=300, help="Selection timeout in seconds (default: 300)")
    p_sel.add_argument("--prepare-only", action="store_true", help="Write anonymized candidates and MISSION_SELECT.md without spawning agy.exe")
    p_sel.add_argument("--approve-quota", action="store_true", help="Explicit user approval to spawn 1 background agy.exe selector session")
    p_sel.add_argument("--json", action="store_true", help="Output JSON")
    p_sel.set_defaults(func=cmd_select)

    # 7. run
    p_run = sub.add_parser("run", help="Run full multi-candidate recursion loop (requires --approve-quota).")
    p_run.add_argument("--workspace", default=".", help="Workspace path (default: .)")
    p_run.add_argument("--mode", choices=("parallel", "sequential", "agg", "seq"), default="parallel", help="Recursion mode")
    p_run.add_argument("--k", type=int, default=1, help="Recursion scale parameter k (default: 1)")
    p_run.add_argument("--domain", default=None, help="Domain name (auto-detected if omitted)")
    p_run.add_argument("--scope", choices=("project", "global"), default="project", help="Target scope for library/winner")
    p_run.add_argument("--global-config-dir", default=str(Path.home() / ".gemini" / "config"), help="Global config directory")
    p_run.add_argument("--no-reflect", action="store_true", help="Skip reflect_adoption experience extraction")
    p_run.add_argument("--apply-winner", action="store_true", help="Apply the selected winning harness to target scope")
    p_run.add_argument("--task", default="", help="Explicit task description")
    p_run.add_argument("--test-cmd", default="", help="Verification test command")
    p_run.add_argument("--effort", choices=("low", "medium", "high", "xhigh", "max"), default="medium", help="Model effort level")
    p_run.add_argument("--timeout", type=int, default=300, help="Session timeout in seconds (default: 300)")
    p_run.add_argument("--project-lib", default=None, help="Project library root")
    p_run.add_argument("--global-lib", default=None, help="Global library root")
    p_run.add_argument("--work-dir", default=None, help="Working directory for recursion artifacts")
    p_run.add_argument("--transcript", default=None, help="Explicit transcript path for base rollout")
    p_run.add_argument("--brain-dir", default=None, help="Override Antigravity brain directory")
    p_run.add_argument("--approve-quota", action="store_true", help="Explicit user approval to spawn 7k background agy.exe sessions")
    p_run.add_argument("--json", action="store_true", help="Output JSON")
    p_run.set_defaults(func=cmd_run)

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for harness2-tune."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:
        if getattr(args, "json", False):
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        else:
            print(f"Error: {exc}", file=sys.stderr)
        return 1


__all__ = [
    "ANTIGRAVITY_SURFACE",
    "AntigravitySubstrate",
    "ChannelSpec",
    "Proposer",
    "WorkspaceTaskAdapter",
    "build_parser",
    "cmd_apply",
    "cmd_prepare",
    "cmd_probe",
    "cmd_record",
    "cmd_run",
    "cmd_select",
    "cmd_validate",
    "discover_full_harness",
    "discover_transcripts",
    "inspect_workspace",
    "main",
    "read_trajectory",
    "record_workspace_experience",
    "run_select",
    "stage_merged_library",
]


if __name__ == "__main__":
    sys.exit(main())
