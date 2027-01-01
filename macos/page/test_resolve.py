#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Resolve an address in a running program; keep the built revision; refuse other code.

  RATTLE_PREFIX=/path/to/rattle python3 -B macos/page/test_resolve.py
"""
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import resolve  # noqa: E402

PREFIX = os.environ.get("RATTLE_PREFIX")


@unittest.skipUnless(PREFIX and shutil.which("node"), "set RATTLE_PREFIX and install Node")
class Resolve(unittest.TestCase):
    def test_address_to_function_mir_and_source(self):
        work = Path(tempfile.mkdtemp(prefix="rattle-resolve-"))
        self.addCleanup(shutil.rmtree, work, True)
        project = work / "project"
        shutil.copytree(HERE / "loaded", project)
        resolve.record(Path(PREFIX), project / "app.crates", work / "first")

        def attach(program=None):
            attached = resolve.Attached(work / "first", program)
            self.addCleanup(attached.close)
            start = next(s for n, s, _ in attached.symbols if n == "app::award")
            return attached, attached.slide + attached.anchor + start + 8

        attached, address = attach()
        lines = attached.resolve(address)
        text = "\n".join(f"{a} [{b}]" for a, b in lines)
        for part in ("app::award + 0x8", "memory of the running program", "recorded MIR of app::award",
                     '["return"', "score.saturating_add(10)", "recorded source"):
            self.assertIn(part, text)
        self.assertTrue(all(origin for _, origin in lines))
        with self.assertRaisesRegex(resolve.Refused, "no recorded function"):
            attached.resolve(attached.slide)

        main = project / "main.rt"
        main.write_text(main.read_text().replace("saturating_add(10)", "saturating_add(11)"))
        text = "\n".join(f"{a} [{b}]" for a, b in attached.resolve(address))
        self.assertIn("score.saturating_add(10)", text)
        self.assertIn("recorded revision, the current file differs", text)

        # The same layout with other code, running: it must not pass for the record.
        resolve.record(Path(PREFIX), project / "app.crates", work / "second")
        other, address = attach(work / "second/program")
        with self.assertRaisesRegex(resolve.Refused, "differs from the recorded build"):
            other.resolve(address)


if __name__ == "__main__":
    unittest.main(verbosity=2)
