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

"""Tests for full 8-component Antigravity harness discovery engine."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harness2.substrate import AntigravitySubstrate, discover_full_harness
from harness2.substrate.antigravity import _parse_frontmatter


class AntigravityDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="test-agy-disc-")
        self.tmp_path = Path(self.tmp)
        self.workspace = self.tmp_path / "workspace"
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.gemini_config = self.tmp_path / "config"
        self.gemini_config.mkdir(parents=True, exist_ok=True)
        self.gemini_app = self.tmp_path / "antigravity"
        self.gemini_app.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_parse_frontmatter_standard(self):
        text = """---
name: sample-rule
trigger: model_decision
description: A sample rule description
custom_flag: true
---
# Main Content
Rule body here.
"""
        fm, body = _parse_frontmatter(text)
        self.assertEqual(fm.get("name"), "sample-rule")
        self.assertEqual(fm.get("trigger"), "model_decision")
        self.assertEqual(fm.get("description"), "A sample rule description")
        self.assertTrue(fm.get("custom_flag"))
        self.assertIn("# Main Content", body)

    def test_parse_frontmatter_fallback_without_dashes(self):
        text = """trigger: user_prompt
description: "Quoted rule description"

Rule body without fences.
"""
        fm, body = _parse_frontmatter(text)
        self.assertEqual(fm.get("trigger"), "user_prompt")
        self.assertEqual(fm.get("description"), "Quoted rule description")
        self.assertIn("Rule body without fences.", body)

    def test_c1_prompt_discovery(self):
        # Workspace files
        (self.workspace / "AGENTS.md").write_text("# Agents\nDo good work.", encoding="utf-8")
        (self.workspace / "GEMINI.md").write_text("# Gemini Context", encoding="utf-8")

        # Global agents not present yet
        result = discover_full_harness(self.workspace, self.gemini_config, self.gemini_app)
        c1 = result["c1_prompt"]

        self.assertTrue(c1["workspace_agents"]["exists"])
        self.assertEqual(c1["workspace_agents"]["content"], "# Agents\nDo good work.")
        self.assertTrue(c1["workspace_gemini"]["exists"])
        self.assertEqual(c1["workspace_gemini"]["content"], "# Gemini Context")
        self.assertNotIn("global_agents", c1)

        # Now create global AGENTS.md
        (self.gemini_config / "AGENTS.md").write_text("# Global Agents", encoding="utf-8")
        result2 = discover_full_harness(self.workspace, self.gemini_config, self.gemini_app)
        c1_2 = result2["c1_prompt"]
        self.assertIn("global_agents", c1_2)
        self.assertTrue(c1_2["global_agents"]["exists"])
        self.assertEqual(c1_2["global_agents"]["content"], "# Global Agents")

    def test_c2_guardrails_discovery(self):
        # Workspace modular rules
        ws_rules_dir = self.workspace / ".agents" / "rules"
        ws_rules_dir.mkdir(parents=True, exist_ok=True)
        (ws_rules_dir / "style.md").write_text(
            "---\ntrigger: model_decision\ndescription: Enforce code style\n---\nUse tabs.",
            encoding="utf-8",
        )
        (ws_rules_dir / "security.md").write_text(
            "---\ntrigger: pre_tool_use\ndescription: Security validation\n---\nVerify commands.",
            encoding="utf-8",
        )

        # Plugin rules
        plug_rules_dir = self.gemini_config / "plugins" / "my-plugin" / "rules"
        plug_rules_dir.mkdir(parents=True, exist_ok=True)
        (plug_rules_dir / "plugin-rule.md").write_text(
            "---\ntrigger: model_decision\ndescription: Plugin specific rule\n---\nRule body.",
            encoding="utf-8",
        )

        result = discover_full_harness(self.workspace, self.gemini_config, self.gemini_app)
        c2 = result["c2_guardrails"]

        self.assertEqual(len(c2["workspace_rules"]), 2)
        ws_rule_names = {r["name"] for r in c2["workspace_rules"]}
        self.assertEqual(ws_rule_names, {"style", "security"})

        style_rule = next(r for r in c2["workspace_rules"] if r["name"] == "style")
        self.assertEqual(style_rule["trigger"], "model_decision")
        self.assertEqual(style_rule["description"], "Enforce code style")
        self.assertEqual(style_rule["scope"], "workspace")

        self.assertEqual(len(c2["plugin_rules"]), 1)
        p_rule = c2["plugin_rules"][0]
        self.assertEqual(p_rule["name"], "plugin-rule")
        self.assertEqual(p_rule["trigger"], "model_decision")
        self.assertEqual(p_rule["description"], "Plugin specific rule")
        self.assertEqual(p_rule["scope"], "plugin:my-plugin")
        self.assertEqual(p_rule["plugin"], "my-plugin")

        # Total rules
        self.assertEqual(len(c2["rules"]), 3)

    def test_c3_memory_discovery(self):
        # Absent initially
        res1 = discover_full_harness(self.workspace, self.gemini_config, self.gemini_app)
        self.assertFalse(res1["c3_memory"]["exists"])
        self.assertIsNone(res1["c3_memory"]["content"])

        # Create LongTermMEMORY.md
        (self.workspace / "LongTermMEMORY.md").write_text("Durable domain facts.", encoding="utf-8")
        (self.workspace / "memory.json").write_text(json.dumps({"cache": "v1"}), encoding="utf-8")

        res2 = discover_full_harness(self.workspace, self.gemini_config, self.gemini_app)
        c3 = res2["c3_memory"]
        self.assertTrue(c3["exists"])
        self.assertEqual(c3["content"], "Durable domain facts.")
        self.assertTrue(c3["long_term_memory"]["exists"])
        self.assertEqual(len(c3["memory_configs"]), 1)
        self.assertEqual(c3["memory_configs"][0]["name"], "memory.json")

    def test_c4_tools_discovery(self):
        server_dir = self.gemini_app / "mcp" / "test-server"
        server_dir.mkdir(parents=True, exist_ok=True)
        (server_dir / "instructions.md").write_text("# Server Instructions\nFollow these.", encoding="utf-8")

        tool_schema = {
            "name": "lookup_docs",
            "description": "Look up developer documentation.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
            },
        }
        (server_dir / "lookup-docs.json").write_text(json.dumps(tool_schema), encoding="utf-8")

        result = discover_full_harness(self.workspace, self.gemini_config, self.gemini_app)
        c4 = result["c4_tools"]

        self.assertEqual(len(c4["servers"]), 1)
        srv = c4["servers"][0]
        self.assertEqual(srv["name"], "test-server")
        self.assertEqual(srv["instructions"], "# Server Instructions\nFollow these.")
        self.assertEqual(len(srv["tools"]), 1)

        tool = srv["tools"][0]
        self.assertEqual(tool["name"], "lookup_docs")
        self.assertEqual(tool["description"], "Look up developer documentation.")
        self.assertEqual(tool["server"], "test-server")
        self.assertEqual(len(c4["tools"]), 1)

    def test_c5_subagents_discovery(self):
        agents_dir = self.workspace / ".agents" / "agents"
        agents_dir.mkdir(parents=True, exist_ok=True)
        (agents_dir / "code-reviewer.md").write_text(
            "---\nname: code-reviewer\ndescription: Reviews pull requests\n---\nPrompt body here.",
            encoding="utf-8",
        )

        result = discover_full_harness(self.workspace, self.gemini_config, self.gemini_app)
        c5 = result["c5_subagents"]

        self.assertTrue(c5["exists"])
        self.assertEqual(len(c5["subagents"]), 1)
        sub = c5["subagents"][0]
        self.assertEqual(sub["name"], "code-reviewer")
        self.assertEqual(sub["description"], "Reviews pull requests")
        self.assertIn("Prompt body here.", sub["body"])

    def test_c6_skills_discovery_all_scopes(self):
        # 1. Workspace skill
        ws_skill = self.workspace / ".agents" / "skills" / "ws-skill"
        ws_skill.mkdir(parents=True, exist_ok=True)
        (ws_skill / "SKILL.md").write_text(
            "---\nname: ws-skill\ndescription: Workspace level skill\n---\nBody.",
            encoding="utf-8",
        )

        # 2. Plugin skill
        p_skill = self.gemini_config / "plugins" / "sample-plug" / "skills" / "plug-skill"
        p_skill.mkdir(parents=True, exist_ok=True)
        (p_skill / "SKILL.md").write_text(
            "---\nname: plug-skill\ndescription: Plugin skill description\n---\nBody.",
            encoding="utf-8",
        )

        # 3. Global skill
        gl_skill = self.gemini_config / "skills" / "global-skill"
        gl_skill.mkdir(parents=True, exist_ok=True)
        (gl_skill / "SKILL.md").write_text(
            "---\nname: global-skill\ndescription: Global skill description\n---\nBody.",
            encoding="utf-8",
        )

        # 4. Builtin skill
        bi_skill = self.gemini_app / "builtin" / "skills" / "builtin-skill"
        bi_skill.mkdir(parents=True, exist_ok=True)
        (bi_skill / "SKILL.md").write_text(
            "---\nname: builtin-skill\ndescription: Builtin skill description\n---\nBody.",
            encoding="utf-8",
        )

        result = discover_full_harness(self.workspace, self.gemini_config, self.gemini_app)
        c6 = result["c6_skills"]

        self.assertEqual(len(c6["skills"]), 4)
        by_name = c6["by_name"]
        self.assertIn("ws-skill", by_name)
        self.assertEqual(by_name["ws-skill"]["scope"], "workspace")
        self.assertEqual(by_name["ws-skill"]["description"], "Workspace level skill")

        self.assertIn("plug-skill", by_name)
        self.assertEqual(by_name["plug-skill"]["scope"], "plugin:sample-plug")

        self.assertIn("global-skill", by_name)
        self.assertEqual(by_name["global-skill"]["scope"], "global")

        self.assertIn("builtin-skill", by_name)
        self.assertEqual(by_name["builtin-skill"]["scope"], "builtin")

        self.assertEqual(len(c6["by_scope"]["workspace"]), 1)
        self.assertEqual(len(c6["by_scope"]["plugin"]), 1)
        self.assertEqual(len(c6["by_scope"]["global"]), 1)
        self.assertEqual(len(c6["by_scope"]["builtin"]), 1)

    def test_c7_scripts_discovery(self):
        # Top-level workspace script
        scripts_dir = self.workspace / "scripts"
        scripts_dir.mkdir(parents=True, exist_ok=True)
        (scripts_dir / "helper.py").write_text("print('workspace script')", encoding="utf-8")

        # Skill script
        skill_dir = self.workspace / ".agents" / "skills" / "deploy-tool"
        (skill_dir / "scripts").mkdir(parents=True, exist_ok=True)
        (skill_dir / "SKILL.md").write_text(
            "---\nname: deploy-tool\ndescription: Deploy tool\n---\nBody",
            encoding="utf-8",
        )
        (skill_dir / "scripts" / "deploy.py").write_text("print('deploy script')", encoding="utf-8")

        result = discover_full_harness(self.workspace, self.gemini_config, self.gemini_app)
        c7 = result["c7_scripts"]

        self.assertEqual(len(c7["workspace_scripts"]), 1)
        self.assertEqual(c7["workspace_scripts"][0]["name"], "helper.py")
        self.assertIsNone(c7["workspace_scripts"][0]["skill"])

        self.assertEqual(len(c7["skill_scripts"]), 1)
        self.assertEqual(c7["skill_scripts"][0]["name"], "deploy.py")
        self.assertEqual(c7["skill_scripts"][0]["skill"], "deploy-tool")

        self.assertEqual(len(c7["scripts"]), 2)

    def test_c8_plugins_hooks_discovery(self):
        # Hooks file
        hooks_data = {
            "hooks": {
                "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo"}]}]
            }
        }
        (self.workspace / "hooks.json").write_text(json.dumps(hooks_data), encoding="utf-8")

        # Workspace plugins folder
        ws_plug = self.workspace / "plugins" / "custom-ext"
        ws_plug.mkdir(parents=True, exist_ok=True)

        # Installed plugins
        installed_plug_dir = self.gemini_config / "plugins" / "my-addon"
        installed_plug_dir.mkdir(parents=True, exist_ok=True)
        manifest = {
            "name": "my-addon",
            "version": "1.2.3",
            "description": "An installed addon plugin",
        }
        (installed_plug_dir / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")

        result = discover_full_harness(self.workspace, self.gemini_config, self.gemini_app)
        c8 = result["c8_plugins_hooks"]

        self.assertTrue(c8["hooks"]["exists"])
        self.assertTrue(c8["hooks"]["valid_json"])
        self.assertEqual(c8["hooks"]["data"], hooks_data)

        self.assertTrue(c8["workspace_plugins"]["exists"])
        self.assertIn("custom-ext", c8["workspace_plugins"]["entries"])

        self.assertEqual(len(c8["installed_plugins"]), 1)
        addon = c8["installed_plugins"][0]
        self.assertEqual(addon["name"], "my-addon")
        self.assertEqual(addon["version"], "1.2.3")
        self.assertEqual(addon["description"], "An installed addon plugin")

    def test_substrate_discover_method(self):
        sub = AntigravitySubstrate()
        res = sub.discover(self.workspace, self.gemini_config, self.gemini_app)
        self.assertIn("c1_prompt", res)
        self.assertIn("c8_plugins_hooks", res)

    def test_defaults_mock_home(self):
        # Mock Path.home() to return temp dir
        with patch("pathlib.Path.home", return_value=self.tmp_path):
            res = discover_full_harness(self.workspace)
            self.assertEqual(res["workspace"], str(self.workspace))
            self.assertIn("c1_prompt", res)
            self.assertIn("c2_guardrails", res)
            self.assertIn("c3_memory", res)
            self.assertIn("c4_tools", res)
            self.assertIn("c5_subagents", res)
            self.assertIn("c6_skills", res)
            self.assertIn("c7_scripts", res)
            self.assertIn("c8_plugins_hooks", res)

    def test_dot_agents_prompt_memory_and_hooks_discovery(self):
        dot_agents = self.workspace / ".agents"
        dot_agents.mkdir(parents=True, exist_ok=True)
        (dot_agents / "AGENTS.md").write_text("# Dot Agents\n", encoding="utf-8")
        (dot_agents / "GEMINI.md").write_text("# Dot Gemini\n", encoding="utf-8")
        (dot_agents / "LongTermMEMORY.md").write_text("Dot memory facts.", encoding="utf-8")
        hooks_data = {"guard": {"PreInvocation": [{"command": "echo ok"}]}}
        (dot_agents / "hooks.json").write_text(json.dumps(hooks_data), encoding="utf-8")

        res = discover_full_harness(self.workspace, self.gemini_config, self.gemini_app)

        c1 = res["c1_prompt"]
        self.assertTrue(c1["workspace_dot_agents"]["exists"])
        self.assertEqual(c1["workspace_dot_agents"]["content"], "# Dot Agents\n")
        self.assertTrue(c1["workspace_dot_gemini"]["exists"])
        self.assertEqual(c1["workspace_dot_gemini"]["content"], "# Dot Gemini\n")
        self.assertEqual(len(c1["all_files"]), 2)

        c3 = res["c3_memory"]
        self.assertTrue(c3["exists"])
        self.assertEqual(c3["content"], "Dot memory facts.")
        self.assertTrue(c3["dot_long_term_memory"]["exists"])

        c8 = res["c8_plugins_hooks"]
        self.assertTrue(c8["hooks"]["exists"])
        self.assertTrue(c8["hooks"]["valid_json"])
        self.assertEqual(c8["hooks"]["data"], hooks_data)
        self.assertTrue(c8["dot_agents_hooks"]["exists"])

    def test_mcp_config_discovery_across_scopes(self):
        (self.workspace / "mcp_config.json").write_text(
            json.dumps({"mcpServers": {"ws-srv": {"command": "python", "args": ["-m", "ws"]}}}),
            encoding="utf-8",
        )
        dot_agents = self.workspace / ".agents"
        dot_agents.mkdir(parents=True, exist_ok=True)
        (dot_agents / "mcp_config.json").write_text(
            json.dumps({"mcpServers": {"dot-srv": {"url": "https://example.com/mcp"}}}),
            encoding="utf-8",
        )
        (self.gemini_config / "mcp_config.json").write_text(
            json.dumps({"mcpServers": {"global-srv": {"command": "node", "args": ["srv.js"]}}}),
            encoding="utf-8",
        )
        p_dir = self.gemini_config / "plugins" / "mcp-plug"
        p_dir.mkdir(parents=True, exist_ok=True)
        (p_dir / "plugin.json").write_text(json.dumps({"name": "mcp-plug"}), encoding="utf-8")
        (p_dir / "mcp_config.json").write_text(
            json.dumps({"mcpServers": {"plug-srv": {"command": "plug-mcp"}}}),
            encoding="utf-8",
        )

        res = discover_full_harness(self.workspace, self.gemini_config, self.gemini_app)
        c4 = res["c4_tools"]
        server_names = {s["name"] for s in c4["servers"]}
        self.assertTrue({"ws-srv", "dot-srv", "global-srv", "plug-srv"}.issubset(server_names))
        cfg_names = {s["name"] for s in c4["configured_servers"]}
        self.assertEqual(cfg_names, {"ws-srv", "dot-srv", "global-srv", "plug-srv"})

    def test_plugins_json_direct_and_parent_entries_with_skills_rules_and_agents(self):
        # 1. Direct plugin directory (has plugin.json directly)
        direct_plug = self.tmp_path / "external" / "harness-optimizer"
        (direct_plug / "skills" / "opt-skill").mkdir(parents=True, exist_ok=True)
        (direct_plug / "rules").mkdir(parents=True, exist_ok=True)
        (direct_plug / "agents").mkdir(parents=True, exist_ok=True)
        (direct_plug / "plugin.json").write_text(
            json.dumps({"name": "harness-optimizer", "version": "0.3.0"}), encoding="utf-8"
        )
        (direct_plug / "skills" / "opt-skill" / "SKILL.md").write_text(
            "---\nname: opt-skill\ndescription: Opt skill\n---\nBody.", encoding="utf-8"
        )
        (direct_plug / "rules" / "AGENTS.md").write_text("# Opt rule\n", encoding="utf-8")
        (direct_plug / "agents" / "opt-agent.md").write_text(
            "---\nname: opt-agent\ndescription: Opt agent\n---\nBody.", encoding="utf-8"
        )

        # 2. Parent directory scanned 1 level deep with exclude filter
        bundle_parent = self.tmp_path / "bundle_plugins"
        for pname in ("kept-plug", "skip-plug"):
            pd = bundle_parent / pname
            pd.mkdir(parents=True, exist_ok=True)
            (pd / "plugin.json").write_text(json.dumps({"name": pname}), encoding="utf-8")

        # 3. Global agent
        gl_agents = self.gemini_config / "agents"
        gl_agents.mkdir(parents=True, exist_ok=True)
        (gl_agents / "global-helper.md").write_text(
            "---\nname: global-helper\ndescription: Global helper\n---\nBody.", encoding="utf-8"
        )

        (self.gemini_config / "plugins.json").write_text(
            json.dumps(
                {
                    "entries": [
                        {"path": str(direct_plug)},
                        {"path": str(bundle_parent), "exclude": ["skip-plug"]},
                    ]
                }
            ),
            encoding="utf-8",
        )

        res = discover_full_harness(self.workspace, self.gemini_config, self.gemini_app)

        installed_names = {p["name"] for p in res["c8_plugins_hooks"]["installed_plugins"]}
        self.assertIn("harness-optimizer", installed_names)
        self.assertIn("kept-plug", installed_names)
        self.assertNotIn("skip-plug", installed_names)

        self.assertIn("opt-skill", res["c6_skills"]["by_name"])
        self.assertTrue(
            any(r["plugin"] == "harness-optimizer" for r in res["c2_guardrails"]["plugin_rules"])
        )
        sub_names = {s["name"] for s in res["c5_subagents"]["subagents"]}
        self.assertIn("opt-agent", sub_names)
        self.assertIn("global-helper", sub_names)


if __name__ == "__main__":
    unittest.main()
