#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Every script that asks unproved.py for the word loads. It builds nothing."""
import importlib.util
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True


# GitHub's Mac checks out a part of the repository, where some scripts miss the modules of others.
@unittest.skipUnless((ROOT / "rattle/compiler/backend/aarch64/lower").is_dir(), "needs the whole repository")
class Scripts(unittest.TestCase):
    def test_each_one_loads(self):
        found = subprocess.run(["git", "-C", ROOT, "grep", "-l", "^import unproved", "--", "*.py"],
                               check=True, capture_output=True, text=True).stdout.splitlines()
        self.assertIn("rattle/compiler/backend/aarch64/lower/tests/mac.py", found)
        for name in found:
            with self.subTest(name):
                # A process of its own: scripts put their own folders on the path.
                done = subprocess.run([sys.executable, "-B", "-c",
                                       "import runpy, sys; from pathlib import Path\n"
                                       "sys.path.insert(0, str(Path(sys.argv[1]).parent))\n"
                                       "runpy.run_path(sys.argv[1], run_name='loaded')", ROOT / name],
                                      capture_output=True, text=True)
                self.assertEqual(done.returncode, 0, done.stderr[-1500:])


if __name__ == "__main__":
    unittest.main()
