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

"""Deterministic inspection and diagnostic CLI for Antigravity sessions."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from harness2.substrate.antigravity import (
    ANTIGRAVITY_SURFACE,
    _text_of,
    discover_full_harness,
    discover_transcripts,
    read_trajectory,
)

_CORRECTION_PATTERNS = [
    re.compile(r"^\s*(no|nope|not that|wrong|stop|wait)[,.\s!]", re.IGNORECASE),
    re.compile(
        r"\b(that('?s| is)|it('?s| is))\s+(wrong|incorrect|broken|failing|not right)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(don'?t|do not)\s+(\w+\s+)?(do that|modify|touch|delete|change|use)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(you\s+(forgot|missed|should have|broke))\b", re.IGNORECASE),
    re.compile(r"\b(please\s+)?(fix|correct)\s+(this|the|that)\b", re.IGNORECASE),
    re.compile(r"\binstead\s+of\b", re.IGNORECASE),
    re.compile(r"\b(that\s+didn'?t\s+work|that\s+failed)\b", re.IGNORECASE),
    re.compile(r"\bactually,?\s+", re.IGNORECASE),
    # Multilingual / Russian markers
    re.compile(r"^\s*(нет|не то|неправильно|стой|подожди)[,.\s!]", re.IGNORECASE),
    re.compile(r"\b(ошибка|неверно|исправь|вместо этого)\b", re.IGNORECASE),
]

_DOMAIN_KEYWORD_MAP: dict[str, set[str]] = {
    "test": {
        "test", "tests", "testing", "pytest", "unittest", "assertionerror",
        "assert", "fixture", "fixtures", "test_failure", "suite", "mock", "bats",
    },
    "python": {
        "python", "traceback", "syntaxerror", "typeerror", "importerror",
        "modulenotfounderror", "attributeerror", "valueerror", "nameerror",
        "pyproject", "pip", "uv", "virtualenv", "venv", "pydantic",
    },
    "async": {
        "async", "asyncio", "await", "coroutine", "event loop",
        "timeout", "timeouterror", "concurrent", "concurrency",
    },
    "git": {
        "git", "rebase", "merge", "conflict", "cherry-pick", "branch",
        "worktree", "commit", "checkout", "stash", "reflog", "repo",
    },
    "l10n": {
        "translation", "translate", "localization", "l10n", "dialogue",
        "overflow", "vwf", "font", "glyph", "yakuwarigo", "po", "gettext",
    },
    "reverse": {
        "revers", "ghidra", "decompile", "disassembl", "binary", "radare",
        "ida", "elf", "pe", "arm9", "thumb", "assembly", "bytecode",
    },
    "docker": {
        "docker", "container", "image", "dockerfile", "compose",
    },
    "shell": {
        "bash", "shell", "sh", "bats", "powershell", "cmd.exe",
    },
    "code_review": {
        "review", "debt", "quality", "clean code", "refactor",
    },
}


class SuggestedLever(dict):
    """Structured suggested lever with string-equality backwards compatibility."""

    def __eq__(self, other: Any) -> bool:
        if isinstance(other, str):
            return self.get("target") == other or self.get("action") == other
        return super().__eq__(other)

    def __hash__(self) -> int:
        return hash((self.get("target"), self.get("type"), self.get("action")))


def detect_user_correction(text: str) -> str | None:
    """Return matched pattern description if text represents a user correction."""
    if not text:
        return None
    for pattern in _CORRECTION_PATTERNS:
        match = pattern.search(text)
        if match:
            return match.group(0).strip()
    return None


_USER_REQ_RX = re.compile(r"<USER_REQUEST>(.*?)</USER_REQUEST>", re.S | re.I)
_METADATA_BLOCKS_RX = re.compile(
    r"<(ADDITIONAL_METADATA|USER_SETTINGS_CHANGE|SYSTEM_MESSAGE)>.*?</\1>",
    re.S | re.I,
)


def sanitize_user_input(text: str) -> str:
    """Extract <USER_REQUEST> if present; otherwise strip metadata blocks."""
    if not text:
        return ""
    matches = _USER_REQ_RX.findall(text)
    if matches:
        return "\n".join(m.strip() for m in matches).strip()
    return _METADATA_BLOCKS_RX.sub("", text).strip()


def identify_candidate_levers(workspace: Path) -> dict[str, Any]:
    """Identify existing and potential harness levers in target workspace."""
    workspace = Path(workspace)
    root_agents = workspace / "AGENTS.md"
    dot_agents = workspace / ".agents" / "AGENTS.md"
    if root_agents.is_file() or not dot_agents.is_file():
        agents_md = root_agents
        agents_rel = "AGENTS.md"
    else:
        agents_md = dot_agents
        agents_rel = ".agents/AGENTS.md"

    rules_dir = workspace / ".agents" / "rules"
    dot_hooks = workspace / ".agents" / "hooks.json"
    root_hooks = workspace / "hooks.json"
    if dot_hooks.is_file() or not root_hooks.is_file():
        hooks_file = dot_hooks if dot_hooks.is_file() else root_hooks
        hooks_rel = ".agents/hooks.json" if dot_hooks.is_file() else "hooks.json"
    else:
        hooks_file = root_hooks
        hooks_rel = "hooks.json"
    skills_dir = workspace / ".agents" / "skills"
    plugins_dir = workspace / "plugins"

    rules_files: list[str] = []
    if rules_dir.is_dir():
        rules_files = sorted(f.name for f in rules_dir.glob("*.md"))

    skills_list: list[str] = []
    if skills_dir.is_dir():
        skills_list = sorted(
            d.name
            for d in skills_dir.iterdir()
            if d.is_dir() and (d / "SKILL.md").is_file()
        )

    hooks_valid = False
    if hooks_file.is_file():
        try:
            json.loads(hooks_file.read_text(encoding="utf-8", errors="replace"))
            hooks_valid = True
        except Exception:
            pass

    return {
        "always_on": {
            "file": agents_rel,
            "path": str(agents_md),
            "exists": agents_md.is_file(),
            "size": agents_md.stat().st_size if agents_md.is_file() else 0,
            "max_size": ANTIGRAVITY_SURFACE.always_on_max,
        },
        "rules": {
            "dir": ".agents/rules",
            "path": str(rules_dir),
            "exists": rules_dir.is_dir(),
            "files": rules_files,
        },
        "hooks": {
            "file": hooks_rel,
            "path": str(hooks_file),
            "exists": hooks_file.is_file(),
            "valid_json": hooks_valid,
        },
        "skills": {
            "dir": ".agents/skills",
            "path": str(skills_dir),
            "exists": skills_dir.is_dir(),
            "skills": skills_list,
        },
        "plugins": {
            "dir": "plugins",
            "path": str(plugins_dir),
            "exists": plugins_dir.is_dir(),
        },
    }


def _infer_session_id(transcript_path: Path) -> str:
    parts = transcript_path.parts
    if ".system_generated" in parts:
        idx = parts.index(".system_generated")
        if idx > 0:
            return parts[idx - 1]
    if transcript_path.parent.name and transcript_path.parent.name not in ("logs", ".system_generated"):
        return transcript_path.parent.name
    return transcript_path.stem


def _detect_event_activities(
    obj: dict[str, Any],
    available_skills: list[dict[str, Any]],
    mcp_tool_names: set[str],
) -> tuple[set[str], set[str]]:
    """Detect skills and MCP tools invoked or referenced in a transcript event."""
    active_skills: set[str] = set()
    active_mcp_tools: set[str] = set()

    tool_calls: list[dict[str, Any]] = []
    raw_tc = obj.get("tool_calls")
    if isinstance(raw_tc, list):
        tool_calls.extend(tc for tc in raw_tc if isinstance(tc, dict))
    elif obj.get("type") in ("TOOL_CALL", "tool_call", "CALL_TOOL"):
        tool_calls.append(obj)

    for tc in tool_calls:
        tname = str(tc.get("name") or tc.get("tool") or "").strip()
        args = tc.get("args") or tc.get("parameters") or {}
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except Exception:
                args = {"raw": args}
        if not isinstance(args, dict):
            args = {}

        # 1. MCP tool detection
        if tname.startswith("mcp_"):
            active_mcp_tools.add(tname)
        elif tname == "call_mcp_tool":
            s_name = args.get("ServerName") or args.get("server") or ""
            tl_name = args.get("ToolName") or args.get("tool") or ""
            if tl_name:
                active_mcp_tools.add(f"mcp_{s_name}_{tl_name}" if s_name else tl_name)
        elif tname in mcp_tool_names:
            active_mcp_tools.add(tname)

        # 2. Skill detection via tool name or subagent
        if tname:
            for sk in available_skills:
                if tname == sk.get("name"):
                    active_skills.add(sk["name"])

        if tname == "invoke_subagent":
            role = str(args.get("Role") or args.get("TypeName") or "").lower()
            for sk in available_skills:
                if sk.get("name", "").lower() in role or role == sk.get("name", "").lower():
                    active_skills.add(sk["name"])

        # 3. Path references in tool args (read_file, write_file, edit_file)
        path_val = args.get("Path") or args.get("path") or args.get("file_path") or ""
        if isinstance(path_val, str) and path_val:
            norm_p = path_val.replace("\\", "/").lower()
            for sk in available_skills:
                sname = sk.get("name", "").lower()
                sdir = sk.get("skill_dir", "").replace("\\", "/").lower()
                spath = sk.get("path", "").replace("\\", "/").lower()
                if (
                    f"/skills/{sname}/" in norm_p
                    or norm_p.endswith(f"/skills/{sname}")
                    or norm_p.endswith(f"/skills/{sname}/skill.md")
                    or f"/.agents/skills/{sname}" in norm_p
                    or f"skills/{sname}" in norm_p
                    or (sdir and sdir in norm_p)
                    or (spath and spath in norm_p)
                ):
                    active_skills.add(sk["name"])

            m = re.search(r"/(?:\.agents/)?skills/([^/]+)(?:/SKILL\.md)?", norm_p, re.IGNORECASE)
            if m:
                extracted = m.group(1)
                active_skills.add(extracted)

        # 4. Command line references in run_command
        cmd_val = args.get("CommandLine") or args.get("command") or ""
        if isinstance(cmd_val, str) and cmd_val:
            cmd_norm = cmd_val.replace("\\", "/").lower()
            for sk in available_skills:
                sname = sk.get("name", "").lower()
                if f"skills/{sname}" in cmd_norm:
                    active_skills.add(sk["name"])

    return active_skills, active_mcp_tools


def _find_missed_skills(
    defect: dict[str, Any],
    available_skills: list[dict[str, Any]],
    session_active_skills: set[str],
) -> list[dict[str, Any]]:
    """Identify available skills that match defect context but were never invoked."""
    dtype = str(defect.get("type", "")).lower()
    tool = str(defect.get("tool", "")).lower()
    msg = str(defect.get("message", "")).lower()
    pat = str(defect.get("matched_pattern", "")).lower()
    stderr = str(defect.get("stderr", "")).lower()
    stdout = str(defect.get("stdout", "")).lower()
    t_args = defect.get("tool_args")
    args_str = json.dumps(t_args).lower() if isinstance(t_args, dict) else str(t_args or "").lower()
    search_text = f"{dtype} {tool} {msg} {pat} {stderr} {stdout} {args_str}"

    text_tokens = set(re.findall(r"[a-z0-9_]{3,}", search_text))

    # Detect matching domains in defect text
    active_domains: set[str] = set()
    for domain, d_keywords in _DOMAIN_KEYWORD_MAP.items():
        if any(k in search_text for k in d_keywords):
            active_domains.add(domain)

    candidates: list[tuple[int, dict[str, Any]]] = []
    _STOPWORDS = {
        "code", "review", "patterns", "pattern", "management", "essentials", "tools",
        "plugin", "expert", "pro", "standard", "standards", "guidance", "development",
        "assistant",
    }

    for sk in available_skills:
        sname = sk.get("name", "")
        if not sname or sname in session_active_skills:
            continue

        sname_lower = sname.lower()
        sdesc_lower = sk.get("description", "").lower()
        scope = sk.get("scope", "")

        score = 0

        # Workspace scope boost: skills defined directly in the workspace have highest priority
        if scope == "workspace":
            score += 5

        # 1. Significant tokens of skill name appearing in defect or stem matching
        name_parts = set(re.findall(r"[a-z0-9]{3,}", sname_lower.replace("-", " ").replace("_", " "))) - _STOPWORDS
        for np in name_parts:
            if np in search_text:
                score += 4
            elif any(tok.startswith(np[:4]) or np.startswith(tok[:4]) for tok in text_tokens if len(tok) >= 4 and len(np) >= 4):
                score += 3

        # 2. Domain matching
        for domain in active_domains:
            d_keywords = _DOMAIN_KEYWORD_MAP[domain]
            if any(k in sname_lower for k in d_keywords):
                score += 4
            elif sum(1 for k in d_keywords if k in sdesc_lower) >= 2:
                score += 3

        # 3. Intent phrase / keyword matches in description
        for token in text_tokens:
            if token not in _STOPWORDS and len(token) >= 4 and token in sdesc_lower:
                score += 2

        if score >= 3:
            candidates.append((score, sk))

    candidates.sort(key=lambda x: (x[0], x[1].get("scope") == "workspace"), reverse=True)
    return [sk for _, sk in candidates[:3]]


def _defect_signature(d: dict[str, Any]) -> tuple:
    """Extract a signature tuple for grouping recurring defect themes."""
    dtype = d.get("type", "")
    if dtype == "tool_error":
        tool = d.get("tool", "unknown")
        raw_msg = d.get("message", "").strip()
        first_line = raw_msg.splitlines()[0] if raw_msg else ""
        norm_msg = re.sub(r"0x[0-9a-fA-F]+|\d+", "", first_line).strip().lower()[:80]
        return (dtype, tool, norm_msg)
    elif dtype == "user_correction":
        pat = str(d.get("matched_pattern", "")).strip().lower()
        return (dtype, pat)
    elif dtype == "test_failure":
        exit_code = d.get("exit_code", 0)
        return (dtype, exit_code)
    else:
        raw_msg = d.get("message", "").strip()
        first_line = raw_msg.splitlines()[0] if raw_msg else ""
        return (dtype, first_line[:80])


def inspect_session(
    workspace: str | Path = ".",
    session_id: str | None = None,
    transcript: str | Path | None = None,
    history: int = 5,
    tier: int | str = 1,
    test_cmd: str | None = None,
    test_timeout: float = 120.0,
    brain_dir: str | Path | None = None,
    gemini_config_dir: str | Path | None = None,
    gemini_app_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Inspect Antigravity session transcripts and workspace for defects and levers."""
    ws_path = Path(workspace).resolve()
    candidate_levers = identify_candidate_levers(ws_path)

    config_path = Path(gemini_config_dir).resolve() if gemini_config_dir else None
    app_path = Path(gemini_app_dir).resolve() if gemini_app_dir else None
    inventory = discover_full_harness(
        workspace=ws_path,
        gemini_config_dir=config_path,
        gemini_app_dir=app_path,
    )
    available_skills: list[dict[str, Any]] = inventory.get("c6_skills", {}).get("skills", [])
    skills_by_name: dict[str, dict[str, Any]] = inventory.get("c6_skills", {}).get("by_name", {})
    mcp_tool_names: set[str] = {
        t.get("name", "")
        for t in inventory.get("c4_tools", {}).get("tools", [])
        if t.get("name")
    }

    # 1. Locate transcript file(s)
    target_transcripts: list[Path] = []
    if transcript is not None:
        p = Path(transcript).resolve()
        if p.is_dir():
            for cand_rel in (
                Path(".system_generated") / "logs" / "transcript.jsonl",
                Path("transcript.jsonl"),
                Path(".system_generated") / "logs" / "transcript_full.jsonl",
                Path("transcript_full.jsonl"),
            ):
                cand = p / cand_rel
                if cand.is_file():
                    target_transcripts.append(cand)
                    break
            if not target_transcripts:
                sub_transcripts = discover_transcripts(brain_dir=p, workspace_path=ws_path)
                if sub_transcripts:
                    target_transcripts.extend(sub_transcripts[:history])
        elif p.is_file():
            target_transcripts.append(p)
        else:
            raise FileNotFoundError(f"Transcript file not found: {transcript}")
    elif session_id is not None:
        b_dir = (
            Path(brain_dir)
            if brain_dir is not None
            else Path.home() / ".gemini" / "antigravity" / "brain"
        )
        sess_dir = b_dir / session_id
        for cand_rel in (
            Path(".system_generated") / "logs" / "transcript.jsonl",
            Path("transcript.jsonl"),
            Path(".system_generated") / "logs" / "transcript_full.jsonl",
            Path("transcript_full.jsonl"),
        ):
            cand = sess_dir / cand_rel
            if cand.is_file():
                target_transcripts.append(cand)
                break
    else:
        found = discover_transcripts(
            brain_dir=Path(brain_dir) if brain_dir is not None else None,
            workspace_path=ws_path,
        )
        if found:
            target_transcripts = found[: max(1, history)]

    sessions_info: list[dict[str, Any]] = []
    all_raw_defects: list[dict[str, Any]] = []

    if not target_transcripts:
        missing_defect = {
            "type": "missing_transcript",
            "message": f"No transcript found for workspace {ws_path}",
            "recurrence_count": 1,
            "is_cross_session_trend": False,
            "sessions": [],
            "active_skills": [],
            "missed_levers": [],
        }
        all_raw_defects.append(missing_defect)
    else:
        for t_path in target_transcripts:
            curr_session_id = _infer_session_id(t_path)
            sess_traj = read_trajectory(t_path)

            try:
                raw_lines = t_path.read_text(
                    encoding="utf-8", errors="replace"
                ).splitlines()
            except OSError as exc:
                raw_lines = []
                err_d = {
                    "type": "unreadable_transcript",
                    "message": f"Failed to read transcript: {exc}",
                    "session_id": curr_session_id,
                    "transcript_path": str(t_path),
                    "active_skills": [],
                    "missed_levers": [],
                }
                all_raw_defects.append(err_d)

            sess_defects: list[dict[str, Any]] = []
            sess_tool_error_count = 0
            sess_user_correction_count = 0
            sess_active_skills: set[str] = set()
            sess_active_mcp_tools: set[str] = set()
            last_tool = "unknown"
            last_tool_args: dict[str, Any] = {}

            for line in raw_lines:
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(obj, dict):
                    continue

                # Detect activities (skills and MCP tools)
                ev_skills, ev_mcp = _detect_event_activities(obj, available_skills, mcp_tool_names)
                sess_active_skills.update(ev_skills)
                sess_active_mcp_tools.update(ev_mcp)

                tool_calls = obj.get("tool_calls")
                if isinstance(tool_calls, list) and tool_calls:
                    first_tc = tool_calls[0]
                    if isinstance(first_tc, dict):
                        last_tool = first_tc.get("name") or first_tc.get("tool") or last_tool
                        last_tool_args = first_tc.get("args") or first_tc.get("parameters") or {}
                elif obj.get("type") in ("TOOL_CALL", "tool_call", "CALL_TOOL"):
                    last_tool = obj.get("name") or obj.get("tool") or last_tool
                    last_tool_args = obj.get("args") or obj.get("parameters") or {}

                status = str(obj.get("status", "")).upper()
                has_error = (
                    status in ("ERROR", "FAILED")
                    or bool(obj.get("error"))
                    or bool(obj.get("error_details"))
                )
                if has_error:
                    sess_tool_error_count += 1
                    err_val = (
                        obj.get("error")
                        or obj.get("error_details")
                        or obj.get("content")
                        or obj.get("message")
                    )
                    err_text = _text_of(err_val).strip()
                    tool_name = obj.get("name") or obj.get("tool") or last_tool
                    active_at_defect = sorted(sess_active_skills)

                    defect_item: dict[str, Any] = {
                        "type": "tool_error",
                        "step_index": obj.get("step_index"),
                        "tool": tool_name,
                        "tool_args": last_tool_args,
                        "message": err_text,
                        "session_id": curr_session_id,
                        "transcript_path": str(t_path),
                        "active_skills": active_at_defect,
                    }
                    if active_at_defect:
                        defect_item["skill_deficiency"] = True

                    missed = _find_missed_skills(defect_item, available_skills, sess_active_skills)
                    defect_item["missed_levers"] = [m["name"] for m in missed]

                    sess_defects.append(defect_item)
                    all_raw_defects.append(defect_item)

                ev_type = str(obj.get("type", ""))
                source = str(obj.get("source", ""))
                if (
                    ev_type == "USER_INPUT"
                    or (source in ("USER", "USER_EXPLICIT") and ev_type != "SYSTEM_MESSAGE")
                ):
                    raw_content = _text_of(
                        obj.get("content") or obj.get("text") or obj.get("message")
                    ).strip()
                    content = sanitize_user_input(raw_content)
                    if not content:
                        continue
                    matched = detect_user_correction(content)
                    if matched:
                        sess_user_correction_count += 1
                        active_at_defect = sorted(sess_active_skills)
                        corr_item: dict[str, Any] = {
                            "type": "user_correction",
                            "step_index": obj.get("step_index"),
                            "matched_pattern": matched,
                            "message": content,
                            "session_id": curr_session_id,
                            "transcript_path": str(t_path),
                            "active_skills": active_at_defect,
                        }
                        if active_at_defect:
                            corr_item["skill_deficiency"] = True

                        missed = _find_missed_skills(corr_item, available_skills, sess_active_skills)
                        corr_item["missed_levers"] = [m["name"] for m in missed]

                        sess_defects.append(corr_item)
                        all_raw_defects.append(corr_item)

            sessions_info.append({
                "session_id": curr_session_id,
                "transcript_path": str(t_path),
                "ok": len(sess_defects) == 0,
                "tool_error_count": sess_tool_error_count,
                "user_correction_count": sess_user_correction_count,
                "active_skills": sorted(sess_active_skills),
                "active_mcp_tools": sorted(sess_active_mcp_tools),
                "defects": sess_defects,
                "trajectory_summary": {
                    "event_count": len(sess_traj.splitlines()) if sess_traj else 0,
                    "trajectory": sess_traj,
                },
            })

    # 2. Execute test command if provided (Tier 2 verification)
    test_result: dict[str, Any] | None = None
    if test_cmd is not None:
        primary_sess_id = (
            sessions_info[0]["session_id"] if sessions_info else (session_id or "unknown")
        )
        try:
            proc = subprocess.run(
                test_cmd,
                shell=True,
                cwd=str(ws_path),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=test_timeout,
            )
            test_result = {
                "cmd": test_cmd,
                "exit_code": proc.returncode,
                "stdout": proc.stdout,
                "stderr": proc.stderr,
                "passed": proc.returncode == 0,
            }
            if proc.returncode != 0:
                tf_defect = {
                    "type": "test_failure",
                    "exit_code": proc.returncode,
                    "stdout": proc.stdout,
                    "stderr": proc.stderr,
                    "message": f"Test command failed with exit code {proc.returncode}",
                    "session_id": primary_sess_id,
                    "active_skills": sessions_info[0]["active_skills"] if sessions_info else [],
                }
                if tf_defect["active_skills"]:
                    tf_defect["skill_deficiency"] = True
                missed = _find_missed_skills(
                    tf_defect,
                    available_skills,
                    set(tf_defect["active_skills"]),
                )
                tf_defect["missed_levers"] = [m["name"] for m in missed]
                all_raw_defects.append(tf_defect)
        except subprocess.TimeoutExpired as exc:
            test_result = {
                "cmd": test_cmd,
                "exit_code": -1,
                "stdout": exc.stdout or "",
                "stderr": f"Command timed out after {exc.timeout}s",
                "passed": False,
            }
            tf_defect = {
                "type": "test_failure",
                "exit_code": -1,
                "stdout": exc.stdout or "",
                "stderr": f"Command timed out after {exc.timeout}s",
                "message": f"Test command timed out after {exc.timeout}s",
                "session_id": primary_sess_id,
                "active_skills": sessions_info[0]["active_skills"] if sessions_info else [],
                "missed_levers": [],
            }
            all_raw_defects.append(tf_defect)
        except Exception as exc:
            test_result = {
                "cmd": test_cmd,
                "exit_code": -1,
                "stdout": "",
                "stderr": str(exc),
                "passed": False,
            }
            tf_defect = {
                "type": "test_failure",
                "exit_code": -1,
                "stdout": "",
                "stderr": str(exc),
                "message": f"Failed to execute test command: {exc}",
                "session_id": primary_sess_id,
                "active_skills": sessions_info[0]["active_skills"] if sessions_info else [],
                "missed_levers": [],
            }
            all_raw_defects.append(tf_defect)

    # 3. Cross-session trend aggregation
    groups: dict[tuple, list[dict[str, Any]]] = {}
    for d in all_raw_defects:
        sig = _defect_signature(d)
        groups.setdefault(sig, []).append(d)

    aggregated_defects: list[dict[str, Any]] = []
    for sig, occurrences in groups.items():
        primary = occurrences[0]
        sessions_with_defect = [
            o.get("session_id") for o in occurrences if o.get("session_id")
        ]
        unique_sessions = sorted(set(sessions_with_defect))
        rec_count = len(occurrences)
        is_cross = rec_count > 1

        merged_active = sorted(
            set().union(*(o.get("active_skills", []) for o in occurrences))
        )
        merged_missed = sorted(
            set().union(*(o.get("missed_levers", []) for o in occurrences))
        )

        agg = dict(primary)
        agg["recurrence_count"] = rec_count
        agg["is_cross_session_trend"] = is_cross
        agg["sessions"] = unique_sessions
        agg["active_skills"] = merged_active
        agg["missed_levers"] = merged_missed
        aggregated_defects.append(agg)

    # 4. Determine suggested levers based on defects and inventory
    suggested_levers: list[SuggestedLever] = []
    for d in aggregated_defects:
        # 1. Skill deficiency: active skill loaded during defect
        for sk_name in d.get("active_skills", []):
            sk_info = skills_by_name.get(sk_name)
            target = (
                sk_info["path"]
                if sk_info
                else f".agents/skills/{sk_name}/SKILL.md"
            )
            suggested_levers.append(
                SuggestedLever({
                    "target": target,
                    "component": "c6_skills",
                    "type": "skill_clarification",
                    "action": (
                        f"Update {sk_name}/SKILL.md to add missing instructions, "
                        f"clarify rules, or add verification checklist"
                    ),
                    "reason": (
                        f"Skill '{sk_name}' was active during defect ({d['type']}), "
                        f"but task had shortcomings"
                    ),
                })
            )

        # 2. Missed lever: available skill matched defect context, not loaded
        for sk_name in d.get("missed_levers", []):
            sk_info = skills_by_name.get(sk_name)
            topic = sk_name.replace("-", " ")
            sk_rel_path = (
                f".agents/skills/{sk_name}/SKILL.md"
                if (sk_info and sk_info.get("scope") == "workspace")
                else (sk_info["path"] if sk_info else f".agents/skills/{sk_name}/SKILL.md")
            )
            suggested_levers.append(
                SuggestedLever({
                    "target": "AGENTS.md",
                    "component": "c6_skills",
                    "type": "missed_lever_trigger",
                    "action": (
                        f"Add trigger line in AGENTS.md: '- When dealing with {topic}, "
                        f"read {sk_rel_path} and follow it.'"
                    ),
                    "reason": (
                        f"Skill '{sk_name}' matches defect context ({d['type']}) "
                        f"but was not invoked in session(s)"
                    ),
                })
            )

        # 3. Rule addition for user corrections or cross-session trends
        if d.get("type") == "user_correction" or d.get("is_cross_session_trend"):
            pat = d.get("matched_pattern") or d.get("message", "")[:50]
            suggested_levers.append(
                SuggestedLever({
                    "target": ".agents/rules/",
                    "component": "c2_guardrails",
                    "type": "rule_addition",
                    "action": f"Add targeted rule in .agents/rules/ addressing: {pat}",
                    "reason": f"Defect '{d['type']}' detected across {d['recurrence_count']} session(s)",
                })
            )
            suggested_levers.append(
                SuggestedLever({
                    "target": "AGENTS.md",
                    "component": "c1_prompt",
                    "type": "rule_addition",
                    "action": f"Add explicit guideline to AGENTS.md regarding: {pat}",
                    "reason": f"User correction detected in session(s): {', '.join(d.get('sessions', []))}",
                })
            )

        # 4. Hook enforcement & prompt rule for tool errors
        if d.get("type") == "tool_error":
            tool = d.get("tool", "tool")
            suggested_levers.append(
                SuggestedLever({
                    "target": "hooks.json",
                    "component": "c8_plugins_hooks",
                    "type": "hook_enforcement",
                    "action": f"Configure pre-tool hook in hooks.json to validate parameters for '{tool}'",
                    "reason": f"Tool '{tool}' failed with error: {d.get('message', '')[:60]}",
                })
            )
            suggested_levers.append(
                SuggestedLever({
                    "target": "AGENTS.md",
                    "component": "c1_prompt",
                    "type": "rule_addition",
                    "action": f"Add operational instructions in AGENTS.md for tool '{tool}' usage",
                    "reason": f"Tool '{tool}' encountered error in session(s)",
                })
            )
            suggested_levers.append(
                SuggestedLever({
                    "target": ".agents/rules/",
                    "component": "c2_guardrails",
                    "type": "rule_addition",
                    "action": f"Add guardrail in .agents/rules/ for tool '{tool}' error handling",
                    "reason": f"Tool '{tool}' failed in session(s)",
                })
            )

        # 5. Rule addition for test failures
        if d.get("type") == "test_failure":
            suggested_levers.append(
                SuggestedLever({
                    "target": ".agents/rules/",
                    "component": "c2_guardrails",
                    "type": "rule_addition",
                    "action": "Add pre-completion verification and test execution rule to .agents/rules/",
                    "reason": f"Test failure detected (exit code {d.get('exit_code')})",
                })
            )
            suggested_levers.append(
                SuggestedLever({
                    "target": "AGENTS.md",
                    "component": "c1_prompt",
                    "type": "rule_addition",
                    "action": "Add test verification requirement to AGENTS.md",
                    "reason": "Test command failure detected",
                })
            )

    seen_keys: set[tuple[str, str, str]] = set()
    deduped_levers: list[SuggestedLever] = []
    for lev in suggested_levers:
        key = (str(lev.get("target")), str(lev.get("type")), str(lev.get("action")))
        if key not in seen_keys:
            seen_keys.add(key)
            deduped_levers.append(lev)

    if not deduped_levers:
        deduped_levers = [
            SuggestedLever({
                "target": "AGENTS.md",
                "component": "c1_prompt",
                "type": "rule_addition",
                "action": "Maintain project conventions and core instructions in AGENTS.md",
                "reason": "Baseline always-on harness instructions",
            }),
            SuggestedLever({
                "target": ".agents/rules/",
                "component": "c2_guardrails",
                "type": "rule_addition",
                "action": "Maintain modular domain-specific rules in .agents/rules/",
                "reason": "Baseline guardrails",
            }),
            SuggestedLever({
                "target": "hooks.json",
                "component": "c8_plugins_hooks",
                "type": "hook_enforcement",
                "action": "Configure event hooks in hooks.json",
                "reason": "Deterministic enforcement",
            }),
            SuggestedLever({
                "target": ".agents/skills/",
                "component": "c6_skills",
                "type": "skill_clarification",
                "action": "Curate task workflows in .agents/skills/",
                "reason": "Reusable capabilities",
            }),
        ]
    suggested_levers = deduped_levers

    total_tool_errors = sum(s.get("tool_error_count", 0) for s in sessions_info)
    total_user_corrections = sum(s.get("user_correction_count", 0) for s in sessions_info)

    primary_session_id = (
        session_id
        if session_id is not None
        else (sessions_info[0]["session_id"] if sessions_info else "unknown")
    )
    primary_transcript_path = (
        sessions_info[0]["transcript_path"] if sessions_info else None
    )
    primary_trajectory_summary = (
        sessions_info[0]["trajectory_summary"]
        if sessions_info
        else {"event_count": 0, "trajectory": ""}
    )

    ok = len(aggregated_defects) == 0 and (
        test_result is None or test_result.get("passed", True)
    )

    return {
        "ok": ok,
        "workspace": str(ws_path),
        "sessions_inspected": len(sessions_info),
        "sessions": sessions_info,
        "session_id": primary_session_id,
        "transcript_path": primary_transcript_path,
        "tier": int(tier) if str(tier).isdigit() else 1,
        "inventory": inventory,
        "candidate_levers": candidate_levers,
        "tool_error_count": total_tool_errors,
        "user_correction_count": total_user_corrections,
        "defects": aggregated_defects,
        "suggested_levers": suggested_levers,
        "test_result": test_result,
        "trajectory_summary": primary_trajectory_summary,
    }


def print_summary(result: dict[str, Any]) -> None:
    """Print a clean readable terminal summary of inspection results."""
    print("=== Harness2 Inspection Summary ===")
    sessions_inspected = result.get("sessions_inspected", 1)
    print(f"Sessions Inspected: {sessions_inspected}")
    if sessions_inspected == 1:
        print(f"Session ID: {result.get('session_id')}")
        print(f"Transcript: {result.get('transcript_path') or 'None'}")
    else:
        print(f"Primary Session: {result.get('session_id')}")
    print(f"Workspace:  {result.get('workspace')}")
    status_str = (
        "OK (Clean)"
        if result.get("ok")
        else f"DEFECTS DETECTED ({len(result.get('defects', []))} defect theme(s))"
    )
    print(f"Status:     {status_str}")
    print()

    defects = result.get("defects", [])
    if defects:
        print(f"Defects ({len(defects)}):")
        for d in defects:
            dtype = d.get("type", "unknown")
            step = d.get("step_index")
            step_str = f"Step {step}: " if step is not None else ""
            msg = d.get("message", "").replace("\n", " ")
            if len(msg) > 80:
                msg = msg[:77] + "..."
            trend_str = ""
            if d.get("is_cross_session_trend"):
                trend_str = f" [CROSS-SESSION TREND (x{d.get('recurrence_count', 1)})]"
            elif d.get("recurrence_count", 1) > 1:
                trend_str = f" (x{d.get('recurrence_count')})"
            print(f"  - [{dtype}]{trend_str} {step_str}{msg}")
            if d.get("active_skills"):
                print(f"      Active Skills: {', '.join(d['active_skills'])}")
            if d.get("missed_levers"):
                print(f"      Missed Levers: {', '.join(d['missed_levers'])}")
        print()

    test_res = result.get("test_result")
    if test_res:
        print("Test Execution (Tier 2):")
        print(f"  Command: {test_res.get('cmd')}")
        status = "PASSED" if test_res.get("passed") else f"FAILED (Exit {test_res.get('exit_code')})"
        print(f"  Result:  {status}")
        print()

    levers = result.get("candidate_levers", {})
    print("Candidate Levers:")
    always_on = levers.get("always_on", {})
    ao_status = f"EXISTS ({always_on.get('size', 0)} bytes / {always_on.get('max_size', 24000)} max)" if always_on.get("exists") else "MISSING"
    print(f"  - AGENTS.md:       {ao_status}")

    rules = levers.get("rules", {})
    rules_status = f"EXISTS ({len(rules.get('files', []))} rule(s): {', '.join(rules.get('files', []))})" if rules.get("exists") else "MISSING"
    print(f"  - .agents/rules/:  {rules_status}")

    hooks = levers.get("hooks", {})
    hooks_status = "EXISTS" if hooks.get("exists") else "MISSING"
    print(f"  - hooks.json:      {hooks_status}")

    skills = levers.get("skills", {})
    skills_status = f"EXISTS ({len(skills.get('skills', []))} skill(s): {', '.join(skills.get('skills', []))})" if skills.get("exists") else "MISSING"
    print(f"  - .agents/skills/: {skills_status}")
    print()

    suggested = result.get("suggested_levers", [])
    if suggested:
        print("Suggested Levers:")
        for s in suggested:
            if isinstance(s, dict):
                stype = s.get("type", "lever")
                target = s.get("target", "")
                action = s.get("action", "")
                print(f"  - [{stype}] {target}: {action}")
            else:
                print(f"  - {s}")


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for harness2-inspect."""
    parser = argparse.ArgumentParser(
        prog="harness2-inspect",
        description="Inspect Antigravity sessions and identify harness adaptation levers.",
    )
    parser.add_argument(
        "--workspace",
        default=".",
        help="Target workspace path (default: .)",
    )
    parser.add_argument(
        "--session-id",
        default=None,
        help="Antigravity session ID",
    )
    parser.add_argument(
        "--transcript",
        default=None,
        help="Explicit path to transcript file",
    )
    parser.add_argument(
        "--history",
        "--max-sessions",
        dest="history",
        type=int,
        default=5,
        help="Maximum number of historical sessions to inspect (default: 5)",
    )
    parser.add_argument(
        "--tier",
        type=int,
        choices=(1, 2, 3),
        default=1,
        help="Verification tier: 1=analytical, 2=test command, 3=probe (default: 1)",
    )
    parser.add_argument(
        "--test-cmd",
        default=None,
        help="Tier 2 verification command to execute",
    )
    parser.add_argument(
        "--test-timeout",
        type=float,
        default=120.0,
        help="Timeout in seconds for test command execution (default: 120.0)",
    )
    parser.add_argument(
        "--brain-dir",
        default=None,
        help="Override Antigravity brain store directory",
    )
    parser.add_argument(
        "--gemini-config-dir",
        default=None,
        help="Override Antigravity config directory (for skills/plugins)",
    )
    parser.add_argument(
        "--gemini-app-dir",
        default=None,
        help="Override Antigravity app directory (for builtin skills/mcp)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output structured JSON diagnostics to stdout",
    )

    args = parser.parse_args(argv)

    try:
        result = inspect_session(
            workspace=args.workspace,
            session_id=args.session_id,
            transcript=args.transcript,
            history=args.history,
            tier=args.tier,
            test_cmd=args.test_cmd,
            test_timeout=args.test_timeout,
            brain_dir=args.brain_dir,
            gemini_config_dir=args.gemini_config_dir,
            gemini_app_dir=args.gemini_app_dir,
        )
    except Exception as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        else:
            print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print_summary(result)

    return 0


if __name__ == "__main__":
    sys.exit(main())
