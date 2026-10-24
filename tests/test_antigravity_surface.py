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

"""Tests for Antigravity SurfaceSpec and schema validation."""

import json
import tempfile
import unittest
from pathlib import Path

from harness2.core import tree
from harness2.substrate.antigravity import ANTIGRAVITY_SURFACE


class AntigravitySurfaceTests(unittest.TestCase):
    def test_surface_spec_metadata(self):
        s = ANTIGRAVITY_SURFACE
        self.assertEqual(s.name, "antigravity")
        self.assertEqual(s.always_on, ("AGENTS.md",))
        self.assertEqual(s.always_on_max, 24_000)
        self.assertIn("concise", s.always_on_cap_reason)
        self.assertEqual(s.skill_dir, ".agents/skills")
        self.assertEqual(s.skill_name_rule, "overrides_dir")
        self.assertEqual(s.trigger_hint, "Add trigger to AGENTS.md or .agents/rules/")
        self.assertEqual(s.autotrigger_file, "AGENTS.md")
        self.assertEqual(
            s.trigger_line,
            "- When {desc}, read .agents/skills/{name}/SKILL.md and follow it.\n",
        )
        self.assertFalse(s.subagent_requires_mode)
        self.assertEqual(s.plugin_dir, "plugins")
        self.assertEqual(s.hooks_file, "hooks.json")
        self.assertEqual(
            s.hook_events,
            frozenset(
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
        )

    def test_is_allowed_permitted_paths(self):
        allowed = [
            "AGENTS.md",
            ".agents/rules/coding-style.md",
            ".agents/rules/testing_rules.md",
            ".agents/rules/RULE-1.md",
            ".agents/skills/deploy-app/SKILL.md",
            ".agents/skills/deploy-app/scripts/run.sh",
            ".agents/skills/deploy-app/scripts/helper.py",
            "scripts/verify_build.py",
            "hooks.json",
            "plugins/optimizer.ts",
            "plugins/harness-optimizer/plugin.json",
            "plugins/harness-optimizer/skills/tune/SKILL.md",
        ]
        for path in allowed:
            with self.subTest(path=path):
                self.assertTrue(
                    tree.is_allowed(ANTIGRAVITY_SURFACE, path),
                    f"Expected {path} to be allowed on ANTIGRAVITY_SURFACE",
                )

    def test_is_allowed_disallowed_paths(self):
        disallowed = [
            "secret.txt",
            "../escape.md",
            "/absolute.md",
            ".agents/rules/not_a_rule.txt",
            ".agents/other.md",
            "scripts/not_python.sh",
            "other_dir/file.txt",
        ]
        for path in disallowed:
            with self.subTest(path=path):
                self.assertFalse(
                    tree.is_allowed(ANTIGRAVITY_SURFACE, path),
                    f"Expected {path} to be rejected on ANTIGRAVITY_SURFACE",
                )

    def test_validate_always_on_cap(self):
        valid_tree = {
            "AGENTS.md": "Use standard styles." * 100,
        }
        census = tree.validate(ANTIGRAVITY_SURFACE, valid_tree)
        self.assertEqual(census["always_on_chars"], len(valid_tree["AGENTS.md"]))

        oversized_tree = {
            "AGENTS.md": "X" * 24_001,
        }
        with self.assertRaises(ValueError) as ctx:
            tree.validate(ANTIGRAVITY_SURFACE, oversized_tree)
        self.assertIn("over the 24000 cap", str(ctx.exception))

    def test_validate_rules(self):
        valid_tree = {
            "AGENTS.md": "See rules in .agents/rules/.",
            ".agents/rules/style.md": "Follow PEP 8.",
        }
        census = tree.validate(ANTIGRAVITY_SURFACE, valid_tree)
        self.assertEqual(census["rules"], 1)

        oversized_rule_tree = {
            "AGENTS.md": "See rules.",
            ".agents/rules/huge.md": "Y" * 24_001,
        }
        with self.assertRaises(ValueError) as ctx:
            tree.validate(ANTIGRAVITY_SURFACE, oversized_rule_tree)
        self.assertIn("over the 24000 cap", str(ctx.exception))

    def test_skill_triggered_in_rules(self):
        t = {
            "AGENTS.md": "Base guidelines.",
            ".agents/rules/deploy.md": "When deploying, invoke deploy-skill.",
            ".agents/skills/deploy-skill/SKILL.md": (
                "---\n"
                "name: deploy-skill\n"
                "description: Deploys the service.\n"
                "---\n"
                "Instructions here.\n"
            ),
        }
        census = tree.validate(ANTIGRAVITY_SURFACE, t)
        self.assertEqual(census["skills"], 1)

    def test_hooks_validation_valid_formats(self):
        # Format 1: Antigravity named hook with matcher and hooks
        h1 = json.dumps(
            {
                "lint-checker": {
                    "PostToolUse": [
                        {
                            "matcher": "run_command",
                            "hooks": [
                                {
                                    "type": "command",
                                    "command": "python scripts/lint.py",
                                    "timeout": 15,
                                }
                            ],
                        }
                    ]
                }
            }
        )
        t1 = {"AGENTS.md": "Rules.", "hooks.json": h1}
        census1 = tree.validate(ANTIGRAVITY_SURFACE, t1)
        self.assertEqual(census1["hooks"], 1)

        # Format 2: Flat handler and disabled hook
        h2 = json.dumps(
            {
                "session-init": {
                    "enabled": True,
                    "SessionStart": [
                        {
                            "command": "python scripts/init.py",
                        }
                    ],
                },
                "disabled-gate": {
                    "enabled": False,
                    "PreToolUse": [
                        {
                            "matcher": "*",
                            "hooks": [{"command": "echo check"}],
                        }
                    ],
                },
            }
        )
        t2 = {"AGENTS.md": "Rules.", "hooks.json": h2}
        census2 = tree.validate(ANTIGRAVITY_SURFACE, t2)
        self.assertEqual(census2["hooks"], 1)

    def test_hooks_validation_invalid_cases(self):
        cases = [
            ("not json", "not valid JSON"),
            (
                json.dumps({"my-hook": {"InvalidEvent": [{"command": "echo 1"}]}}),
                "unknown event 'InvalidEvent'",
            ),
            (
                json.dumps(
                    {
                        "my-hook": {
                            "PostToolUse": [
                                {
                                    "matcher": "*",
                                    "hooks": [{"type": "unsupported", "command": "echo 1"}],
                                }
                            ]
                        }
                    }
                ),
                'hook type must be "command"',
            ),
            (
                json.dumps(
                    {
                        "my-hook": {
                            "PostToolUse": [
                                {
                                    "matcher": "*",
                                    "hooks": [{"command": "   "}],
                                }
                            ]
                        }
                    }
                ),
                "empty `command`",
            ),
        ]
        for src, err_substr in cases:
            with self.subTest(err=err_substr):
                t = {"AGENTS.md": "Rules.", "hooks.json": src}
                with self.assertRaises(ValueError) as ctx:
                    tree.validate(ANTIGRAVITY_SURFACE, t)
                self.assertIn(err_substr, str(ctx.exception))

    def test_read_and_write_tree(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            t = {
                "AGENTS.md": "Root agents file.",
                ".agents/rules/style.md": "Style rules.",
                ".agents/skills/test-skill/SKILL.md": (
                    "---\n"
                    "description: A test skill.\n"
                    "---\n"
                    "Test skill body.\n"
                ),
                "scripts/helper.py": "print('hello')\n",
                "plugins/harness-optimizer/plugin.json": '{"name": "test"}',
            }
            # Trigger the skill in AGENTS.md
            t["AGENTS.md"] += "\nWhen testing, invoke test-skill.\n"

            dest = tree.write_tree(ANTIGRAVITY_SURFACE, t, tmp_path)
            self.assertTrue((dest / "AGENTS.md").is_file())
            self.assertTrue((dest / ".agents/rules/style.md").is_file())
            self.assertTrue((dest / "scripts/helper.py").is_file())

            # Add an off-surface file on disk
            (dest / "ignored.txt").write_text("Should be rejected", encoding="utf-8")

            rejected = []
            read_back = tree.read_tree(ANTIGRAVITY_SURFACE, dest, rejected=rejected)
            self.assertIn("AGENTS.md", read_back)
            self.assertIn(".agents/rules/style.md", read_back)
            self.assertIn("ignored.txt", rejected)
            self.assertNotIn("ignored.txt", read_back)


if __name__ == "__main__":
    unittest.main()
