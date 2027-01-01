#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Controls for the mixed object check. A stand-in script takes the place of the compiler."""
import os
from pathlib import Path
import shutil
import tempfile
import unittest

import mixed


class Controls(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()

    def compiler(self, script):
        path = self.root / "rattle"
        path.write_text("#!/bin/sh\n" + script)
        path.chmod(0o700)
        return mixed.Compiler(path, self.root)

    def refuse(self, script):
        output = self.root / "program"
        output.unlink(missing_ok=True)
        return self.compiler(script).refuse("another version of `helper`", "link", "app", output)

    def test_refusal(self):
        said = "echo 'error: `left` was compiled against another version of `helper`' >&2\n"
        self.assertIn("`left`", self.refuse(said + "exit 1\n"))
        for script, reason in ((said + "exit 0\n", "should be refused"),
                               ("echo other >&2; exit 1\n", "should say"),
                               (said + "kill -9 $$\n", "should be refused"),
                               (said + "touch program; exit 1\n", "still wrote")):
            with self.subTest(reason), self.assertRaisesRegex(ValueError, reason):
                self.refuse(script)

    def test_failed_step(self):
        with self.assertRaisesRegex(ValueError, "exited 0"):
            self.compiler("exit 0\n").run("object", "app", self.root / "absent")

    def test_mac_writers(self):
        """Only the older size limit leaves the compiler out, and the two have to agree."""
        def image(script):
            for old in self.root.glob("app.*s"):
                old.unlink()
            rattle = self.compiler(script)
            tool = self.root / "translator"
            tool.write_text('#!/bin/sh\necho image > "$2"\n')
            tool.chmod(0o700)
            return rattle.mac_image("link", "app", self.root / "app.elf", ()).name, rattle.writers["app"]

        self.assertEqual(image("echo image > app.s\n"), ("app.s", "compiler"))
        self.assertEqual(image(f"echo elf > app.s; echo '{mixed.NO_ROOM}' >&2; exit 1\n"),
                         ("app.writer.s", "checkout macos.rt, older compiler refused"))
        for script, reason in (("echo other > app.s\n", "disagree"), ("exit 0\n", "exited 0"),
                               ("echo other >&2; exit 1\n", "exited 1"),
                               (f"echo '{mixed.NO_ROOM}' >&2; echo other >&2; exit 1\n", "exited 1")):
            with self.subTest(reason), self.assertRaisesRegex(ValueError, reason):
                image(script)

    def test_dependencies_come_first(self):
        for name in mixed.GRAPH:
            order = mixed.below(name)
            self.assertNotIn(name, order)
            for i, crate in enumerate(order):
                self.assertLessEqual(set(mixed.GRAPH[crate]), set(order[:i]))
        self.assertEqual(mixed.below("app")[-3:], ["helper", "left", "right"])

    def test_edits_match_once(self):
        text = (mixed.EXAMPLE / "helper.rs").read_text()
        for edit in mixed.EDITS:
            changed = mixed.edited(text, edit)
            self.assertNotEqual(text, changed)
            with self.assertRaisesRegex(ValueError, "once"):
                mixed.edited(changed, edit)

    @unittest.skipUnless(shutil.which("rustc"), "needs rustc")
    def test_edits_change_what_rustc_computes(self):
        sources = {n: mixed.EXAMPLE / f for n, f in mixed.SOURCES.items()}
        before = mixed.observe(mixed.reference(self.root, sources, "original"), mixed.SEEDS)
        for edit, (_, _, visible) in mixed.EDITS.items():
            path = self.root / (edit + ".rs")
            path.write_text(mixed.edited(sources["helper"].read_text(), edit))
            after = mixed.observe(mixed.reference(self.root, {**sources, "helper": path}, edit), mixed.SEEDS)
            self.assertEqual(before != after, visible, edit)


@unittest.skipUnless({"RATTLE_HOSTED", "RATTLE_HOSTED_LIBRARY"} <= os.environ.keys(),
                     "set RATTLE_HOSTED and RATTLE_HOSTED_LIBRARY")
class Native(unittest.TestCase):
    def test_matrix(self):
        with tempfile.TemporaryDirectory() as work:
            mixed.check(Path(os.environ["RATTLE_HOSTED"]), Path(os.environ["RATTLE_HOSTED_LIBRARY"]),
                        Path(work).resolve() / "mixed")


if __name__ == "__main__":
    unittest.main()
