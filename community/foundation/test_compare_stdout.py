# SPDX-License-Identifier: Apache-2.0
"""Exercise the #794 comparator with synthetic recordings."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class Comparison(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.linux, self.mac = (Path(tmp.name) / label for label in ("linux", "mac"))
        for folder in (self.linux, self.mac):
            folder.mkdir()
            for name, digit in zip(("utf8_scan", "lease", "checkpoint"), "abc"):
                (folder / f"{name}.commit").write_bytes(digit.encode() * 40 + b"\n")
                (folder / f"{name}.stdout").write_bytes(b"\x00\xff\n")

    def check_cli(self, error=None):
        script = Path(__file__).with_name("compare_stdout.py")
        run = subprocess.run([sys.executable, "-IB", script, self.linux, self.mac],
                             capture_output=True, text=True)
        if error is None:
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stdout.count("stdout matches (3 bytes)"), 3)
        else:
            self.assertEqual(run.returncode, 1)
            self.assertIn(error, run.stderr)
            self.assertEqual(run.stdout, "")

    def test_bytes(self):
        self.check_cli()
        path = self.mac / "checkpoint.stdout"
        path.write_bytes(b"\x00\xfe\n")
        self.check_cli("checkpoint stdout differs at offset 1")
        path.write_bytes(b"\x00\xff")
        self.check_cli("checkpoint stdout differs at offset 2")

    def test_commits(self):
        path = self.mac / "lease.commit"
        path.write_bytes(b"a" * 40)
        self.check_cli("lease commits differ")
        for bad in (b"", b"abc123", b"0" * 40, b"g" * 40):
            path.write_bytes(bad)
            self.check_cli("lease.commit needs")
        path.unlink()
        self.check_cli("lease.commit")

    def test_missing_empty_or_reused_stdout(self):
        path = self.linux / "utf8_scan.stdout"
        path.write_bytes(b"")
        self.check_cli("nonempty")
        path.unlink()
        self.check_cli("utf8_scan.stdout")
        path.symlink_to(self.mac / path.name)
        self.check_cli("two separate stdout files")


if __name__ == "__main__":
    unittest.main()
