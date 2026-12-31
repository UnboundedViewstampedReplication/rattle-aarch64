# SPDX-License-Identifier: Apache-2.0
"""Exercise the source inventory independently of the pinned runtime comparison."""
from contextlib import redirect_stdout
import io
from pathlib import Path
import tempfile
import unittest

from check_inventory import check, recorded


class Inventory(unittest.TestCase):
    def run_cases(self, *cases):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()) as log:
            root = Path(tmp) / "stack/server/src"
            root.mkdir(parents=True)
            (root / "tests.rs").write_text("".join(f"#[test]\nfn {name}() {{\n}}\n" for name in cases))
            ok = check({"server::tests::old"}, Path(tmp))
            return ok, log.getvalue()

    def test_recordings(self):
        self.assertEqual(len(recorded()), 157)

    def test_growth(self):
        ok, text = self.run_cases("new", "old")
        self.assertTrue(ok)
        self.assertIn("1 added, 0 missing", text)
        self.assertIn("added server::tests::new", text)

    def test_renamed(self):
        ok, text = self.run_cases("new")
        self.assertFalse(ok)
        self.assertIn("1 added, 1 missing", text)
        self.assertIn("missing server::tests::old", text)

    def test_duplicate(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.run_cases("old", "old")

    def test_changed_body_same_id(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()) as log:
            for label in ("before", "after"):
                root = Path(tmp) / label / "stack/server/src"
                root.mkdir(parents=True)
                (root / "tests.rs").write_text(f"#[test]\nfn old() {{\n    {label}();\n}}\n")
            self.assertTrue(check({"server::tests::old"}, Path(tmp) / "after", Path(tmp) / "before"))
            self.assertIn("changed server::tests::old", log.getvalue())


if __name__ == "__main__":
    unittest.main()
