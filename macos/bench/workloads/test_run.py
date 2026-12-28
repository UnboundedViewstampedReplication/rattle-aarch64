#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Which rounds count, and which outputs and builds are refused. Needs neither a Mac nor a kit."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import run

PROGRAMS = {"rust": Path("rust"), "O3": Path("O3")}
SIZES = {"sort": 10, "start": 0}


def printed(line):
    return lambda program, folder, workload, size, seed: (line(program), 1.0, 2, 3, 4)


class Rounds(unittest.TestCase):
    def rounds(self, loads, line=lambda program: "7", wanted=2, limit=3):
        """`loads` are read in turn: until one is low enough, then once after the round."""
        with patch.object(run, "once", printed(line)), patch.object(run.time, "sleep"), \
                patch.object(run.os, "getloadavg", side_effect=[(it, 0, 0) for it in loads]):
            return run.rounds(PROGRAMS, None, SIZES, wanted, limit, patience=1)

    def test_only_quiet_rounds_count(self):
        kept, dropped, lines = self.rounds([9, 1, 8, 2, 2.5, 1, 1])
        self.assertEqual([it["load"] for it in kept], [[2, 2.5], [1, 1]])
        self.assertEqual((dropped, lines), (1, {"sort": "7", "start": "7"}))

    def test_a_busy_mac_ends_the_run(self):
        with patch.object(run.time, "monotonic", side_effect=[0, 30, 61]), \
                self.assertRaisesRegex(run.common.Failed, "stayed above 3 for 1 minutes"):
            self.rounds([50] * 9)

    def test_rounds_that_never_stay_quiet_end_the_run(self):
        with self.assertRaisesRegex(run.common.Failed, "all 3 rounds ended at a load above 3"):
            self.rounds([1, 9] * 3, wanted=1)

    def test_three_rounds_outlive_a_mac_that_gets_busy(self):
        with patch.object(run.time, "monotonic", side_effect=[0, 0, 0, 0, 61]):
            self.assertEqual(len(self.rounds([1] * 6 + [50], wanted=9)[0]), 3)

    def test_a_different_line_is_refused(self):
        with self.assertRaisesRegex(run.common.Failed, "sort: O3 prints O3, not rust"):
            self.rounds([1, 1], line=lambda program: program.name)


class Tables(unittest.TestCase):
    def test_ratios_are_taken_within_a_round(self):
        # The second round is ten times as slow for both, as on a Mac that something disturbs.
        times = [{"rust": [1.0], "O3": [2.0]}, {"rust": [10.0], "O3": [30.0]},
                 {"rust": [1.0], "O3": [1.5]}]
        kept = [{"runs": {name: it for name in run.SIZES}} for it in times]
        out = []
        with patch("builtins.print"):
            run.tables(kept, {"sort": 10}, ["rust", "O3"], out, "seconds", 0, 1, ".1f")
        self.assertEqual(out[3].split(), ["sort", "10", "1.0", "2.0"])
        self.assertEqual(out[7].split(), ["sort", "10", "1.00", "(1.00-1.00)", "2.00",
                                          "(1.50-3.00)"])
        self.assertEqual(out[9].split(), ["all", "fifteen", "1.00", "2.00"])


class Stops(unittest.TestCase):
    def test_a_build_that_accepts_the_fault_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            quiet = Path(folder) / "quiet"
            quiet.write_text("#!/bin/sh\necho 0\n")
            quiet.chmod(0o755)
            with self.assertRaisesRegex(run.common.Failed, "O3 accepted index 0 of nothing"):
                run.stops({"O3": quiet}, folder, [])


class Blood(unittest.TestCase):
    def test_every_workload_has_a_blood_version(self):
        rust, blood = ((run.HERE / name).read_text() for name in ("work.rs", "blood/work.blood"))
        for name in [*run.SIZES, "generate-sort", "generate-histogram", "generate-floats"]:
            self.assertIn(f'"{name}" => ', rust)
            self.assertIn(f'name == "{name}" ', blood)


if __name__ == "__main__":
    unittest.main()
