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

from harness2.cli._common import SUBSTRATES
from harness2.core import runmark as RM
from harness2.core.proposer import ChannelSpec, Proposer, ProposerError
from harness2.substrate import (
    ANTIGRAVITY_SURFACE,
    AntigravitySubstrate,
    Install,
    RunRequest,
    Substrate,
)
from harness2.substrate.antigravity import (
    find_agy_bin,
    parse_agy_stream_output,
    read_trajectory,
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

    def test_find_agy_bin_and_parse_stream_output(self):
        with patch.dict("os.environ", {"AGY_BIN": "/custom/bin/agy"}, clear=False):
            self.assertEqual(find_agy_bin(), "/custom/bin/agy")

        with patch.dict("os.environ", {"AGY_BIN": ""}, clear=False):
            with patch("shutil.which", side_effect=lambda name: "/usr/local/bin/agy" if name == "agy" else None):
                self.assertEqual(find_agy_bin(), "/usr/local/bin/agy")

        stream_lines = [
            json.dumps({
                "type": "assistant",
                "thinking": "Analyzing workspace structure",
                "tool_calls": [{"name": "run_command", "args": {"CommandLine": "pytest -q"}}],
            }),
            json.dumps({
                "type": "TOOL_RESPONSE",
                "status": "DONE",
                "content": "2 passed in 0.12s",
            }),
            json.dumps({
                "role": "assistant",
                "text": "Tests are green.",
            }),
        ]
        steps = parse_agy_stream_output("\n".join(stream_lines), prompt="Run unit tests")
        self.assertEqual(steps[0]["type"], "USER_INPUT")
        self.assertEqual(steps[0]["content"], "Run unit tests")
        self.assertEqual(steps[0]["step_index"], 0)

        run_dir = self.tmp_path / "parsed_run"
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "transcript.jsonl").write_text(
            "\n".join(json.dumps(s) for s in steps) + "\n", encoding="utf-8"
        )
        traj = read_trajectory(run_dir)
        self.assertIn("[USER] Run unit tests", traj)
        self.assertIn("[THINK] Analyzing workspace structure", traj)
        self.assertIn("[ACTION] run_command", traj)
        self.assertIn("[OBSERVATION] 2 passed in 0.12s", traj)
        self.assertIn("[THINK] Tests are green.", traj)

        # Plain text fallback
        plain_steps = parse_agy_stream_output("Hello plain output\nLine two", prompt="Prompt")
        self.assertEqual(len(plain_steps), 2)
        self.assertEqual(plain_steps[1]["type"], "PLANNER_RESPONSE")
        self.assertIn("Hello plain output", plain_steps[1]["content"])

    def test_execute_runs_headless_agy_and_writes_transcript(self):
        runs_root = self.tmp_path / "agy_runs"
        ws_root = self.tmp_path / "workspace"
        ws_root.mkdir(parents=True, exist_ok=True)
        (ws_root / "app.py").write_text("print('ok')\n", encoding="utf-8")

        sub = AntigravitySubstrate(
            runs_root=runs_root,
            run_agy=True,
            workspace_root=ws_root,
            effort="high",
        )
        tree_dir = self._create_sample_tree()
        install = sub.materialise(
            tree_dir,
            None,
            {
                "task_prompt": "Fix the bug in app.py",
                "test_cmd": "pytest -q",
                "effort": "medium",
            },
        )

        recorded_cmds: list[list[str] | str] = []

        def fake_subprocess_run(cmd, *args, **kwargs):
            recorded_cmds.append(cmd)
            if isinstance(cmd, list) and any("agy" in str(c) for c in cmd):
                stdout = "\n".join([
                    json.dumps({
                        "type": "PLANNER_RESPONSE",
                        "thinking": "Inspecting app.py",
                        "tool_calls": [{"name": "read_file", "args": {"Path": "app.py"}}],
                    }),
                    json.dumps({
                        "type": "TOOL_RESPONSE",
                        "status": "DONE",
                        "content": "print('ok')",
                    }),
                    json.dumps({
                        "role": "assistant",
                        "content": "Everything looks good.",
                    }),
                ])
                return SimpleNamespace(returncode=0, stdout=stdout, stderr="")
            # test_cmd execution
            return SimpleNamespace(returncode=0, stdout="1 passed\n", stderr="")

        with patch("harness2.substrate.antigravity.find_agy_bin", return_value="agy.exe"):
            with patch("harness2.substrate.antigravity.subprocess.run", side_effect=fake_subprocess_run):
                dirs = sub.execute("task-headless", install, ["run_1"], timeout=180)

        self.assertEqual(len(dirs), 1)
        run_dir = dirs[0]
        self.assertTrue((run_dir / "app.py").is_file())
        self.assertTrue((run_dir / "AGENTS.md").is_file())
        self.assertTrue((run_dir / "transcript.jsonl").is_file())
        self.assertTrue((run_dir / "test_result.json").is_file())

        agy_cmd = recorded_cmds[0]
        self.assertIsInstance(agy_cmd, list)
        self.assertEqual(agy_cmd[0], "agy.exe")
        self.assertIn("-p", agy_cmd)
        self.assertIn("Fix the bug in app.py", agy_cmd)
        self.assertIn("--dangerously-skip-permissions", agy_cmd)
        self.assertIn("--mode", agy_cmd)
        self.assertIn("stream-json", agy_cmd)
        self.assertIn("medium", agy_cmd)
        self.assertIn("180s", agy_cmd)

        traj = sub.read_trajectory(run_dir)
        self.assertIn("[USER] Fix the bug in app.py", traj)
        self.assertIn("[THINK] Inspecting app.py", traj)
        self.assertIn("[ACTION] read_file", traj)
        self.assertIn("[OBSERVATION] print('ok')", traj)

        test_res = json.loads((run_dir / "test_result.json").read_text(encoding="utf-8"))
        self.assertTrue(test_res["ok"])
        self.assertEqual(test_res["returncode"], 0)
        self.assertIn("1 passed", test_res["stdout"])

        shutil.rmtree(install.staging_dir, ignore_errors=True)

    def test_proposer_agy_cli_channel_harvests_edited_harness(self):
        self.assertIn("agy", SUBSTRATES)
        self.assertIn("antigravity", SUBSTRATES)

        ctx_dir = self.tmp_path / "ctx"
        harness_dir = ctx_dir / "harness"
        harness_dir.mkdir(parents=True, exist_ok=True)
        (harness_dir / "AGENTS.md").write_text("# Old rules\n", encoding="utf-8")

        audit_dir = self.tmp_path / "audit"
        spec = ChannelSpec(kind="agy_cli", model="", effort="medium", timeout=90)
        proposer = Proposer(spec=spec, audit_dir=audit_dir)
        self.assertEqual(proposer.spec.model, "auto")

        recorded_calls = []

        def fake_agy_proposer_run(cmd, *args, **kwargs):
            cwd = Path(kwargs["cwd"])
            recorded_calls.append((cmd, cwd))
            self.assertTrue((cwd / "MISSION.md").is_file())
            edited = cwd / "context" / "harness" / "AGENTS.md"
            edited.write_text("# Improved rules\nUse pytest.\n", encoding="utf-8")
            return SimpleNamespace(
                returncode=0,
                stdout="Updated AGENTS.md with pytest instructions.",
                stderr="",
            )

        with patch("harness2.core.proposer.subprocess.run", side_effect=fake_agy_proposer_run):
            reply = proposer.call(
                "Update AGENTS.md to mention pytest.",
                ctx_dir,
                "inv1",
                system="You are an improver.",
                harvest="context/harness",
            )

        self.assertTrue(reply.ok)
        self.assertEqual(reply.channel, "agy_cli")
        self.assertIn("Updated AGENTS.md", reply.text)
        self.assertIsNotNone(reply.workspace)
        self.assertTrue((reply.workspace / "AGENTS.md").is_file())
        self.assertIn(
            "# Improved rules",
            (reply.workspace / "AGENTS.md").read_text(encoding="utf-8"),
        )
        self.assertIsNotNone(reply.audit)
        self.assertTrue(reply.audit.is_file())

        cmd, _ = recorded_calls[0]
        self.assertIn("-p", cmd)
        self.assertIn("--dangerously-skip-permissions", cmd)
        self.assertIn("--output-format", cmd)
        self.assertIn("text", cmd)
        self.assertIn("90s", cmd)
        self.assertNotIn("--model", cmd)

    def test_run_env_scrubs_secrets(self):
        sub = AntigravitySubstrate()
        dirty = {
            "OPENAI_API_KEY": "sk-secret",
            "ANTHROPIC_API_KEY": "ant-secret",
            "HARNESS2_JUDGE_API_KEY": "secret-judge",
            "GITHUB_TOKEN": "ghp_tok",
            "SAFE_VAR": "hello",
            "GOOGLE_APPLICATION_CREDENTIALS": "/creds.json",
        }
        clean = sub.run_env(dirty)
        for secret in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "HARNESS2_JUDGE_API_KEY", "GITHUB_TOKEN"):
            self.assertNotIn(secret, clean)
        self.assertEqual(clean.get("SAFE_VAR"), "hello")
        self.assertEqual(clean.get("GOOGLE_APPLICATION_CREDENTIALS"), "/creds.json")

    def test_execute_passes_scrubbed_env(self):
        runs_root = self.tmp_path / "env_runs"
        sub = AntigravitySubstrate(runs_root=runs_root, run_agy=True)
        tree_dir = self._create_sample_tree()
        install = sub.materialise(
            tree_dir,
            None,
            {"task_prompt": "Task 1", "test_cmd": "echo test"},
        )
        passed_envs = []

        def fake_subprocess_run(cmd, *args, **kwargs):
            passed_envs.append(kwargs.get("env"))
            if isinstance(cmd, list):
                return SimpleNamespace(returncode=0, stdout="", stderr="")
            return SimpleNamespace(returncode=0, stdout="passed", stderr="")

        with patch.dict("os.environ", {"HARNESS2_JUDGE_API_KEY": "secret", "USER_ENV": "val"}):
            with patch("harness2.substrate.antigravity.find_agy_bin", return_value="agy"):
                with patch("harness2.substrate.antigravity.subprocess.run", side_effect=fake_subprocess_run):
                    sub.execute("task-env", install, ["run_1"], timeout=60)

        self.assertEqual(len(passed_envs), 2)
        for env_dict in passed_envs:
            self.assertIsNotNone(env_dict)
            self.assertNotIn("HARNESS2_JUDGE_API_KEY", env_dict)
            self.assertEqual(env_dict.get("USER_ENV"), "val")
        shutil.rmtree(install.staging_dir, ignore_errors=True)

    def test_execute_records_exit_code_when_stderr_empty(self):
        runs_root = self.tmp_path / "exit_runs"
        sub = AntigravitySubstrate(runs_root=runs_root, run_agy=True)
        tree_dir = self._create_sample_tree()
        install = sub.materialise(tree_dir, None, {"task_prompt": "Task fail"})

        cases = [
            (1, "", "Process exited with status 1"),
            (124, "", "Process was stopped at timeout (exit 124)"),
            (-9, "", "Process was killed with SIGKILL (-9)"),
            (137, "", "Process was killed with SIGKILL (137)"),
            (-15, "", "Process was killed by signal 15"),
            (2, "custom stderr message", "custom stderr message"),
        ]

        for rc, stderr_text, expected_error in cases:
            with self.subTest(rc=rc, stderr=stderr_text):
                def fake_run(cmd, *args, **kwargs):
                    return SimpleNamespace(returncode=rc, stdout="", stderr=stderr_text)

                with patch("harness2.substrate.antigravity.find_agy_bin", return_value="agy"):
                    with patch("harness2.substrate.antigravity.subprocess.run", side_effect=fake_run):
                        dirs = sub.execute(f"task-{rc}", install, [f"run_{rc}"], timeout=30)
                transcript = (dirs[0] / "transcript.jsonl").read_text(encoding="utf-8")
                records = [json.loads(line) for line in transcript.splitlines() if line.strip()]
                error_steps = [s for s in records if s.get("status") == "ERROR"]
                self.assertEqual(len(error_steps), 1)
                self.assertEqual(error_steps[0]["error"], expected_error)

        shutil.rmtree(install.staging_dir, ignore_errors=True)

    def test_proposer_agy_cli_nonzero_returncode_fails(self):
        ctx_dir = self.tmp_path / "ctx_fail"
        ctx_dir.mkdir(parents=True, exist_ok=True)
        audit_dir = self.tmp_path / "audit_fail"
        spec = ChannelSpec(kind="agy_cli", model="", effort="medium", timeout=90)
        proposer = Proposer(spec=spec, audit_dir=audit_dir, attempts=1)

        # 1. Direct _run_agy_cli test: plant answer.md and stdout, ensure nonzero rc rejects it
        cwd = self.tmp_path / "cwd_agy"
        cwd.mkdir(parents=True, exist_ok=True)
        out = cwd / "out"
        out.mkdir(parents=True, exist_ok=True)
        (out / "answer.md").write_text("Should NOT be returned!", encoding="utf-8")

        fake_res = SimpleNamespace(
            returncode=1,
            stdout="Stdout output that should be ignored",
            stderr="Fatal error: process crashed",
        )
        with patch("harness2.core.proposer.subprocess.run", return_value=fake_res):
            txt, cost, err = proposer._run_agy_cli(cwd, "Do something", "system", 90)
            self.assertEqual(txt, "")
            self.assertEqual(cost, 0.0)
            self.assertIn("rc=1", err)
            self.assertIn("Fatal error: process crashed", err)

        # 2. Fallback to stdout when stderr is empty
        fake_res_out = SimpleNamespace(
            returncode=2,
            stdout="Stdout error description",
            stderr="",
        )
        with patch("harness2.core.proposer.subprocess.run", return_value=fake_res_out):
            txt, cost, err = proposer._run_agy_cli(cwd, "Do something", "system", 90)
            self.assertEqual(txt, "")
            self.assertIn("rc=2", err)
            self.assertIn("Stdout error description", err)

        # 3. Fallback to rc when both stdout and stderr are empty
        fake_res_empty = SimpleNamespace(returncode=3, stdout="", stderr="")
        with patch("harness2.core.proposer.subprocess.run", return_value=fake_res_empty):
            txt, cost, err = proposer._run_agy_cli(cwd, "Do something", "system", 90)
            self.assertEqual(txt, "")
            self.assertEqual(err, "rc=3: rc=3")

        # 4. Proposer.call raising ProposerError on non-zero returncode
        with patch("harness2.core.proposer.subprocess.run", return_value=fake_res):
            with self.assertRaises(ProposerError) as caught:
                proposer.call(
                    "Do something",
                    ctx_dir,
                    "inv1",
                )
            self.assertIn("rc=1", str(caught.exception))
            self.assertIn("Fatal error: process crashed", str(caught.exception))
            self.assertFalse(proposer._calls[-1].ok)
            self.assertEqual(proposer._calls[-1].text, "")

    def test_execute_cleans_up_git_worktree_and_preserves_artifacts(self):
        import subprocess

        repo = self.tmp_path / "git_repo"
        repo.mkdir(parents=True, exist_ok=True)
        (repo / "app.py").write_text("print('base')\n", encoding="utf-8")
        subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
        subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo, check=True)
        subprocess.run(["git", "add", "app.py"], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)

        runs_root = self.tmp_path / "wt_runs"
        sub = AntigravitySubstrate(
            runs_root=runs_root,
            run_agy=True,
            workspace_root=repo,
            effort="medium",
        )
        tree_dir = self._create_sample_tree()
        install = sub.materialise(tree_dir, None, {"task_prompt": "Check repo"})

        real_run = subprocess.run

        def selective_run(cmd, *args, **kwargs):
            if isinstance(cmd, list) and cmd and "agy" in str(cmd[0]):
                cwd = Path(kwargs["cwd"])
                (cwd / "generated.txt").write_text("artifact content\n", encoding="utf-8")
                return SimpleNamespace(
                    returncode=0,
                    stdout=json.dumps({"role": "assistant", "content": "done"}),
                    stderr="",
                )
            return real_run(cmd, *args, **kwargs)

        with patch("harness2.substrate.antigravity.find_agy_bin", return_value="agy.exe"):
            with patch("harness2.substrate.antigravity.subprocess.run", side_effect=selective_run):
                dirs = sub.execute("task-wt", install, ["run_1"], timeout=60)

        run_dir = dirs[0]
        self.assertTrue((run_dir / "transcript.jsonl").is_file())
        self.assertTrue((run_dir / "AGENTS.md").is_file())
        self.assertTrue((run_dir / "generated.txt").is_file())

        wt_list = real_run(
            ["git", "worktree", "list", "--porcelain"],
            cwd=repo,
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        worktrees = [ln for ln in wt_list.splitlines() if ln.startswith("worktree ")]
        self.assertEqual(len(worktrees), 1, f"Leaked worktrees: {wt_list}")

        shutil.rmtree(install.staging_dir, ignore_errors=True)

    def test_execute_writes_long_prompt_to_file_for_agy(self):
        long_prompt = "Requirement line.\n" * 600  # > 10,000 chars
        self.assertGreater(len(long_prompt), 8000)

        runs_root = self.tmp_path / "long_prompt_runs"
        sub = AntigravitySubstrate(runs_root=runs_root, run_agy=True)
        tree_dir = self._create_sample_tree()
        install = sub.materialise(tree_dir, None, {"task_prompt": long_prompt})

        captured_cmds = []

        def fake_run(cmd, *args, **kwargs):
            captured_cmds.append(cmd)
            cwd = Path(kwargs["cwd"])
            self.assertTrue((cwd / ".harness2_task_prompt.md").is_file())
            return SimpleNamespace(
                returncode=0,
                stdout=json.dumps({"role": "assistant", "content": "ok"}),
                stderr="",
            )

        with patch("harness2.substrate.antigravity.find_agy_bin", return_value="agy.exe"):
            with patch("harness2.substrate.antigravity.subprocess.run", side_effect=fake_run):
                dirs = sub.execute("task-long", install, ["run_1"], timeout=60)

        p_idx = captured_cmds[0].index("-p")
        cli_prompt = captured_cmds[0][p_idx + 1]
        self.assertLessEqual(len(cli_prompt), 500)
        self.assertIn(".harness2_task_prompt.md", cli_prompt)

        transcript = (dirs[0] / "transcript.jsonl").read_text(encoding="utf-8")
        first_step = json.loads(transcript.splitlines()[0])
        self.assertEqual(first_step["type"], "USER_INPUT")
        self.assertEqual(first_step["content"], long_prompt)

        shutil.rmtree(install.staging_dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
