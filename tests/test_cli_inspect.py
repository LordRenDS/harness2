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

"""Tests for harness2-inspect CLI and inspection engine."""

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from harness2.cli.inspect import inspect_session, main, sanitize_user_input


class CliInspectTests(unittest.TestCase):
    def setUp(self):
        self.maxDiff = None

    def _create_mock_transcript(
        self,
        target_path: Path,
        include_tool_error: bool = True,
        include_user_correction: bool = True,
    ) -> list[dict]:
        events = [
            {
                "step_index": 0,
                "source": "USER",
                "type": "USER_INPUT",
                "content": "Please implement the new feature according to specifications.",
            },
            {
                "step_index": 1,
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "thinking": "Checking repository structure.",
                "tool_calls": [
                    {
                        "name": "read_file",
                        "args": {"Path": "src/main.py"},
                    }
                ],
            },
            {
                "step_index": 2,
                "source": "MODEL",
                "type": "GENERIC",
                "status": "DONE",
                "content": "def main(): pass",
            },
        ]
        if include_tool_error:
            events.extend(
                [
                    {
                        "step_index": 3,
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "thinking": "Executing tests.",
                        "tool_calls": [
                            {
                                "name": "run_command",
                                "args": {"CommandLine": "pytest"},
                            }
                        ],
                    },
                    {
                        "step_index": 4,
                        "source": "MODEL",
                        "type": "GENERIC",
                        "status": "ERROR",
                        "error": "Command failed: exit code 1. AssertionError: test_main failed.",
                    },
                ]
            )
        if include_user_correction:
            events.append(
                {
                    "step_index": 5,
                    "source": "USER",
                    "type": "USER_INPUT",
                    "content": "No, that is incorrect. You should not modify the existing fixtures.",
                }
            )

        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text(
            "\n".join(json.dumps(ev) for ev in events), encoding="utf-8"
        )
        return events

    def test_inspect_session_defect_extraction(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir) / "workspace"
            ws.mkdir()
            transcript_path = Path(tmpdir) / "transcript.jsonl"
            self._create_mock_transcript(
                transcript_path,
                include_tool_error=True,
                include_user_correction=True,
            )

            result = inspect_session(
                workspace=ws,
                transcript=transcript_path,
                session_id="test-session-123",
            )

            self.assertFalse(result["ok"])
            self.assertEqual(result["session_id"], "test-session-123")
            self.assertEqual(result["tool_error_count"], 1)
            self.assertEqual(result["user_correction_count"], 1)

            defect_types = [d["type"] for d in result["defects"]]
            self.assertIn("tool_error", defect_types)
            self.assertIn("user_correction", defect_types)

            # Check candidate levers
            candidate_levers = result["candidate_levers"]
            self.assertIn("always_on", candidate_levers)
            self.assertIn("rules", candidate_levers)
            self.assertIn("hooks", candidate_levers)
            self.assertIn("skills", candidate_levers)

            # Check suggested levers
            self.assertTrue(len(result["suggested_levers"]) > 0)
            self.assertIn("AGENTS.md", result["suggested_levers"])

    def test_inspect_session_clean(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir) / "workspace"
            ws.mkdir()
            transcript_path = Path(tmpdir) / "transcript.jsonl"
            self._create_mock_transcript(
                transcript_path,
                include_tool_error=False,
                include_user_correction=False,
            )

            result = inspect_session(
                workspace=ws,
                transcript=transcript_path,
                session_id="clean-session",
            )

            self.assertTrue(result["ok"])
            self.assertEqual(result["tool_error_count"], 0)
            self.assertEqual(result["user_correction_count"], 0)
            self.assertEqual(len(result["defects"]), 0)

    def test_inspect_session_tier2_test_cmd_success(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir) / "workspace"
            ws.mkdir()
            transcript_path = Path(tmpdir) / "transcript.jsonl"
            self._create_mock_transcript(
                transcript_path,
                include_tool_error=False,
                include_user_correction=False,
            )

            test_cmd = f'"{sys.executable}" -c "print(\'tests passed\')"'
            result = inspect_session(
                workspace=ws,
                transcript=transcript_path,
                tier=2,
                test_cmd=test_cmd,
            )

            self.assertTrue(result["ok"])
            self.assertIsNotNone(result["test_result"])
            self.assertEqual(result["test_result"]["exit_code"], 0)
            self.assertTrue(result["test_result"]["passed"])
            self.assertIn("tests passed", result["test_result"]["stdout"])

    def test_inspect_session_tier2_test_cmd_failure(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir) / "workspace"
            ws.mkdir()
            transcript_path = Path(tmpdir) / "transcript.jsonl"
            self._create_mock_transcript(
                transcript_path,
                include_tool_error=False,
                include_user_correction=False,
            )

            test_cmd = f'"{sys.executable}" -c "import sys; print(\'fail\', file=sys.stderr); sys.exit(3)"'
            result = inspect_session(
                workspace=ws,
                transcript=transcript_path,
                tier=2,
                test_cmd=test_cmd,
            )

            self.assertFalse(result["ok"])
            self.assertIsNotNone(result["test_result"])
            self.assertEqual(result["test_result"]["exit_code"], 3)
            self.assertFalse(result["test_result"]["passed"])
            self.assertIn("fail", result["test_result"]["stderr"])

            defect_types = [d["type"] for d in result["defects"]]
            self.assertIn("test_failure", defect_types)

    def test_inspect_session_tier2_test_cmd_timeout(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir) / "workspace"
            ws.mkdir()
            transcript_path = Path(tmpdir) / "transcript.jsonl"
            self._create_mock_transcript(
                transcript_path,
                include_tool_error=False,
                include_user_correction=False,
            )

            test_cmd = f'"{sys.executable}" -c "import time; time.sleep(5)"'
            result = inspect_session(
                workspace=ws,
                transcript=transcript_path,
                tier=2,
                test_cmd=test_cmd,
                test_timeout=0.2,
            )

            self.assertFalse(result["ok"])
            self.assertIsNotNone(result["test_result"])
            self.assertEqual(result["test_result"]["exit_code"], -1)
            self.assertFalse(result["test_result"]["passed"])
            self.assertIn("Command timed out after 0.2s", result["test_result"]["stderr"])

            defect_types = [d["type"] for d in result["defects"]]
            self.assertIn("test_failure", defect_types)
            timeout_defect = next(
                d for d in result["defects"] if d["type"] == "test_failure"
            )
            self.assertIn("timed out after 0.2s", timeout_defect["message"])

            # Also verify via CLI main with --test-timeout flag
            f = io.StringIO()
            with redirect_stdout(f):
                code = main(
                    [
                        "--workspace",
                        str(ws),
                        "--transcript",
                        str(transcript_path),
                        "--test-cmd",
                        test_cmd,
                        "--test-timeout",
                        "0.2",
                        "--json",
                    ]
                )
            self.assertEqual(code, 0)
            parsed = json.loads(f.getvalue())
            self.assertFalse(parsed["ok"])
            self.assertIn("Command timed out after 0.2s", parsed["test_result"]["stderr"])

    def test_candidate_levers_detection_existing_files(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir) / "workspace"
            ws.mkdir()
            (ws / "AGENTS.md").write_text("# Workspace rules\n", encoding="utf-8")
            rules_dir = ws / ".agents" / "rules"
            rules_dir.mkdir(parents=True)
            (rules_dir / "testing.md").write_text("# Testing rule\n", encoding="utf-8")
            (ws / "hooks.json").write_text("{}", encoding="utf-8")
            skills_dir = ws / ".agents" / "skills" / "helper"
            skills_dir.mkdir(parents=True)
            (skills_dir / "SKILL.md").write_text(
                "---\nname: helper\ndescription: help\n---\n", encoding="utf-8"
            )

            transcript_path = Path(tmpdir) / "transcript.jsonl"
            self._create_mock_transcript(
                transcript_path,
                include_tool_error=False,
                include_user_correction=False,
            )

            result = inspect_session(workspace=ws, transcript=transcript_path)

            levers = result["candidate_levers"]
            self.assertTrue(levers["always_on"]["exists"])
            self.assertTrue(levers["rules"]["exists"])
            self.assertIn("testing.md", levers["rules"]["files"])
            self.assertTrue(levers["hooks"]["exists"])
            self.assertTrue(levers["skills"]["exists"])
            self.assertIn("helper", levers["skills"]["skills"])

    def test_candidate_levers_fallback_to_dot_agents_files(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir) / "workspace"
            dot_agents = ws / ".agents"
            dot_agents.mkdir(parents=True)
            (dot_agents / "AGENTS.md").write_text("# Dot agents\n", encoding="utf-8")
            (dot_agents / "hooks.json").write_text(
                json.dumps({"g": {"PreInvocation": [{"command": "echo hi"}]}}),
                encoding="utf-8",
            )
            transcript_path = Path(tmpdir) / "transcript.jsonl"
            self._create_mock_transcript(
                transcript_path,
                include_tool_error=False,
                include_user_correction=False,
            )

            result = inspect_session(workspace=ws, transcript=transcript_path)
            levers = result["candidate_levers"]
            self.assertTrue(levers["always_on"]["exists"])
            self.assertEqual(levers["always_on"]["file"], ".agents/AGENTS.md")
            self.assertTrue(levers["hooks"]["exists"])
            self.assertTrue(levers["hooks"]["valid_json"])
            self.assertEqual(levers["hooks"]["file"], ".agents/hooks.json")

    def test_session_discovery_from_brain_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir) / "target_workspace"
            ws.mkdir()
            brain_dir = Path(tmpdir) / "brain"
            session_dir = brain_dir / "session-xyz"
            logs_dir = session_dir / ".system_generated" / "logs"
            logs_dir.mkdir(parents=True)
            t_path = logs_dir / "transcript.jsonl"
            self._create_mock_transcript(t_path)

            meta_file = session_dir / "metadata.json"
            meta_file.write_text(
                json.dumps({"workspace_uris": [str(ws)]}), encoding="utf-8"
            )

            result = inspect_session(workspace=ws, brain_dir=brain_dir)
            self.assertEqual(result["session_id"], "session-xyz")
            self.assertEqual(Path(result["transcript_path"]).resolve(), t_path.resolve())

    def test_cli_main_json_output(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir) / "workspace"
            ws.mkdir()
            transcript_path = Path(tmpdir) / "transcript.jsonl"
            self._create_mock_transcript(
                transcript_path,
                include_tool_error=True,
                include_user_correction=True,
            )

            f = io.StringIO()
            with redirect_stdout(f):
                code = main(
                    [
                        "--workspace",
                        str(ws),
                        "--transcript",
                        str(transcript_path),
                        "--session-id",
                        "sess-cli",
                        "--tier",
                        "1",
                        "--json",
                    ]
                )

            self.assertEqual(code, 0)
            output = f.getvalue()
            parsed = json.loads(output)
            self.assertIn("ok", parsed)
            self.assertIn("session_id", parsed)
            self.assertEqual(parsed["session_id"], "sess-cli")
            self.assertIn("defects", parsed)
            self.assertIn("suggested_levers", parsed)
            self.assertIn("candidate_levers", parsed)
            self.assertEqual(parsed["tool_error_count"], 1)
            self.assertEqual(parsed["user_correction_count"], 1)

    def test_cli_main_terminal_summary_output(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir) / "workspace"
            ws.mkdir()
            transcript_path = Path(tmpdir) / "transcript.jsonl"
            self._create_mock_transcript(
                transcript_path,
                include_tool_error=True,
                include_user_correction=False,
            )

            f = io.StringIO()
            with redirect_stdout(f):
                code = main(
                    [
                        "--workspace",
                        str(ws),
                        "--transcript",
                        str(transcript_path),
                        "--session-id",
                        "summary-session",
                    ]
                )

            self.assertEqual(code, 0)
            output = f.getvalue()
            self.assertIn("summary-session", output)
            self.assertIn("Harness2 Inspection Summary", output)
            self.assertIn("Defects", output)
            self.assertIn("Candidate Levers", output)

    def test_inventory_mapping_eight_components(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir) / "workspace"
            ws.mkdir()
            transcript_path = Path(tmpdir) / "transcript.jsonl"
            self._create_mock_transcript(transcript_path, include_tool_error=False, include_user_correction=False)

            result = inspect_session(workspace=ws, transcript=transcript_path)
            self.assertIn("inventory", result)
            inv = result["inventory"]
            for comp in (
                "c1_prompt",
                "c2_guardrails",
                "c3_memory",
                "c4_tools",
                "c5_subagents",
                "c6_skills",
                "c7_scripts",
                "c8_plugins_hooks",
            ):
                self.assertIn(comp, inv)

    def test_multi_session_history_scanning(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir) / "target_ws"
            ws.mkdir()
            brain_dir = Path(tmpdir) / "brain"

            session_ids = ["sess-001", "sess-002", "sess-003"]
            timestamps = [1000.0, 2000.0, 3000.0]
            for sid, ts in zip(session_ids, timestamps):
                s_dir = brain_dir / sid
                log_dir = s_dir / ".system_generated" / "logs"
                log_dir.mkdir(parents=True)
                t_file = log_dir / "transcript.jsonl"
                self._create_mock_transcript(t_file, include_tool_error=False, include_user_correction=False)
                meta_file = s_dir / "metadata.json"
                meta_file.write_text(json.dumps({"workspace_uris": [str(ws)]}), encoding="utf-8")
                os.utime(t_file, (ts, ts))

            # Request history=2
            result = inspect_session(workspace=ws, brain_dir=brain_dir, history=2)
            self.assertEqual(result["sessions_inspected"], 2)
            self.assertEqual(len(result["sessions"]), 2)
            inspected_ids = [s["session_id"] for s in result["sessions"]]
            self.assertEqual(inspected_ids, ["sess-003", "sess-002"])

    def test_cross_session_trend_recurrence(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir) / "target_ws"
            ws.mkdir()
            brain_dir = Path(tmpdir) / "brain"

            for idx, sid in enumerate(["sess-alpha", "sess-beta"]):
                s_dir = brain_dir / sid
                log_dir = s_dir / ".system_generated" / "logs"
                log_dir.mkdir(parents=True)
                t_file = log_dir / "transcript.jsonl"
                # Both sessions experience identical pytest failure
                events = [
                    {
                        "step_index": 0,
                        "source": "USER",
                        "type": "USER_INPUT",
                        "content": "Run tests.",
                    },
                    {
                        "step_index": 1,
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "tool_calls": [
                            {"name": "run_command", "args": {"CommandLine": "pytest tests/test_core.py"}}
                        ],
                    },
                    {
                        "step_index": 2,
                        "source": "MODEL",
                        "type": "GENERIC",
                        "status": "ERROR",
                        "error": "Command failed: exit code 1. AssertionError: test_auth failed.",
                    },
                ]
                t_file.write_text("\n".join(json.dumps(e) for e in events), encoding="utf-8")
                meta_file = s_dir / "metadata.json"
                meta_file.write_text(json.dumps({"workspace_uris": [str(ws)]}), encoding="utf-8")
                ts = 1000.0 + idx * 100
                os.utime(t_file, (ts, ts))

            result = inspect_session(workspace=ws, brain_dir=brain_dir, history=5)
            self.assertEqual(result["sessions_inspected"], 2)
            self.assertFalse(result["ok"])

            # Check defect trend
            self.assertEqual(len(result["defects"]), 1)
            defect = result["defects"][0]
            self.assertEqual(defect["type"], "tool_error")
            self.assertEqual(defect["tool"], "run_command")
            self.assertEqual(defect["recurrence_count"], 2)
            self.assertTrue(defect["is_cross_session_trend"])
            self.assertEqual(sorted(defect["sessions"]), ["sess-alpha", "sess-beta"])

    def test_cross_session_user_correction_recurrence(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir) / "target_ws"
            ws.mkdir()
            brain_dir = Path(tmpdir) / "brain"

            for idx, sid in enumerate(["sess-c1", "sess-c2"]):
                s_dir = brain_dir / sid
                log_dir = s_dir / ".system_generated" / "logs"
                log_dir.mkdir(parents=True)
                t_file = log_dir / "transcript.jsonl"
                events = [
                    {
                        "step_index": 0,
                        "source": "USER",
                        "type": "USER_INPUT",
                        "content": "No, that is incorrect. You should not modify public interfaces.",
                    },
                ]
                t_file.write_text("\n".join(json.dumps(e) for e in events), encoding="utf-8")
                meta_file = s_dir / "metadata.json"
                meta_file.write_text(json.dumps({"workspace_uris": [str(ws)]}), encoding="utf-8")
                ts = 1000.0 + idx * 100
                os.utime(t_file, (ts, ts))

            result = inspect_session(workspace=ws, brain_dir=brain_dir, history=5)
            self.assertEqual(result["sessions_inspected"], 2)
            self.assertFalse(result["ok"])
            self.assertEqual(len(result["defects"]), 1)
            defect = result["defects"][0]
            self.assertEqual(defect["type"], "user_correction")
            self.assertEqual(defect["recurrence_count"], 2)
            self.assertTrue(defect["is_cross_session_trend"])
            self.assertEqual(sorted(defect["sessions"]), ["sess-c1", "sess-c2"])

    def test_missed_lever_detection(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir) / "workspace"
            ws.mkdir()
            skill_dir = ws / ".agents" / "skills" / "python-testing-patterns"
            skill_dir.mkdir(parents=True)
            (skill_dir / "SKILL.md").write_text(
                "---\nname: python-testing-patterns\ndescription: Master Python testing with pytest, fixtures, and assertions\n---\n# Testing Patterns\n",
                encoding="utf-8",
            )

            transcript_path = Path(tmpdir) / "transcript.jsonl"
            events = [
                {
                    "step_index": 0,
                    "source": "USER",
                    "type": "USER_INPUT",
                    "content": "Please run the test suite.",
                },
                {
                    "step_index": 1,
                    "source": "MODEL",
                    "type": "PLANNER_RESPONSE",
                    "tool_calls": [
                        {"name": "run_command", "args": {"CommandLine": "pytest"}}
                    ],
                },
                {
                    "step_index": 2,
                    "source": "MODEL",
                    "type": "GENERIC",
                    "status": "ERROR",
                    "error": "Command failed: exit code 1. AssertionError: test_main failed.",
                },
            ]
            transcript_path.write_text("\n".join(json.dumps(e) for e in events), encoding="utf-8")

            result = inspect_session(workspace=ws, transcript=transcript_path)
            self.assertFalse(result["ok"])
            self.assertEqual(len(result["defects"]), 1)
            defect = result["defects"][0]

            # python-testing-patterns was available but not loaded in the session
            self.assertIn("python-testing-patterns", defect["missed_levers"])

            # Check suggested levers for missed lever trigger
            missed_levers = [l for l in result["suggested_levers"] if l.get("type") == "missed_lever_trigger"]
            self.assertTrue(len(missed_levers) > 0)
            target_lever = next(
                l for l in missed_levers if "python-testing-patterns" in l.get("reason", "")
            )
            self.assertEqual(target_lever["target"], "AGENTS.md")
            self.assertEqual(target_lever["component"], "c6_skills")
            self.assertIn("python testing patterns", target_lever["action"].lower())

    def test_active_skill_deficiency_suggestion(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir) / "workspace"
            ws.mkdir()
            skill_dir = ws / ".agents" / "skills" / "git-advanced-workflows"
            skill_dir.mkdir(parents=True)
            (skill_dir / "SKILL.md").write_text(
                "---\nname: git-advanced-workflows\ndescription: Master advanced Git workflows including rebase and conflict resolution\n---\n# Git\n",
                encoding="utf-8",
            )

            transcript_path = Path(tmpdir) / "transcript.jsonl"
            # Session loads the skill, but then fails during execution
            events = [
                {
                    "step_index": 0,
                    "source": "USER",
                    "type": "USER_INPUT",
                    "content": "Rebase the feature branch.",
                },
                {
                    "step_index": 1,
                    "source": "MODEL",
                    "type": "PLANNER_RESPONSE",
                    "tool_calls": [
                        {
                            "name": "read_file",
                            "args": {"Path": str(skill_dir / "SKILL.md")},
                        }
                    ],
                },
                {
                    "step_index": 2,
                    "source": "MODEL",
                    "type": "GENERIC",
                    "status": "DONE",
                    "content": "Skill loaded.",
                },
                {
                    "step_index": 3,
                    "source": "MODEL",
                    "type": "PLANNER_RESPONSE",
                    "tool_calls": [
                        {"name": "run_command", "args": {"CommandLine": "git rebase main"}}
                    ],
                },
                {
                    "step_index": 4,
                    "source": "MODEL",
                    "type": "GENERIC",
                    "status": "ERROR",
                    "error": "fatal: could not resolve rebase conflict: patch failed",
                },
            ]
            transcript_path.write_text("\n".join(json.dumps(e) for e in events), encoding="utf-8")

            result = inspect_session(workspace=ws, transcript=transcript_path)
            self.assertFalse(result["ok"])
            self.assertEqual(len(result["defects"]), 1)
            defect = result["defects"][0]

            self.assertIn("git-advanced-workflows", defect["active_skills"])
            self.assertTrue(defect.get("skill_deficiency"))

            # Check suggested levers for skill clarification
            clarifications = [l for l in result["suggested_levers"] if l.get("type") == "skill_clarification"]
            self.assertTrue(len(clarifications) > 0)
            target_lever = next(
                l for l in clarifications if "git-advanced-workflows" in str(l.get("target", ""))
            )
            self.assertEqual(target_lever["component"], "c6_skills")
            self.assertIn("verification checklist", target_lever["action"].lower())
            self.assertIn("was active during defect", target_lever["reason"])

    def test_cli_main_history_flag(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir) / "workspace"
            ws.mkdir()
            brain_dir = Path(tmpdir) / "brain"

            for idx, sid in enumerate(["s1", "s2", "s3"]):
                s_dir = brain_dir / sid
                log_dir = s_dir / ".system_generated" / "logs"
                log_dir.mkdir(parents=True)
                t_file = log_dir / "transcript.jsonl"
                self._create_mock_transcript(t_file, include_tool_error=False, include_user_correction=False)
                meta_file = s_dir / "metadata.json"
                meta_file.write_text(json.dumps({"workspace_uris": [str(ws)]}), encoding="utf-8")
                ts = 1000.0 + idx * 50
                os.utime(t_file, (ts, ts))

            f = io.StringIO()
            with redirect_stdout(f):
                code = main(
                    [
                        "--workspace",
                        str(ws),
                        "--brain-dir",
                        str(brain_dir),
                        "--history",
                        "2",
                        "--json",
                    ]
                )
            self.assertEqual(code, 0)
            parsed = json.loads(f.getvalue())
            self.assertEqual(parsed["sessions_inspected"], 2)
            self.assertEqual(len(parsed["sessions"]), 2)

    def test_user_input_sanitization_and_correction_filtering(self):
        # Unit test sanitize_user_input directly
        self.assertEqual(
            sanitize_user_input(
                "<USER_SETTINGS_CHANGE>\nmodel: use opus instead of sonnet\n</USER_SETTINGS_CHANGE>"
            ),
            "",
        )
        self.assertEqual(
            sanitize_user_input(
                "<ADDITIONAL_METADATA>\nsome metadata\n</ADDITIONAL_METADATA>\n"
                "<USER_REQUEST>\nDo the task\n</USER_REQUEST>"
            ),
            "Do the task",
        )
        self.assertEqual(
            sanitize_user_input("Bare user prompt without tags"),
            "Bare user prompt without tags",
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir) / "workspace"
            ws.mkdir()
            transcript_path = ws / "transcript.jsonl"

            # Case 1: Metadata block with "instead of" should NOT trigger user correction
            events_benign = [
                {
                    "step_index": 0,
                    "source": "USER",
                    "type": "USER_INPUT",
                    "content": (
                        "<USER_SETTINGS_CHANGE>\n"
                        "Use claude-3-5-sonnet instead of gpt-4o.\n"
                        "</USER_SETTINGS_CHANGE>\n"
                        "<ADDITIONAL_METADATA>\n"
                        "Note: run pytest instead of tox\n"
                        "</ADDITIONAL_METADATA>\n"
                        "<USER_REQUEST>\n"
                        "Please implement the requested feature.\n"
                        "</USER_REQUEST>"
                    ),
                },
                {
                    "step_index": 1,
                    "source": "MODEL",
                    "type": "PLANNER_RESPONSE",
                    "status": "DONE",
                    "content": "Done.",
                },
            ]
            transcript_path.write_text(
                "\n".join(json.dumps(e) for e in events_benign), encoding="utf-8"
            )
            res1 = inspect_session(workspace=ws, transcript=transcript_path)
            self.assertTrue(res1["ok"])
            self.assertEqual(len(res1["defects"]), 0)

            # Case 2: User correction inside <USER_REQUEST> MUST trigger user correction
            events_req_corr = [
                {
                    "step_index": 0,
                    "source": "USER",
                    "type": "USER_INPUT",
                    "content": (
                        "<ADDITIONAL_METADATA>\ninfo\n</ADDITIONAL_METADATA>\n"
                        "<USER_REQUEST>\n"
                        "No, that is wrong, use pytest instead of unittest.\n"
                        "</USER_REQUEST>"
                    ),
                },
            ]
            transcript_path.write_text(
                "\n".join(json.dumps(e) for e in events_req_corr), encoding="utf-8"
            )
            res2 = inspect_session(workspace=ws, transcript=transcript_path)
            self.assertFalse(res2["ok"])
            self.assertEqual(len(res2["defects"]), 1)
            self.assertEqual(res2["defects"][0]["type"], "user_correction")
            self.assertIn("pytest instead of unittest", res2["defects"][0]["message"])

            # Case 3: Bare user input (no <USER_REQUEST> tags) with correction MUST trigger user correction
            events_bare_corr = [
                {
                    "step_index": 0,
                    "source": "USER",
                    "type": "USER_INPUT",
                    "content": "No, that didn't work. Fix the bug.",
                },
            ]
            transcript_path.write_text(
                "\n".join(json.dumps(e) for e in events_bare_corr), encoding="utf-8"
            )
            res3 = inspect_session(workspace=ws, transcript=transcript_path)
            self.assertFalse(res3["ok"])
            self.assertEqual(len(res3["defects"]), 1)
            self.assertEqual(res3["defects"][0]["type"], "user_correction")
            self.assertEqual(res3["defects"][0]["message"], "No, that didn't work. Fix the bug.")


if __name__ == "__main__":
    unittest.main()
