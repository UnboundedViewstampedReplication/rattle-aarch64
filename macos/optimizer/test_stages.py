# SPDX-License-Identifier: Apache-2.0
"""Negative controls for compiler comparison. Real builds run separately."""
import os
from pathlib import Path
import tempfile
import unittest

from capture import plan
from stages import build, compare, verify_outputs

TREE = Path(os.environ.get("RATTLE_OPT_TREE", Path(__file__).resolve().parents[2] / "rattle"))


class Comparison(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.names = [u["name"] for u in plan(TREE)]
        self.full = self.root / "full"
        self.full.mkdir()
        for name in self.names:
            for kind in build.KINDS:
                (self.full / f"{name}.{kind}").write_text(name + kind)
        for extra in ("antt.shims", "rattle.imports"):
            (self.full / extra).write_text(extra)

    def test_compare_every_file(self):
        values = verify_outputs(self.root, self.names)
        self.assertEqual(len(values), 3 * len(self.names) + 2)
        for name in ("rattle.object", "core.interface", "std.codegen-interface",
                     "antt.shims", "rattle.imports"):
            file = self.full / name
            before = file.read_bytes()
            file.write_bytes(before + b"x")
            with self.assertRaisesRegex(ValueError, "1 output"):
                compare(values, verify_outputs(self.root, self.names))
            file.write_bytes(before)
        compare(values, verify_outputs(self.root, self.names))

    def test_missing_or_unexpected_output(self):
        for names in (self.names[:100], self.names[:-1] + self.names[:1]):
            with self.assertRaisesRegex(ValueError, "distinct crates"):
                verify_outputs(self.root, names)
        path = self.full / "extra"
        path.write_text("extra")
        with self.assertRaisesRegex(ValueError, "unexpected"):
            verify_outputs(self.root, self.names)
        path.unlink()
        (self.full / "rattle.object").unlink()
        with self.assertRaisesRegex(ValueError, "incomplete"):
            verify_outputs(self.root, self.names)

    def test_substitute(self):
        target = self.full / "rattle.object"
        target.unlink()
        target.symlink_to(self.full / "core.object")
        with self.assertRaisesRegex(ValueError, "non-regular"):
            verify_outputs(self.root, self.names)


if __name__ == "__main__":
    unittest.main()
