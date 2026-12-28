#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Derived private text stays hidden, public text does not, disclosure ends with its session.

  RATTLE_PREFIX=/path/to/rattle python3 -B macos/page/test_private.py
"""
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import shutil
import subprocess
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
SECRET = "hello ADA LOVELACE"


def call(server, method, path, session="", body=None):
    link = HTTPConnection("127.0.0.1", server.server_address[1], timeout=120)
    headers = {"X-Rattle-Token": server.token, "X-Rattle-Session": session, "Origin": server.origin}
    link.request(method, path, json.dumps(body) if body is not None else None, headers)
    reply = link.getresponse()
    answer = reply.status, reply.read().decode()
    link.close()
    return answer


@unittest.skipUnless(PREFIX, "set RATTLE_PREFIX to a Rattle installation")
class PrivateValues(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix="rattle-private-"))
        self.addCleanup(shutil.rmtree, self.work, True)
        shutil.copytree(HERE / "demo", self.work / "demo")

    def test_hidden_until_asked_and_only_for_that_session(self):
        server = serve.start(self.work / "demo/private.crates", self.work / "state.sqlite", PREFIX)
        self.addCleanup(serve.stop, server)
        browser = Browser()
        self.addCleanup(browser.close)
        body = "document.body.innerText"

        def shown(text):
            browser.wait(f"{body}.includes({json.dumps(text)})", 600)

        browser.open(server.url)
        shown("visits 0")
        shown("[private]")
        self.assertNotIn("LOVELACE", browser.value("document.documentElement.outerHTML"))
        browser.click("#show-greeting")
        shown(SECRET)

        # Another session of the same owner sees only what is public.
        other = json.loads(call(server, "POST", "/api/session", body={})[1])["session"]
        for session in ("", other, "made-up"):
            status, answer = call(server, "GET", "/api/state", session)
            self.assertEqual(status, 200)
            self.assertIn("visits 0", answer)
            self.assertNotIn("ada lovelace", answer.lower())

        browser.reload()
        shown("[private]")
        browser.wait(f"!{body}.includes('LOVELACE')")
        browser.click("#do-visit")
        shown("visits 1")
        self.assertNotIn("LOVELACE", browser.value(body))

        # A session that left, or fell silent, takes its disclosure with it.
        for end in ("leave", "silence"):
            session = json.loads(call(server, "POST", "/api/session", body={})[1])["session"]
            self.assertIn(SECRET, call(server, "POST", "/api/disclose", session, {"field": "greeting"})[1])
            if end == "leave":
                call(server, "POST", "/api/leave", session, {})
            else:
                server.app.viewers[session][1] -= serve.IDLE + 1
            self.assertNotIn("LOVELACE", call(server, "GET", "/api/state", session)[1])
            status, answer = call(server, "POST", "/api/disclose", session, {"field": "greeting"})
            self.assertEqual(status, 409, answer)

    def test_a_program_cannot_take_the_text_out(self):
        source = self.work / "demo/private.rt"
        source.write_text(source.read_text().replace(
            'let label = format!("visits {count}");', 'let label = format!("visits {}", greeting.text);'))
        done = subprocess.run([sys.executable, "-B", str(HERE.parent / "bootstrap/build.py"), PREFIX,
                               str(self.work / "demo/private.crates"), "-o", str(self.work / "leak")],
                              capture_output=True, text=True, timeout=900)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("`Private` has no visible field `text`", done.stderr)
        self.assertFalse((self.work / "leak").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
