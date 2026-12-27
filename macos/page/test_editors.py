#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""An editor builds its own copy; only the owner swaps, undoes and writes back.

  RATTLE_PREFIX=/path/to/rattle python3 -B macos/page/test_editors.py
"""
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import serve  # noqa: E402
from browser import Browser  # noqa: E402

PREFIX = os.environ.get("RATTLE_PREFIX")


def call(server, method, path, token, body=None, origin=None):
    link = HTTPConnection("127.0.0.1", server.server_address[1], timeout=900)
    headers = {"X-Rattle-Token": token}
    if origin:
        headers["Origin"] = origin
    link.request(method, path, json.dumps(body) if body is not None else None, headers)
    reply = link.getresponse()
    answer = reply.status, json.loads(reply.read())
    link.close()
    return answer


@unittest.skipUnless(PREFIX, "set RATTLE_PREFIX to a Rattle installation")
class OwnCopies(unittest.TestCase):
    def test_editor_and_owner(self):
        work = Path(tempfile.mkdtemp(prefix="rattle-editors-"))
        self.addCleanup(shutil.rmtree, work, True)
        (work / "project").mkdir()
        source = work / "project/main.rt"
        shutil.copyfile(HERE / "app/main.rt", source)
        original = source.read_text()
        server = serve.start(source, work / "state.sqlite", PREFIX)
        self.addCleanup(serve.stop, server)
        app = server.app
        browser = Browser()
        self.addCleanup(browser.close)

        def shown(text):
            browser.wait(f"document.body.innerText.includes({json.dumps(text)})", 600)

        browser.open(server.url)
        shown("count 0")
        browser.value("document.getElementById('name').value = 'ada'")
        browser.click("#add")
        browser.wait("document.getElementById('granted').textContent.includes('token ')", 600)
        granted = dict(line.split(" ", 1) for line in
                       browser.value("document.getElementById('granted').textContent").splitlines())
        token, copy = granted["token"], Path(granted["copy"]) / "main.rt"

        # The editor changes and builds its own copy. Nothing of the owner's moves.
        copy.write_text(original.replace("STEP: u64 = 10", "STEP: u64 = 3"))
        status, built = call(server, "POST", "/api/editor/build", token)
        self.assertEqual(status, 200, built)
        self.assertEqual(source.read_text(), original)
        self.assertIn("Add 10", json.dumps(app.snapshot()["view"]))

        # Every command of the owner is refused to the editor, and changes nothing.
        before = (app.current(), source.read_text())
        for path, body in (("/api/swap", {"ticket": built["ticket"]}), ("/api/undo", {}),
                           ("/api/keep", {"editor": "ada"}), ("/api/action", {"action": "add"}),
                           ("/api/editors", {"name": "eve"}), ("/api/reject", {"ticket": built["ticket"]})):
            answer = call(server, "POST", path, token, body, server.origin)
            self.assertEqual(answer, (403, {"refused": "token"}), path)
        self.assertEqual(call(server, "GET", "/api/state", token)[0], 403)
        self.assertEqual(call(server, "POST", "/api/editor/build", token, origin="http://127.0.0.1:1")[0], 403)
        self.assertEqual((app.current(), source.read_text()), before)

        # The owner clicks, and swaps the proposal in on the state of that moment.
        browser.click("#do-add")
        shown("count 10")
        browser.click("#swap-ada")
        shown("Add 3")
        browser.click("#do-add")
        shown("count 13")
        self.assertEqual(source.read_text(), original)
        browser.click("#undo")
        shown("Add 10")
        shown("count 13")

        # The owner saves while the editor works on: both changes are kept.
        copy.write_text(copy.read_text().replace("A counter behind a page.", "A counter, edited by ada."))
        source.write_text(original.replace('"add" => count.saturating_add(STEP),',
                                           '"add" => count.saturating_add(STEP + 1),'))
        browser.click("#keep-ada")
        shown("written: main.rt")
        merged = source.read_text()
        for part in ("A counter, edited by ada.", "STEP: u64 = 3", "saturating_add(STEP + 1)"):
            self.assertIn(part, merged)

        # The same line saved on both sides: nothing is written.
        copy.write_text(copy.read_text().replace("STEP: u64 = 3", "STEP: u64 = 4"))
        source.write_text(merged.replace("STEP: u64 = 3", "STEP: u64 = 5"))
        browser.click("#keep-ada")
        shown("overlap, nothing written")
        self.assertEqual(source.read_text(), merged.replace("STEP: u64 = 3", "STEP: u64 = 5"))

        # A link in the copy could stand for any file of the owner.
        os.symlink("/etc/hosts", copy.parent / "other.rt")
        status, answer = call(server, "POST", "/api/editor/build", token)
        self.assertEqual(status, 409)
        self.assertIn("links are not allowed", answer["error"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
