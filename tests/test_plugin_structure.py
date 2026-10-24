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
        self.skill_file = self.plugin_dir / "skills" / "harness-tune" / "SKILL.md"
        self.rule_file = self.plugin_dir / "rules" / "tune-triggers.md"

    def test_plugin_json_structure(self):
        """Test that plugin.json exists, is valid JSON, and adheres to manifest specs."""
        self.assertTrue(self.plugin_json.is_file(), f"plugin.json missing at {self.plugin_json}")
        
        with open(self.plugin_json, "r", encoding="utf-8") as f:
            data = json.load(f)

        self.assertEqual(data.get("name"), "harness-optimizer")
        self.assertIn("version", data)
        self.assertTrue(isinstance(data.get("version"), str) and len(data["version"]) > 0)
        self.assertIn("description", data)
        self.assertTrue(len(data["description"]) > 10)
        
        if "suggestedPrompts" in data:
            self.assertIsInstance(data["suggestedPrompts"], list)
            self.assertLessEqual(len(data["suggestedPrompts"]), 3)
            for prompt in data["suggestedPrompts"]:
                self.assertIsInstance(prompt, str)
                self.assertTrue(len(prompt.strip()) > 0)

    def test_harness_tune_skill_structure(self):
        """Test that harness-tune/SKILL.md has valid frontmatter and operational instructions."""
        self.assertTrue(self.skill_file.is_file(), f"SKILL.md missing at {self.skill_file}")
        
        raw_content = self.skill_file.read_text(encoding="utf-8")
        self.assertLess(len(raw_content.encode("utf-8")), 24000, "SKILL.md exceeds 24KB limit")

        frontmatter, body = parse_frontmatter(raw_content)
        self.assertEqual(frontmatter.get("name"), "harness-tune")
        self.assertIn("description", frontmatter)
        self.assertTrue(len(frontmatter["description"]) > 10)

        # Operational steps assertions
        self.assertIn("harness2-inspect --json", body, "Skill must reference 'harness2-inspect --json'")
        self.assertIn("--history", body, "Skill must reference '--history' flag")
        self.assertTrue(
            "diff" in body.lower() or "patch" in body.lower(),
            "Skill must instruct proposing code/instruction diffs"
        )
        self.assertTrue(
            "[P]" in body and "[G]" in body,
            "Skill must instruct handling placement with [P] (Project) and [G] (Global)"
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
            "tune-triggers.md must specify 'trigger: model_decision'"
        )

        # Assert body outlines trigger criteria and suggests harness-tune
        lower_body = body.lower()
        self.assertTrue(
            "test" in lower_body or "error" in lower_body or "failure" in lower_body or "defect" in lower_body,
            "Rule must describe triggers based on errors, test failures, or defects"
        )
        self.assertIn("harness-tune", body, "Rule must recommend invoking 'harness-tune'")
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


if __name__ == "__main__":
    unittest.main()
