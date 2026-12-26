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
        self.assertEqual(
            s.always_on,
            (
                "AGENTS.md",
                "GEMINI.md",
                ".agents/AGENTS.md",
                ".agents/GEMINI.md",
                "LongTermMEMORY.md",
                ".agents/LongTermMEMORY.md",
            ),
        )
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
                    "SessionStart",
                    "PreToolUse",
                    "PostToolUse",
                    "PreInvocation",
                    "PostInvocation",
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
            # write_tree should only auto-create AGENTS.md, not optional aliases like GEMINI.md
            self.assertFalse((dest / "GEMINI.md").exists())
            self.assertFalse((dest / ".agents/GEMINI.md").exists())

    def test_allows_all_antigravity_ecosystem_paths(self):
        ecosystem_paths = [
            # c1 / c3 always-on & memory
            "AGENTS.md",
            "GEMINI.md",
            ".agents/AGENTS.md",
            ".agents/GEMINI.md",
            "LongTermMEMORY.md",
            ".agents/LongTermMEMORY.md",
            # c2 rules
            ".agents/rules/security.md",
            # c4 mcp configs
            "mcp_config.json",
            ".agents/mcp_config.json",
            "plugins/my-plugin/mcp_config.json",
            ".agents/plugins/my-plugin/mcp_config.json",
            # c5 subagents
            ".agents/agents/code-reviewer.md",
            "plugins/my-plugin/agents/debugger.md",
            ".agents/plugins/my-plugin/agents/auditor.md",
            "sub_agents/legacy-agent/AGENT.md",
            # c6 skills & subdirectories & manifest
            ".agents/skills/my-skill/SKILL.md",
            ".agents/skills/my-skill/scripts/run.py",
            ".agents/skills/my-skill/references/api.md",
            ".agents/skills/my-skill/resources/template.json",
            ".agents/skills/my-skill/examples/sample.py",
            ".agents/skills.json",
            # c7 scripts
            "scripts/check_env.py",
            # c8 hooks & plugins & manifest
            "hooks.json",
            ".agents/hooks.json",
            "plugins/my-plugin/plugin.json",
            "plugins/my-plugin/hooks.json",
            ".agents/plugins/my-plugin/plugin.json",
            ".agents/plugins/my-plugin/hooks.json",
            ".agents/plugins/my-plugin/skills/helper/SKILL.md",
            ".agents/plugins.json",
        ]
        for path in ecosystem_paths:
            with self.subTest(path=path):
                self.assertTrue(
                    tree.is_allowed(ANTIGRAVITY_SURFACE, path),
                    f"Expected {path} to be allowed on ANTIGRAVITY_SURFACE",
                )

    def test_validates_pre_and_post_invocation_hooks(self):
        hooks_doc = json.dumps(
            {
                "invocation-guard": {
                    "PreInvocation": [{"command": "python scripts/pre_inv.py"}],
                    "PostInvocation": [
                        {"type": "command", "command": "python scripts/post_inv.py"}
                    ],
                }
            }
        )
        t = {
            "AGENTS.md": "Base instructions.",
            ".agents/hooks.json": hooks_doc,
            "plugins/my-plugin/hooks.json": hooks_doc,
        }
        census = tree.validate(ANTIGRAVITY_SURFACE, t)
        self.assertEqual(census["hooks"], 1)

        bad_plugin_hooks = json.dumps(
            {"invocation-guard": {"UnknownHookEvent": [{"command": "echo 1"}]}}
        )
        with self.assertRaises(ValueError) as ctx:
            tree.validate(
                ANTIGRAVITY_SURFACE,
                {"AGENTS.md": "Base.", ".agents/plugins/my-plugin/hooks.json": bad_plugin_hooks},
            )
        self.assertIn("unknown event 'UnknownHookEvent'", str(ctx.exception))

    def test_hooks_validation_enforces_antigravity_flat_vs_grouped_schema(self):
        cases = [
            # Bare top-level event name without named hook wrapper
            (
                json.dumps({"PreToolUse": [{"matcher": "*", "hooks": [{"command": "echo 1"}]}]}),
                "named hook",
            ),
            # Flat handler directly inside PreToolUse / PostToolUse
            (
                json.dumps({"my-hook": {"PreToolUse": [{"command": "echo 1"}]}}),
                "grouped",
            ),
            (
                json.dumps({"my-hook": {"PostToolUse": [{"command": "echo 1"}]}}),
                "grouped",
            ),
            # Grouped wrapper inside flat events
            (
                json.dumps(
                    {
                        "my-hook": {
                            "SessionStart": [
                                {"matcher": "*", "hooks": [{"command": "echo 1"}]}
                            ]
                        }
                    }
                ),
                "flat",
            ),
            (
                json.dumps(
                    {
                        "my-hook": {
                            "PreInvocation": [
                                {"matcher": "*", "hooks": [{"command": "echo 1"}]}
                            ]
                        }
                    }
                ),
                "flat",
            ),
            (
                json.dumps(
                    {
                        "my-hook": {
                            "PostInvocation": [
                                {"matcher": "*", "hooks": [{"command": "echo 1"}]}
                            ]
                        }
                    }
                ),
                "flat",
            ),
            (
                json.dumps(
                    {
                        "my-hook": {
                            "Stop": [
                                {"matcher": "*", "hooks": [{"command": "echo 1"}]}
                            ]
                        }
                    }
                ),
                "flat",
            ),
            # Unsupported Claude Code events
            (
                json.dumps({"my-hook": {"UserPromptSubmit": [{"command": "echo 1"}]}}),
                "unknown event 'UserPromptSubmit'",
            ),
            (
                json.dumps({"my-hook": {"PermissionRequest": [{"command": "echo 1"}]}}),
                "unknown event 'PermissionRequest'",
            ),
            (
                json.dumps({"my-hook": {"SubagentStart": [{"command": "echo 1"}]}}),
                "unknown event 'SubagentStart'",
            ),
            (
                json.dumps({"my-hook": {"SubagentStop": [{"command": "echo 1"}]}}),
                "unknown event 'SubagentStop'",
            ),
        ]
        for src, expected_substr in cases:
            with self.subTest(expected=expected_substr, src=src):
                t = {"AGENTS.md": "Rules.", "hooks.json": src}
                with self.assertRaises(ValueError) as ctx:
                    tree.validate(ANTIGRAVITY_SURFACE, t)
                self.assertIn(expected_substr, str(ctx.exception))

    def test_rejects_nested_hooks_dir_in_native_plugin(self):
        hooks_doc = json.dumps(
            {"h": {"PreToolUse": [{"matcher": "*", "hooks": [{"command": "echo 1"}]}]}}
        )
        for bad_path in (
            "plugins/my-plugin/hooks/hooks.json",
            ".agents/plugins/my-plugin/hooks/hooks.json",
        ):
            with self.subTest(bad_path=bad_path):
                t = {"AGENTS.md": "Rules.", bad_path: hooks_doc}
                with self.assertRaises(ValueError) as ctx:
                    tree.validate(ANTIGRAVITY_SURFACE, t)
                self.assertIn("hooks/hooks.json", str(ctx.exception))

        # Invalid plugin.json must also be rejected
        with self.assertRaises(ValueError) as ctx2:
            tree.validate(
                ANTIGRAVITY_SURFACE,
                {"AGENTS.md": "Rules.", "plugins/my-plugin/plugin.json": '["not", "a", "dict"]'},
            )
        self.assertIn("plugin.json", str(ctx2.exception))

    def test_validates_mcp_config_stdio_and_http_and_rejects_invalid(self):
        valid_mcp = json.dumps(
            {
                "mcpServers": {
                    "local-stdio": {
                        "command": "python",
                        "args": ["-m", "my_mcp_server"],
                        "env": {"PYTHONUNBUFFERED": "1"},
                    },
                    "remote-http": {
                        "url": "https://example.com/mcp",
                    },
                    "remote-server-url": {
                        "serverUrl": "http://localhost:8080/mcp",
                    },
                }
            }
        )
        t = {
            "AGENTS.md": "Rules.",
            "mcp_config.json": valid_mcp,
            ".agents/mcp_config.json": valid_mcp,
            "plugins/my-plugin/mcp_config.json": valid_mcp,
        }
        tree.validate(ANTIGRAVITY_SURFACE, t)

        invalid_cases = [
            ("not json", "not valid JSON"),
            (json.dumps({"wrongKey": {}}), "mcpServers"),
            (
                json.dumps({"mcpServers": {"bad-stdio": {"command": "  "}}}),
                "command",
            ),
            (
                json.dumps({"mcpServers": {"bad-args": {"command": "node", "args": "not-a-list"}}}),
                "args",
            ),
            (
                json.dumps({"mcpServers": {"bad-env": {"command": "node", "env": ["not-a-dict"]}}}),
                "env",
            ),
            (
                json.dumps({"mcpServers": {"legacy-sse": {"url": "https://example.com/sse"}}}),
                "/sse",
            ),
            (
                json.dumps({"mcpServers": {"empty-srv": {}}}),
                "mcpServers.empty-srv",
            ),
        ]
        for bad_src, expected_msg in invalid_cases:
            with self.subTest(expected=expected_msg):
                with self.assertRaises(ValueError) as ctx:
                    tree.validate(
                        ANTIGRAVITY_SURFACE,
                        {"AGENTS.md": "Rules.", ".agents/mcp_config.json": bad_src},
                    )
                self.assertIn(expected_msg, str(ctx.exception))

    def test_validates_antigravity_subagents_in_dot_agents(self):
        t = {
            "AGENTS.md": "Rules.",
            ".agents/agents/reviewer.md": "---\ndescription: Reviews code diffs.\n---\nPrompt.\n",
            "plugins/p1/agents/debugger.md": "---\ndescription: Debugs failures.\n---\nPrompt.\n",
            ".agents/plugins/p2/agents/auditor.md": "---\ndescription: Audits security.\n---\nPrompt.\n",
            "sub_agents/legacy/AGENT.md": "---\ndescription: Legacy agent.\n---\nPrompt.\n",
        }
        names = tree.subagent_names(ANTIGRAVITY_SURFACE, t)
        self.assertEqual(names, ["auditor", "debugger", "legacy", "reviewer"])
        census = tree.validate(ANTIGRAVITY_SURFACE, t)
        self.assertEqual(census["sub_agents"], 4)

        bad_subagent_tree = {
            "AGENTS.md": "Rules.",
            ".agents/agents/missing-desc.md": "---\nname: missing-desc\n---\nNo description.\n",
        }
        with self.assertRaises(ValueError) as ctx:
            tree.validate(ANTIGRAVITY_SURFACE, bad_subagent_tree)
        self.assertIn(".agents/agents/missing-desc.md", str(ctx.exception))
        self.assertIn("description:", str(ctx.exception))

    def test_validates_skills_and_plugins_json_manifests(self):
        valid_manifest = json.dumps(
            {
                "entries": [{"path": ".agents/skills/my-skill"}],
                "inherits": [{"path": "../shared-skills"}],
            }
        )
        t = {
            "AGENTS.md": "Rules.",
            ".agents/skills.json": valid_manifest,
            ".agents/plugins.json": valid_manifest,
        }
        tree.validate(ANTIGRAVITY_SURFACE, t)

        invalid_manifests = [
            ("[]", "JSON object"),
            (json.dumps({"entries": "not-a-list"}), "entries"),
            (json.dumps({"entries": [{}]}), "path"),
            (json.dumps({"inherits": [{"path": "   "}]}), "path"),
        ]
        for bad_src, expected_err in invalid_manifests:
            with self.subTest(expected=expected_err):
                with self.assertRaises(ValueError) as ctx:
                    tree.validate(
                        ANTIGRAVITY_SURFACE,
                        {"AGENTS.md": "Rules.", ".agents/skills.json": bad_src},
                    )
                self.assertIn(expected_err, str(ctx.exception))



if __name__ == "__main__":
    unittest.main()
