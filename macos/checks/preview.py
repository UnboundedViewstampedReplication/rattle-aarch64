#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Replay the pinned baseline preview from a local RATTLE_PREVIEW archive."""
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
MAC = HERE.parent
sys.path.insert(0, str(MAC / "package"))
import install

# Pin the public package itself. Never trust a checksum supplied alongside it.
ARCHIVE = "df18ff3dc0d7f6955b69a3e5575687ed9b8aba30f7956644276fc2d463d22db5"
COMPILER = "d8d3b99e57d68dfc7e26cb4341884c21485ef5c8a52469bc277e5a31f72e640b"
DEVELOPER = ("P04", "P05", "P07", "P09")


class Preview(unittest.TestCase):
    def command(self, *args, status=0, timeout=90):
        result = subprocess.run(args, cwd=self.work, env=self.env, stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=timeout)
        self.assertEqual(result.returncode, status,
                         f"{args[0]}: {result.stderr[-2000:]!r}")
        return result

    def library(self, prefix):
        self.assertEqual({str(path.relative_to(prefix)) for path in (prefix / "lib").iterdir()},
                         set(install.LIBRARY))
        self.assertEqual(len(install.LIBRARY), 21)
        records = (prefix / "handoff.sha256").read_text().splitlines()
        state = {}
        for name in install.LIBRARY:
            path = prefix / name
            self.assertTrue(path.is_file() and not path.is_symlink() and path.stat().st_size)
            digest = install.digest(path)
            self.assertEqual(records.count(f"{digest}  {name}"), 1)
            state[name] = (digest, path.stat().st_mtime_ns)
        return state

    def exercise(self, prefix):
        self.command(*self.installer, prefix, "--sha256", ARCHIVE)
        compiler = prefix / install.COMPILER
        self.assertEqual(install.digest(compiler), COMPILER)
        install.verify_binary(compiler)
        launcher = prefix / install.LAUNCHER
        info = json.loads(self.command(launcher, "--doctor").stdout)
        self.assertEqual(info["arch"], "arm64")
        self.assertEqual(info["runtime_probe"], "passed")
        self.assertEqual(info["library_files"], 21)
        self.assertEqual(Path(info["compiler"]).resolve(), compiler)
        self.assertEqual(Path(info["runtime"]).resolve(), prefix / "libexec" / install.RUNTIME)
        before = self.library(prefix)
        folder = self.work / (prefix.name + " examples")
        shutil.copytree(prefix / "examples", folder)
        outputs = {}
        for ext in ("rt", "crates"):
            source = folder / ("hello." + ext)
            binary = folder / ("program-" + ext)
            self.command(launcher, source, "-o", binary)
            install.verify_binary(binary)
            run = self.command(binary, timeout=15)
            self.assertEqual((run.stdout, run.stderr), (b"Hello from ARM64\n", b""))
            outputs[ext] = binary
        self.assertEqual(self.library(prefix), before)
        return outputs

    def test_preview(self):
        archive = os.environ.get("RATTLE_PREVIEW")
        if not archive:
            self.skipTest("set RATTLE_PREVIEW to the trusted local preview archive")
        if ((platform.system(), platform.machine()) != ("Darwin", "arm64")
                or int(platform.mac_ver()[0].split(".")[0]) < 15):
            self.skipTest("requires Apple Silicon and macOS 15 or later")
        if not all(shutil.which(tool) for tool in ("rustc", "xcrun", "codesign")):
            self.skipTest("requires Apple's command line tools and Rust")
        original = Path(archive).expanduser().resolve(strict=True)
        self.assertTrue(original.is_file())
        self.assertEqual(install.digest(original), ARCHIVE, "unexpected preview archive")
        with tempfile.TemporaryDirectory(prefix="Rattle preview ", dir="/private/tmp") as tmp:
            self.work = Path(tmp).resolve()
            self.assertNotIn(MAC.parent, self.work.parents)
            self.env = dict(os.environ, PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1",
                            TMPDIR=str(self.work), CARGO_NET_OFFLINE="true")
            for key in ("PYTHONPATH", "PYTHONHOME", "RATTLE_PREVIEW"):
                self.env.pop(key, None)
            script, payload = self.work / "install.py", self.work / "preview.tar.gz"
            shutil.copyfile(install.__file__, script)
            shutil.copyfile(original, payload)
            self.installer = (sys.executable, "-IB", script, payload)
            rejected = self.work / "wrong digest"
            bad = self.command(*self.installer, rejected, "--sha256", "0" * 64, status=1)
            self.assertIn(b"archive SHA-256 mismatch", bad.stderr)
            self.assertFalse(os.path.lexists(rejected))
            first = self.exercise(self.work / "first install")
            prefix = self.work / "second install"
            second = self.exercise(prefix)
            for ext in first:
                self.assertTrue(first[ext].read_bytes() == second[ext].read_bytes(),
                                f"different signed .{ext} programs after reinstall")
            before = self.library(prefix)
            result = self.command(sys.executable, "-B", HERE / "developer.py", prefix, timeout=1200)
            lines = result.stdout.decode().splitlines()
            checks = []
            for key in DEVELOPER:
                hits = [line for line in lines if line.startswith(f"PASS {key} ")]
                self.assertEqual(len(hits), 1, f"missing or repeated developer check {key}")
                checks.extend(hits)
            self.assertEqual(self.library(prefix), before)
            self.assertEqual(install.digest(payload), ARCHIVE)
        for key, message in (
            ("D02", "prebuilt signed arm64 compiler"),
            ("D03", "21 unchanged library artifacts in both installations"),
            ("D04", "standalone builds outside the checkout"),
            ("D07", "wrong digest rejected, pinned archive and strict signatures verified"),
            ("D08", "two offline installs produced byte-identical signed programs"),
            ("N01", "native compiler and runtime probe on Apple Silicon"),
            ("P01", "compiled and ran hello.rt"),
            ("P02", "compiled and ran hello.crates"),
            ("P03", "standard library and two-crate dependencies"),
        ):
            print(f"PASS {key} {message}")
        for line in checks:
            print(line)


if __name__ == "__main__":
    unittest.main()
