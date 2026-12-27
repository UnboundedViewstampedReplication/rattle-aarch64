#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""A timed drawing: edit its tick while it runs, replay the ticks, select a shape.

  RATTLE_PREFIX=/path/to/rattle python3 -B macos/page/test_scene.py
"""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import serve  # noqa: E402
from browser import Browser  # noqa: E402

PREFIX = os.environ.get("RATTLE_PREFIX")


@unittest.skipUnless(PREFIX, "set RATTLE_PREFIX to a Rattle installation")
class Scene(unittest.TestCase):
    def test_edit_while_ticking_replay_and_select(self):
        work = Path(tempfile.mkdtemp(prefix="rattle-scene-"))
        self.addCleanup(shutil.rmtree, work, True)
        shutil.copytree(HERE / "demo", work / "demo")
        source = work / "demo/scene.rt"
        server = serve.start(work / "demo/scene.crates", work / "state.sqlite", PREFIX, tick=0.1)
        self.addCleanup(serve.stop, server)
        app = server.app
        browser = Browser()
        self.addCleanup(browser.close)
        browser.open(server.url)
        browser.wait("document.querySelector('circle') !== null", 300)
        ball = "Number(document.querySelector('circle').getAttribute('cx'))"
        first = browser.value(ball)
        browser.wait(f"{ball} !== {first}")

        def journal():
            return app.database_rows("SELECT version,action,before,after FROM journal ORDER BY id")

        def wait(condition):
            end = time.monotonic() + 300
            while not condition():
                self.assertLess(time.monotonic(), end, app.problem)
                time.sleep(0.1)

        wait(lambda: len(journal()) >= 5)
        source.write_text(source.read_text().replace("let step = 7;", "let step = 3;"))
        wait(lambda: len({row[0] for row in journal()}) == 2)
        switched = next(i for i, row in enumerate(journal()) if row[1] == "migrate")
        wait(lambda: len(journal()) >= switched + 5)

        browser.click("#pause")
        browser.wait("document.getElementById('pause').textContent === 'Resume'")
        rows = journal()
        states = [[json.loads(before), json.loads(after), action] for _, action, before, after in rows]
        # One count of ticks from the first step to the last: nothing lost or restarted.
        ticks = [after[0] for _, after, action in states if action == "tick"]
        self.assertEqual(ticks, list(range(1, len(ticks) + 1)))
        moved = [abs(after[1] - before[1]) for before, after, action in states
                 if action == "tick" and 0 < after[1] < 300 and 0 < before[1] < 300]
        self.assertEqual(sorted(set(moved), reverse=True), [7, 3])
        self.assertEqual(states[switched][0], states[switched][1])
        time.sleep(0.5)
        self.assertEqual(len(journal()), len(rows), "paused, but ticks went on")

        self.assertEqual(app.replay(), len(rows))
        old, new = rows[0][0], rows[-1][0]
        with self.assertRaisesRegex(ValueError, "gave another state"):
            app.replay({old: new})

        circle = next(i for i, e in enumerate(app.snapshot()["view"]["elements"]) if e["kind"] == "circle")
        browser.click(f"#shape-{circle}")
        browser.wait("document.getElementById('source').textContent.includes('circle!(&mut ui')")
        self.assertIn("circle  scene.rt:", browser.value("document.getElementById('source').textContent"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
