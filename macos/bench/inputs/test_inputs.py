#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The tables on made-up times with known changes, and what is refused. Needs neither a Mac nor a kit.

With rustc on PATH it also runs inputs.rs, and checks the sums against Python's own."""

import copy
import itertools
import math
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import inputs

NAMES = ["rust", "O3"]
CELLS = [["heap", "random", 10, 1], ["heap", "random", 1000, 1],
         ["heap", "few", 10, 1], ["heap", "few", 1000, 1]]


def record(ratio, rounds=12):
    """Rust takes 100 us a run, and O3 `ratio(round, kind, size, seed)` times as long."""
    return {"host": "none", "made": {"host": "none", "rustc": "none", "rattle-host": "0" * 64,
                                     "left to the baseline": {"O3": []}, "programs": {}},
            "names": NAMES, "seeds": [1, 2, 3], "cells": CELLS, "results": ["7"] * 12,
            "left out": 0, "rounds": [
                {"load": [1, 2], "runs": [
                    [[50_000, 100_000, 100_000],
                     [50_000, value := round(100_000 * ratio(at, kind, size, seed)), value]]
                    for _, kind, size, _ in CELLS for seed in (1, 2, 3)]} for at in range(rounds)]}


def lines(*records):
    out = []
    inputs.report([inputs.Record(it, "ab"[at]) for at, it in enumerate(records)],
                  lambda line="": out.append(line))
    return out


class Changes(unittest.TestCase):
    def factors(self, ratio):
        found = inputs.changes(inputs.Record(record(ratio)), "O3")
        return {what: round(max(it.values()), 3) for what, it in found.items()}

    def test_each_thing_shows_alone(self):
        same = dict.fromkeys(("nothing", "seed", "size", "kind"), 1)
        self.assertEqual(self.factors(lambda at, kind, size, seed: 2), same)
        self.assertEqual(self.factors(lambda at, kind, size, seed: 1 + (seed == 3)), same | {"seed": 2})
        self.assertEqual(self.factors(lambda at, kind, size, seed: 1 + (size == 10)), same | {"size": 2})
        self.assertEqual(self.factors(lambda at, kind, size, seed: 1 + (kind == "few")),
                         same | {"kind": 2})

    def test_noise_shows_in_the_control(self):
        found = self.factors(lambda at, kind, size, seed: 1 + (at % 3) / 10)
        self.assertEqual(found, {"nothing": 1.2, "seed": 1, "size": 1, "kind": 1})

    def test_two_machines_agree_only_on_what_the_input_causes(self):
        def agreement(what, *ratios):
            return inputs.agreement(*(inputs.Record(record(it)) for it in ratios), "O3", what)

        def slow(some):
            return lambda at, kind, size, seed: 1 + (seed == some)

        self.assertAlmostEqual(agreement("seed", slow(3), slow(3)), 1)
        self.assertAlmostEqual(agreement("seed", slow(3), slow(1)), -0.5)
        self.assertTrue(math.isnan(agreement("size", slow(3), slow(3))), "nothing changes with it")

    def test_a_small_input_is_made_once_and_used_often(self):
        data = record(lambda *_: 2)
        self.assertEqual(inputs.Record(data).together("O3", ("heap", "few", 10, 1))[0], 250_000,
                         "each sort has a copy of its own")
        data["cells"] = [["sum", kind, size, 100] for _, kind, size, _ in CELLS]
        self.assertEqual(inputs.Record(data).together("O3", ("sum", "few", 10, 1))[0], 52_000)

    def test_a_ratio_is_taken_within_a_round(self):
        data = record(lambda at, kind, size, seed: 2)
        for at, it in enumerate(data["rounds"]):
            it["runs"] = [[[a, b * (at + 1), c] for a, b, c in row] for row in it["runs"]]
        it = inputs.Record(data)
        self.assertEqual({it.over("O3", case) for case in it.inputs}, {2})


class Outliers(unittest.TestCase):
    def test_far(self):
        self.assertEqual(inputs.far([100, 101, 99, 100, 160, 100, 98]), [4])
        self.assertEqual(inputs.far([100, 100, 100, 104, 100]), [], "within 5%")
        self.assertEqual(inputs.far([100, 140, 80, 120, 150, 70]), [], "all are spread")
        self.assertEqual(inputs.far([100, 100, 100, 50, 100]), [3])

    def test_three(self):
        self.assertEqual(inputs.three(range(1, 11)), "5.50  9.00  10.00")

    def test_a_far_run_is_reported_with_its_round(self):
        found = lines(record(lambda at, kind, size, seed:
                             5 if (at, kind, size, seed) == (6, "few", 10, 2) else 1))
        self.assertIn("  5.00 of the median: a, round 7, O3, heap few 10 2", found)
        self.assertIn("   by round: 0 0 0 0 0 0 1 0 0 0 0 0", found)


class Refused(unittest.TestCase):
    def test_records_of_other_programs(self):
        first = record(lambda *_: 1)
        lines(first, first)
        for change in (lambda it: it["made"].update(rustc="other"),
                       lambda it: it["results"].__setitem__(0, "8"),
                       lambda it: it.update(seeds=[1, 2, 4])):
            other = copy.deepcopy(first)
            change(other)
            with self.assertRaisesRegex(inputs.common.Failed, "not of the same programs"):
                lines(first, other)
        with self.assertRaisesRegex(inputs.common.Failed, "three rounds"):
            lines(record(lambda *_: 1, rounds=2))

    def check(self, answer):
        with patch.object(inputs, "once", lambda name, *case: (answer(name, *case), [])):
            return inputs.check({name: name for name in NAMES})

    def test_results(self):
        def right(name, work, kind, size, seed, times, repeats):
            return f"{'sort' if work in ('heap', 'library') else work} {kind} {size} {seed}"

        self.assertEqual(len(self.check(right)), 3 * len(inputs.cells()))
        for message, wrong in (
                ("results differ", lambda name, *case: right(name, *case) + name * (case[0] == "sum")),
                ("two sorts", lambda name, *case: right(name, *case) + "!" * (case[0] == "heap")),
                ("two seeds", lambda name, *case: "7" if case[0] == "matrix" else right(name, *case))):
            with self.subTest(message), self.assertRaisesRegex(inputs.common.Failed, message):
                self.check(wrong)


def numbers(seed):
    """The generator of inputs.rs."""
    while True:
        seed = (seed + 0x9E3779B97F4A7C15) % 2**64
        z = seed
        z = (z ^ z >> 30) * 0xBF58476D1CE4E5B9 % 2**64
        z = (z ^ z >> 27) * 0x94D049BB133111EB % 2**64
        yield z ^ z >> 31


def mix(values, total=0):
    for value in values:
        total = (total ^ value) * 0x100000001B3 % 2**64
    return total


@unittest.skipUnless(shutil.which("rustc"), "needs rustc")
class Program(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.program = Path(folder.name) / "rust"
        subprocess.run(["rustc", "--edition", "2024", "-O", inputs.HERE / "inputs.rs",
                        "-o", cls.program], check=True)

    def result(self, *case):
        line, samples = inputs.once(self.program, *case, 2)
        self.assertEqual(len(samples), 2)
        return int(line)

    def test_against_python(self):
        made = list(itertools.islice(numbers(11), 5000))
        self.assertEqual(self.result("heap", "random", 5000, 11, 1), mix(sorted(made)))
        few = sorted(it % 16 * 0x0123456789ABCDEF % 2**64 for it in made)
        self.assertEqual(self.result("library", "few", 5000, 11, 3), mix(few * 3))
        rising = list(itertools.accumulate(1 + it % 1000 for it in made))
        for kind in ("rising", "falling", "nearly"):
            self.assertEqual(self.result("library", kind, 5000, 11, 1), mix(rising))
        counts = [0] * 256
        for at, it in enumerate(made):
            counts[it % (256 if at % 2 else 8)] += 2
        self.assertEqual(self.result("small", "skewed", 5000, 11, 2), mix(counts))
        total = squares = 0.0
        for it in made:
            value = struct.unpack("d", struct.pack("Q", it & 0x800FFFFFFFFFFFFF
                                                   | 1003 + (it >> 53) % 41 << 52))[0]
            total += value
            squares += value * value
        total, squares = struct.unpack("QQ", struct.pack("dd", total, squares))
        self.assertEqual(self.result("sum", "wide", 5000, 11, 1), mix([squares], total))

    def test_unknown_input(self):
        for case in (("heap", "sorted"), ("small", "whole"), ("matrix", "even"), ("tree", "unit")):
            with self.subTest(case), self.assertRaisesRegex(inputs.common.Failed, "ended with"):
                inputs.once(self.program, *case, 10, 1, 1, 1)


if __name__ == "__main__":
    unittest.main()
