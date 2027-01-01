#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Two editors' changes tried together under a proof, activated by the owner only.

  RATTLE_PREFIX=/path/to/rattle python3 -B macos/page/test_compose.py

PREFIX needs the hosted compiler. The first proof of the core library takes
much longer than the rest, which reuse it.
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
from test_editors import call  # noqa: E402

PREFIX = os.environ.get("RATTLE_PREFIX")


@unittest.skipUnless(PREFIX and (Path(PREFIX or ".") / "bin/rattle-host").is_file(),
                     "set RATTLE_PREFIX to an installation with the hosted compiler")
class Trial(unittest.TestCase):
    def wait(self, condition, seconds=3000):
        end = time.monotonic() + seconds
        while not condition():
            self.assertLess(time.monotonic(), end, (self.app.trial.report(), self.app.problem))
            time.sleep(0.2)

    def test_compose_cancel_refuse_remove_approve(self):
        work = Path(tempfile.mkdtemp(prefix="rattle-compose-"))
        self.addCleanup(shutil.rmtree, work, True)
        shutil.copytree(HERE / "proved", work / "project")
        server = serve.start(work / "project/app.crates", work / "state.sqlite", PREFIX)
        self.addCleanup(serve.stop, server)
        app = self.app = server.app
        trial = app.trial
        self.wait(lambda: app.current() is not None)
        copies = {n: Path(app.editors.add(n)["workspace"]) / "rules/src/lib.rt" for n in ("ada", "bo")}

        def build(name, old, new):
            text = copies[name].read_text()
            self.assertIn(old, text)
            copies[name].write_text(text.replace(old, new))
            token = app.editors.tokens[name]
            status, answer = call(server, "POST", "/api/editor/build", token)
            self.assertEqual(status, 200, answer)

        def view():
            return app.snapshot()["view"]["elements"][0]["text"]

        def owner(body, token=None):
            return call(server, "POST", "/api/trial", token or server.token, body, server.origin)

        build("ada", "    10\n", "    20\n")
        self.wait(lambda: trial.proof is not None, 120)
        build("bo", "    5\n", "    500\n")  # breaks its contract
        report = trial.report()
        self.assertEqual((report["status"], report["cancelled_proofs"]), ("proving", 1))
        status, answer = owner({"revision": report["revision"]})
        self.assertEqual(status, 409)
        self.assertIn("while the trial is proving", answer["error"])
        self.assertEqual(view(), "fee 10 bonus 5")

        self.wait(lambda: trial.report()["status"] != "proving")
        report = trial.report()
        self.assertEqual((report["status"], report["members"], report["removed"]),
                         ("proved", ["ada"], {"bo": "the proof fails with its change"}), report)
        self.assertIn("rules", report["failure"])
        self.assertEqual(view(), "fee 10 bonus 5")  # proved is not yet active
        self.assertEqual(owner({"revision": report["revision"]}, app.editors.tokens["ada"])[0], 403)
        self.assertEqual(owner({"revision": report["revision"] - 1})[0], 409)
        status, answer = owner({"revision": report["revision"]})
        self.assertEqual(status, 200, answer)
        self.assertEqual(view(), "fee 20 bonus 5")

        # Two changes that both hold are combined into one revision.
        build("bo", "    500\n", "    7\n")
        build("ada", "    20\n", "    30\n")
        self.wait(lambda: trial.report()["status"] != "proving")
        report = trial.report()
        self.assertEqual((report["status"], sorted(report["members"]), report["removed"]),
                         ("proved", ["ada", "bo"], {}), report)
        self.assertEqual(owner({"revision": report["revision"]})[0], 200)
        self.assertEqual(view(), "fee 30 bonus 7")
        self.assertIn("    10\n", (work / "project/rules/src/lib.rt").read_text())


if __name__ == "__main__":
    unittest.main(verbosity=2)
