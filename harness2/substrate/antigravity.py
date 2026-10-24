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

from ..core import runmark as RM
from ..core import tree as HT
from ..core.tree import (
    SurfaceSpec,
    check_antigravity_hooks,
    check_hooks,
    check_rules,
)
from .base import Install, Launcher, RunRequest, Substrate

ANTIGRAVITY_SURFACE = SurfaceSpec(
    name="antigravity",
    always_on=("AGENTS.md",),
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
            "PreToolUse",
            "PostToolUse",
            "PermissionRequest",
            "SessionStart",
            "SubagentStart",
            "SubagentStop",
            "UserPromptSubmit",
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


_AGY_INSTALL_MODES = (
    "antigravity_workspace",
    "antigravity_root",
    "workspace_agents_md",
    "workspace",
)

ANTIGRAVITY_ROOT_ENTRIES = ("AGENTS.md", ".agents", "scripts", "hooks.json", "plugins")


class AntigravitySubstrate:
    """Google Antigravity as a solver substrate."""

    name: str = "antigravity"

    def __init__(
        self,
        launcher: Launcher | None = None,
        runs_root: Path | None = None,
    ):
        self._launcher = launcher
        self._runs_root = Path(runs_root) if runs_root is not None else None

    def surface(self) -> SurfaceSpec:
        return ANTIGRAVITY_SURFACE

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

        base = (
            self._runs_root / task_ref
            if self._runs_root is not None
            else Path(tempfile.mkdtemp(prefix=f"agy-run-{task_ref}-"))
        )
        out: list[Path] = []
        for rid in run_ids:
            run_dir = base / rid
            run_dir.mkdir(parents=True, exist_ok=True)
            if install.staging_dir.is_dir():
                shutil.copytree(install.staging_dir, run_dir, dirs_exist_ok=True)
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


__all__ = [
    "ANTIGRAVITY_SURFACE",
    "AntigravitySubstrate",
    "SurfaceSpec",
    "check_hooks",
    "check_antigravity_hooks",
    "check_rules",
    "discover_transcripts",
    "read_trajectory",
]
