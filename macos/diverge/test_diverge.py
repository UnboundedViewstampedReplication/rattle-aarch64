#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Two builds of score.rt, one with a changed helper, on the same recorded input.

  RATTLE_PREFIX=/path/to/rattle python3 -B macos/diverge/test_diverge.py
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import diverge  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import unproved  # noqa: E402

PREFIX = os.environ.get("RATTLE_PREFIX")
INPUT = ["5", "12", "21", "9"]


@unittest.skipUnless(PREFIX, "set RATTLE_PREFIX to a Rattle installation")
class Diverge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = Path(tempfile.mkdtemp(prefix="rattle-diverge-"))
        cls.addClassCleanup(shutil.rmtree, cls.work, True)
        source = (HERE / "score.rt").read_text()
        changed = source.replace("3 * level)", "4 * level)")
        assert changed != source
        for name, text in (("first", source), ("second", changed)):
            (cls.work / f"{name}.rt").write_text(text)
            subprocess.run([Path(PREFIX) / "bin/rattle-mac", cls.work / f"{name}.rt",
                            "-o", cls.work / name,
                            *unproved.words(PREFIX)], check=True, timeout=600)
        for record, program, numbers in (("a", "first", INPUT), ("again", "first", INPUT),
                                         ("b", "second", INPUT), ("other", "first", ["5"]),
                                         ("failed", "first", ["x"])):
            diverge.record(cls.work / program, cls.work / record, numbers)

    def refusal(self, first, second):
        with self.assertRaises(diverge.Refused) as caught:
            diverge.compare(self.work / first, self.work / second)
        return str(caught.exception)

    def test_names_the_changed_helper(self):
        self.assertEqual(diverge.compare(self.work / "a", self.work / "b"),
                         "call 6, bonus(3, 0): returned 9 in the first run and 12 in the second")

    def test_equal_runs(self):
        self.assertIsNone(diverge.compare(self.work / "a", self.work / "again"))

    def test_refuses_what_cannot_be_compared(self):
        self.assertIn("different inputs", self.refusal("a", "other"))
        self.assertIn("ended with status", self.refusal("a", "failed"))

    def test_refuses_incomplete_and_changed_records(self):
        data = json.loads((self.work / "a").read_text())
        (self.work / "cut").write_text((self.work / "a").read_text()[:-40])
        self.assertIn("not a whole record", self.refusal("cut", "b"))
        for name, calls, why in (("no-end", data["body"]["calls"][:-1], "no end line"),
                                 ("hole", data["body"]["calls"][1:], "don't add up")):
            body = {**data["body"], "calls": calls}
            seal = diverge.digest(json.dumps(body))
            (self.work / name).write_text(json.dumps({"body": body, "seal": seal}))
            self.assertIn(why, self.refusal(name, "b"))
            (self.work / f"{name}-edited").write_text(json.dumps({**data, "body": body}))
            self.assertIn("changed after", self.refusal(f"{name}-edited", "b"))


if __name__ == "__main__":
    unittest.main()
