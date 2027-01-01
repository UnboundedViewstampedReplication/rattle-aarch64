#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Elements from two crates report where they were made. A release build has no marks.

  RATTLE_PREFIX=/path/to/rattle python3 -B macos/page/test_marks.py
"""
import json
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
import serve  # noqa: E402
from browser import Browser  # noqa: E402

PREFIX = os.environ.get("RATTLE_PREFIX")
BUILD = HERE.parent / "bootstrap/build.py"


def line_of(path, text):
    lines = (HERE / "demo" / path).read_text().splitlines()
    found = [n for n, line in enumerate(lines, 1) if text in line]
    assert len(found) == 1, (path, text, found)
    return path, found[0]


def place(mark):
    return (mark["file"], mark["line"]) if mark else None


@unittest.skipUnless(PREFIX, "set RATTLE_PREFIX to a Rattle installation")
class Marks(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix="rattle-marks-"))
        self.addCleanup(shutil.rmtree, self.work, True)
        shutil.copytree(HERE / "demo", self.work / "demo")
        self.project = self.work / "demo"

    def view(self, manifest):
        binary = self.work / (manifest + ".bin")
        subprocess.run([sys.executable, "-B", str(BUILD), PREFIX, str(self.project / manifest),
                        "-o", str(binary)], check=True, timeout=600)
        out = subprocess.run([binary, "view"], input=b"5\n", capture_output=True, check=True, timeout=10)
        return json.loads(out.stdout)["elements"], binary.read_bytes()

    def test_locations_chains_and_the_missing_one(self):
        items, binary = self.view("app.crates")
        got = {i["text"]: (place(i["at"]), [(c["name"], place(c)) for c in i["chain"]]) for i in items}
        card = ("card", line_of("main.rt", "card(&mut ui"))
        stepper = ("stepper", line_of("widgets/lib.rt", "stepper(ui, step));"))
        self.assertEqual(got, {
            "count 5": (line_of("widgets/lib.rt", "text!(ui"), [card]),
            "Add 10": (line_of("widgets/lib.rt", "button!(ui"), [card, stepper]),
            "Reset": (line_of("main.rt", 'button!(ui, "Reset"'), []),
            "drawn without a mark": (None, []),
        })
        self.assertIn(b'"column"', binary)

    def test_release_omits_marks(self):
        items, binary = self.view("release.crates")
        self.assertEqual([i["text"] for i in items], ["count 5", "Add 10", "Reset", "drawn without a mark"])
        self.assertFalse(any("at" in i or "chain" in i for i in items))
        for text in (b'"line"', b'"column"', b'"chain"', b"widgets/lib.rt"):
            self.assertNotIn(text, binary)

    def test_page_shows_the_built_source(self):
        server = serve.start(self.project / "app.crates", self.work / "state.sqlite", PREFIX)
        self.addCleanup(serve.stop, server)
        browser = Browser()
        self.addCleanup(browser.close)
        browser.open(server.url)
        browser.wait("document.querySelector('#do-add') !== null", 300)
        shown = "document.getElementById('source').textContent"
        browser.click("#source-1")
        browser.wait(shown + ".includes('button!(ui, &label')")
        text = browser.value(shown)
        for part in ("card  main.rt:", "stepper  widgets/lib.rt:", "button  widgets/lib.rt:"):
            self.assertIn(part, text)
        browser.click("#source-3")
        browser.wait(shown + ".includes('no location recorded')")
        # An edit that does not build leaves the version, and its source, in place.
        widgets = self.project / "widgets/lib.rt"
        widgets.write_text(widgets.read_text().replace("button!(ui, &label", "broken!(ui, &label"))
        browser.wait("document.getElementById('problem').textContent !== ''", 300)
        browser.click("#source-1")
        browser.wait(shown + ".includes('edited since')")
        self.assertIn("button!(ui, &label", browser.value(shown))


if __name__ == "__main__":
    unittest.main(verbosity=2)
