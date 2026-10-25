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

"""Tests for unified harness2-tune CLI (prepare, validate, probe, apply, run) and quota gate."""

from __future__ import annotations

import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from harness2.cli.tune import main
from harness2.core.workspace_adapter import record_workspace_experience
from harness2.substrate.antigravity import ANTIGRAVITY_SURFACE


class CliTuneTests(unittest.TestCase):
    def setUp(self) -> None:
        self.maxDiff = None
        self.tmp = tempfile.mkdtemp(prefix="test-cli-tune-")
        self.root = Path(self.tmp)
        self.workspace = self.root / "workspace"
        self.workspace.mkdir(parents=True, exist_ok=True)
        (self.workspace / "AGENTS.md").write_text(
            "# Workspace Rules\n- Follow project conventions.\n",
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write_transcript(self, path: Path) -> Path:
        events = [
            {
                "step_index": 0,
                "source": "USER",
                "type": "USER_INPUT",
                "content": "<USER_REQUEST>Fix failing pytest unit test in auth.py</USER_REQUEST>",
            },
            {
                "step_index": 1,
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "thinking": "Running pytest on auth tests.",
                "tool_calls": [
                    {
                        "name": "edit_file",
                        "args": {"Path": "auth.py"},
                    },
                    {
                        "name": "run_command",
                        "args": {"CommandLine": "pytest tests/test_auth.py"},
                    },
                ],
            },
            {
                "step_index": 2,
                "source": "MODEL",
                "type": "GENERIC",
                "status": "ERROR",
                "error": "Command failed: exit code 1. AssertionError: test_login failed.",
            },
            {
                "step_index": 3,
                "source": "USER",
                "type": "USER_INPUT",
                "content": "No, that is wrong. Don't modify the test fixtures.",
            },
        ]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "\n".join(json.dumps(ev, ensure_ascii=False) for ev in events) + "\n",
            encoding="utf-8",
        )
        return path

    def _run_cli(self, argv: list[str]) -> tuple[int, dict]:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(argv)
        out = buf.getvalue().strip()
        payload = json.loads(out) if out else {}
        return rc, payload

    def test_prepare_builds_evidence_tree_base_snapshot_and_four_missions(self) -> None:
        transcript = self._write_transcript(self.root / "sessions" / "s1" / "transcript.jsonl")
        out_dir = self.root / "tune_active"
        proj_lib = self.root / "proj_lib"
        glob_lib = self.root / "glob_lib"

        # Seed a global library entry for domain "test"
        record_workspace_experience(
            ANTIGRAVITY_SURFACE,
            glob_lib,
            "test",
            "prior-test-case",
            {"AGENTS.md": "# Old\n"},
            {"AGENTS.md": "# Old\n- Verify fixtures before running pytest.\n"},
            cue="When pytest fails with fixture errors",
            lesson="Add fixture preservation rule in AGENTS.md",
            evidence="base1 failed on fixture mutation; adopted passed",
        )

        rc, data = self._run_cli(
            [
                "prepare",
                "--workspace",
                str(self.workspace),
                "--transcript",
                str(transcript),
                "--out-dir",
                str(out_dir),
                "--project-lib",
                str(proj_lib),
                "--global-lib",
                str(glob_lib),
                "--json",
            ]
        )

        self.assertEqual(rc, 0)
        self.assertTrue(data["ok"])
        self.assertEqual(Path(data["out_dir"]).resolve(), out_dir.resolve())
        self.assertEqual(Path(data["context_dir"]).resolve(), (out_dir / "context").resolve())
        self.assertEqual(data["domain"], "test")
        self.assertIn("prior-test-case", data["library_entries"])
        self.assertIn("inspection", data)
        self.assertGreaterEqual(data["inspection"]["tool_error_count"], 1)

        # Base snapshot and editable context/harness exist
        self.assertTrue((out_dir / "base_harness" / "AGENTS.md").is_file())
        self.assertTrue((out_dir / "context" / "harness" / "AGENTS.md").is_file())
        self.assertTrue((out_dir / "context" / "task.md").is_file())
        self.assertTrue((out_dir / "context" / "rollouts" / "base1.md").is_file())
        self.assertTrue((out_dir / "context" / "library" / "INDEX.md").is_file())

        # All 4 official Harness2 missions written
        missions = data["missions"]
        for key, filename in (
            ("INV", "MISSION_INV.md"),
            ("DOM", "MISSION_DOM.md"),
            ("AGGREGATE", "MISSION_AGGREGATE.md"),
            ("EXPERIENCE", "MISSION_EXPERIENCE.md"),
        ):
            self.assertIn(key, missions)
            m_path = Path(missions[key])
            self.assertEqual(m_path.name, filename)
            self.assertTrue(m_path.is_file())
            content = m_path.read_text(encoding="utf-8")
            self.assertIn("# YOUR EVIDENCE", content)
            self.assertIn("context/task.md", content)

    def test_validate_detects_untriggered_skill_and_repairs_with_autotrigger(self) -> None:
        transcript = self._write_transcript(self.root / "sessions" / "s1" / "transcript.jsonl")
        out_dir = self.root / "tune_validate"
        self._run_cli(
            [
                "prepare",
                "--workspace",
                str(self.workspace),
                "--transcript",
                str(transcript),
                "--out-dir",
                str(out_dir),
                "--json",
            ]
        )

        # Add a new skill without a trigger in AGENTS.md
        skill_file = out_dir / "context" / "harness" / ".agents" / "skills" / "pytest-guard" / "SKILL.md"
        skill_file.parent.mkdir(parents=True, exist_ok=True)
        skill_file.write_text(
            "---\nname: pytest-guard\ndescription: Guard pytest fixture integrity\n---\n# Pytest Guard\n",
            encoding="utf-8",
        )

        # Validate without --autotrigger should fail
        rc_fail, res_fail = self._run_cli(
            [
                "validate",
                "--context-dir",
                str(out_dir),
                "--workspace",
                str(self.workspace),
                "--json",
            ]
        )
        self.assertEqual(rc_fail, 1)
        self.assertFalse(res_fail["ok"])
        self.assertIn("pytest-guard", json.dumps(res_fail["validation"]))

        # Validate with --autotrigger and --test-cmd should repair trigger and pass
        test_cmd = f'"{sys.executable}" -c "print(\'validation test passed\')"'
        rc_ok, res_ok = self._run_cli(
            [
                "validate",
                "--context-dir",
                str(out_dir / "context"),
                "--autotrigger",
                "--test-cmd",
                test_cmd,
                "--workspace",
                str(self.workspace),
                "--json",
            ]
        )
        self.assertEqual(rc_ok, 0)
        self.assertTrue(res_ok["ok"])
        self.assertIn(".agents/skills/pytest-guard/SKILL.md", res_ok["diff"]["added"])
        self.assertIn("AGENTS.md", res_ok["diff"]["modified"])
        self.assertTrue(res_ok["test_result"]["passed"])
        self.assertIn("pytest-guard", (out_dir / "context" / "harness" / "AGENTS.md").read_text(encoding="utf-8"))

    def test_probe_quota_gate_blocks_until_approved(self) -> None:
        transcript = self._write_transcript(self.root / "sessions" / "s1" / "transcript.jsonl")
        out_dir = self.root / "tune_probe"
        self._run_cli(
            [
                "prepare",
                "--workspace",
                str(self.workspace),
                "--transcript",
                str(transcript),
                "--out-dir",
                str(out_dir),
                "--json",
            ]
        )

        # 1. Without --approve-quota -> blocked with exit code 2 and zero agy invocations
        with patch("harness2.substrate.antigravity.subprocess.run") as mock_subproc:
            rc_blocked, data_blocked = self._run_cli(
                [
                    "probe",
                    "--context-dir",
                    str(out_dir),
                    "--workspace",
                    str(self.workspace),
                    "--effort",
                    "high",
                    "--timeout",
                    "180",
                    "--json",
                ]
            )
            mock_subproc.assert_not_called()

        self.assertEqual(rc_blocked, 2)
        self.assertFalse(data_blocked["ok"])
        self.assertTrue(data_blocked["quota_gate_blocked"])
        self.assertEqual(data_blocked["estimated_sessions"], 1)
        self.assertEqual(data_blocked["effort"], "high")
        self.assertEqual(data_blocked["timeout"], 180)
        self.assertIn("--approve-quota", data_blocked["message"])

        # 2. With --approve-quota -> runs isolated probe and returns trajectory + test_result
        def fake_subproc(cmd, *args, **kwargs):
            if isinstance(cmd, list) and any("agy" in str(c) for c in cmd):
                stdout = json.dumps(
                    {
                        "type": "PLANNER_RESPONSE",
                        "thinking": "Executed probe verification",
                        "tool_calls": [{"name": "write_file", "args": {"Path": "auth.py"}}],
                    }
                )
                return SimpleNamespace(returncode=0, stdout=stdout, stderr="")
            return SimpleNamespace(returncode=0, stdout="1 passed\n", stderr="")

        with patch("harness2.substrate.antigravity.find_agy_bin", return_value="agy.exe"):
            with patch("harness2.substrate.antigravity.subprocess.run", side_effect=fake_subproc):
                rc_ok, data_ok = self._run_cli(
                    [
                        "probe",
                        "--context-dir",
                        str(out_dir),
                        "--workspace",
                        str(self.workspace),
                        "--test-cmd",
                        "pytest -q",
                        "--approve-quota",
                        "--json",
                    ]
                )

        self.assertEqual(rc_ok, 0)
        self.assertTrue(data_ok["ok"])
        self.assertFalse(data_ok["quota_gate_blocked"])
        self.assertEqual(data_ok["sessions_used"], 1)
        self.assertIn("[ACTION] write_file", data_ok["trajectory"])
        self.assertTrue(data_ok["test_result"]["ok"])

    def test_apply_project_and_global_scopes_with_library_recording(self) -> None:
        # Include an obsolete rule in workspace to test removal as well
        old_rule = self.workspace / ".agents" / "rules" / "obsolete.md"
        old_rule.parent.mkdir(parents=True, exist_ok=True)
        old_rule.write_text("# Obsolete rule\n", encoding="utf-8")

        transcript = self._write_transcript(self.root / "sessions" / "s1" / "transcript.jsonl")
        out_dir = self.root / "tune_apply"
        proj_lib = self.root / "proj_lib"
        glob_lib = self.root / "glob_lib"
        glob_cfg = self.root / "gemini_config"

        self._run_cli(
            [
                "prepare",
                "--workspace",
                str(self.workspace),
                "--transcript",
                str(transcript),
                "--out-dir",
                str(out_dir),
                "--project-lib",
                str(proj_lib),
                "--global-lib",
                str(glob_lib),
                "--json",
            ]
        )

        # Modify context/harness:
        # 1. Remove obsolete.md
        (out_dir / "context" / "harness" / ".agents" / "rules" / "obsolete.md").unlink()
        # 2. Add new skill, rule, mcp_config, and trigger in AGENTS.md
        harness_root = out_dir / "context" / "harness"
        (harness_root / "AGENTS.md").write_text(
            "# Workspace Rules\n- Follow project conventions.\n- When running tests, load the `auth-test-skill` skill.\n",
            encoding="utf-8",
        )
        new_skill = harness_root / ".agents" / "skills" / "auth-test-skill" / "SKILL.md"
        new_skill.parent.mkdir(parents=True, exist_ok=True)
        new_skill.write_text(
            "---\nname: auth-test-skill\ndescription: Auth test workflow\n---\n# Auth Test Skill\n",
            encoding="utf-8",
        )
        new_rule = harness_root / ".agents" / "rules" / "fixture-safety.md"
        new_rule.parent.mkdir(parents=True, exist_ok=True)
        new_rule.write_text(
            "---\ntrigger: model_decision\ndescription: Protect test fixtures\n---\nNever mutate shared fixtures.\n",
            encoding="utf-8",
        )
        mcp_cfg = harness_root / ".agents" / "mcp_config.json"
        mcp_cfg.write_text(
            json.dumps({"mcpServers": {"local-checker": {"command": "python", "args": ["-m", "checker"]}}}),
            encoding="utf-8",
        )

        # Apply to project scope
        rc_proj, data_proj = self._run_cli(
            [
                "apply",
                "--context-dir",
                str(out_dir),
                "--workspace",
                str(self.workspace),
                "--scope",
                "project",
                "--project-lib",
                str(proj_lib),
                "--domain",
                "test",
                "--case-id",
                "auth-fix-01",
                "--cue",
                "When pytest fails on auth login fixtures",
                "--lesson",
                "Add fixture-safety rule and auth-test-skill workflow",
                "--evidence",
                "Prevented fixture mutation in step 3",
                "--verdict",
                "helped",
                "--confidence",
                "high",
                "--json",
            ]
        )
        self.assertEqual(rc_proj, 0)
        self.assertTrue(data_proj["ok"])
        self.assertEqual(data_proj["scope"], "project")
        self.assertTrue((self.workspace / ".agents" / "skills" / "auth-test-skill" / "SKILL.md").is_file())
        self.assertTrue((self.workspace / ".agents" / "rules" / "fixture-safety.md").is_file())
        self.assertTrue((self.workspace / ".agents" / "mcp_config.json").is_file())
        self.assertFalse((self.workspace / ".agents" / "rules" / "obsolete.md").exists())
        self.assertIsNotNone(data_proj["experience_dir"])
        self.assertTrue((Path(data_proj["experience_dir"]) / "EXPERIENCE.md").is_file())

        # Apply to global scope (verifying .agents/* -> root layout mapping in ~/.gemini/config)
        rc_glob, data_glob = self._run_cli(
            [
                "apply",
                "--context-dir",
                str(out_dir),
                "--workspace",
                str(self.workspace),
                "--scope",
                "global",
                "--global-config-dir",
                str(glob_cfg),
                "--global-lib",
                str(glob_lib),
                "--domain",
                "test",
                "--case-id",
                "auth-fix-global-01",
                "--cue",
                "When global pytest fixtures fail",
                "--lesson",
                "Install global auth-test-skill and fixture-safety rule",
                "--evidence",
                "Verified across multiple repositories",
                "--json",
            ]
        )
        self.assertEqual(rc_glob, 0)
        self.assertTrue(data_glob["ok"])
        self.assertEqual(data_glob["scope"], "global")
        self.assertTrue((glob_cfg / "skills" / "auth-test-skill" / "SKILL.md").is_file())
        self.assertTrue((glob_cfg / "rules" / "fixture-safety.md").is_file())
        self.assertTrue((glob_cfg / "mcp_config.json").is_file())
        self.assertTrue((glob_cfg / "AGENTS.md").is_file())
        self.assertIsNotNone(data_glob["experience_dir"])
        self.assertTrue((Path(data_glob["experience_dir"]) / "EXPERIENCE.md").is_file())

    def test_run_quota_gate_and_approved_recursion(self) -> None:
        transcript = self._write_transcript(self.root / "sessions" / "s1" / "transcript.jsonl")
        # 1. Without --approve-quota -> blocks and returns 7k session estimate (exit code 2)
        rc_blocked, data_blocked = self._run_cli(
            [
                "run",
                "--workspace",
                str(self.workspace),
                "--mode",
                "parallel",
                "--k",
                "2",
                "--effort",
                "medium",
                "--timeout",
                "240",
                "--json",
            ]
        )
        self.assertEqual(rc_blocked, 2)
        self.assertFalse(data_blocked["ok"])
        self.assertTrue(data_blocked["quota_gate_blocked"])
        self.assertEqual(data_blocked["solver_sessions"], 8)
        self.assertEqual(data_blocked["improver_sessions"], 6)
        self.assertEqual(data_blocked["estimated_sessions"], 14)

        # 2. With --approve-quota -> invokes recursion.run_parallel and returns ModeResult dict
        fake_mode_res = SimpleNamespace(
            ok=True,
            to_dict=lambda: {
                "mode": "agg",
                "task_id": "workspace-task",
                "k": 1,
                "finals": ["agg1"],
                "ok": True,
                "fell_back": [],
                "kept_base": [],
                "stages": [],
                "similarity": {"n": 1, "n_distinct": 1, "mean_line_jaccard": 1.0},
                "ledger": {"R": 4, "P": 3},
                "errors": [],
            },
        )
        with patch("harness2.cli.tune.recursion.run_parallel", return_value=fake_mode_res) as mock_run_par:
            rc_ok, data_ok = self._run_cli(
                [
                    "run",
                    "--workspace",
                    str(self.workspace),
                    "--transcript",
                    str(transcript),
                    "--project-lib",
                    str(self.root / "proj_lib"),
                    "--global-lib",
                    str(self.root / "glob_lib"),
                    "--mode",
                    "parallel",
                    "--k",
                    "1",
                    "--approve-quota",
                    "--json",
                ]
            )
            mock_run_par.assert_called_once()

        self.assertEqual(rc_ok, 0)
        self.assertTrue(data_ok["ok"])
        self.assertFalse(data_ok["quota_gate_blocked"])
        self.assertEqual(data_ok["finals"], ["agg1"])


if __name__ == "__main__":
    unittest.main()
