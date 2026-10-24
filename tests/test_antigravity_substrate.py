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

"""Tests for AntigravitySubstrate protocol implementation and materialization."""

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from harness2.core import runmark as RM
from harness2.substrate import (
    ANTIGRAVITY_SURFACE,
    AntigravitySubstrate,
    Install,
    RunRequest,
    Substrate,
)


class AntigravitySubstrateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="test-agy-sub-")
        self.tmp_path = Path(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _create_sample_tree(self) -> Path:
        tree_dir = self.tmp_path / "source_tree"
        tree_dir.mkdir(parents=True, exist_ok=True)
        (tree_dir / "AGENTS.md").write_text("# Project Agents\nAlways follow rules.", encoding="utf-8")
        rules_dir = tree_dir / ".agents" / "rules"
        rules_dir.mkdir(parents=True, exist_ok=True)
        (rules_dir / "style.md").write_text("trigger: model_decision\nUse tabs.", encoding="utf-8")
        skill_dir = tree_dir / ".agents" / "skills" / "my-skill"
        skill_dir.mkdir(parents=True, exist_ok=True)
        (skill_dir / "SKILL.md").write_text("---\nname: my-skill\ndescription: A test skill\n---\nBody.", encoding="utf-8")
        hooks_data = {
            "hooks": {
                "PreToolUse": [
                    {
                        "matcher": "Bash",
                        "hooks": [{"type": "command", "command": "echo pre"}],
                    }
                ]
            }
        }
        (tree_dir / "hooks.json").write_text(json.dumps(hooks_data), encoding="utf-8")
        scripts_dir = tree_dir / "scripts"
        scripts_dir.mkdir(parents=True, exist_ok=True)
        (scripts_dir / "helper.py").write_text("print('helper')", encoding="utf-8")
        return tree_dir

    def test_substrate_protocol_adherence(self):
        sub = AntigravitySubstrate()
        self.assertIsInstance(sub, Substrate)
        self.assertEqual(sub.name, "antigravity")
        self.assertEqual(sub.surface(), ANTIGRAVITY_SURFACE)

    def test_materialise_layout_and_ctx(self):
        sub = AntigravitySubstrate()
        tree_dir = self._create_sample_tree()

        ctx = {
            "file:configs/integration.json": json.dumps({"active": True}),
            "extra_key": "extra_value",
        }
        spec = SimpleNamespace(install_mode="antigravity_workspace")
        install = sub.materialise(tree_dir, spec, ctx)

        self.assertIsInstance(install, Install)
        staging = install.staging_dir
        self.assertTrue(staging.is_dir())

        # Check expected file layout
        self.assertTrue((staging / "AGENTS.md").is_file())
        self.assertEqual((staging / "AGENTS.md").read_text(encoding="utf-8"), "# Project Agents\nAlways follow rules.")
        self.assertTrue((staging / ".agents" / "rules" / "style.md").is_file())
        self.assertTrue((staging / ".agents" / "skills" / "my-skill" / "SKILL.md").is_file())
        self.assertTrue((staging / "hooks.json").is_file())
        self.assertTrue((staging / "scripts" / "helper.py").is_file())
        self.assertTrue((staging / "configs" / "integration.json").is_file())
        self.assertEqual(
            json.loads((staging / "configs" / "integration.json").read_text(encoding="utf-8")),
            {"active": True},
        )

        # Check extras and install_mode
        self.assertEqual(install.extras.get("extra_key"), "extra_value")
        self.assertEqual(install.extras.get("install_mode"), "antigravity_workspace")

        # Cleanup staging
        shutil.rmtree(staging, ignore_errors=True)

    def test_fingerprint_computation(self):
        sub = AntigravitySubstrate()
        tree_dir = self._create_sample_tree()
        install1 = sub.materialise(tree_dir, None, {})
        expected_fp = RM.fingerprint(tree_dir)
        self.assertEqual(install1.fingerprint, expected_fp)

        # Mutate file in source tree -> fingerprint must change
        (tree_dir / "AGENTS.md").write_text("# Updated", encoding="utf-8")
        install2 = sub.materialise(tree_dir, None, {})
        self.assertNotEqual(install1.fingerprint, install2.fingerprint)
        self.assertEqual(install2.fingerprint, RM.fingerprint(tree_dir))

        shutil.rmtree(install1.staging_dir, ignore_errors=True)
        shutil.rmtree(install2.staging_dir, ignore_errors=True)

    def test_materialise_invalid_tree(self):
        sub = AntigravitySubstrate()
        empty_dir = self.tmp_path / "empty_dir"
        empty_dir.mkdir(parents=True, exist_ok=True)
        with self.assertRaises(ValueError) as cm:
            sub.materialise(empty_dir, None, {})
        self.assertIn("not an antigravity harness tree", str(cm.exception).lower())

    def test_materialise_invalid_mode(self):
        sub = AntigravitySubstrate()
        tree_dir = self._create_sample_tree()
        spec = SimpleNamespace(install_mode="unsupported_mode")
        with self.assertRaises(ValueError) as cm:
            sub.materialise(tree_dir, spec, {})
        self.assertIn("unsupported_mode", str(cm.exception))

    def test_preflight_success(self):
        sub = AntigravitySubstrate()
        # Should succeed in normal test environment
        sub.preflight()

    def test_preflight_checks_python_version(self):
        sub = AntigravitySubstrate()
        with patch.object(sys, "version_info", (3, 11, 2)):
            with self.assertRaises(RuntimeError) as cm:
                sub.preflight()
            self.assertIn("Python 3.12+", str(cm.exception))

    def test_preflight_checks_git_available(self):
        sub = AntigravitySubstrate()
        with patch("shutil.which", return_value=None):
            with self.assertRaises(RuntimeError) as cm:
                sub.preflight()
            self.assertIn("git", str(cm.exception).lower())

    def test_preflight_checks_writeability(self):
        sub = AntigravitySubstrate()
        with patch("tempfile.gettempdir", return_value="C:\\nonexistent_dir_for_test_12345"):
            with self.assertRaises(RuntimeError) as cm:
                sub.preflight()
            self.assertIn("write", str(cm.exception).lower())

    def test_execute_default(self):
        runs_root = self.tmp_path / "runs"
        sub = AntigravitySubstrate(runs_root=runs_root)
        tree_dir = self._create_sample_tree()
        install = sub.materialise(tree_dir, None, {})

        dirs = sub.execute("task-42", install, ["run_a", "run_b"], timeout=60)
        self.assertEqual(len(dirs), 2)
        for d in dirs:
            self.assertTrue(d.is_dir())
            self.assertTrue((d / "AGENTS.md").is_file())
            self.assertTrue((d / "scripts" / "helper.py").is_file())

        shutil.rmtree(install.staging_dir, ignore_errors=True)

    def test_execute_with_launcher(self):
        called_requests: list[RunRequest] = []
        target_dir = self.tmp_path / "mock_run"
        target_dir.mkdir(parents=True, exist_ok=True)

        def mock_launcher(req: RunRequest, inst: Install) -> list[Path]:
            called_requests.append(req)
            return [target_dir]

        sub = AntigravitySubstrate(launcher=mock_launcher)
        tree_dir = self._create_sample_tree()
        install = sub.materialise(tree_dir, None, {})

        result = sub.execute("task-99", install, ["r1"], timeout=120)
        self.assertEqual(result, [target_dir])
        self.assertEqual(len(called_requests), 1)
        self.assertEqual(called_requests[0].task_ref, "task-99")
        self.assertEqual(called_requests[0].run_ids, ("r1",))
        self.assertEqual(called_requests[0].timeout, 120)

        shutil.rmtree(install.staging_dir, ignore_errors=True)

    def test_read_trajectory_delegation(self):
        sub = AntigravitySubstrate()
        trans_file = self.tmp_path / "transcript.jsonl"
        events = [
            {"step_index": 0, "type": "USER_INPUT", "content": "Hello agent"},
            {"step_index": 1, "type": "TOOL_CALL", "tool": "run_command", "args": {"CommandLine": "ls"}},
            {"step_index": 2, "type": "TOOL_RESULT", "status": "DONE", "content": "file1.txt\nfile2.txt"},
        ]
        trans_file.write_text("\n".join(json.dumps(e) for e in events), encoding="utf-8")

        rendered = sub.read_trajectory(trans_file, obs_trunc=1000, max_chars=1000, args_trunc=200)
        self.assertIn("[USER] Hello agent", rendered)
        self.assertIn("[ACTION] run_command", rendered)
        self.assertIn("[OBSERVATION] file1.txt", rendered)


if __name__ == "__main__":
    unittest.main()
