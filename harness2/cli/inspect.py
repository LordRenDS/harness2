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


def detect_user_correction(text: str) -> str | None:
    """Return matched pattern description if text represents a user correction."""
    if not text:
        return None
    for pattern in _CORRECTION_PATTERNS:
        match = pattern.search(text)
        if match:
            return match.group(0).strip()
    return None


def identify_candidate_levers(workspace: Path) -> dict[str, Any]:
    """Identify existing and potential harness levers in target workspace."""
    workspace = Path(workspace)
    agents_md = workspace / "AGENTS.md"
    rules_dir = workspace / ".agents" / "rules"
    hooks_file = workspace / "hooks.json"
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
            "file": "AGENTS.md",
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
            "file": "hooks.json",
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


def inspect_session(
    workspace: str | Path = ".",
    session_id: str | None = None,
    transcript: str | Path | None = None,
    tier: int | str = 1,
    test_cmd: str | None = None,
    test_timeout: float = 120.0,
    brain_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Inspect an Antigravity session transcript and workspace for defects and levers."""
    ws_path = Path(workspace).resolve()
    candidate_levers = identify_candidate_levers(ws_path)

    # 1. Locate transcript file
    transcript_path: Path | None = None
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
                    transcript_path = cand
                    break
        elif p.is_file():
            transcript_path = p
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
                transcript_path = cand
                break
    else:
        found = discover_transcripts(
            brain_dir=Path(brain_dir) if brain_dir is not None else None,
            workspace_path=ws_path,
        )
        if found:
            transcript_path = found[0]

    defects: list[dict[str, Any]] = []
    tool_error_count = 0
    user_correction_count = 0
    trajectory = ""

    if transcript_path is None or not transcript_path.is_file():
        defects.append(
            {
                "type": "missing_transcript",
                "message": f"No transcript found for workspace {ws_path}",
            }
        )
    else:
        if session_id is None:
            session_id = _infer_session_id(transcript_path)

        trajectory = read_trajectory(transcript_path)

        try:
            raw_lines = transcript_path.read_text(
                encoding="utf-8", errors="replace"
            ).splitlines()
        except OSError as exc:
            raw_lines = []
            defects.append(
                {
                    "type": "unreadable_transcript",
                    "message": f"Failed to read transcript: {exc}",
                }
            )

        last_tool = "unknown"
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

            tool_calls = obj.get("tool_calls")
            if isinstance(tool_calls, list) and tool_calls:
                first_tc = tool_calls[0]
                if isinstance(first_tc, dict):
                    last_tool = first_tc.get("name") or first_tc.get("tool") or last_tool
            elif obj.get("type") in ("TOOL_CALL", "tool_call", "CALL_TOOL"):
                last_tool = obj.get("name") or obj.get("tool") or last_tool

            status = str(obj.get("status", "")).upper()
            has_error = (
                status in ("ERROR", "FAILED")
                or bool(obj.get("error"))
                or bool(obj.get("error_details"))
            )
            if has_error:
                tool_error_count += 1
                err_val = (
                    obj.get("error")
                    or obj.get("error_details")
                    or obj.get("content")
                    or obj.get("message")
                )
                err_text = _text_of(err_val).strip()
                tool_name = obj.get("name") or obj.get("tool") or last_tool
                defects.append(
                    {
                        "type": "tool_error",
                        "step_index": obj.get("step_index"),
                        "tool": tool_name,
                        "message": err_text,
                    }
                )

            ev_type = str(obj.get("type", ""))
            source = str(obj.get("source", ""))
            if (
                ev_type == "USER_INPUT"
                or (source in ("USER", "USER_EXPLICIT") and ev_type != "SYSTEM_MESSAGE")
            ):
                content = _text_of(
                    obj.get("content") or obj.get("text") or obj.get("message")
                ).strip()
                matched = detect_user_correction(content)
                if matched:
                    user_correction_count += 1
                    defects.append(
                        {
                            "type": "user_correction",
                            "step_index": obj.get("step_index"),
                            "matched_pattern": matched,
                            "message": content,
                        }
                    )

    # 2. Execute test command if provided (Tier 2 verification)
    test_result: dict[str, Any] | None = None
    if test_cmd is not None:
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
                defects.append(
                    {
                        "type": "test_failure",
                        "exit_code": proc.returncode,
                        "stdout": proc.stdout,
                        "stderr": proc.stderr,
                        "message": f"Test command failed with exit code {proc.returncode}",
                    }
                )
        except subprocess.TimeoutExpired as exc:
            test_result = {
                "cmd": test_cmd,
                "exit_code": -1,
                "stdout": exc.stdout or "",
                "stderr": f"Command timed out after {exc.timeout}s",
                "passed": False,
            }
            defects.append(
                {
                    "type": "test_failure",
                    "exit_code": -1,
                    "stdout": exc.stdout or "",
                    "stderr": f"Command timed out after {exc.timeout}s",
                    "message": f"Test command timed out after {exc.timeout}s",
                }
            )
        except Exception as exc:
            test_result = {
                "cmd": test_cmd,
                "exit_code": -1,
                "stdout": "",
                "stderr": str(exc),
                "passed": False,
            }
            defects.append(
                {
                    "type": "test_failure",
                    "exit_code": -1,
                    "stdout": "",
                    "stderr": str(exc),
                    "message": f"Failed to execute test command: {exc}",
                }
            )

    # 3. Determine suggested levers based on defects
    suggested_levers: list[str] = []
    if any(d["type"] == "user_correction" for d in defects):
        suggested_levers.extend(["AGENTS.md", ".agents/rules/"])
    if any(d["type"] == "tool_error" for d in defects):
        suggested_levers.extend(["hooks.json", "AGENTS.md", ".agents/rules/"])
    if any(d["type"] == "test_failure" for d in defects):
        suggested_levers.extend([".agents/rules/", "AGENTS.md", ".agents/skills/"])

    if not suggested_levers:
        suggested_levers = ["AGENTS.md", ".agents/rules/", "hooks.json", ".agents/skills/"]
    else:
        seen = set()
        deduped = []
        for s in suggested_levers:
            if s not in seen:
                seen.add(s)
                deduped.append(s)
        suggested_levers = deduped

    ok = len(defects) == 0 and (test_result is None or test_result.get("passed", True))

    return {
        "ok": ok,
        "session_id": session_id or "unknown",
        "workspace": str(ws_path),
        "tier": int(tier) if str(tier).isdigit() else 1,
        "transcript_path": str(transcript_path) if transcript_path else None,
        "tool_error_count": tool_error_count,
        "user_correction_count": user_correction_count,
        "defects": defects,
        "candidate_levers": candidate_levers,
        "suggested_levers": suggested_levers,
        "test_result": test_result,
        "trajectory_summary": {
            "event_count": len(trajectory.splitlines()) if trajectory else 0,
            "trajectory": trajectory,
        },
    }


def print_summary(result: dict[str, Any]) -> None:
    """Print a clean readable terminal summary of inspection results."""
    print("=== Harness2 Inspection Summary ===")
    print(f"Session ID: {result.get('session_id')}")
    print(f"Workspace:  {result.get('workspace')}")
    status_str = "OK (Clean)" if result.get("ok") else f"DEFECTS DETECTED ({len(result.get('defects', []))} defect(s))"
    print(f"Status:     {status_str}")
    print(f"Transcript: {result.get('transcript_path') or 'None'}")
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
            print(f"  - [{dtype}] {step_str}{msg}")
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
            tier=args.tier,
            test_cmd=args.test_cmd,
            test_timeout=args.test_timeout,
            brain_dir=args.brain_dir,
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
