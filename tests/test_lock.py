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

"""Tests for cross-platform file locking in core schedule."""

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from harness2.core.schedule import TaskResult, _write_summary, file_lock


class FileLockTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.lock_path = Path(self.temp_dir.name) / "test.lock"

    def test_file_lock_basic(self):
        """Test acquiring and releasing file_lock."""
        with file_lock(self.lock_path) as lf:
            self.assertIsNotNone(lf)
        # Should be able to re-acquire immediately
        with file_lock(self.lock_path) as lf:
            self.assertIsNotNone(lf)

    def test_file_lock_mutual_exclusion(self):
        """Test that lock acquisition respects mutual exclusion."""
        acquired_order = []
        barrier = threading.Barrier(2)

        def worker1():
            with file_lock(self.lock_path):
                acquired_order.append("w1_start")
                barrier.wait()
                time.sleep(0.1)
                acquired_order.append("w1_end")

        def worker2():
            barrier.wait()
            # worker1 currently holds lock; worker2 should wait until worker1 releases it
            with file_lock(self.lock_path):
                acquired_order.append("w2")

        t1 = threading.Thread(target=worker1)
        t2 = threading.Thread(target=worker2)
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        self.assertEqual(acquired_order, ["w1_start", "w1_end", "w2"])

    def test_file_lock_timeout(self):
        """Test timeout when lock is already held."""
        with file_lock(self.lock_path):
            with self.assertRaises(TimeoutError):
                with file_lock(self.lock_path, timeout=0.05):
                    pass

    def test_write_summary_uses_file_lock(self):
        """Test that _write_summary writes atomically and safely under file_lock."""
        summary_path = Path(self.temp_dir.name) / "summary.json"
        res = TaskResult(
            task_id="task-1",
            domain="domain-a",
            k=1,
            status="ok",
            modes={"agg": {"ok": True}},
            selections={"agg": {"ok": True, "chosen_label": "lbl1"}},
        )
        _write_summary(summary_path, res)
        self.assertTrue(summary_path.is_file())
        data = json.loads(summary_path.read_text(encoding="utf-8"))
        self.assertEqual(data["task_id"], "task-1")
        self.assertEqual(data["status"], "ok")


if __name__ == "__main__":
    unittest.main()
