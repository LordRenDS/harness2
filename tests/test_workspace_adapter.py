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

"""Tests for WorkspaceTaskAdapter, evidence tree construction, and two-tier Experience Library."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from harness2.core import tree as HT
from harness2.core.spec import BenchmarkAdapter, RunView
from harness2.core.workspace_adapter import (
    WorkspaceTaskAdapter,
    record_workspace_experience,
    stage_merged_library,
)
from harness2.substrate.antigravity import ANTIGRAVITY_SURFACE


class WorkspaceAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="test-ws-adapter-")
        self.root = Path(self.tmp)
        self.workspace = self.root / "workspace"
        self.workspace.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write_transcript(self, path: Path, events: list[dict]) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "\n".join(json.dumps(ev, ensure_ascii=False) for ev in events) + "\n",
            encoding="utf-8",
        )
        return path

    def test_adapter_protocol_and_base_tree_fallback(self) -> None:
        # Workspace initially has no AGENTS.md on disk
        rule_path = self.workspace / ".agents" / "rules" / "coding.md"
        rule_path.parent.mkdir(parents=True, exist_ok=True)
        rule_path.write_text("---\ntrigger: model_decision\ndescription: Coding rule\n---\nUse type hints.\n", encoding="utf-8")

        adapter = WorkspaceTaskAdapter(
            self.workspace,
            domain="python",
            task_id="fix-typing",
        )
        self.assertIsInstance(adapter, BenchmarkAdapter)
        self.assertEqual(adapter.tasks(), {"python": ["fix-typing"]})
        self.assertEqual(adapter.tasks("all"), ["fix-typing"])
        self.assertEqual(adapter.domain_of("fix-typing"), "python")
        self.assertEqual(adapter.spec.name, "antigravity_workspace")
        self.assertEqual(adapter.spec.install_mode, "antigravity_workspace")
        self.assertEqual(adapter.spec.prompts.domain_word, "workspace")
        self.assertEqual(adapter.spec.prompts.deliverable_word, "solution")

        base = adapter.base_tree()
        self.assertIn("AGENTS.md", base)
        self.assertEqual(base["AGENTS.md"], "")
        self.assertIn(".agents/rules/coding.md", base)

    def test_task_prompt_extraction_from_transcripts(self) -> None:
        sess1 = self._write_transcript(
            self.root / "sessions" / "s1" / "transcript.jsonl",
            [
                {
                    "step_index": 0,
                    "type": "USER_INPUT",
                    "source": "USER_EXPLICIT",
                    "content": "System preamble\n<USER_REQUEST>\nImplement strict schema validation for hooks.json.\n</USER_REQUEST>",
                },
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "thinking": "Reading tree.py",
                    "tool_calls": [{"name": "read_file", "args": {"Path": "harness2/core/tree.py"}}],
                },
                {
                    "step_index": 2,
                    "type": "USER_INPUT",
                    "source": "USER_EXPLICIT",
                    "content": "No, don't put hooks.json inside hooks/hooks.json — keep it at the plugin root.",
                },
            ],
        )

        adapter = WorkspaceTaskAdapter(
            self.workspace,
            session_paths=[sess1],
            domain="antigravity",
            task_id="validate-hooks",
        )
        prompt_text = adapter.task_prompt("validate-hooks")
        self.assertIn("Implement strict schema validation for hooks.json.", prompt_text)
        self.assertIn("don't put hooks.json inside hooks/hooks.json", prompt_text)

        # Explicit task_text overrides transcript extraction
        explicit_adapter = WorkspaceTaskAdapter(
            self.workspace,
            session_paths=[sess1],
            task_text="Explicit task instructions.",
        )
        self.assertEqual(explicit_adapter.task_prompt("validate-hooks"), "Explicit task instructions.")

    def test_build_evidence_context_with_rollouts_and_library(self) -> None:
        (self.workspace / "AGENTS.md").write_text("# Workspace Rules\nAlways run unit tests.\n", encoding="utf-8")
        skill_md = self.workspace / ".agents" / "skills" / "debug-skill" / "SKILL.md"
        skill_md.parent.mkdir(parents=True, exist_ok=True)
        skill_md.write_text("---\nname: debug-skill\ndescription: Debug helper\n---\nSteps.\n", encoding="utf-8")

        sess1 = self._write_transcript(
            self.root / "sessions" / "s1" / "transcript.jsonl",
            [
                {
                    "step_index": 0,
                    "type": "USER_INPUT",
                    "content": "<USER_REQUEST>Fix failing unit tests in parser.py</USER_REQUEST>",
                },
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "thinking": "Running pytest on parser",
                    "tool_calls": [
                        {"name": "edit_file", "args": {"Path": "parser.py"}},
                        {"name": "run_command", "args": {"CommandLine": "pytest tests/test_parser.py"}},
                    ],
                },
                {
                    "step_index": 2,
                    "type": "TOOL_RESPONSE",
                    "status": "ERROR",
                    "error": "AssertionError: expected 42 got None",
                },
            ],
        )

        # Populate a library entry first
        lib_root = self.root / "project_lib"
        base_tree = {"AGENTS.md": "# Old\n"}
        adopted_tree = {
            "AGENTS.md": "# Old\n- When debugging parser issues, read .agents/skills/parser-check/SKILL.md\n",
            ".agents/skills/parser-check/SKILL.md": "---\nname: parser-check\ndescription: Parser check\n---\nCheck AST.\n",
        }
        entry_dir = record_workspace_experience(
            ANTIGRAVITY_SURFACE,
            lib_root,
            "python",
            "case-001",
            base_tree,
            adopted_tree,
            cue="When parser tests fail on None values",
            lesson="Add AST validation skill before running parser assertions",
            evidence="base1 failed with AssertionError; adopted harness passed",
            verdict="helped",
            confidence="high",
        )
        self.assertIsNotNone(entry_dir)

        staged_lib = stage_merged_library(
            ANTIGRAVITY_SURFACE,
            "python",
            lib_root,
            self.root / "empty_global_lib",
            self.root / "staged_lib",
        )
        self.assertIsNotNone(staged_lib)

        adapter = WorkspaceTaskAdapter(
            self.workspace,
            session_paths=[sess1],
            domain="python",
            task_id="parser-fix",
        )
        ctx_dest = self.root / "out_context"
        ctx_tree = adapter.build_evidence_context(ctx_dest, library_dir=staged_lib)

        self.assertEqual(ctx_tree.task_id, "parser-fix")
        self.assertEqual(ctx_tree.rollouts, ["base1"])
        self.assertTrue(ctx_tree.library)
        self.assertTrue((ctx_dest / "task.md").is_file())
        self.assertIn("Fix failing unit tests in parser.py", (ctx_dest / "task.md").read_text(encoding="utf-8"))
        self.assertTrue((ctx_dest / "rollouts" / "base1.md").is_file())
        rollout_text = (ctx_dest / "rollouts" / "base1.md").read_text(encoding="utf-8")
        self.assertIn("[ACTION] edit_file", rollout_text)
        self.assertIn("[ERROR] AssertionError", rollout_text)
        self.assertTrue((ctx_dest / "deliverables" / "base1.md").is_file())
        self.assertIn("parser.py", (ctx_dest / "deliverables" / "base1.md").read_text(encoding="utf-8"))
        self.assertTrue((ctx_dest / "harness" / "AGENTS.md").is_file())
        self.assertTrue((ctx_dest / "harness" / ".agents" / "skills" / "debug-skill" / "SKILL.md").is_file())
        self.assertTrue((ctx_dest / "library" / "INDEX.md").is_file())
        self.assertTrue((ctx_dest / "library" / "harnesses" / "case-001" / "EXPERIENCE.md").is_file())

    def test_record_experience_and_stage_merged_library_override(self) -> None:
        global_lib_root = self.root / "global_lib"
        project_lib_root = self.root / "project_lib"
        staging_root = self.root / "staging_lib"

        # Empty libraries -> returns None
        self.assertIsNone(
            stage_merged_library(
                ANTIGRAVITY_SURFACE,
                "l10n",
                project_lib_root,
                global_lib_root,
                staging_root,
            )
        )

        # Add "shared-case" and "global-only" to global library
        base_tree = {"AGENTS.md": "# Base\n"}
        global_tree_shared = {"AGENTS.md": "# Global version of shared-case\n"}
        global_tree_only = {
            "AGENTS.md": "# Global only\n",
            "scripts/check_tags.py": "print('global tags')\n",
        }
        record_workspace_experience(
            ANTIGRAVITY_SURFACE,
            global_lib_root,
            "l10n",
            "shared-case",
            base_tree,
            global_tree_shared,
            cue="Global cue for shared case",
            lesson="Global lesson",
            evidence="Global evidence",
        )
        record_workspace_experience(
            ANTIGRAVITY_SURFACE,
            global_lib_root,
            "l10n",
            "global-only",
            base_tree,
            global_tree_only,
            cue="When control tags break in translation",
            lesson="Run scripts/check_tags.py to verify tag parity",
            evidence="Tag mismatch caught before packing",
        )

        # Add overriding "shared-case" and "project-only" to project library
        project_tree_shared = {
            "AGENTS.md": "# Project override of shared-case\n",
            ".agents/rules/glossary.md": "Always follow project glossary.\n",
        }
        project_tree_only = {"AGENTS.md": "# Project only\n"}
        exp_dir = record_workspace_experience(
            ANTIGRAVITY_SURFACE,
            project_lib_root,
            "l10n",
            "shared-case",
            base_tree,
            project_tree_shared,
            cue="Project cue override for shared case",
            lesson="Project specific glossary lesson",
            evidence="Project evidence contrast",
            verdict="helped",
            confidence="high",
            why="Project glossary rules resolved terminology drift",
        )
        self.assertIsNotNone(exp_dir)
        exp_md = (exp_dir / "EXPERIENCE.md").read_text(encoding="utf-8")
        self.assertIn(".agents/rules/glossary.md", exp_md)
        self.assertIn("helped", exp_md)
        self.assertIn("Project cue override for shared case", exp_md)

        record_workspace_experience(
            ANTIGRAVITY_SURFACE,
            project_lib_root,
            "l10n",
            "project-only",
            base_tree,
            project_tree_only,
            cue="When VWF width overflows dialogue box",
            lesson="Check pixel width limit",
            evidence="Prevented overflow in scene 3",
        )

        merged_dir = stage_merged_library(
            ANTIGRAVITY_SURFACE,
            "l10n",
            project_lib_root,
            global_lib_root,
            staging_root,
        )
        self.assertIsNotNone(merged_dir)
        self.assertTrue((merged_dir / "INDEX.md").is_file())
        index_text = (merged_dir / "INDEX.md").read_text(encoding="utf-8")

        # All 3 entries must appear in INDEX.md
        self.assertIn("harnesses/global-only/", index_text)
        self.assertIn("harnesses/project-only/", index_text)
        self.assertIn("harnesses/shared-case/", index_text)

        # Project version of shared-case must override global version
        self.assertIn("Project cue override for shared case", index_text)
        self.assertNotIn("Global cue for shared case", index_text)
        shared_agents = (
            merged_dir / "harnesses" / "shared-case" / "harness" / "AGENTS.md"
        ).read_text(encoding="utf-8")
        self.assertEqual(shared_agents, "# Project override of shared-case\n")
        self.assertTrue(
            (merged_dir / "harnesses" / "shared-case" / "harness" / ".agents" / "rules" / "glossary.md").is_file()
        )

    def test_execute_and_inspect_run(self) -> None:
        (self.workspace / "AGENTS.md").write_text("# Base\n", encoding="utf-8")
        (self.workspace / "module.py").write_text("def add(a, b): return a + b\n", encoding="utf-8")

        adapter = WorkspaceTaskAdapter(
            self.workspace,
            domain="python",
            task_id="test-exec",
            task_text="Verify module.py",
            test_cmd="pytest -q",
            run_agy=True,
        )

        def fake_subprocess_run(cmd, *args, **kwargs):
            if isinstance(cmd, list) and any("agy" in str(c) for c in cmd):
                stdout = json.dumps({
                    "type": "PLANNER_RESPONSE",
                    "thinking": "Checked module.py",
                    "tool_calls": [{"name": "write_file", "args": {"Path": "new_helper.py"}}],
                })
                return SimpleNamespace(returncode=0, stdout=stdout, stderr="")
            return SimpleNamespace(returncode=0, stdout="1 passed in 0.05s\n", stderr="")

        candidate_tree = {"AGENTS.md": "# Candidate Harness\n"}
        with patch("harness2.substrate.antigravity.find_agy_bin", return_value="agy.exe"):
            with patch("harness2.substrate.antigravity.subprocess.run", side_effect=fake_subprocess_run):
                views = adapter.execute("test-exec", candidate_tree, ["probe1"], label="probe1")

        self.assertEqual(len(views), 1)
        rv = views[0]
        self.assertIsInstance(rv, RunView)
        self.assertEqual(rv.label, "probe1")
        self.assertTrue(rv.ok)
        self.assertTrue(rv.delivered)
        self.assertTrue(rv.stream_path.is_file())
        self.assertIn("new_helper.py", rv.produced_files)
        rendered = rv.render_deliverable()
        self.assertIn("1 passed in 0.05s", rendered)
        self.assertIn("new_helper.py", rendered)

    def test_integration_with_recursion_run_parallel(self) -> None:
        from harness2.core import recursion
        from harness2.core.proposer import ChannelSpec, Proposer, Reply

        (self.workspace / "AGENTS.md").write_text("# Base Workspace Rules\n", encoding="utf-8")
        sess1 = self._write_transcript(
            self.root / "sessions" / "s1" / "transcript.jsonl",
            [
                {"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>Add helper</USER_REQUEST>"},
                {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "Done."},
            ],
        )

        adapter = WorkspaceTaskAdapter(
            self.workspace,
            session_paths=[sess1],
            domain="python",
            task_id="rec-task",
            run_agy=False,
        )
        base_rollouts = [adapter.inspect_run("rec-task", sess1, label="base1")]

        class FakeProposer(Proposer):
            def call(self, mission, context_dir, label, **kwargs):
                ws = Path(context_dir) / "harness"
                (ws / "AGENTS.md").write_text(f"# Updated by {label}\n", encoding="utf-8")
                return Reply(label=label, text="<notes>Updated AGENTS.md</notes>", ok=True, attempts=1, workspace=ws)

        prop = FakeProposer(ChannelSpec("agy_cli", "auto", effort="medium"))
        res = recursion.run_parallel(
            "rec-task",
            1,
            base_rollouts,
            adapter=adapter,
            prop=prop,
            work_dir=self.root / "rec_work",
            run_id_of=lambda lbl: f"rec-task-{lbl}",
            base_tree=adapter.base_tree(),
        )
        self.assertTrue(res.ok)
        self.assertEqual(res.finals, ["agg1"])
        self.assertIn("Updated by agg1", res.trees["agg1"]["AGENTS.md"])

    def test_library_inventory_counts_all_antigravity_components(self) -> None:
        from harness2.core.library import _inventory

        tree = {
            "AGENTS.md": "# Rules\nUse my-skill.\n",
            ".agents/rules/guard.md": "---\ntrigger: model_decision\n---\nGuard.\n",
            ".agents/agents/reviewer.md": "---\ndescription: Review diffs\n---\nBody.\n",
            ".agents/skills/my-skill/SKILL.md": "---\ndescription: My skill\n---\nBody.\n",
            ".agents/skills/my-skill/scripts/helper.py": "print(1)\n",
            "scripts/check.py": "print(2)\n",
            ".agents/hooks.json": json.dumps({"g": {"Stop": [{"command": "echo ok"}]}}),
            ".agents/mcp_config.json": json.dumps({"mcpServers": {"srv": {"command": "python"}}}),
            "plugins/p1/plugin.json": json.dumps({"name": "p1"}),
        }
        inv = _inventory(ANTIGRAVITY_SURFACE, tree)
        self.assertIn("1 skills", inv)
        self.assertIn("1 sub_agents", inv)
        self.assertIn("1 rules", inv)
        self.assertIn("2 scripts", inv)
        self.assertIn("1 hooks", inv)
        self.assertIn("1 mcp", inv)
        self.assertIn("1 plugins", inv)

    def test_render_deliverable_includes_workspace_git_status_and_diff(self) -> None:
        import subprocess

        repo = self.root / "git_deliv_repo"
        repo.mkdir(parents=True, exist_ok=True)
        tracked = repo / "tracked.py"
        tracked.write_text("x = 1\n", encoding="utf-8")
        subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
        subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo, check=True)
        subprocess.run(["git", "add", "tracked.py"], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)

        tracked.write_text("x = 1\ny = 2\n", encoding="utf-8")
        (repo / "new_file.py").write_text("z = 3\n", encoding="utf-8")

        sess1 = self._write_transcript(
            self.root / "sessions" / "s_git" / "transcript.jsonl",
            [
                {"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>Update tracked</USER_REQUEST>"},
                {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "Updated."},
            ],
        )

        adapter = WorkspaceTaskAdapter(repo, session_paths=[sess1], domain="python")
        rendered = adapter.render_deliverable(sess1)
        self.assertIn("## Workspace Git Status", rendered)
        self.assertIn("tracked.py", rendered)
        self.assertIn("new_file.py", rendered)
        self.assertIn("1 file changed", rendered)


if __name__ == "__main__":
    unittest.main()
