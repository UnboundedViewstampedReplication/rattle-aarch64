# SPDX-License-Identifier: Apache-2.0
"""The parts of stage1.py and program.py that need no build."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import program
import stage1


class Stage1Test(unittest.TestCase):
    def test_a_missing_vendor_folder_is_named(self):
        with tempfile.TemporaryDirectory() as work:
            lacks = stage1.missing(Path(work), Path(work) / "none")
        self.assertTrue(any("vendored crates" in it for it in lacks), lacks)

    def test_each_segment_starts_on_the_page(self):
        items = ["constant 1 10 1 0 a", "code 2 5000 4 0 b", "data 3 10 1 0 c"]
        for page in (4096, 16384):
            hints = stage1.lay_out(items, 300, 300000, page, lambda number, text: None)
            size = dict((name, int(value)) for name, value in
                        stage1.re.findall(r"(rodata|text|variables) = (\d+)[;}]", hints))
            text = 8192 + (size["rodata"] // 4096 + 1) * 4096
            data = text + (size["text"] // 4096 + 1) * 4096
            self.assertEqual((text % page, data % page), (0, 0), (page, hints))

    def test_an_output_that_differs_is_refused(self):
        with self.assertRaises(stage1.Failure):
            program.check("/bin/echo", b"sum of squares to 100: 338350\n")


if __name__ == "__main__":
    unittest.main()
