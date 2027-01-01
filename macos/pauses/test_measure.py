#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Short runs of measure.py with rustc's programs: is every click there, once, in the right shape?"""
import copy
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import measure  # noqa: E402


@unittest.skipUnless(shutil.which("rustc"), "rustc unavailable")
class Pauses(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = Path(tempfile.mkdtemp(prefix="rattle-pauses-"))
        cls.addClassCleanup(shutil.rmtree, cls.work, True)
        cls.programs = measure.build(cls.work, None)

    def test_every_way_in_both_stores(self):
        for kind in ("page", "keyed"):
            for way in (*measure.WAYS, "swap and move"):
                with self.subTest(store=kind, way=way):  # run() verifies what was stored.
                    row = measure.run(kind, way, self.programs, 10, 0, 2, 0.5)
                    if way != "restart" and not row["clicks"]:  # A busy machine answers none in half a second.
                        row = measure.run(kind, way, self.programs, 10, 0, 2, 5)
                    self.assertGreater(row["clicks"] + (way == "restart"), 0)
                    if kind == "page" or way == "swap and move":
                        self.assertEqual(row["moved"], 10)
                    if way == "restart":  # Nobody answered in between, and a click waited for that.
                        self.assertGreater(row["longest"], 0.05)

    def test_a_state_of_4_mib(self):
        with self.assertRaisesRegex(ValueError, "state exceeds 1 MiB"):
            measure.run("page", "swap", self.programs, 20000, 170, 1, 0.5)
        self.assertGreater(measure.run("keyed", "swap", self.programs, 20000, 170, 1, 0.5)["clicks"], 0)

    def test_a_lost_click_and_a_wrong_shape_are_noticed(self):
        orders = {str(key): (1, measure.order(key, False, 0)) for key in range(3)}
        orders["2"][1][-2] += 1
        measure.verify(orders, 3, 0, 1)
        with self.assertRaisesRegex(ValueError, "2 clicks were answered and 1 are stored"):
            measure.verify(orders, 3, 0, 2)
        wrong = copy.deepcopy(orders)
        wrong["1"] = (2, wrong["1"][1])
        with self.assertRaisesRegex(ValueError, "order 1 of version 2"):
            measure.verify(wrong, 3, 0, 1)
        del orders["0"]
        with self.assertRaises(ValueError):
            measure.verify(orders, 3, 0, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
