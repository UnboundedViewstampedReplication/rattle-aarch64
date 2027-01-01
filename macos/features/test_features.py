#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the feature programs, their expected answers and the recorded run without a Rattle compiler."""
import ast
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

import features

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results.json"
RUSTC = shutil.which("rustc")
# What each route of `dispatch.rs` calls, in order. Three types replace the last one, so it has two numbers.
METHODS = [1, 3, 4, 5, 6, 7, 8, 9, 10]
TYPES = [1, 2, 3, 4, 6, 7]


class Programs(unittest.TestCase):
    def test_every_file_is_used(self):
        self.assertEqual({p.stem for p in (HERE / "programs").iterdir()}, set(features.PROGRAMS))
        names = {p.name for p in (HERE / "refused").iterdir() if p.suffix != ".stderr"}
        self.assertEqual(names, {*features.REFUSED, "system_call.rs"})

    def test_reasons(self):
        reasons = {name: (HERE / "refused" / name).with_suffix(".stderr").read_text() for name in features.REFUSED}
        self.assertEqual(len(set(reasons.values())), len(reasons))
        for name, reason in reasons.items():
            self.assertIn(name, reason)
            self.assertNotRegex(reason, "/Users/|/private/|/home/")

    @unittest.skipUnless(RUSTC, "needs rustc")
    def test_references(self):
        """The answers don't depend on how rustc optimizes, or they'd be no reference for Rattle."""
        for name in features.PROGRAMS:
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                work = Path(tmp)
                answers = features.expected(name, work)
                self.assertEqual(len(set(answers.values())), len(features.INPUTS))
                fast = work / "fast"
                subprocess.run([RUSTC, "--edition=2024", "-Awarnings", "-Coverflow-checks=yes", "-Cpanic=abort",
                                "-Copt-level=3", "--crate-name=app", "-", "-o", fast], check=True, text=True,
                               input=features.rust_text(name))
                if name != "target":
                    self.assertEqual(features.observe(fast), answers)

    @unittest.skipUnless(RUSTC, "needs rustc")
    def test_dispatch_answers(self):
        """The formula in `dispatch.rs`, by another route than a call: each number names its type and method."""
        with tempfile.TemporaryDirectory() as tmp:
            answers = features.expected("dispatch", Path(tmp))
        for n, text in answers.items():
            routes = {}
            for line in text.splitlines():
                route, _, rest = line.partition(" ")
                if route in ("bound", "erased", "object", "upcast", "steps"):
                    kind, _, seen = rest.partition(" ")
                    routes.setdefault(int(kind), {})[route] = ast.literal_eval(seen)
            self.assertEqual(list(routes), list(range(len(TYPES))))
            for kind, by_route in routes.items():
                self.assertEqual(len(by_route), 5)
                seen, *others = by_route.values()
                self.assertTrue(all(other == seen for other in others), (n, kind))
                self.assertEqual({answer // 10_000 for answer in seen}, {TYPES[kind]})
                self.assertEqual([answer // 100 % 100 for answer in seen[:-1]], METHODS)
                self.assertIn(seen[-1] // 100 % 100, (2, 12))

    @unittest.skipUnless(RUSTC, "needs rustc")
    def test_what_rustc_refuses(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, is_rust in features.REFUSED.items():
                if is_rust is not None:
                    with self.subTest(name):
                        text = (HERE / "refused" / name).read_text()
                        self.assertEqual(features.smoke.rustc(text, Path(tmp) / "peer"), is_rust)

    def test_calls(self):
        """`blr x8`, `blr x30` and then `br x8`, `ret`, `bl` and a word that has `blr`'s bits elsewhere."""
        words = (0xD63F0100, 0xD63F03C0, 0xD61F0100, 0xD65F03C0, 0x94000001, 0xD63F0801)
        self.assertEqual(features.calls(struct.pack("<6I", *words)), 2)

    def test_generators(self):
        """A function that O3 says it leaves out, one with the same frame that it doesn't name, and an upcast."""
        framed = features.FRAME + bytes(8)
        own = [("app::take", framed), ("app::shared", framed), ("app::up::call-1", framed), ("app::plain", bytes(16)),
               ("app::take.thunk", framed)]
        note = "note: `{}` is left to the baseline generator (loading: a reason)\n"
        notes = "".join(map(note.format, ("app::take", "app::up::call-1", "core::other")))
        self.assertEqual(features.generators("dispatch", own, "o3", notes),
                         {"functions": 4, "from_baseline": 2, "upcasts_from_baseline": 1})
        self.assertEqual(features.generators("dispatch", own, "dev", "")["from_baseline"], 3)
        for name, bad, reason in (("dispatch", "", "leaves"), ("casts", notes, "leaves"),
                                  ("dispatch", notes + note.format("app::plain"), "another frame")):
            with self.assertRaisesRegex(ValueError, reason):
                features.generators(name, own, "o3", bad)
        with self.assertRaisesRegex(ValueError, "another generator"):
            features.generators("dispatch", own, "baseline", "")


@unittest.skipUnless(RESULTS.is_file(), "no recorded run")
class Recorded(unittest.TestCase):
    def test_record(self):
        report = json.loads(RESULTS.read_text())
        self.assertEqual(sorted(report["programs"]), sorted(features.PROGRAMS))
        self.assertEqual(report["inputs"], list(features.INPUTS))
        for name, row in report["programs"].items():
            self.assertEqual(row["source_sha256"],
                             features.mir_replay.digest(HERE / "programs" / f"{name}.rs"))
            self.assertEqual(sorted(row["levels"]), sorted(features.LEVELS))
            for level, program in row["levels"].items():
                self.assertIn("adhoc", program["signature"])
                self.assertEqual(program["registers"]["x18"], 0)
        self.assertEqual({name: row["says"] for name, row in report["refused"].items()},
                         {name: (HERE / "refused" / name).with_suffix(".stderr").read_text().splitlines()[0]
                          for name in features.REFUSED})


if __name__ == "__main__":
    unittest.main()
