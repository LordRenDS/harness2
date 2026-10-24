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

"""AntigravitySubstrate: Google Antigravity as a solver substrate.

Carries the c1..c8 surface (ANTIGRAVITY_SURFACE), custom rule and hook validation,
and bridges Antigravity agent sessions with Harness2.
"""

from __future__ import annotations

from ..core import tree as HT
from ..core.tree import (
    SurfaceSpec,
    check_antigravity_hooks,
    check_hooks,
    check_rules,
)

ANTIGRAVITY_SURFACE = SurfaceSpec(
    name="antigravity",
    always_on=("AGENTS.md",),
    always_on_max=24_000,
    always_on_cap_reason="AGENTS.md and rules must remain concise to avoid context bloat",
    skill_dir=".agents/skills",
    skill_name_rule="overrides_dir",
    trigger_hint="Add trigger to AGENTS.md or .agents/rules/",
    autotrigger_file="AGENTS.md",
    trigger_line="- When {desc}, read .agents/skills/{name}/SKILL.md and follow it.\n",
    subagent_requires_mode=False,
    plugin_dir="plugins",
    hooks_file="hooks.json",
    hook_events=frozenset(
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
    compile_skill_scripts=True,
    reject_empty_always_on=False,
    rules_dir=".agents/rules",
    stubs=(
        (
            "scripts/README.md",
            "<!-- c7: deterministic helpers, run as `python3 scripts/<name>.py`. "
            "Add one by emitting scripts/<name>.py. -->\n",
        ),
        (
            ".agents/skills/README.md",
            "<!-- c6: reusable workflows. Add one as .agents/skills/<name>/SKILL.md with YAML "
            "frontmatter: `description:` is REQUIRED; `name:` is optional. -->\n",
        ),
        (
            ".agents/rules/README.md",
            "<!-- c2: modular rules. Add one as .agents/rules/<name>.md. "
            "Must be concise (<= 24,000 bytes). -->\n",
        ),
    ),
)

__all__ = [
    "ANTIGRAVITY_SURFACE",
    "SurfaceSpec",
    "check_hooks",
    "check_antigravity_hooks",
    "check_rules",
]
