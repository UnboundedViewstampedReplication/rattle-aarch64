#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run a project live from an installed rattle_py and get the source of an action as data.

  RATTLE_PREFIX=/path/to/rattle python3 -B macos/python/test_live.py

The installed package runs without the checkout, site-packages or Python variables, and with
the system's tools only.
"""
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_python import pip_install  # noqa: E402

PREFIX = os.environ.get("RATTLE_PREFIX")
DEMO = HERE.parent / "page/demo"
MODULE = "import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); runpy.run_module('rattle_py', run_name='__main__')"


def line_of(path, text):
    found = [(n, line) for n, line in enumerate((DEMO / path).read_text().splitlines(), 1) if text in line]
    assert len(found) == 1, (path, text, found)
    return path, *found[0]


def place(mark):
    return mark["file"], mark["line"], mark["text"]


@unittest.skipUnless(PREFIX, "set RATTLE_PREFIX to a Rattle installation")
class Live(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.work = Path(temp.name).resolve()
        pip_install(cls.work, cls.work / "installed", HERE)
        cls.project = cls.work / "project"
        shutil.copytree(DEMO, cls.project)

    def command(self, *words):
        return [sys.executable, "-S", "-I", "-B", "-c", MODULE, str(self.work / "installed"), *map(str, words)]

    def rattle_py(self, *words):
        return subprocess.run(self.command(*words), cwd=self.work, env={"PATH": "/usr/bin:/bin"}, capture_output=True,
                              text=True, stdin=subprocess.DEVNULL, timeout=900)

    def test_an_action_and_its_source(self):
        done = self.rattle_py("trace", self.project / "app.crates", "--prefix", PREFIX,
                              "--send", "add", "--send", "add", "--action", "add")
        self.assertEqual(done.returncode, 0, done.stderr)
        row, = json.loads(done.stdout)
        self.assertEqual((row["kind"], row["shows"], row["version"]), ("button", "Add 10", 1))
        self.assertEqual(place(row["at"]), line_of("widgets/lib.rt", "button!(ui"))
        self.assertEqual([(c["name"], *place(c)) for c in row["chain"]],
                         [("card", *line_of("main.rt", "card(&mut ui")),
                          ("stepper", *line_of("widgets/lib.rt", "stepper(ui, step));"))])
        self.assertFalse(row["at"]["edited"])

    def test_every_element_and_refusals(self):
        sys.path.insert(0, str(HERE))
        from rattle_py import live
        with live.start(self.project / "app.crates", prefix=PREFIX) as app:
            before = app.status()["elements"][0]["text"]
            self.assertEqual((before, app.send("add")["elements"][0]["text"]), ("count 0", "count 10"))
            places = {row["shows"]: row["at"] for row in app.trace()}
            self.assertIsNone(places["drawn without a mark"])
            self.assertEqual(place(places["count 10"]), line_of("widgets/lib.rt", "text!(ui"))
            with self.assertRaisesRegex(live.LiveError, "nothing on the page offers 'fly'"):
                app.trace("fly")
            with self.assertRaises(live.LiveError):
                app.send("view")
            app._token = "wrong"
            with self.assertRaisesRegex(live.LiveError, "refused"):
                app.status()

    def test_a_project_that_does_not_build(self):
        broken = self.work / "broken.rt"
        broken.write_text("fn main() -> u8 { missing() }\n")
        done = self.rattle_py("trace", broken, "--prefix", PREFIX)
        self.assertEqual(done.returncode, 1)
        self.assertRegex(done.stderr, "(?s)rattle-py: .*missing")
        self.assertEqual(done.stdout, "")

    def test_the_server_ends_with_its_parent(self):
        parent = subprocess.Popen(self.command("live", self.project / "app.crates", "--prefix", PREFIX),
                                  cwd=self.work, env={"PATH": "/usr/bin:/bin"}, stdout=subprocess.PIPE, text=True)
        self.addCleanup(parent.stdout.close)
        self.assertTrue(json.loads(parent.stdout.readline())["url"].startswith("http://127.0.0.1:"))
        child = int(subprocess.check_output(["/usr/bin/pgrep", "-P", str(parent.pid)]))
        parent.send_signal(signal.SIGKILL)
        parent.wait()
        for _ in range(100):
            if subprocess.run(["/bin/kill", "-0", str(child)], capture_output=True).returncode:
                return
            time.sleep(0.1)
        os.kill(child, signal.SIGKILL)
        self.fail("the server outlived its parent")


if __name__ == "__main__":
    unittest.main(verbosity=2)
