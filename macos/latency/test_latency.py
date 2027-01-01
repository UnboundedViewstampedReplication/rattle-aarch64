#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Controls for the edit latency measurement. They need rustc and SQLite, and no Rattle compiler."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import latency


class Latency(unittest.TestCase):
    def test_edits(self):
        for workload in latency.WORKLOADS:
            for place in latency.PLACES:
                before = latency.files(workload)[place].splitlines()
                after = [text.splitlines() for text in latency.states(workload, place).values()]
                self.assertEqual(len(after), 5)
                for text in after:
                    self.assertEqual(sum(a != b for a, b in zip(before, text, strict=True)), 1)
                    before = text

    def test_answers(self):
        with tempfile.TemporaryDirectory() as work:
            for workload in latency.WORKLOADS:
                # This refuses an edit that changes no output.
                self.assertEqual(len(latency.reference(workload, Path(work))), 11)

    def test_readme(self):
        """The README has the numbers of the saved reports."""
        text = (latency.HERE / "README.md").read_text()
        reports = sorted((latency.HERE / "results").glob("*.json"))
        self.assertTrue(reports)
        for path in reports:
            report = json.loads(path.read_text())
            self.assertEqual(report["failed"], {})
            self.assertIn("\n".join(latency.table(report)), text, path.name)

    def test_refusals(self):
        with tempfile.NamedTemporaryFile() as file:
            path = Path(file.name)
            for answer, before, message in ((b"old", b"old", "from before"), (b"other", b"old", "it prints")):
                with self.assertRaisesRegex(ValueError, message):
                    latency.check(path, answer, b"new", before, (), None)
            if not latency.IS_MAC:
                with self.assertRaisesRegex(ValueError, "not an ARM64 ELF"):
                    latency.check(path, b"new", b"new", b"old", (), None)

    def test_clock(self):
        """The time of a program counts while it runs, and once, after it has ended."""
        busy = "import time\nwhile time.process_time() < 0.5: pass\nprint(time.process_time(), flush=True)\ninput()"
        clock = latency.Clock()
        start = clock.now()
        with subprocess.Popen([sys.executable, "-c", busy], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
            clock.running = process.pid
            used = float(process.stdout.readline())
            seen = clock.now() - start
            clock.running = None
            process.communicate(b"\n")
        for total in (seen, clock.now() - start):
            self.assertAlmostEqual(total, used, delta=0.25)


if __name__ == "__main__":
    unittest.main()
