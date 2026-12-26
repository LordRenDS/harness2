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

"""AntigravitySubstrate: Google Antigravity as a solver substrate.

Carries the c1..c8 surface (ANTIGRAVITY_SURFACE), custom rule and hook validation,
and bridges Antigravity agent sessions with Harness2.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import unquote, urlparse

from .. import config
from ..core import runmark as RM
from ..core import spec as _spec
from ..core import tree as HT
from ..core.tree import (
    SurfaceSpec,
    check_antigravity_hooks,
    check_antigravity_plugins,
    check_hooks,
    check_json_manifest,
    check_mcp_config,
    check_rules,
)
from .base import Install, Launcher, RunRequest, Substrate

if "agy_cli" not in _spec.CHANNELS:
    _spec.CHANNELS = (*_spec.CHANNELS, "agy_cli")

ANTIGRAVITY_SURFACE = SurfaceSpec(
    name="antigravity",
    always_on=(
        "AGENTS.md",
        "GEMINI.md",
        ".agents/AGENTS.md",
        ".agents/GEMINI.md",
        "LongTermMEMORY.md",
        ".agents/LongTermMEMORY.md",
    ),
    always_on_max=24_000,
    always_on_cap_reason="AGENTS.md and rules must remain concise to avoid context bloat",
    skill_dir=".agents/skills",
    skill_name_rule="overrides_dir",
    trigger_hint="Add trigger to AGENTS.md or .agents/rules/",
    autotrigger_file="AGENTS.md",
    trigger_line="- When {desc}, read .agents/skills/{name}/SKILL.md and follow it.\n",
    subagent_requires_mode=False,
    plugin_dir="plugins",
    hooks_file="hooks.json",
    hook_events=frozenset(
        {
            "SessionStart",
            "PreToolUse",
            "PostToolUse",
            "PreInvocation",
            "PostInvocation",
            "Stop",
        }
    ),
    compile_skill_scripts=True,
    reject_empty_always_on=False,
    rules_dir=".agents/rules",
    stubs=(
        (
            "scripts/README.md",
            "<!-- c7: deterministic helpers, run as `python3 scripts/<name>.py`. "
            "Add one by emitting scripts/<name>.py. -->\n",
        ),
        (
            ".agents/skills/README.md",
            "<!-- c6: reusable workflows. Add one as .agents/skills/<name>/SKILL.md with YAML "
            "frontmatter: `description:` is REQUIRED; `name:` is optional. -->\n",
        ),
        (
            ".agents/rules/README.md",
            "<!-- c2: modular rules. Add one as .agents/rules/<name>.md. "
            "Must be concise (<= 24,000 bytes). -->\n",
        ),
    ),
)


_TRUNC_FMT = "…(+{n} chars — render truncation)"


def _clip(s: Any, n: int) -> str:
    s = "" if s is None else str(s)
    s = s.replace("\x00", "")
    if n <= 0 or len(s) <= n:
        return s
    return s[:n] + _TRUNC_FMT.format(n=len(s) - n)


def _text_of(obj: Any) -> str:
    """Best-effort text extraction from a message-ish payload (str, dict, list)."""
    if obj is None:
        return ""
    if isinstance(obj, str):
        return obj
    if isinstance(obj, dict):
        for k in (
            "content",
            "text",
            "message",
            "summary",
            "error",
            "error_details",
            "output",
            "result",
        ):
            v = obj.get(k)
            if isinstance(v, str) and v.strip():
                return v
            if isinstance(v, (list, dict)):
                t = _text_of(v)
                if t.strip():
                    return t
        return json.dumps(obj, default=str, ensure_ascii=False)
    if isinstance(obj, list):
        return "\n".join(t for t in (_text_of(x) for x in obj) if t.strip())
    return str(obj)


def _normalize_windows_paths(s: str) -> str:
    """Replace Windows backslash path separators with forward slashes."""
    if not s:
        return s
    return s.replace("\\", "/")


def _normalize_obj_paths(obj: Any) -> Any:
    if isinstance(obj, str):
        s = obj
        if len(s) >= 2 and s.startswith('"') and s.endswith('"'):
            try:
                unquoted = json.loads(s)
                if isinstance(unquoted, str):
                    s = unquoted
            except Exception:
                pass
        return s.replace("\\", "/")
    if isinstance(obj, dict):
        return {k: _normalize_obj_paths(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_normalize_obj_paths(v) for v in obj]
    return obj


def _format_tool_args(args: Any) -> str:
    if args is None:
        return ""
    if isinstance(args, str):
        try:
            parsed = json.loads(args)
            return json.dumps(_normalize_obj_paths(parsed), ensure_ascii=False)
        except json.JSONDecodeError:
            return _normalize_windows_paths(args)
    return json.dumps(_normalize_obj_paths(args), ensure_ascii=False)


def _load_full_transcript_index(full_path: Path) -> tuple[dict[int, dict], list[dict]]:
    full_by_step: dict[int, dict] = {}
    full_by_line: list[dict] = []
    if not full_path.is_file():
        return full_by_step, full_by_line
    try:
        raw = full_path.read_text(encoding="utf-8", errors="replace").replace("\x00", "")
        for ln in raw.splitlines():
            ln = ln.strip()
            if not ln.startswith("{"):
                continue
            try:
                fobj = json.loads(ln)
                if isinstance(fobj, dict):
                    if "step_index" in fobj and isinstance(fobj["step_index"], int):
                        full_by_step[fobj["step_index"]] = fobj
                    full_by_line.append(fobj)
            except json.JSONDecodeError:
                continue
    except OSError:
        pass
    return full_by_step, full_by_line


def read_trajectory(
    stream_path: Path,
    *,
    obs_trunc: int = 50_000,
    max_chars: int = 50_000,
    args_trunc: int = 400,
) -> str:
    """Render an Antigravity transcript into the shared grammar.

    Extracts:
    - User inputs -> [USER] <text>
    - Assistant thoughts / plan responses -> [THINK] <thinking>
    - Tool calls -> [ACTION] <tool>(<args>)
    - Tool results -> [OBSERVATION] <output> or [ERROR] <error>
    Respects obs_trunc, args_trunc, max_chars, and Windows path normalization.
    """
    path = Path(stream_path)
    if path.is_dir():
        candidates = [
            path / ".system_generated" / "logs" / "transcript.jsonl",
            path / "transcript.jsonl",
            path / ".system_generated" / "logs" / "transcript_full.jsonl",
            path / "transcript_full.jsonl",
        ]
        for c in candidates:
            if c.is_file():
                path = c
                break

    if not path.is_file():
        return f"(failed to read trajectory: file not found: {stream_path})"

    if path.name == "transcript.jsonl":
        full_path = path.with_name("transcript_full.jsonl")
    else:
        full_path = path.parent / "transcript_full.jsonl"

    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return f"(failed to read trajectory: {e})"

    raw = raw.replace("\x00", "")
    if not raw.strip():
        return "(no parseable events in trajectory)"

    full_by_step, full_by_line = _load_full_transcript_index(full_path)

    lines: list[str] = []
    line_idx = 0
    for raw_line in raw.splitlines():
        raw_line = raw_line.strip()
        if not raw_line.startswith("{"):
            continue
        try:
            obj = json.loads(raw_line)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue

        if obj.get("truncated_fields"):
            step_idx = obj.get("step_index")
            full_obj = None
            if isinstance(step_idx, int) and step_idx in full_by_step:
                full_obj = full_by_step[step_idx]
            elif line_idx < len(full_by_line):
                full_obj = full_by_line[line_idx]
            if full_obj is not None:
                merged = dict(obj)
                merged.update(full_obj)
                obj = merged

        line_idx += 1

        ev_type = str(obj.get("type", ""))
        source = str(obj.get("source", ""))
        status = str(obj.get("status", "")).upper()

        # User input
        if ev_type == "USER_INPUT" or (
            source in ("USER", "USER_EXPLICIT") and ev_type != "SYSTEM_MESSAGE"
        ):
            content = _text_of(
                obj.get("content") or obj.get("text") or obj.get("message")
            ).strip()
            if content:
                lines.append(f"[USER] {_clip(_normalize_windows_paths(content), obs_trunc)}")
            continue

        # Skip internal system setup messages
        if ev_type == "SYSTEM_MESSAGE" or source == "SYSTEM":
            continue

        # Assistant thoughts / planning
        thinking = obj.get("thinking")
        if thinking:
            th_text = _text_of(thinking).strip()
            if th_text:
                lines.append(f"[THINK] {_clip(_normalize_windows_paths(th_text), obs_trunc)}")
        elif ev_type == "PLANNER_RESPONSE" and obj.get("content"):
            c_text = _text_of(obj["content"]).strip()
            if c_text:
                lines.append(f"[THINK] {_clip(_normalize_windows_paths(c_text), obs_trunc)}")

        # Tool calls
        tool_calls = obj.get("tool_calls")
        if isinstance(tool_calls, list):
            for tc in tool_calls:
                if isinstance(tc, dict):
                    t_name = tc.get("name") or tc.get("tool") or "tool"
                    t_args = tc.get("args") if "args" in tc else tc.get("arguments")
                    args_str = _format_tool_args(t_args)
                    lines.append(f"[ACTION] {t_name}({_clip(args_str, args_trunc)})")
        elif ev_type in ("TOOL_CALL", "tool_call", "CALL_TOOL"):
            t_name = obj.get("name") or obj.get("tool") or "tool"
            t_args = obj.get("args") if "args" in obj else obj.get("arguments")
            args_str = _format_tool_args(t_args)
            lines.append(f"[ACTION] {t_name}({_clip(args_str, args_trunc)})")

        # Tool observations or errors
        has_error = (
            status in ("ERROR", "FAILED")
            or bool(obj.get("error"))
            or bool(obj.get("error_details"))
        )
        if has_error:
            err_val = (
                obj.get("error")
                or obj.get("error_details")
                or obj.get("content")
                or obj.get("message")
            )
            err_text = _text_of(err_val).strip()
            lines.append(f"[ERROR] {_clip(_normalize_windows_paths(err_text), obs_trunc)}")
        elif status == "DONE" or ev_type in (
            "GENERIC",
            "TOOL_RESULT",
            "TOOL_OUTPUT",
            "OBSERVATION",
            "TOOL_RESPONSE",
        ):
            obs_val = obj.get("content") or obj.get("output") or obj.get("result")
            if obs_val is not None:
                obs_text = _text_of(obs_val).strip()
                lines.append(
                    f"[OBSERVATION] {_clip(_normalize_windows_paths(obs_text), obs_trunc)}"
                )

    rendered = "\n".join(lines).strip()
    if not rendered:
        return "(no parseable events in trajectory)"
    if len(rendered) > max_chars:
        dropped = len(rendered) - max_chars
        rendered = rendered[:max_chars] + "\n" + _TRUNC_FMT.format(n=dropped)
    return rendered


def _normalize_workspace_uri_or_path(uri_or_path: str | Path) -> str:
    s = str(uri_or_path).strip()
    if s.startswith("file://"):
        parsed = urlparse(s)
        p = unquote(parsed.path)
        if len(p) > 2 and p[0] == "/" and p[2] == ":":
            p = p[1:]
        s = p
    s = s.replace("\\", "/")
    return s.rstrip("/").lower()


def _extract_workspace_strings(obj: Any) -> list[str]:
    extracted: list[str] = []
    if obj is None:
        return extracted
    if isinstance(obj, str):
        s = obj.strip()
        if s.startswith("[") and s.endswith("]"):
            try:
                parsed = json.loads(s)
                extracted.extend(_extract_workspace_strings(parsed))
                return extracted
            except Exception:
                pass
        extracted.append(s)
    elif isinstance(obj, list):
        for item in obj:
            extracted.extend(_extract_workspace_strings(item))
    elif isinstance(obj, dict):
        for k in (
            "workspace_uris",
            "workspace_uri",
            "workspaces",
            "workspace",
            "workspace_path",
        ):
            if k in obj:
                extracted.extend(_extract_workspace_strings(obj[k]))
    return extracted


def discover_transcripts(
    brain_dir: Path | None = None,
    workspace_path: Path | None = None,
) -> list[Path]:
    """Discover transcript files in Antigravity's brain store, optionally filtered by workspace."""
    if brain_dir is None:
        brain_dir = Path.home() / ".gemini" / "antigravity" / "brain"
    else:
        brain_dir = Path(brain_dir)

    if not brain_dir.is_dir():
        return []

    targets: set[str] = set()
    if workspace_path is not None:
        targets.add(_normalize_workspace_uri_or_path(workspace_path))
        try:
            targets.add(_normalize_workspace_uri_or_path(Path(workspace_path).resolve()))
        except Exception:
            pass

    # Preload conversation_summaries.db if present
    db_candidates = [
        brain_dir.parent / "conversation_summaries.db",
        brain_dir / "conversation_summaries.db",
    ]
    db_workspaces: dict[str, list[str]] = {}
    for db_file in db_candidates:
        if db_file.is_file():
            try:
                con = sqlite3.connect(db_file)
                cur = con.cursor()
                rows = cur.execute(
                    "SELECT conversation_id, workspace_uris FROM conversation_summaries"
                ).fetchall()
                for cid, uris_raw in rows:
                    if cid and uris_raw:
                        db_workspaces.setdefault(str(cid), []).extend(
                            _extract_workspace_strings(uris_raw)
                        )
                con.close()
            except Exception:
                pass

    found: list[Path] = []
    for entry in brain_dir.iterdir():
        if not entry.is_dir():
            continue

        transcript_candidates = [
            entry / ".system_generated" / "logs" / "transcript.jsonl",
            entry / "transcript.jsonl",
            entry / ".system_generated" / "logs" / "transcript_full.jsonl",
            entry / "transcript_full.jsonl",
        ]
        t_path = None
        for cand in transcript_candidates:
            if cand.is_file():
                t_path = cand
                break
        if t_path is None:
            continue

        if not targets:
            found.append(t_path)
            continue

        matched = False
        ws_strings: list[str] = []

        if entry.name in db_workspaces:
            ws_strings.extend(db_workspaces[entry.name])

        meta_candidates = [
            entry / "metadata.json",
            entry / ".system_generated" / "metadata.json",
            entry / "session.json",
            entry / ".session.json",
        ]
        for mc in meta_candidates:
            if mc.is_file():
                try:
                    m_data = json.loads(mc.read_text(encoding="utf-8", errors="replace"))
                    ws_strings.extend(_extract_workspace_strings(m_data))
                except Exception:
                    pass

        for ws in ws_strings:
            norm = _normalize_workspace_uri_or_path(ws)
            if norm in targets:
                matched = True
                break

        if matched:
            found.append(t_path)

    found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return found


def _read_file_safe(p: Path) -> str | None:
    if p.is_file():
        try:
            return p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
    return None


def _parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Parse YAML frontmatter from markdown text.

    Returns (metadata_dict, body_text).
    """
    text = text.lstrip("\ufeff")
    metadata: dict[str, Any] = {}
    body = text

    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            fm_text = parts[1]
            body = parts[2].lstrip("\r\n")
            current_key: str | None = None
            current_lines: list[str] = []

            def _commit_key() -> None:
                nonlocal current_key, current_lines
                if current_key is not None:
                    val = "\n".join(current_lines).strip()
                    if len(val) >= 2 and (
                        (val[0] == '"' and val[-1] == '"')
                        or (val[0] == "'" and val[-1] == "'")
                    ):
                        val = val[1:-1]
                    elif val.lower() == "true":
                        metadata[current_key] = True
                        current_key, current_lines = None, []
                        return
                    elif val.lower() == "false":
                        metadata[current_key] = False
                        current_key, current_lines = None, []
                        return
                    metadata[current_key] = val
                    current_key, current_lines = None, []

            for raw_line in fm_text.splitlines():
                line = raw_line.rstrip()
                if not line.strip() or line.strip().startswith("#"):
                    continue
                if not raw_line.startswith((" ", "\t")) and ":" in line:
                    _commit_key()
                    k, v = line.split(":", 1)
                    current_key = k.strip()
                    v_str = v.strip()
                    if v_str in (">", "|", ">-", "|-"):
                        current_lines = []
                    elif v_str:
                        current_lines = [v_str]
                    else:
                        current_lines = []
                elif current_key is not None and (
                    raw_line.startswith((" ", "\t")) or not line.strip()
                ):
                    current_lines.append(line.strip())
            _commit_key()
            return metadata, body

    # Fallback without --- delimiters
    lines = text.splitlines()
    body_start_idx = 0
    in_header = True
    current_key = None
    current_lines = []

    def _commit_key_fallback() -> None:
        nonlocal current_key, current_lines
        if current_key is not None:
            val = "\n".join(current_lines).strip()
            if len(val) >= 2 and (
                (val[0] == '"' and val[-1] == '"')
                or (val[0] == "'" and val[-1] == "'")
            ):
                val = val[1:-1]
            elif val.lower() == "true":
                metadata[current_key] = True
                current_key, current_lines = None, []
                return
            elif val.lower() == "false":
                metadata[current_key] = False
                current_key, current_lines = None, []
                return
            metadata[current_key] = val
            current_key, current_lines = None, []

    for idx, raw_line in enumerate(lines):
        s = raw_line.strip()
        if not s:
            if metadata or current_key:
                body_start_idx = idx + 1
                break
            continue
        if (
            not raw_line.startswith((" ", "\t"))
            and ":" in s
            and in_header
            and not s.startswith("#")
        ):
            _commit_key_fallback()
            k, v = s.split(":", 1)
            current_key = k.strip()
            v_str = v.strip()
            if v_str in (">", "|", ">-", "|-"):
                current_lines = []
            elif v_str:
                current_lines = [v_str]
            else:
                current_lines = []
        elif current_key is not None and in_header and raw_line.startswith((" ", "\t")):
            current_lines.append(s)
        else:
            in_header = False
            body_start_idx = idx
            break
    _commit_key_fallback()

    if metadata:
        body = "\n".join(lines[body_start_idx:]).lstrip("\r\n")
    return metadata, body


def _resolve_manifest_path(raw_path: str, base_dir: Path, workspace: Path) -> Path:
    s = str(raw_path).strip()
    if s.startswith("~"):
        return Path(s).expanduser()
    p = Path(s)
    if p.is_absolute():
        return p
    cand = base_dir / p
    if cand.exists():
        return cand
    return workspace / p


def _matches_filter_list(name: str, path_str: str, items: list[str]) -> bool:
    norm_path = path_str.replace("\\", "/")
    for item in items:
        s = str(item).strip()
        if not s:
            continue
        if "/" in s or "\\" in s:
            norm_item = s.replace("\\", "/")
            if norm_path.endswith(norm_item):
                return True
        elif name == s:
            return True
    return False


def _resolve_plugin_dirs(
    workspace: Path,
    gemini_config_dir: Path,
) -> list[tuple[str, Path]]:
    """Resolve all plugin directories across default folders and plugins.json manifests."""
    seen_paths: set[str] = set()
    resolved: list[tuple[str, Path]] = []

    def _add_plugin(p_dir: Path) -> None:
        if not p_dir.is_dir():
            return
        try:
            key = str(p_dir.resolve()).lower()
        except OSError:
            key = str(p_dir).lower()
        if key in seen_paths:
            return
        seen_paths.add(key)
        resolved.append((p_dir.name, p_dir))

    def _scan_dir(
        d: Path,
        include_only: list[str] | None = None,
        exclude: list[str] | None = None,
    ) -> None:
        if not d.is_dir():
            return
        # Direct plugin directory (contains plugin.json directly)
        if (d / "plugin.json").is_file():
            if include_only and not _matches_filter_list(d.name, str(d), include_only):
                return
            if exclude and _matches_filter_list(d.name, str(d), exclude):
                return
            _add_plugin(d)
            return
        # Otherwise scan one level deep
        for child in sorted(d.iterdir()):
            if not child.is_dir():
                continue
            if include_only and not _matches_filter_list(child.name, str(child), include_only):
                continue
            if exclude and _matches_filter_list(child.name, str(child), exclude):
                continue
            _add_plugin(child)

    visited_manifests: set[str] = set()

    def _process_manifest(manifest_path: Path) -> None:
        if not manifest_path.is_file():
            return
        try:
            m_key = str(manifest_path.resolve()).lower()
        except OSError:
            m_key = str(manifest_path).lower()
        if m_key in visited_manifests:
            return
        visited_manifests.add(m_key)
        raw = _read_file_safe(manifest_path)
        if not raw:
            return
        try:
            data = json.loads(raw)
        except Exception:
            return
        if not isinstance(data, dict):
            return
        base_dir = manifest_path.parent
        for inh in data.get("inherits", []) or []:
            if isinstance(inh, dict) and isinstance(inh.get("path"), str) and inh["path"].strip():
                _process_manifest(_resolve_manifest_path(inh["path"], base_dir, workspace))
        for ent in data.get("entries", []) or []:
            if isinstance(ent, dict) and isinstance(ent.get("path"), str) and ent["path"].strip():
                target = _resolve_manifest_path(ent["path"], base_dir, workspace)
                inc = ent.get("include_only") if isinstance(ent.get("include_only"), list) else None
                exc = ent.get("exclude") if isinstance(ent.get("exclude"), list) else None
                _scan_dir(target, include_only=inc, exclude=exc)

    _scan_dir(gemini_config_dir / "plugins")
    _scan_dir(workspace / ".agents" / "plugins")
    _process_manifest(workspace / ".agents" / "plugins.json")
    _process_manifest(gemini_config_dir / "plugins.json")

    return resolved


def _parse_mcp_config_servers(mcp_file: Path, scope: str) -> list[dict[str, Any]]:
    raw = _read_file_safe(mcp_file)
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except Exception:
        return []
    if not isinstance(data, dict):
        return []
    mcp_servers = data.get("mcpServers")
    if not isinstance(mcp_servers, dict):
        return []
    out: list[dict[str, Any]] = []
    for s_name, spec in sorted(mcp_servers.items()):
        if not isinstance(spec, dict):
            continue
        out.append({
            "name": s_name,
            "path": str(mcp_file),
            "scope": scope,
            "config": spec,
            "tools": [],
            "instructions": None,
        })
    return out


def discover_full_harness(
    workspace: Path | str,
    gemini_config_dir: Path | str | None = None,
    gemini_app_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Comprehensively catalog all 8 components (c1..c8) across workspace and global Antigravity.

    Cataloged components:
    - c1_prompt: workspace AGENTS.md, GEMINI.md, .agents/AGENTS.md, .agents/GEMINI.md, and global AGENTS.md
    - c2_guardrails: modular rules in workspace and resolved plugin rules with frontmatter
    - c3_memory: LongTermMEMORY.md, .agents/LongTermMEMORY.md, and memory configurations
    - c4_tools: MCP server directories, tool schemas, and mcp_config.json servers
    - c5_subagents: subagent definitions in workspace, global config, and resolved plugins
    - c6_skills: catalog of workspace, plugin, global, and builtin skills
    - c7_scripts: deterministic helpers in workspace scripts/ and skill scripts/
    - c8_plugins_hooks: .agents/hooks.json, hooks.json, workspace plugins, and installed/declared plugins
    """
    workspace = Path(workspace)
    if gemini_config_dir is None:
        gemini_config_dir = Path.home() / ".gemini" / "config"
    else:
        gemini_config_dir = Path(gemini_config_dir)

    if gemini_app_dir is None:
        gemini_app_dir = Path.home() / ".gemini" / "antigravity"
    else:
        gemini_app_dir = Path(gemini_app_dir)

    plugin_dirs = _resolve_plugin_dirs(workspace, gemini_config_dir)

    # 1. c1_prompt
    ws_agents = workspace / "AGENTS.md"
    ws_gemini = workspace / "GEMINI.md"
    ws_dot_agents = workspace / ".agents" / "AGENTS.md"
    ws_dot_gemini = workspace / ".agents" / "GEMINI.md"
    gl_agents = gemini_config_dir / "AGENTS.md"

    def _prompt_entry(p: Path) -> dict[str, Any]:
        exists = p.is_file()
        return {
            "path": str(p),
            "exists": exists,
            "content": _read_file_safe(p),
            "size": p.stat().st_size if exists else 0,
        }

    c1_prompt: dict[str, Any] = {
        "workspace_agents": _prompt_entry(ws_agents),
        "workspace_gemini": _prompt_entry(ws_gemini),
        "workspace_dot_agents": _prompt_entry(ws_dot_agents),
        "workspace_dot_gemini": _prompt_entry(ws_dot_gemini),
    }
    if gl_agents.is_file():
        c1_prompt["global_agents"] = _prompt_entry(gl_agents)
    c1_prompt["all_files"] = [
        v for v in c1_prompt.values() if isinstance(v, dict) and v.get("exists")
    ]

    # 2. c2_guardrails
    ws_rules: list[dict[str, Any]] = []
    plugin_rules: list[dict[str, Any]] = []

    ws_rules_dir = workspace / ".agents" / "rules"
    if ws_rules_dir.is_dir():
        for rf in sorted(ws_rules_dir.glob("*.md")):
            if not rf.is_file():
                continue
            raw = _read_file_safe(rf) or ""
            fm, body = _parse_frontmatter(raw)
            ws_rules.append({
                "name": rf.stem,
                "path": str(rf),
                "scope": "workspace",
                "trigger": fm.get("trigger"),
                "description": fm.get("description", ""),
                "frontmatter": fm,
                "content": raw,
                "body": body,
            })

    for p_name, p_dir in plugin_dirs:
        p_rules_dir = p_dir / "rules"
        if p_rules_dir.is_dir():
            for rf in sorted(p_rules_dir.glob("*.md")):
                if not rf.is_file():
                    continue
                raw = _read_file_safe(rf) or ""
                fm, body = _parse_frontmatter(raw)
                plugin_rules.append({
                    "name": rf.stem,
                    "path": str(rf),
                    "scope": f"plugin:{p_name}",
                    "plugin": p_name,
                    "trigger": fm.get("trigger"),
                    "description": fm.get("description", ""),
                    "frontmatter": fm,
                    "content": raw,
                    "body": body,
                })

    c2_guardrails = {
        "workspace_rules": ws_rules,
        "plugin_rules": plugin_rules,
        "rules": ws_rules + plugin_rules,
    }

    # 3. c3_memory
    lt_mem = workspace / "LongTermMEMORY.md"
    dot_lt_mem = workspace / ".agents" / "LongTermMEMORY.md"
    dot_mem_exists = dot_lt_mem.is_file()
    dot_mem_content = _read_file_safe(dot_lt_mem) if dot_mem_exists else None

    active_mem_path = lt_mem if lt_mem.is_file() else (dot_lt_mem if dot_mem_exists else lt_mem)
    mem_exists = active_mem_path.is_file()
    mem_content = _read_file_safe(active_mem_path) if mem_exists else None

    memory_configs: list[dict[str, Any]] = []
    for cand in [
        "memory.json",
        "memory.yaml",
        "memory.yml",
        "memory.md",
        ".agents/memory.json",
        ".agents/memory.yaml",
        ".agents/memory.md",
    ]:
        cp = workspace / cand
        if cp.is_file():
            memory_configs.append({
                "name": cp.name,
                "path": str(cp),
                "exists": True,
                "content": _read_file_safe(cp),
            })

    c3_memory = {
        "path": str(active_mem_path),
        "exists": mem_exists,
        "content": mem_content,
        "long_term_memory": {
            "path": str(active_mem_path),
            "exists": mem_exists,
            "content": mem_content,
        },
        "dot_long_term_memory": {
            "path": str(dot_lt_mem),
            "exists": dot_mem_exists,
            "content": dot_mem_content,
        },
        "memory_configs": memory_configs,
    }

    # 4. c4_tools
    servers: list[dict[str, Any]] = []
    configured_servers: list[dict[str, Any]] = []
    all_tools: list[dict[str, Any]] = []

    mcp_dir = gemini_app_dir / "mcp"
    if mcp_dir.is_dir():
        for s_dir in sorted(mcp_dir.iterdir()):
            if not s_dir.is_dir():
                continue
            server_tools: list[dict[str, Any]] = []
            instructions_file = s_dir / "instructions.md"
            instructions_text = (
                _read_file_safe(instructions_file)
                if instructions_file.is_file()
                else None
            )

            for jf in sorted(s_dir.glob("*.json")):
                if not jf.is_file():
                    continue
                raw = _read_file_safe(jf)
                doc: dict[str, Any] = {}
                if raw:
                    try:
                        parsed = json.loads(raw)
                        if isinstance(parsed, dict):
                            doc = parsed
                    except Exception:
                        pass
                t_name = doc.get("name") or jf.stem
                t_desc = doc.get("description", "")
                tool_entry = {
                    "name": t_name,
                    "description": t_desc,
                    "server": s_dir.name,
                    "path": str(jf),
                    "schema": doc,
                }
                server_tools.append(tool_entry)
                all_tools.append(tool_entry)

            servers.append({
                "name": s_dir.name,
                "path": str(s_dir),
                "tools": server_tools,
                "instructions": instructions_text,
            })

    mcp_cfg_sources: list[tuple[str, Path]] = [
        ("workspace", workspace / "mcp_config.json"),
        ("workspace", workspace / ".agents" / "mcp_config.json"),
        ("global", gemini_config_dir / "mcp_config.json"),
    ]
    for p_name, p_dir in plugin_dirs:
        mcp_cfg_sources.append((f"plugin:{p_name}", p_dir / "mcp_config.json"))

    seen_mcp_files: set[str] = set()
    for scope, mcp_file in mcp_cfg_sources:
        if not mcp_file.is_file():
            continue
        try:
            mk = str(mcp_file.resolve()).lower()
        except OSError:
            mk = str(mcp_file).lower()
        if mk in seen_mcp_files:
            continue
        seen_mcp_files.add(mk)
        for entry in _parse_mcp_config_servers(mcp_file, scope):
            configured_servers.append(entry)
            servers.append(entry)

    c4_tools = {
        "servers": servers,
        "configured_servers": configured_servers,
        "tools": all_tools,
    }

    # 5. c5_subagents
    subagents: list[dict[str, Any]] = []
    seen_agent_paths: set[str] = set()

    def _scan_agents_dir(d: Path, scope: str, plugin_name: str | None = None) -> None:
        if not d.is_dir():
            return
        for f in sorted(d.glob("*.md")):
            if not f.is_file():
                continue
            try:
                ak = str(f.resolve()).lower()
            except OSError:
                ak = str(f).lower()
            if ak in seen_agent_paths:
                continue
            seen_agent_paths.add(ak)
            content = _read_file_safe(f) or ""
            fm, body = _parse_frontmatter(content)
            item: dict[str, Any] = {
                "name": fm.get("name") or f.stem,
                "path": str(f),
                "scope": scope,
                "description": fm.get("description", ""),
                "frontmatter": fm,
                "content": content,
                "body": body,
            }
            if plugin_name:
                item["plugin"] = plugin_name
            subagents.append(item)

    agents_dir = workspace / ".agents" / "agents"
    _scan_agents_dir(agents_dir, "workspace")
    _scan_agents_dir(gemini_config_dir / "agents", "global")
    for p_name, p_dir in plugin_dirs:
        _scan_agents_dir(p_dir / "agents", f"plugin:{p_name}", plugin_name=p_name)

    c5_subagents = {
        "dir": str(agents_dir),
        "exists": agents_dir.is_dir() or bool(subagents),
        "subagents": subagents,
        "agents": subagents,
    }

    # 6. c6_skills
    seen_skill_paths: set[str] = set()

    def _catalog_skill(skill_md: Path, scope: str) -> dict[str, Any] | None:
        if not skill_md.is_file():
            return None
        try:
            sk_key = str(skill_md.resolve()).lower()
        except OSError:
            sk_key = str(skill_md).lower()
        if sk_key in seen_skill_paths:
            return None
        seen_skill_paths.add(sk_key)
        content = _read_file_safe(skill_md) or ""
        fm, body = _parse_frontmatter(content)
        name = fm.get("name") or skill_md.parent.name
        desc = fm.get("description", "")
        return {
            "name": name,
            "description": desc,
            "path": str(skill_md),
            "scope": scope,
            "skill_dir": str(skill_md.parent),
            "frontmatter": fm,
            "body": body,
        }

    skills: list[dict[str, Any]] = []

    # 1. workspace: workspace / .agents / skills / * / SKILL.md
    ws_skills_dir = workspace / ".agents" / "skills"
    if ws_skills_dir.is_dir():
        for d in sorted(ws_skills_dir.iterdir()):
            if d.is_dir():
                sk = _catalog_skill(d / "SKILL.md", "workspace")
                if sk:
                    skills.append(sk)

    # 2. plugins: resolved plugin dirs (default plugins/ + plugins.json)
    for p_name, p_dir in plugin_dirs:
        p_skills_dir = p_dir / "skills"
        if p_skills_dir.is_dir():
            for d in sorted(p_skills_dir.iterdir()):
                if d.is_dir():
                    sk = _catalog_skill(d / "SKILL.md", f"plugin:{p_name}")
                    if sk:
                        skills.append(sk)

    # 3. global: gemini_config_dir / skills / * / SKILL.md
    gl_skills_dir = gemini_config_dir / "skills"
    if gl_skills_dir.is_dir():
        for d in sorted(gl_skills_dir.iterdir()):
            if d.is_dir():
                sk = _catalog_skill(d / "SKILL.md", "global")
                if sk:
                    skills.append(sk)

    # 4. builtin: gemini_app_dir / builtin / skills / * / SKILL.md
    builtin_skills_dir = gemini_app_dir / "builtin" / "skills"
    if builtin_skills_dir.is_dir():
        for d in sorted(builtin_skills_dir.iterdir()):
            if d.is_dir():
                sk = _catalog_skill(d / "SKILL.md", "builtin")
                if sk:
                    skills.append(sk)

    c6_skills = {
        "skills": skills,
        "by_name": {s["name"]: s for s in skills},
        "by_scope": {
            "workspace": [s for s in skills if s["scope"] == "workspace"],
            "global": [s for s in skills if s["scope"] == "global"],
            "builtin": [s for s in skills if s["scope"] == "builtin"],
            "plugin": [s for s in skills if s["scope"].startswith("plugin:")],
        },
    }

    # 7. c7_scripts
    ws_scripts: list[dict[str, Any]] = []
    skill_scripts: list[dict[str, Any]] = []

    # workspace scripts in workspace / scripts / *.py
    top_scripts_dir = workspace / "scripts"
    if top_scripts_dir.is_dir():
        for f in sorted(top_scripts_dir.glob("*.py")):
            if f.is_file():
                ws_scripts.append({
                    "name": f.name,
                    "path": str(f),
                    "scope": "workspace",
                    "skill": None,
                })

    # skill scripts in workspace skills
    if ws_skills_dir.is_dir():
        for sd in sorted(ws_skills_dir.iterdir()):
            if sd.is_dir():
                scr_dir = sd / "scripts"
                if scr_dir.is_dir():
                    for sf in sorted(scr_dir.iterdir()):
                        if sf.is_file():
                            skill_scripts.append({
                                "name": sf.name,
                                "path": str(sf),
                                "scope": "workspace",
                                "skill": sd.name,
                            })

    # skill scripts in other skills (plugin, global, builtin)
    for sk in skills:
        if sk["scope"] != "workspace":
            s_path = Path(sk["skill_dir"]) / "scripts"
            if s_path.is_dir():
                for sf in sorted(s_path.iterdir()):
                    if sf.is_file():
                        skill_scripts.append({
                            "name": sf.name,
                            "path": str(sf),
                            "scope": sk["scope"],
                            "skill": sk["name"],
                        })

    c7_scripts = {
        "scripts": ws_scripts + skill_scripts,
        "workspace_scripts": ws_scripts,
        "skill_scripts": skill_scripts,
    }

    # 8. c8_plugins_hooks
    def _hooks_entry(hf: Path) -> dict[str, Any]:
        exists = hf.is_file()
        content = _read_file_safe(hf) if exists else None
        valid = False
        data = None
        if content:
            try:
                parsed = json.loads(content)
                if isinstance(parsed, dict):
                    data = parsed
                    valid = True
            except Exception:
                pass
        return {
            "path": str(hf),
            "exists": exists,
            "valid_json": valid,
            "content": content,
            "data": data,
        }

    dot_hooks_info = _hooks_entry(workspace / ".agents" / "hooks.json")
    root_hooks_info = _hooks_entry(workspace / "hooks.json")
    active_hooks_info = dot_hooks_info if dot_hooks_info["exists"] else root_hooks_info

    ws_plugins_dir = workspace / "plugins"
    ws_plugins_entries = []
    if ws_plugins_dir.is_dir():
        ws_plugins_entries = [e.name for e in sorted(ws_plugins_dir.iterdir())]

    installed_plugins: list[dict[str, Any]] = []
    for p_dir_name, p_dir in plugin_dirs:
        p_manifest = p_dir / "plugin.json"
        p_name = p_dir_name
        p_version = None
        p_desc = ""
        p_data = None
        if p_manifest.is_file():
            raw_p = _read_file_safe(p_manifest)
            if raw_p:
                try:
                    p_data = json.loads(raw_p)
                    if isinstance(p_data, dict):
                        p_name = p_data.get("name") or p_name
                        p_version = p_data.get("version")
                        p_desc = p_data.get("description", "")
                except Exception:
                    pass
        installed_plugins.append({
            "name": p_name,
            "version": p_version,
            "description": p_desc,
            "path": str(p_dir),
            "manifest": p_data,
        })

    c8_plugins_hooks = {
        "hooks": active_hooks_info,
        "dot_agents_hooks": dot_hooks_info,
        "root_hooks": root_hooks_info,
        "workspace_plugins": {
            "path": str(ws_plugins_dir),
            "exists": ws_plugins_dir.is_dir(),
            "entries": ws_plugins_entries,
        },
        "installed_plugins": installed_plugins,
        "plugins": installed_plugins,
    }

    return {
        "workspace": str(workspace),
        "c1_prompt": c1_prompt,
        "c2_guardrails": c2_guardrails,
        "c3_memory": c3_memory,
        "c4_tools": c4_tools,
        "c5_subagents": c5_subagents,
        "c6_skills": c6_skills,
        "c7_scripts": c7_scripts,
        "c8_plugins_hooks": c8_plugins_hooks,
    }


_AGY_INSTALL_MODES = (
    "antigravity_workspace",
    "antigravity_root",
    "workspace_agents_md",
    "workspace",
)

ANTIGRAVITY_ROOT_ENTRIES = (
    "AGENTS.md",
    "GEMINI.md",
    "LongTermMEMORY.md",
    ".agents",
    "scripts",
    "hooks.json",
    "mcp_config.json",
    "plugins",
)


def find_agy_bin() -> str | None:
    """Locate the Antigravity CLI binary (`agy` or `agy.exe`)."""
    env_bin = os.environ.get("AGY_BIN", "").strip()
    if env_bin:
        return env_bin
    for name in ("agy", "agy.exe"):
        found = shutil.which(name)
        if found:
            return found
    win_candidates = [
        Path.home() / "AppData" / "Local" / "agy" / "bin" / "agy.exe",
        Path.home() / "AppData" / "Local" / "Programs" / "Antigravity" / "bin" / "agy.exe",
        Path.home() / "AppData" / "Local" / "Programs" / "agy" / "bin" / "agy.exe",
    ]
    for cand in win_candidates:
        if cand.is_file():
            return str(cand)
    return None


def parse_agy_stream_output(raw_output: str, prompt: str = "") -> list[dict[str, Any]]:
    """Convert `agy --output-format stream-json` (or plain text/JSON) into canonical transcript steps."""
    steps: list[dict[str, Any]] = []
    plain_lines: list[str] = []

    def _flush_plain() -> None:
        nonlocal plain_lines
        if not plain_lines:
            return
        text = "\n".join(plain_lines).strip()
        plain_lines = []
        if text:
            steps.append({
                "type": "PLANNER_RESPONSE",
                "content": text,
            })

    cleaned = (raw_output or "").replace("\x00", "")
    for line in cleaned.splitlines():
        stripped = line.strip()
        if not stripped:
            if plain_lines:
                plain_lines.append("")
            continue

        obj: dict[str, Any] | None = None
        if stripped.startswith("{"):
            try:
                parsed = json.loads(stripped)
                if isinstance(parsed, dict):
                    obj = parsed
            except json.JSONDecodeError:
                obj = None

        if obj is None:
            plain_lines.append(line)
            continue

        _flush_plain()

        ev_type = str(obj.get("type", ""))
        role = str(obj.get("role", ""))

        # Already canonical Antigravity step type
        if ev_type in (
            "USER_INPUT",
            "PLANNER_RESPONSE",
            "TOOL_RESPONSE",
            "TOOL_RESULT",
            "TOOL_OUTPUT",
            "OBSERVATION",
            "TOOL_CALL",
            "CALL_TOOL",
            "GENERIC",
        ):
            step: dict[str, Any] = {"type": ev_type}
            for k in (
                "step_index",
                "content",
                "thinking",
                "tool_calls",
                "status",
                "tool",
                "name",
                "args",
                "arguments",
                "error",
                "error_details",
                "output",
                "result",
            ):
                if k in obj and obj[k] is not None:
                    step[k] = obj[k]
            if ev_type == "TOOL_RESPONSE" and "status" not in step:
                step["status"] = "DONE"
            steps.append(step)
            continue

        # User input in stream-json
        if role == "user" or ev_type == "user":
            u_text = _text_of(obj.get("content") or obj.get("message") or obj.get("text")).strip()
            steps.append({"type": "USER_INPUT", "content": u_text})
            continue

        # Tool result in stream-json
        if ev_type == "tool_result" or "tool_result" in obj:
            res_text = _text_of(
                obj.get("content")
                or obj.get("output")
                or obj.get("tool_result")
                or obj.get("result")
            ).strip()
            steps.append({
                "type": "TOOL_RESPONSE",
                "status": "ERROR" if obj.get("is_error") else str(obj.get("status") or "DONE"),
                "content": res_text,
            })
            continue

        # Assistant / planner / delta / tool_use / tool_call
        thinking_parts: list[str] = []
        content_parts: list[str] = []
        tc_list: list[dict[str, Any]] = []

        if obj.get("thinking"):
            th = _text_of(obj["thinking"]).strip()
            if th:
                thinking_parts.append(th)

        if isinstance(obj.get("tool_calls"), list):
            for tc in obj["tool_calls"]:
                if isinstance(tc, dict):
                    tc_list.append(tc)

        for tc_key in ("tool_use", "tool_call"):
            if isinstance(obj.get(tc_key), dict):
                t_obj = obj[tc_key]
                t_name = t_obj.get("name") or t_obj.get("tool") or "tool"
                t_args = (
                    t_obj.get("input")
                    if "input" in t_obj
                    else t_obj.get("args", t_obj.get("arguments", {}))
                )
                tc_list.append({"name": t_name, "args": t_args})

        if ev_type in ("tool_use", "tool_call"):
            t_name = obj.get("name") or obj.get("tool") or "tool"
            t_args = (
                obj.get("input")
                if "input" in obj
                else obj.get("args", obj.get("arguments", {}))
            )
            tc_list.append({"name": t_name, "args": t_args})

        def _extract_payload(payload: Any) -> None:
            if payload is None:
                return
            if isinstance(payload, str):
                if payload.strip():
                    content_parts.append(payload.strip())
                return
            if isinstance(payload, list):
                for item in payload:
                    if isinstance(item, dict):
                        b_type = str(item.get("type", ""))
                        if b_type == "thinking":
                            th_txt = _text_of(item.get("thinking") or item.get("text")).strip()
                            if th_txt:
                                thinking_parts.append(th_txt)
                        elif b_type in ("tool_use", "tool_call"):
                            t_name = item.get("name") or item.get("tool") or "tool"
                            t_args = (
                                item.get("input")
                                if "input" in item
                                else item.get("args", item.get("arguments", {}))
                            )
                            tc_list.append({"name": t_name, "args": t_args})
                        else:
                            txt = _text_of(item).strip()
                            if txt:
                                content_parts.append(txt)
                    else:
                        txt = _text_of(item).strip()
                        if txt:
                            content_parts.append(txt)
                return
            if isinstance(payload, dict):
                if payload.get("thinking"):
                    th_txt = _text_of(payload["thinking"]).strip()
                    if th_txt:
                        thinking_parts.append(th_txt)
                if isinstance(payload.get("tool_calls"), list):
                    for tc in payload["tool_calls"]:
                        if isinstance(tc, dict):
                            tc_list.append(tc)
                if "content" in payload:
                    _extract_payload(payload["content"])
                elif "text" in payload:
                    _extract_payload(payload["text"])
                else:
                    txt = _text_of(payload).strip()
                    if txt:
                        content_parts.append(txt)

        if "message" in obj:
            _extract_payload(obj["message"])
        elif "content" in obj:
            _extract_payload(obj["content"])
        elif "delta" in obj:
            _extract_payload(obj["delta"])
        elif "text" in obj:
            _extract_payload(obj["text"])
        elif "result" in obj:
            _extract_payload(obj["result"])

        p_step: dict[str, Any] = {
            "type": "PLANNER_RESPONSE",
            "content": "\n".join(content_parts).strip(),
        }
        if thinking_parts:
            p_step["thinking"] = "\n".join(thinking_parts).strip()
        if tc_list:
            p_step["tool_calls"] = tc_list
        if obj.get("status"):
            p_step["status"] = obj["status"]
        if obj.get("error") or obj.get("is_error"):
            p_step["status"] = "ERROR"
            p_step["error"] = _text_of(
                obj.get("error") or obj.get("message") or obj.get("content") or obj
            ).strip()

        if p_step.get("content") or p_step.get("thinking") or p_step.get("tool_calls") or p_step.get("error"):
            steps.append(p_step)

    _flush_plain()

    if prompt and not any(s.get("type") == "USER_INPUT" for s in steps):
        steps.insert(0, {"step_index": 0, "type": "USER_INPUT", "content": prompt})

    for idx, s in enumerate(steps):
        s["step_index"] = idx

    return steps


class AntigravitySubstrate:
    """Google Antigravity as a solver substrate."""

    name: str = "antigravity"

    def __init__(
        self,
        launcher: Launcher | None = None,
        runs_root: Path | None = None,
        *,
        run_agy: bool = False,
        workspace_root: Path | None = None,
        effort: str = "medium",
    ):
        self._launcher = launcher
        self._runs_root = Path(runs_root) if runs_root is not None else None
        self._run_agy = bool(run_agy)
        self._workspace_root = Path(workspace_root) if workspace_root is not None else None
        self._effort = effort or "medium"

    def surface(self) -> SurfaceSpec:
        return ANTIGRAVITY_SURFACE

    def run_env(self, base_env: Mapping[str, str] | None = None) -> dict[str, str]:
        """Return copy of base_env (default os.environ) with runner and host secrets removed."""
        return config.scrub_env(base_env)

    def materialise(
        self,
        tree_dir: Path,
        spec: Any = None,
        ctx: Mapping[str, str] | None = None,
    ) -> Install:
        """Stage the editable tree as substrate-native files into the target workspace root.

        `spec.install_mode` must be an antigravity mode (e.g. 'antigravity_workspace').
        `ctx` carries benchmark integration files ('file:<rel>') and extra parameters.
        """
        if spec is not None and hasattr(spec, "install_mode"):
            mode = spec.install_mode
        elif isinstance(spec, str):
            mode = spec
        else:
            mode = "antigravity_workspace"

        if mode not in _AGY_INSTALL_MODES:
            raise ValueError(
                f"install_mode {mode!r} is not an antigravity mode; this substrate supports "
                f"{_AGY_INSTALL_MODES}"
            )

        tree_dir = Path(tree_dir)
        if not HT.is_tree(ANTIGRAVITY_SURFACE, tree_dir) and not (tree_dir / ".agents").is_dir():
            raise ValueError(
                f"{tree_dir} is not an antigravity harness tree (no AGENTS.md or .agents/ directory)"
            )

        staged = Path(tempfile.mkdtemp(prefix="adapt-agy-"))
        try:
            for entry in ANTIGRAVITY_ROOT_ENTRIES:
                src = tree_dir / entry
                if not src.exists():
                    continue
                if src.is_dir():
                    shutil.copytree(src, staged / entry, dirs_exist_ok=True)
                else:
                    shutil.copy2(src, staged / entry)

            if not (staged / "AGENTS.md").exists():
                (staged / "AGENTS.md").write_text("", encoding="utf-8")

            if ctx:
                for key, body in ctx.items():
                    if key.startswith("file:"):
                        rel = HT.normalize_rel(key[len("file:") :])
                        p = staged / rel
                        p.parent.mkdir(parents=True, exist_ok=True)
                        p.write_text(body, encoding="utf-8")
        except BaseException:
            shutil.rmtree(staged, ignore_errors=True)
            raise

        extras_dict: dict[str, str] = {"install_mode": mode}
        if ctx:
            for k, v in ctx.items():
                if not k.startswith("file:"):
                    extras_dict[k] = str(v)

        return Install(
            staging_dir=staged,
            fingerprint=RM.fingerprint(tree_dir),
            extras=extras_dict,
        )

    def execute(
        self,
        task_ref: str,
        install: Install,
        run_ids: list[str],
        timeout: int = 3600,
    ) -> list[Path]:
        """Run rollouts via the benchmark-supplied launcher or isolated worktree staging."""
        if self._launcher is not None:
            return self._launcher(
                RunRequest(task_ref=task_ref, run_ids=tuple(run_ids), timeout=int(timeout)),
                install,
            )

        should_run_agy = (
            self._run_agy
            or install.extras.get("run_agy") in ("1", "true", "True")
            or bool(install.extras.get("task_prompt"))
        )

        base = (
            self._runs_root / task_ref
            if self._runs_root is not None
            else Path(tempfile.mkdtemp(prefix=f"agy-run-{task_ref}-"))
        )
        out: list[Path] = []
        for rid in run_ids:
            run_dir = base / rid
            run_dir.mkdir(parents=True, exist_ok=True)
            worktree_ok = False
            wt_parent: Path | None = None
            exec_dir = run_dir

            if self._workspace_root is not None and self._workspace_root.is_dir():
                if (self._workspace_root / ".git").exists():
                    wt_parent = Path(tempfile.mkdtemp(prefix=f"agy-wt-{rid}-"))
                    wt_path = wt_parent / "wt"
                    try:
                        wt_proc = subprocess.run(
                            ["git", "worktree", "add", "--detach", str(wt_path)],
                            cwd=str(self._workspace_root),
                            capture_output=True,
                            text=True,
                            timeout=60,
                        )
                        if wt_proc.returncode == 0 and wt_path.is_dir():
                            worktree_ok = True
                            exec_dir = wt_path
                    except Exception:
                        worktree_ok = False
                if not worktree_ok:
                    if wt_parent is not None:
                        shutil.rmtree(wt_parent, ignore_errors=True)
                        wt_parent = None
                    shutil.copytree(
                        self._workspace_root,
                        run_dir,
                        dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns(".git", ".superpowers", "__pycache__"),
                    )

            try:
                exec_dir.mkdir(parents=True, exist_ok=True)
                if install.staging_dir.is_dir():
                    shutil.copytree(install.staging_dir, exec_dir, dirs_exist_ok=True)

                if should_run_agy:
                    agy_bin = find_agy_bin() or "agy"
                    task_prompt = install.extras.get("task_prompt") or f"Execute task {task_ref}"
                    effort = install.extras.get("effort") or self._effort or "medium"
                    if len(task_prompt) > 8000:
                        (exec_dir / ".harness2_task_prompt.md").write_text(
                            task_prompt, encoding="utf-8"
                        )
                        cli_prompt = (
                            "Read .harness2_task_prompt.md first and execute every requirement in it."
                        )
                    else:
                        cli_prompt = task_prompt

                    cmd = [
                        agy_bin,
                        "-p",
                        cli_prompt,
                        "--dangerously-skip-permissions",
                        "--mode",
                        "auto",
                        "--output-format",
                        "stream-json",
                        "--effort",
                        effort,
                        "--print-timeout",
                        f"{int(timeout)}s",
                    ]
                    try:
                        proc = subprocess.run(
                            cmd,
                            cwd=str(exec_dir),
                            env=self.run_env(),
                            capture_output=True,
                            text=True,
                            timeout=timeout,
                            errors="replace",
                        )
                        raw_out = proc.stdout or ""
                        steps = parse_agy_stream_output(raw_out, prompt=task_prompt)
                        if proc.returncode != 0 and not any(
                            s.get("status") == "ERROR" for s in steps
                        ):
                            err_text = (proc.stderr or "").strip()
                            if not err_text:
                                if proc.returncode in (-9, 137):
                                    err_text = f"Process was killed with SIGKILL ({proc.returncode})"
                                elif proc.returncode == 124:
                                    err_text = "Process was stopped at timeout (exit 124)"
                                elif proc.returncode < 0:
                                    err_text = f"Process was killed by signal {-proc.returncode}"
                                else:
                                    err_text = f"Process exited with status {proc.returncode}"
                            steps.append({
                                "step_index": len(steps),
                                "type": "PLANNER_RESPONSE",
                                "status": "ERROR",
                                "error": err_text,
                            })
                    except subprocess.TimeoutExpired as exc:
                        partial = (
                            exc.stdout.decode("utf-8", errors="replace")
                            if isinstance(exc.stdout, bytes)
                            else (exc.stdout or "")
                        )
                        steps = parse_agy_stream_output(partial, prompt=task_prompt)
                        steps.append({
                            "step_index": len(steps),
                            "type": "PLANNER_RESPONSE",
                            "status": "ERROR",
                            "error": f"TimeoutExpired after {timeout}s",
                        })

                    (exec_dir / "transcript.jsonl").write_text(
                        "\n".join(json.dumps(s, ensure_ascii=False) for s in steps)
                        + ("\n" if steps else ""),
                        encoding="utf-8",
                    )

                    test_cmd = install.extras.get("test_cmd", "").strip()
                    if test_cmd:
                        try:
                            t_proc = subprocess.run(
                                test_cmd,
                                shell=True,
                                cwd=str(exec_dir),
                                env=self.run_env(),
                                capture_output=True,
                                text=True,
                                timeout=timeout,
                            )
                            test_res = {
                                "returncode": t_proc.returncode,
                                "stdout": t_proc.stdout or "",
                                "stderr": t_proc.stderr or "",
                                "ok": t_proc.returncode == 0,
                            }
                        except subprocess.TimeoutExpired:
                            test_res = {
                                "returncode": -1,
                                "stdout": "",
                                "stderr": f"test_cmd timed out after {timeout}s",
                                "ok": False,
                            }
                        (exec_dir / "test_result.json").write_text(
                            json.dumps(test_res, indent=2, ensure_ascii=False),
                            encoding="utf-8",
                        )

                if worktree_ok:
                    if install.staging_dir.is_dir():
                        shutil.copytree(install.staging_dir, run_dir, dirs_exist_ok=True)
                    for fname in (
                        "transcript.jsonl",
                        "test_result.json",
                        ".harness2_task_prompt.md",
                    ):
                        src_f = exec_dir / fname
                        if src_f.is_file():
                            shutil.copy2(src_f, run_dir / fname)
                    try:
                        st_proc = subprocess.run(
                            ["git", "status", "--porcelain", "-uall"],
                            cwd=str(exec_dir),
                            capture_output=True,
                            text=True,
                            timeout=30,
                        )
                        if st_proc.returncode == 0:
                            for line in (st_proc.stdout or "").splitlines():
                                if len(line) < 4:
                                    continue
                                rel_entry = line[3:].strip()
                                if " -> " in rel_entry:
                                    rel_entry = rel_entry.split(" -> ", 1)[1].strip()
                                rel_entry = rel_entry.strip('"')
                                src_p = exec_dir / rel_entry
                                if src_p.is_file():
                                    dst_p = run_dir / rel_entry
                                    dst_p.parent.mkdir(parents=True, exist_ok=True)
                                    shutil.copy2(src_p, dst_p)
                    except Exception:
                        pass
            finally:
                if worktree_ok and self._workspace_root is not None:
                    try:
                        subprocess.run(
                            ["git", "worktree", "remove", "--force", str(exec_dir)],
                            cwd=str(self._workspace_root),
                            capture_output=True,
                            text=True,
                            timeout=30,
                        )
                    except Exception:
                        pass
                    try:
                        subprocess.run(
                            ["git", "worktree", "prune"],
                            cwd=str(self._workspace_root),
                            capture_output=True,
                            text=True,
                            timeout=30,
                        )
                    except Exception:
                        pass
                if wt_parent is not None:
                    shutil.rmtree(wt_parent, ignore_errors=True)

            out.append(run_dir)
        return out

    def read_trajectory(
        self,
        stream_path: Path,
        *,
        obs_trunc: int = 50_000,
        max_chars: int = 50_000,
        args_trunc: int = 400,
    ) -> str:
        return read_trajectory(
            Path(stream_path),
            obs_trunc=obs_trunc,
            max_chars=max_chars,
            args_trunc=args_trunc,
        )

    def preflight(self) -> None:
        """Health checks before money is spent: Python >= 3.12, git, and path writeability."""
        if sys.version_info < (3, 12):
            raise RuntimeError(
                f"AntigravitySubstrate requires Python 3.12+ (current: {sys.version.split()[0]}). "
                "Please upgrade your Python environment."
            )

        if shutil.which("git") is None:
            raise RuntimeError(
                "git command not found on PATH. Please install git and ensure it is on PATH."
            )
        try:
            subprocess.run(["git", "--version"], capture_output=True, text=True, check=True)
        except Exception as e:
            raise RuntimeError(f"Failed to execute git: {e}")

        try:
            test_file = Path(tempfile.gettempdir()) / f".agy_preflight_write_test_{os.getpid()}"
            test_file.write_text("ok", encoding="utf-8")
            test_file.unlink()
        except Exception as e:
            raise RuntimeError(
                f"Filesystem write check failed in temp directory {tempfile.gettempdir()}: {e}"
            )

    def discover(
        self,
        workspace: Path | str,
        gemini_config_dir: Path | str | None = None,
        gemini_app_dir: Path | str | None = None,
    ) -> dict[str, Any]:
        """Discover the 8-component Antigravity harness for a workspace."""
        return discover_full_harness(workspace, gemini_config_dir, gemini_app_dir)


__all__ = [
    "ANTIGRAVITY_ROOT_ENTRIES",
    "ANTIGRAVITY_SURFACE",
    "AntigravitySubstrate",
    "SurfaceSpec",
    "check_hooks",
    "check_antigravity_hooks",
    "check_antigravity_plugins",
    "check_json_manifest",
    "check_mcp_config",
    "check_rules",
    "discover_full_harness",
    "discover_transcripts",
    "find_agy_bin",
    "parse_agy_stream_output",
    "read_trajectory",
]
