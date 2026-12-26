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

"""Tests for Antigravity plugin and skill bridge packaging."""

import json
import unittest
from pathlib import Path


from harness2.core import tree as HT
from harness2.substrate.antigravity import ANTIGRAVITY_SURFACE


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """Extract and parse YAML frontmatter from markdown text."""
    stripped = text.strip()
    if not stripped.startswith("---"):
        raise ValueError("Missing opening '---' frontmatter delimiter")
    parts = stripped.split("---", 2)
    if len(parts) < 3:
        raise ValueError("Missing closing '---' frontmatter delimiter")
    raw_yaml = parts[1].strip()
    body = parts[2].strip()

    frontmatter: dict[str, str] = {}
    current_key = None
    for line in raw_yaml.splitlines():
        line_str = line.strip()
        if not line_str or line_str.startswith("#"):
            continue
        if ":" in line_str and not line_str.startswith("-"):
            key, val = line_str.split(":", 1)
            current_key = key.strip()
            frontmatter[current_key] = val.strip().strip("'\"")
        elif current_key and line.startswith("  "):
            # Multi-line string continuation
            continuation = line_str.strip("'\"")
            frontmatter[current_key] = (frontmatter[current_key] + " " + continuation).strip()

    return frontmatter, body


class TestPluginStructure(unittest.TestCase):
    """Validate harness-optimizer plugin package compliance with Antigravity specifications."""

    def setUp(self):
        self.repo_root = Path(__file__).resolve().parent.parent
        self.plugin_dir = self.repo_root / "plugins" / "harness-optimizer"
        self.plugin_json = self.plugin_dir / "plugin.json"
        self.readme_file = self.plugin_dir / "README.md"
        self.launcher_file = self.plugin_dir / "skills" / "harness-tune" / "scripts" / "run_harness2.py"
        self.agents_dir = self.plugin_dir / "agents"
        self.skill_file = self.plugin_dir / "skills" / "harness-tune" / "SKILL.md"
        self.agents_rule_file = self.plugin_dir / "rules" / "AGENTS.md"
        self.rule_file = self.plugin_dir / "rules" / "tune-triggers.md"

    def test_plugin_json_structure(self):
        """Test that plugin.json exists, is valid JSON, and adheres to v0.3.0 manifest specs."""
        self.assertTrue(self.plugin_json.is_file(), f"plugin.json missing at {self.plugin_json}")

        with open(self.plugin_json, "r", encoding="utf-8") as f:
            data = json.load(f)

        self.assertEqual(data.get("name"), "harness-optimizer")
        self.assertEqual(data.get("version"), "0.3.0")
        self.assertIn("description", data)
        self.assertTrue(len(data["description"]) > 20)
        self.assertIn("INV", data["description"])
        self.assertIn("DOM", data["description"])
        self.assertIn("author", data)
        self.assertIn("repository", data)
        self.assertEqual(data.get("logo"), "assets/logo.png")
        self.assertTrue(
            (self.plugin_dir / data["logo"]).is_file(),
            f"Plugin logo missing at {self.plugin_dir / data['logo']}",
        )

        allowed_top_level = {
            "name",
            "displayName",
            "version",
            "description",
            "logo",
            "suggestedPrompts",
            "author",
            "homepage",
            "repository",
            "disabled",
        }
        unknown_keys = set(data.keys()) - allowed_top_level
        self.assertEqual(unknown_keys, set(), f"Unknown top-level keys in plugin.json: {unknown_keys}")

        if "suggestedPrompts" in data:
            self.assertIsInstance(data["suggestedPrompts"], list)
            self.assertLessEqual(len(data["suggestedPrompts"]), 3)
            for prompt in data["suggestedPrompts"]:
                self.assertIsInstance(prompt, str)
                self.assertTrue(len(prompt.strip()) > 0)

    def test_plugin_readme_and_uv_docs(self):
        """Test that plugin README.md exists and documents uv installation."""
        self.assertTrue(self.readme_file.is_file(), f"README.md missing at {self.readme_file}")
        content = self.readme_file.read_text(encoding="utf-8")
        self.assertIn("uv", content.lower())
        self.assertIn("plugins.json", content)

    def test_portable_launcher_runs_outside_repo(self):
        """Test that run_harness2.py compiles and runs tune/inspect --help from an external cwd."""
        import subprocess
        import sys
        import tempfile

        self.assertTrue(self.launcher_file.is_file(), f"Launcher missing at {self.launcher_file}")
        src = self.launcher_file.read_text(encoding="utf-8")
        compile(src, str(self.launcher_file), "exec")

        with tempfile.TemporaryDirectory() as ext_cwd:
            for subcmd in ("tune", "inspect"):
                proc = subprocess.run(
                    [sys.executable, str(self.launcher_file), subcmd, "--help"],
                    cwd=ext_cwd,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                self.assertEqual(
                    proc.returncode,
                    0,
                    f"Launcher {subcmd} --help failed: stdout={proc.stdout!r} stderr={proc.stderr!r}",
                )
                self.assertIn(f"harness2-{subcmd}", proc.stdout)

    def test_plugin_native_subagents_structure(self):
        """Test that all 4 native Harness2 subagents exist with valid frontmatter."""
        expected_agents = (
            "harness-inv-proposer",
            "harness-dom-proposer",
            "harness-composer",
            "harness-reflector",
        )
        for agent_name in expected_agents:
            a_path = self.agents_dir / f"{agent_name}.md"
            self.assertTrue(a_path.is_file(), f"Missing plugin subagent {a_path}")
            raw = a_path.read_text(encoding="utf-8")
            self.assertLess(len(raw.encode("utf-8")), 24000, f"{a_path.name} exceeds 24KB limit")
            fm, body = parse_frontmatter(raw)
            self.assertEqual(fm.get("name"), agent_name)
            self.assertIn("description", fm)
            self.assertTrue(len(fm["description"]) > 10)
            self.assertTrue(len(body.strip()) > 30)

    def test_plugin_agents_rule_structure(self):
        """Test that rules/AGENTS.md exists alongside rules/tune-triggers.md and respects caps."""
        self.assertTrue(
            self.agents_rule_file.is_file(),
            f"rules/AGENTS.md missing at {self.agents_rule_file}",
        )
        raw_content = self.agents_rule_file.read_text(encoding="utf-8")
        self.assertLess(
            len(raw_content.encode("utf-8")),
            24000,
            "rules/AGENTS.md exceeds 24KB limit",
        )
        self.assertFalse(
            raw_content.lstrip().startswith("---"),
            "rules/AGENTS.md inside a plugin should be plain markdown without frontmatter",
        )
        self.assertIn("harness-tune", raw_content)
        self.assertIn("--approve-quota", raw_content)
        self.assertIn("[P]", raw_content)
        self.assertIn("[G]", raw_content)

    def test_harness_tune_skill_structure(self):
        """Test that harness-tune/SKILL.md has valid frontmatter and 5-phase Harness2 workflow."""
        self.assertTrue(self.skill_file.is_file(), f"SKILL.md missing at {self.skill_file}")

        raw_content = self.skill_file.read_text(encoding="utf-8")
        self.assertLess(len(raw_content.encode("utf-8")), 24000, "SKILL.md exceeds 24KB limit")

        frontmatter, body = parse_frontmatter(raw_content)
        self.assertEqual(frontmatter.get("name"), "harness-tune")
        self.assertIn("description", frontmatter)
        self.assertTrue(len(frontmatter["description"]) > 10)

        # Core CLI commands & 5-phase workflow assertions
        self.assertIn("harness2-tune prepare", body)
        self.assertIn("harness2-tune validate", body)
        self.assertIn("harness2-tune probe", body)
        self.assertIn("harness2-tune apply", body)
        self.assertIn("harness2-tune run", body)
        self.assertIn("--approve-quota", body)
        self.assertIn("harness2-inspect --json", body, "Skill must reference 'harness2-inspect --json'")
        self.assertIn("--history", body, "Skill must reference '--history' flag")

        # Mode A (General) vs Mode B (Specific) routing
        self.assertIn("Mode A", body)
        self.assertIn("Mode B", body)

        # Harness2 core artifacts
        self.assertIn("MISSION_INV.md", body)
        self.assertIn("MISSION_DOM.md", body)
        self.assertIn("MISSION_AGGREGATE.md", body)
        self.assertIn("MISSION_EXPERIENCE.md", body)
        self.assertIn("EXPERIENCE.md", body)
        self.assertIn("INDEX.md", body)
        self.assertIn("run_harness2.py", body)
        self.assertIn("harness2-tune select", body)
        self.assertIn("harness2-tune record", body)
        self.assertIn("--prepare-only", body)
        self.assertIn("--mode sequential", body)
        for agent_name in (
            "harness-inv-proposer",
            "harness-dom-proposer",
            "harness-composer",
            "harness-reflector",
        ):
            self.assertIn(agent_name, body)
        self.assertIn("deliverables/base1.md", body)

        # All 6 Antigravity ecosystem surfaces + scripts
        for surface_token in (
            ".agents/rules/",
            ".agents/skills/",
            ".agents/agents/",
            ".agents/hooks.json",
            ".agents/mcp_config.json",
            "plugins/",
            "scripts/",
        ):
            self.assertIn(
                surface_token,
                body,
                f"Skill must document Antigravity surface path '{surface_token}'",
            )

        # Hook events
        for ev in ("PreToolUse", "PostToolUse", "PreInvocation", "PostInvocation", "Stop"):
            self.assertIn(ev, body, f"Skill must document hook event '{ev}'")

        self.assertTrue(
            "diff" in body.lower() or "patch" in body.lower(),
            "Skill must instruct proposing code/instruction diffs",
        )
        self.assertTrue(
            "[P]" in body and "[G]" in body,
            "Skill must instruct handling placement with [P] (Project) and [G] (Global)",
        )

        # 8-component inventory coverage (c1..c8)
        for i in range(1, 9):
            component_key = f"c{i}"
            self.assertTrue(
                component_key in body,
                f"Skill must reference component '{component_key}' in the 8-component inventory",
            )

        # Specific remediation concepts
        self.assertIn("missed_lever", body, "Skill must cover 'missed_lever'")
        self.assertIn("skill_clarification", body, "Skill must cover 'skill_clarification'")
        self.assertTrue(
            "skill_deficiency" in body or "skill_clarification" in body,
            "Skill must cover skill deficiency/clarification remediation",
        )
        self.assertTrue(
            "is_cross_session_trend" in body or "cross-session" in body.lower(),
            "Skill must cover cross-session defect trends",
        )

    def test_tune_triggers_rule_structure(self):
        """Test that tune-triggers.md has valid frontmatter and trigger definitions."""
        self.assertTrue(self.rule_file.is_file(), f"tune-triggers.md missing at {self.rule_file}")

        raw_content = self.rule_file.read_text(encoding="utf-8")
        self.assertLess(len(raw_content.encode("utf-8")), 24000, "tune-triggers.md exceeds 24KB limit")

        frontmatter, body = parse_frontmatter(raw_content)
        self.assertEqual(
            frontmatter.get("trigger"),
            "model_decision",
            "tune-triggers.md must specify 'trigger: model_decision'",
        )

        # Assert body outlines trigger criteria and suggests harness-tune
        lower_body = body.lower()
        self.assertTrue(
            "test" in lower_body or "error" in lower_body or "failure" in lower_body or "defect" in lower_body,
            "Rule must describe triggers based on errors, test failures, or defects",
        )
        self.assertIn("harness-tune", body, "Rule must recommend invoking 'harness-tune'")
        self.assertIn("harness2-tune prepare", body, "Rule must reference 'harness2-tune prepare'")
        self.assertIn("--history", body, "Rule must recommend running with '--history'")

        # Assert coverage of multi-session trends and missed levers
        self.assertTrue(
            "cross-session" in lower_body or "is_cross_session_trend" in body,
            "Rule must describe cross-session defect triggers",
        )
        self.assertTrue(
            "missed lever" in lower_body or "missed_lever" in body or "neglected" in lower_body,
            "Rule must describe missed lever triggers",
        )
        self.assertTrue(
            "regression" in lower_body or "test" in lower_body,
            "Rule must describe test regression triggers",
        )
        self.assertTrue(
            "correction" in lower_body,
            "Rule must describe user correction triggers",
        )

    def test_plugin_directory_validates_on_antigravity_surface(self):
        """Test that the plugin bundle passes HT.validate(ANTIGRAVITY_SURFACE, ...)."""
        plugin_files = [
            p for p in sorted(self.plugin_dir.rglob("*")) if p.is_file() and "__pycache__" not in p.parts
        ]
        self.assertGreaterEqual(len(plugin_files), 4)

        tree: dict[str, str] = {}
        for p in plugin_files:
            rel = p.relative_to(self.repo_root).as_posix()
            self.assertTrue(
                HT.is_allowed(ANTIGRAVITY_SURFACE, rel),
                f"Plugin file '{rel}' is not allowed on ANTIGRAVITY_SURFACE",
            )
            tree[rel] = p.read_text(encoding="utf-8", errors="replace")

        census = HT.validate(ANTIGRAVITY_SURFACE, tree)
        self.assertEqual(census["sub_agents"], 4)
        self.assertEqual(census["plugins"], len(plugin_files))


if __name__ == "__main__":
    unittest.main()
