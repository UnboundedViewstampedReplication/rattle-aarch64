#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Importer controls on any host. Optionally add the installed Mac driver run."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import import_project

HERE = Path(__file__).resolve().parent
DRIVER = None


def cli(project, *args):
    process = subprocess.run([sys.executable, "-B", HERE / "import_project.py", project, *args],
                             stdout=subprocess.PIPE)
    return process.returncode, json.loads(process.stdout)


class ImportTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.project = self.root / "project.crates"

    def test_map(self):
        (self.root / "with spaces.rt").touch()
        self.project.write_text('app "with spaces.rt" std # a trailing comment\n')
        before = import_project.snapshot(self.root)
        status, result = cli(self.project)
        self.assertEqual(status, 0)
        self.assertEqual(result["crates"][0]["dependencies"], ["core", "std"])
        self.assertEqual(result["crates"][0]["root"], "with spaces.rt")
        self.assertEqual(import_project.snapshot(self.root), before)

    def test_flags(self):
        self.project.write_text("# mixed\nmath rust:math/Cargo.toml features=x,y no-default-features\n"
                                "fast c:fast.c second.c cflag=-O2\n")
        status, result = cli(self.project, "--run", "never-called")
        self.assertEqual(status, 2)
        cargo, fast = result["crates"]
        self.assertEqual(cargo["features"], ["x", "y"])
        self.assertEqual(cargo["flags"], ["no-default-features"])
        self.assertEqual(fast["additional_roots"], ["second.c"])
        self.assertEqual(fast["flags"], ["cflag=-O2"])
        self.assertIn("project.crates:3:", result["unsupported"][1])
        self.assertNotIn("build_status", result)

    def test_directive(self):
        (self.root / "main.rt").touch()
        self.project.write_text("\napp main.rt std unknown=3\n")
        status, result = cli(self.project)
        self.assertEqual(status, 2)
        self.assertIn("project.crates:2: unsupported directive 'unknown=3'", result["unsupported"][0])

    def test_escape(self):
        self.project.write_text("app ../main.rt std\n")
        status, result = cli(self.project)
        self.assertEqual(status, 2)
        self.assertIn("project.crates:1:", result["unsupported"][0])

    def test_installed(self):
        if DRIVER is None:
            self.skipTest("supply the absolute path to the Mac driver")
        status, result = cli(HERE / "fixtures/app.crates", "--run", DRIVER)
        self.assertEqual(status, 0, result)
        self.assertEqual(result["before"], result["after"])
        self.assertEqual(result["build_status"], 0)
        self.assertEqual(result["run_status"], 0)
        self.assertEqual(result["stdout"], "10\n")


if __name__ == "__main__":
    if len(sys.argv) == 2 and not sys.argv[1].startswith("-"):
        DRIVER = sys.argv.pop()
    unittest.main()
