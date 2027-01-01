# SPDX-License-Identifier: Apache-2.0
"""Small command-line checks for the shared recording format."""

import hashlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


CLI = [sys.executable, "-IB", str(Path(__file__).with_name("compare.py"))]


class Comparison(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reference = subprocess.check_output(CLI + ["--export"])
        cls.rows = cls.reference.splitlines()

    def check_file(self, data, error=None):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "candidate.tsv"
            path.write_bytes(data)
            run = subprocess.run(CLI + [str(path)], capture_output=True, text=True)
        if error is None:
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertIn("35/35 recordings match", run.stdout)
        else:
            self.assertEqual(run.returncode, 1)
            self.assertIn(error, run.stderr)

    def test_published_sample(self):
        self.assertEqual(len(self.rows), 35)
        self.assertEqual(hashlib.sha256(self.reference).hexdigest(),
                         "6cb4d55475d511a5326f6ba28961637b2edce4b2c0abe23b26ada9f2a3ddcdea")
        self.check_file(b"\r\n".join(reversed(self.rows)))

    def test_changed_input_and_output(self):
        self.check_file(self.reference.replace(b"d2f78085", b"d2f78084", 1),
                        "integer-00000', field word")
        self.check_file(self.reference.replace(b"bc04000000000000", b"bc05000000000000", 1),
                        "integer-00000', field out")

    def test_case_set(self):
        self.check_file(b"\n".join(self.rows[1:]), "Missing id integer-00000")
        self.check_file(self.reference + self.rows[0], "duplicate id")
        self.check_file(self.reference + self.rows[0].replace(b"00000", b"99999", 1),
                        "unexpected id")
        self.check_file(self.reference + b"bad row", "malformed row")


if __name__ == "__main__":
    unittest.main()
