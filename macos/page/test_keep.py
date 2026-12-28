#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""An owner's save in the last moment of a "Keep" is merged, and a crash there is made good.

Needs no compiler. macos/recovery does the same with whole hosts.
"""
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import serve  # noqa: E402
import editors  # noqa: E402

TEXT = "owner 0\n\n\n\nada 0\n"
exchange = editors.exchange


class Killed(BaseException):
    pass


@unittest.skipUnless(sys.platform == "darwin", "exchanges files with a call of macOS")
class LastMoment(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix="rattle-keep-")).resolve()
        self.addCleanup(shutil.rmtree, self.work, True)
        self.source = self.work / "project/main.rt"
        self.copy = self.work / "project.editors/ada/main.rt"
        for path, text in ((self.source, TEXT), (self.copy, TEXT.replace("ada 0", "ada 1"))):
            path.parent.mkdir(parents=True)
            path.write_text(text)
        self.app = self.start()
        with self.app.writing() as db:
            self.app.editors.rebase(db, "ada", {"main.rt": TEXT})

    def start(self):
        app = serve.App(self.source, self.work / "state.sqlite", "no compiler")
        app.editors.tokens["ada"] = "token"
        return app

    def save(self, old, new):
        """As an editor does, which knows only its own text."""
        saved = self.work / "saved"
        saved.write_text(TEXT.replace(old, new))
        saved.replace(self.source)

    def keep(self, before):
        """Keep, with something done just before each exchange of two files."""
        calls = []

        def disturbed(one, other):
            calls.append(1)
            before(len(calls))
            exchange(one, other)

        with mock.patch.object(editors, "exchange", disturbed):
            return self.app.editors.keep("ada")

    def test_saves_just_before_the_exchange(self):
        for saves in range(6):
            with self.subTest(saves=saves):
                self.setUp()
                self.assertEqual(self.keep(lambda call: call <= saves and self.save(
                    "owner 0", f"owner {call}")), ["main.rt"])
                text = self.source.read_text()
                self.assertIn("ada 1", text)
                self.assertIn(f"owner {saves}\n", text)
                self.assertEqual([p.name for p in self.source.parent.iterdir()], ["main.rt"])

    def test_an_overlapping_save_stays(self):
        with self.assertRaisesRegex(ValueError, "overlap"):
            self.keep(lambda call: call == 1 and self.save("ada 0", "ada of the owner"))
        self.assertEqual(self.source.read_text(), TEXT.replace("ada 0", "ada of the owner"))
        with self.assertRaisesRegex(ValueError, "overlap"):  # The change is not taken for kept.
            self.app.editors.keep("ada")

    def test_killed_around_the_exchange(self):
        for saved in (False, True):
            for after in (False, True):
                with self.subTest(saved=saved, after=after):
                    self.setUp()

                    def die(one, other):
                        if saved:
                            self.save("owner 0", "owner 1")
                        if after:
                            exchange(one, other)
                        raise Killed

                    with mock.patch.object(editors, "exchange", die), self.assertRaises(Killed):
                        self.app.editors.keep("ada")
                    self.assertIsNone(self.start().problem)
                    text = self.source.read_text()
                    self.assertEqual(text, f"owner {int(saved)}\n\n\n\nada 1\n")
                    self.assertEqual([p.name for p in self.source.parent.iterdir()], ["main.rt"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
