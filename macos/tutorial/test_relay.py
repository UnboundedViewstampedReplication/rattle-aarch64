# SPDX-License-Identifier: Apache-2.0
"""Replay the installation controls and the relay lesson using a real Mac checker."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent


class Lesson(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("RATTLE_CORE"), "requires installed native antt-core")
    def test_edit_and_repair(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "relay lesson"
            lesson = subprocess.run(["sh", HERE / "relay.sh", directory],
                                    capture_output=True, timeout=240, text=True)
            self.assertEqual(lesson.returncode, 0, lesson.stdout + lesson.stderr)
            steps = lesson.stdout.splitlines()
            self.assertIn("PASS installation, relay, rejected edit and repair", steps)
            self.assertIn("x=false, y=false, returned true, expected false", lesson.stdout)
            self.assertFalse((directory / "broken").exists())
            reports = [json.loads(row) for row in steps if row.startswith("{")]
            self.assertEqual(len(reports), 2)
            self.assertNotEqual(reports[0]["source_sha256"], reports[1]["source_sha256"])
            self.assertNotEqual(reports[0]["core_sha256"], reports[1]["core_sha256"])
            for job in reports:
                self.assertFalse(job["receipt_reused"])
                self.assertEqual(job["kernel"], "new")
                self.assertEqual(job["observations"], [[x, y, x] for x in "01" for y in "01"])
                self.assertFalse(job["rattle_verdict"] or job["macho_proved"])


if __name__ == "__main__":
    unittest.main()
