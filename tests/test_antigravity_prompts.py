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

"""Tests for Antigravity authoring, composition, and reflection prompts."""

from __future__ import annotations

import unittest

from harness2.core import prompts
from harness2.core.spec import BenchPrompts
from harness2.substrate.antigravity import ANTIGRAVITY_SURFACE


class TestAntigravityPrompts(unittest.TestCase):
    def setUp(self) -> None:
        self.bp_adapt = BenchPrompts(
            work="Solve complex software engineering tasks in this workspace.",
            domain_word="software engineering",
            inv_levers="Prefer deterministic scripts for verification.",
            dom_levers="Encode module boundary contracts as skills.",
            yardstick="Every deliverable compiles and passes unit tests.",
            deliverable_word="patch",
            domain_guidance="Check edge cases before finalizing.",
            selection_checks="Verify all tests pass without regressions.",
            selection_lead="Check compilation first.",
            selection_conformance="full",
            prompt_pack="adapt",
        )
        self.bp_tts = BenchPrompts(
            work="Solve complex software engineering tasks in this workspace.",
            domain_word="software engineering",
            inv_levers="Prefer deterministic scripts for verification.",
            dom_levers="Encode module boundary contracts as skills.",
            yardstick="Every deliverable compiles and passes unit tests.",
            deliverable_word="patch",
            domain_guidance="Check edge cases before finalizing.",
            selection_checks="Verify all tests pass without regressions.",
            selection_lead="Check compilation first.",
            selection_conformance="full",
            prompt_pack="tts",
        )

    def test_surface_constants_and_slices_exist(self) -> None:
        self.assertTrue(hasattr(prompts, "_SURFACE_ANTIGRAVITY"))
        self.assertTrue(hasattr(prompts, "_TTS_SURFACE_HEAD_ANTIGRAVITY"))
        surface_md = prompts._SURFACE_ANTIGRAVITY
        self.assertIn("# WHAT YOU CAN CHANGE", surface_md)
        self.assertIn("A skill only exists", surface_md)
        self.assertIn("THE DELIVERABLE'S SHAPE", surface_md)
        self.assertIn("# HOW TO MAKE A CHANGE", surface_md)
        # Verify all 8 levers are documented
        self.assertIn("AGENTS.md", surface_md)
        self.assertIn("GEMINI.md", surface_md)
        self.assertIn(".agents/AGENTS.md", surface_md)
        self.assertIn(".agents/rules/", surface_md)
        self.assertIn("24,000", surface_md)
        self.assertIn("LongTermMEMORY.md", surface_md)
        self.assertIn(".agents/LongTermMEMORY.md", surface_md)
        self.assertIn(".agents/mcp_config.json", surface_md)
        self.assertIn("mcp_config.json", surface_md)
        self.assertIn(".agents/agents/", surface_md)
        self.assertIn("invoke_subagent", surface_md)
        self.assertIn(".agents/skills/", surface_md)
        self.assertIn(".agents/skills.json", surface_md)
        self.assertIn("scripts/", surface_md)
        self.assertIn(".agents/hooks.json", surface_md)
        self.assertIn("hooks.json", surface_md)
        self.assertIn("plugins/", surface_md)

    def test_propose_inv_and_dom_adapt_pack(self) -> None:
        for surface in (ANTIGRAVITY_SURFACE, "antigravity"):
            inv_prompt = prompts.propose(self.bp_adapt, "INV", surface, k=2, index=1, round_t=None)
            self.assertIn("# YOUR DIMENSION: INV", inv_prompt)
            self.assertIn(
                "hook in `.agents/hooks.json` (e.g. `PreToolUse`, `PostToolUse`, or `Stop`)",
                inv_prompt,
            )
            self.assertIn("# WHAT YOU CAN CHANGE", inv_prompt)
            self.assertIn(".agents/rules/", inv_prompt)
            self.assertIn("candidate 1 of 2", inv_prompt)

            dom_prompt = prompts.propose(self.bp_adapt, "DOM", surface, k=2, index=2, round_t=None)
            self.assertIn("# YOUR DIMENSION: DOM", dom_prompt)
            self.assertIn(
                "A skill exists only once its name appears in `AGENTS.md` or `.agents/rules/` "
                "as a trigger: write that trigger line in the same edit.",
                dom_prompt,
            )
            self.assertIn("# WHAT YOU CAN CHANGE", dom_prompt)
            self.assertIn("candidate 2 of 2", dom_prompt)

    def test_propose_sequential_round_t(self) -> None:
        for surface in (ANTIGRAVITY_SURFACE, "antigravity"):
            seq_inv = prompts.propose(self.bp_adapt, "INV", surface, k=1, index=1, round_t=2)
            self.assertIn("This is round 2.", seq_inv)
            self.assertIn("# WHAT YOU CAN CHANGE", seq_inv)

            # Even when prompt_pack="tts", round_t != None uses sequential format with surface_md
            seq_tts = prompts.propose(self.bp_tts, "DOM", surface, k=1, index=1, round_t=2)
            self.assertIn("This is round 2.", seq_tts)
            self.assertIn("# WHAT YOU CAN CHANGE", seq_tts)

    def test_propose_inv_and_dom_tts_pack(self) -> None:
        for surface in (ANTIGRAVITY_SURFACE, "antigravity"):
            inv_tts = prompts.propose(self.bp_tts, "INV", surface, k=2, index=1, round_t=None)
            self.assertIn("# YOUR DIMENSION: INVARIANT", inv_tts)
            self.assertIn("# EDITABLE HARNESS SURFACE", inv_tts)
            self.assertIn("A skill only exists", inv_tts)
            self.assertIn("# HOW TO MAKE A CHANGE", inv_tts)
            self.assertNotIn("THE DELIVERABLE'S SHAPE", inv_tts)

            dom_tts = prompts.propose(self.bp_tts, "DOM", surface, k=2, index=2, round_t=None)
            self.assertIn("# YOUR DIMENSION: DOMAIN", dom_tts)
            self.assertIn("# EDITABLE HARNESS SURFACE", dom_tts)
            self.assertIn("A skill only exists", dom_tts)
            self.assertIn("# HOW TO MAKE A CHANGE", dom_tts)

    def test_aggregate_adapt_and_tts(self) -> None:
        for surface in (ANTIGRAVITY_SURFACE, "antigravity"):
            agg_adapt = prompts.aggregate(self.bp_adapt, surface, k=2, index=1)
            self.assertIn("You are composing THE final harness", agg_adapt)
            self.assertIn("# WHAT YOU CAN CHANGE", agg_adapt)
            self.assertIn(".agents/hooks.json", agg_adapt)

            agg_tts = prompts.aggregate(self.bp_tts, surface, k=2, index=1)
            self.assertIn("You are the integration judge and synthesizer.", agg_tts)
            self.assertIn("# EDITABLE HARNESS SURFACE", agg_tts)
            self.assertIn("A skill only exists", agg_tts)
            self.assertIn("# HOW TO MAKE A CHANGE", agg_tts)

    def test_compose_round(self) -> None:
        for surface in (ANTIGRAVITY_SURFACE, "antigravity"):
            comp_r1 = prompts.compose_round(self.bp_adapt, surface, t=1, k=2)
            self.assertIn("You are composing checkpoint 1 of 2", comp_r1)
            self.assertIn("This is the FIRST round", comp_r1)
            self.assertIn("# WHAT YOU CAN CHANGE", comp_r1)

            comp_r2 = prompts.compose_round(self.bp_adapt, surface, t=2, k=2)
            self.assertIn("You are composing checkpoint 2 of 2", comp_r2)
            self.assertIn("Compose THE FINAL harness", comp_r2)
            self.assertIn("# WHAT YOU CAN CHANGE", comp_r2)

    def test_select_and_experience(self) -> None:
        sel_mixed = prompts.select(self.bp_adapt, n=4, pool_kind="mixed")
        self.assertIn("choosing which of 4 candidate answers", sel_mixed)
        self.assertIn("UNMODIFIED HARNESS", sel_mixed)

        sel_finals_tts = prompts.select(self.bp_tts, n=3, pool_kind="finals")
        self.assertIn("choosing which of 3 candidate ANSWERS", sel_finals_tts)
        self.assertIn("1. COVERAGE.", sel_finals_tts)

        exp = prompts.experience(self.bp_adapt)
        self.assertIn("# WHAT EACH EDIT DID", exp)
        self.assertIn("# THE ONE LESSON THAT TRANSFERS", exp)
        self.assertIn("<experience>", exp)


if __name__ == "__main__":
    unittest.main()
