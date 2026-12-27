# SPDX-License-Identifier: Apache-2.0
"""Exercise the reference, rejection paths and real Rust-only harness."""
import argparse
import json
from math import isqrt
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest

import bench


class BenchmarkTests(unittest.TestCase):
    def test_reference(self):
        for limit in range(2, 300):
            primes = [i for i in range(2, limit + 1)
                      if all(i % p for p in range(2, isqrt(i) + 1))]
            self.assertEqual(bench.expected(limit), f"{len(primes)} {sum(primes)}\n".encode())
        self.assertEqual(bench.expected(4000000), b"283146 544501644261\n")

    def test_wrong_output_and_failed_command(self):
        for command in ("/usr/bin/true", "/usr/bin/false"):
            with self.assertRaises(ValueError):
                bench.trial(Path(command), 10, bench.expected(10))

    def test_invalid_archive_never_unpacked(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            archive = work / "bad.tar.gz"
            archive.write_bytes(b"bad")
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                bench.build_blood(argparse.Namespace(blood_archive=archive,
                                                    fetch_blood=False), work, False)
            self.assertFalse((work / "toolchain").exists())

    @unittest.skipUnless(platform.system() == "Darwin" and platform.machine() == "arm64"
                         and shutil.which("rustc"), "requires Apple Silicon and rustc")
    def test_native_rust_control(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "control report.json"
            cmd = [sys.executable, "-B", str(bench.HERE / "bench.py"), "--rust-only",
                   "--cycles", "3", "--limit", "100003", "-o", str(report)]
            subprocess.run(cmd, check=True, timeout=180)
            data = json.loads(report.read_text())
            self.assertEqual(data["scope"], "Rust control only")
            self.assertEqual(list(data["programs"]), ["rust"])
            self.assertEqual(len(data["rounds"]), 3)
            self.assertTrue(all(r[0]["ns"] > 0 for r in data["rounds"]))
            prior = report.read_bytes()
            second = subprocess.run(cmd, capture_output=True, timeout=10)
            self.assertNotEqual(second.returncode, 0)
            self.assertEqual(report.read_bytes(), prior)


if __name__ == "__main__":
    unittest.main()
