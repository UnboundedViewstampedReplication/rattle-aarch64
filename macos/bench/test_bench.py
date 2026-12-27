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
from unittest.mock import patch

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

    def test_snapshot_is_shared_across_builds(self):
        # Record invocations without executing compilers. Deterministically
        # edit a private checkout between the rustc and Rattle invocations.
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            origin, sources = work / "checkout", work / "inputs"
            original = bench.snapshot(bench.HERE, origin)
            manifest = bench.snapshot(origin, sources)
            prefix = work / "native"
            (prefix / "bin").mkdir(parents=True)
            (prefix / "bin/rattle-bootstrap").write_bytes(b"fixture")
            (prefix / "lib").mkdir()
            args = argparse.Namespace(native=prefix, image=None, fetch_blood=False,
                                      blood_archive=work / "unused")
            blood = work / "blood"
            blood.write_bytes(b"fixture")
            seen = []

            def record(command, **kwargs):
                source = Path(command[command.index("-o") - 1])
                seen.append(source)
                if len(seen) == 1:
                    (origin / "src/sieve.rs").write_text("edited after rustc")
                    (origin / "blood/main.blood").write_text("edited after rustc")
                Path(command[-1]).write_bytes(b"fixture")

            with patch.object(bench.shutil, "which", return_value="rustc"), \
                    patch.object(bench.subprocess, "run", side_effect=record), \
                    patch.object(bench, "build_blood", return_value=(blood, {})) as build_blood, \
                    patch.object(bench, "tool", return_value="arm64"):
                bench.build(args, work, sources)
            build_blood.assert_called_once_with(args, work, True, sources / "blood")
            self.assertEqual(seen, [sources / "src/sieve.rs", sources / "src/main.rt"])
            self.assertEqual(seen[1].with_name("sieve.rs"), seen[0])
            self.assertEqual(manifest, original)
            bench.verify_snapshot(sources, manifest)
            for name in ("src/sieve.rs", "blood/main.blood"):
                self.assertNotEqual(bench.digest(origin / name), manifest[name])
            (sources / "src/sieve.rs").write_text("changed private copy")
            with self.assertRaisesRegex(ValueError, "snapshot changed"):
                bench.verify_snapshot(sources, manifest)

    def test_blood_package_entry(self):
        manifest = (bench.HERE / "blood/package.blood").read_text()
        source = (bench.HERE / "blood/main.blood").read_text()
        self.assertRegex(manifest, r'(?m)^\s*name:\s*"sieve"\s*$')
        self.assertRegex(manifest, r'(?m)^\s*src:\s*"\."\s*$')
        self.assertRegex(manifest, r'(?m)^\s*entry:\s*"sieve\.main"\s*$')
        self.assertRegex(source, r"(?m)^namespace sieve\s+pub fn main\(\)")

    def test_invalid_archive_never_unpacked(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            archive = work / "bad.tar.gz"
            archive.write_bytes(b"bad")
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                bench.build_blood(argparse.Namespace(blood_archive=archive,
                                                    fetch_blood=False), work, False, work / "unused")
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
            self.assertEqual(data["source"], {
                name: bench.digest(bench.HERE / name) for name in bench.SOURCE_FILES})
            self.assertEqual(list(data["programs"]), ["rust"])
            self.assertEqual(len(data["rounds"]), 3)
            self.assertTrue(all(r[0]["ns"] > 0 for r in data["rounds"]))
            prior = report.read_bytes()
            second = subprocess.run(cmd, capture_output=True, timeout=10)
            self.assertNotEqual(second.returncode, 0)
            self.assertEqual(report.read_bytes(), prior)


if __name__ == "__main__":
    unittest.main()
