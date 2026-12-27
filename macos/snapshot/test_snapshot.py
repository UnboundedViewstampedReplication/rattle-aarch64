#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Snapshot and restore the demo state, keep its sharing and its ring, refuse the rest.

  RATTLE_PREFIX=/path/to/rattle python3 -B macos/snapshot/test_snapshot.py
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import generate  # noqa: E402

PREFIX = os.environ.get("RATTLE_PREFIX")
CHECKS = ("same-snapshot", "alias", "equal-but-separate", "write-seen-by-alias",
          "write-not-seen-by-twin", "nested", "variants", "shared-text", "cycle")


class Snapshot(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix="rattle-snapshot-"))
        self.addCleanup(shutil.rmtree, self.work, True)

    def test_reports_what_it_cannot_own(self):
        source = self.work / "types.rt"
        source.write_text("""#![dialect(Rust)]
pub struct Inner { pub log: std::fs::File, pub name: &'static str }
pub struct State {
    pub fine: u64, pub inner: Vec<Inner>, pub raw: *const u8,
    pub weak: std::rc::Weak<u8>, pub handle: std::os::fd::OwnedFd,
}
""")
        done = subprocess.run([sys.executable, "-B", str(HERE / "generate.py"), str(source), "State",
                               "-o", str(self.work / "snapshot.rt")], capture_output=True, text=True)
        self.assertEqual(done.returncode, 1)
        self.assertFalse((self.work / "snapshot.rt").exists())
        for line in ("Inner.log: std::fs::File: resource", "Inner.name: &'static str: borrowed",
                     "State.raw: *const u8: externally owned", "State.weak: std::rc::Weak<u8>: unsupported",
                     "State.handle: std::os::fd::OwnedFd: externally owned"):
            self.assertIn(line, done.stderr)

    @unittest.skipUnless(PREFIX, "set RATTLE_PREFIX to a Rattle installation")
    def test_round_trip(self):
        for path in (HERE / "demo").glob("*.rt"):
            if path.name != "snapshot.rt":
                shutil.copyfile(path, self.work / path.name)
        (self.work / "app.crates").write_text("app main.rt std\n")
        (self.work / "snapshot.rt").write_text(generate.generate(self.work / "types.rt", "State"))
        program = self.work / "program"
        subprocess.run([sys.executable, "-B", str(HERE.parent / "bootstrap/build.py"), PREFIX,
                        str(self.work / "app.crates"), "-o", str(program)], check=True, timeout=900)

        def run(*words):
            done = subprocess.run([program, *words], capture_output=True, text=True, check=True, timeout=20)
            return done.stdout.splitlines()

        text, *checks = run()
        self.assertEqual(checks, [name + " true" for name in CHECKS])
        self.assertEqual(run(text), [text])
        # A reference to an object that is not there, a cut, an extra word, a wrong tag.
        for damaged in (text.replace(" r 0 ", " r 7 ", 1), text.rsplit(" ", 1)[0], text + " 0",
                        text.replace(" o ", " x ", 1)):
            self.assertNotEqual(damaged, text)
            self.assertEqual(run(damaged), ["refused"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
