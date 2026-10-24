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

"""Tests for Antigravity transcript parser and trajectory extractor."""

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harness2.substrate.antigravity import (
    discover_transcripts,
    read_trajectory,
)


class AntigravityTrajectoryParserTests(unittest.TestCase):
    def test_read_trajectory_basic(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            transcript_file = Path(tmpdir) / "transcript.jsonl"
            lines = [
                {
                    "step_index": 0,
                    "source": "USER",
                    "type": "USER_INPUT",
                    "content": "Please inspect the codebase and run tests.",
                },
                {
                    "step_index": 1,
                    "source": "MODEL",
                    "type": "PLANNER_RESPONSE",
                    "thinking": "Need to check the source file C:\\project\\main.py first.",
                    "tool_calls": [
                        {
                            "name": "read_file",
                            "args": {"Path": "C:\\project\\main.py"},
                        }
                    ],
                },
                {
                    "step_index": 2,
                    "source": "MODEL",
                    "type": "GENERIC",
                    "status": "DONE",
                    "content": "def main():\n    return 0\n",
                },
                {
                    "step_index": 3,
                    "source": "MODEL",
                    "type": "PLANNER_RESPONSE",
                    "thinking": "Now running the test suite.",
                    "tool_calls": [
                        {
                            "name": "run_command",
                            "args": {"CommandLine": "python tests\\test_main.py"},
                        }
                    ],
                },
                {
                    "step_index": 4,
                    "source": "MODEL",
                    "type": "GENERIC",
                    "status": "ERROR",
                    "content": "AssertionError: expected 1 got 0",
                },
            ]
            transcript_file.write_text(
                "\n".join(json.dumps(item) for item in lines), encoding="utf-8"
            )

            result = read_trajectory(transcript_file)

            expected_lines = [
                "[USER] Please inspect the codebase and run tests.",
                "[THINK] Need to check the source file C:/project/main.py first.",
                '[ACTION] read_file({"Path": "C:/project/main.py"})',
                "[OBSERVATION] def main():\n    return 0",
                "[THINK] Now running the test suite.",
                '[ACTION] run_command({"CommandLine": "python tests/test_main.py"})',
                "[ERROR] AssertionError: expected 1 got 0",
            ]
            self.assertEqual(result, "\n".join(expected_lines))

    def test_read_trajectory_truncated_fields_resolves_from_full(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            logs_dir = Path(tmpdir) / ".system_generated" / "logs"
            logs_dir.mkdir(parents=True)
            compact_file = logs_dir / "transcript.jsonl"
            full_file = logs_dir / "transcript_full.jsonl"

            compact_items = [
                {
                    "step_index": 0,
                    "type": "USER_INPUT",
                    "content": "Review file.",
                },
                {
                    "step_index": 1,
                    "type": "GENERIC",
                    "status": "DONE",
                    "content": "truncated summary",
                    "truncated_fields": ["content"],
                },
            ]
            full_items = [
                {
                    "step_index": 0,
                    "type": "USER_INPUT",
                    "content": "Review file.",
                },
                {
                    "step_index": 1,
                    "type": "GENERIC",
                    "status": "DONE",
                    "content": "full original content that was truncated in compact log",
                },
            ]

            compact_file.write_text(
                "\n".join(json.dumps(item) for item in compact_items), encoding="utf-8"
            )
            full_file.write_text(
                "\n".join(json.dumps(item) for item in full_items), encoding="utf-8"
            )

            result = read_trajectory(compact_file)
            self.assertIn(
                "[OBSERVATION] full original content that was truncated in compact log",
                result,
            )
            self.assertNotIn("truncated summary", result)

    def test_read_trajectory_truncation_limits(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            transcript_file = Path(tmpdir) / "transcript.jsonl"
            long_args = {"data": "A" * 1000}
            long_obs = "B" * 1000
            lines = [
                {
                    "step_index": 0,
                    "type": "PLANNER_RESPONSE",
                    "tool_calls": [{"name": "process_data", "args": long_args}],
                },
                {
                    "step_index": 1,
                    "type": "GENERIC",
                    "status": "DONE",
                    "content": long_obs,
                },
            ]
            transcript_file.write_text(
                "\n".join(json.dumps(item) for item in lines), encoding="utf-8"
            )

            # Test obs_trunc and args_trunc
            traj = read_trajectory(
                transcript_file, obs_trunc=50, max_chars=10_000, args_trunc=60
            )
            self.assertIn("…(+", traj)
            self.assertIn("chars — render truncation)", traj)

            # Test max_chars limit
            traj_capped = read_trajectory(
                transcript_file, obs_trunc=1000, max_chars=100, args_trunc=1000
            )
            self.assertLessEqual(len(traj_capped), 150)
            self.assertIn("render truncation", traj_capped)

    def test_read_trajectory_empty_and_error_handling(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            non_existent = Path(tmpdir) / "non_existent.jsonl"
            res_missing = read_trajectory(non_existent)
            self.assertTrue(res_missing.startswith("(failed to read trajectory:"))

            empty_file = Path(tmpdir) / "empty.jsonl"
            empty_file.write_text("", encoding="utf-8")
            res_empty = read_trajectory(empty_file)
            self.assertEqual(res_empty, "(no parseable events in trajectory)")

            corrupt_file = Path(tmpdir) / "corrupt.jsonl"
            corrupt_file.write_text("not json\n{broken", encoding="utf-8")
            res_corrupt = read_trajectory(corrupt_file)
            self.assertEqual(res_corrupt, "(no parseable events in trajectory)")

    def test_read_trajectory_directory_input(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            session_dir = Path(tmpdir)
            logs_dir = session_dir / ".system_generated" / "logs"
            logs_dir.mkdir(parents=True)
            t_file = logs_dir / "transcript.jsonl"
            t_file.write_text(
                json.dumps(
                    {
                        "step_index": 0,
                        "type": "USER_INPUT",
                        "content": "Directory test.",
                    }
                ),
                encoding="utf-8",
            )

            result = read_trajectory(session_dir)
            self.assertEqual(result, "[USER] Directory test.")

    def test_discover_transcripts_filtering(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            brain_dir = Path(tmpdir) / "brain"
            brain_dir.mkdir()

            # Session 1: matches workspace
            s1 = brain_dir / "session-1"
            (s1 / ".system_generated" / "logs").mkdir(parents=True)
            t1 = s1 / ".system_generated" / "logs" / "transcript.jsonl"
            t1.write_text('{"step_index": 0}\n', encoding="utf-8")
            (s1 / "metadata.json").write_text(
                json.dumps({"workspace_uris": ["file:///d%3A/workspace/harness2"]}),
                encoding="utf-8",
            )

            # Session 2: different workspace
            s2 = brain_dir / "session-2"
            (s2 / ".system_generated" / "logs").mkdir(parents=True)
            t2 = s2 / ".system_generated" / "logs" / "transcript.jsonl"
            t2.write_text('{"step_index": 0}\n', encoding="utf-8")
            (s2 / "metadata.json").write_text(
                json.dumps({"workspace_uris": ["file:///d%3A/workspace/other"]}),
                encoding="utf-8",
            )

            # Session 3: flat transcript layout, matches workspace via .system_generated/metadata.json
            s3 = brain_dir / "session-3"
            (s3 / ".system_generated").mkdir(parents=True)
            t3 = s3 / "transcript.jsonl"
            t3.write_text('{"step_index": 0}\n', encoding="utf-8")
            (s3 / ".system_generated" / "metadata.json").write_text(
                json.dumps({"workspace_uri": "D:\\workspace\\harness2"}),
                encoding="utf-8",
            )

            # Filter for harness2 workspace
            ws = Path("D:/workspace/harness2")
            found = discover_transcripts(brain_dir, workspace_path=ws)
            self.assertEqual(len(found), 2)
            self.assertIn(t1, found)
            self.assertIn(t3, found)
            self.assertNotIn(t2, found)

            # Filter for other workspace
            found_other = discover_transcripts(brain_dir, workspace_path=Path("D:/workspace/other"))
            self.assertEqual(found_other, [t2])

            # No filter returns all
            all_found = discover_transcripts(brain_dir, workspace_path=None)
            self.assertEqual(len(all_found), 3)

    def test_discover_transcripts_with_sqlite_summaries(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            brain_dir = base_dir / "brain"
            brain_dir.mkdir()

            s1 = brain_dir / "session-uuid-1"
            (s1 / ".system_generated" / "logs").mkdir(parents=True)
            t1 = s1 / ".system_generated" / "logs" / "transcript.jsonl"
            t1.write_text('{"step_index": 0}\n', encoding="utf-8")

            # Create conversation_summaries.db in parent dir of brain
            db_path = base_dir / "conversation_summaries.db"
            con = sqlite3.connect(db_path)
            cur = con.cursor()
            cur.execute(
                """
                CREATE TABLE conversation_summaries (
                    conversation_id TEXT PRIMARY KEY,
                    workspace_uris TEXT
                )
                """
            )
            cur.execute(
                "INSERT INTO conversation_summaries VALUES (?, ?)",
                ("session-uuid-1", json.dumps(["file:///d%3A/repo/my_app"])),
            )
            con.commit()
            con.close()

            found = discover_transcripts(brain_dir, workspace_path=Path("D:/repo/my_app"))
            self.assertEqual(found, [t1])

            found_none = discover_transcripts(brain_dir, workspace_path=Path("D:/repo/non_existent"))
            self.assertEqual(found_none, [])

    def test_discover_transcripts_default_brain_dir(self):
        with patch("pathlib.Path.home") as mock_home:
            with tempfile.TemporaryDirectory() as tmpdir:
                fake_home = Path(tmpdir)
                mock_home.return_value = fake_home
                default_brain = fake_home / ".gemini" / "antigravity" / "brain"
                default_brain.mkdir(parents=True)

                s = default_brain / "session-default"
                s.mkdir(parents=True)
                (s / "transcript.jsonl").write_text('{"step_index": 0}\n', encoding="utf-8")

                discovered = discover_transcripts(None)
                self.assertEqual(discovered, [s / "transcript.jsonl"])


if __name__ == "__main__":
    unittest.main()
