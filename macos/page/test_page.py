#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Serve an editable program, click and reload in a real browser, refuse other origins.

  RATTLE_PREFIX=/path/to/rattle python3 -B macos/page/test_page.py
"""
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import unittest

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import serve  # noqa: E402
from browser import Browser  # noqa: E402

PREFIX = os.environ.get("RATTLE_PREFIX")


class Blank(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass


def request(server, method, path, headers, body=None):
    link = HTTPConnection("127.0.0.1", server.server_address[1], timeout=60)
    link.putrequest(method, path, skip_host=True)
    data = json.dumps(body).encode() if body is not None else b""
    for name, value in headers.items():
        link.putheader(name, value)
    link.putheader("Content-Length", str(len(data)))
    link.endheaders(data)
    reply = link.getresponse()
    answer = reply.status, json.loads(reply.read())
    link.close()
    return answer


@unittest.skipUnless(PREFIX, "set RATTLE_PREFIX to a Rattle installation")
class Page(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix="rattle-page-"))
        self.addCleanup(shutil.rmtree, self.work, True)
        self.source = self.work / "main.rt"
        shutil.copyfile(HERE / "app/main.rt", self.source)
        self.server = serve.start(self.source, self.work / "state.sqlite", PREFIX, confine=True)
        self.addCleanup(serve.stop, self.server)
        self.browser = Browser()
        self.addCleanup(self.browser.close)

    def text(self, wanted):
        self.browser.wait(f"document.body.innerText.includes({json.dumps(wanted)})")

    def state(self):
        return self.server.app.snapshot()["state"]

    def test_click_edit_reload_and_refusals(self):
        browser, server = self.browser, self.server
        browser.open(server.url)
        self.text("count 0")
        browser.click("#do-add")
        self.text("count 10")
        browser.reload()
        self.text("count 10")

        self.source.write_text(self.source.read_text().replace("STEP: u64 = 10", "STEP: u64 = 7"))
        self.text("Add 7")
        browser.reload()
        self.text("count 10")
        browser.click("#do-add")
        self.text("count 17")

        good = {"Host": server.host, "Origin": server.origin, "X-Rattle-Token": server.token}
        for change, reason in (({"Origin": "http://127.0.0.1:1"}, "origin"),
                               ({"Origin": "null"}, "origin"),
                               ({"Host": "attacker.example"}, "host"),
                               ({"X-Rattle-Token": "x" * 43}, "token")):
            answer = request(server, "POST", "/api/action", {**good, **change}, {"action": "add"})
            self.assertEqual(answer, (403, {"refused": reason}))
        self.assertEqual(self.state(), 17)
        self.assertEqual(request(server, "POST", "/api/action", good, {"action": "add"})[0], 200)
        self.assertEqual(self.state(), 24)

        # A page of another origin that even knows the token, in the same browser.
        other = ThreadingHTTPServer(("127.0.0.1", 0), Blank)
        threading.Thread(target=other.serve_forever, daemon=True).start()
        self.addCleanup(other.server_close)
        self.addCleanup(other.shutdown)
        browser.open(f"http://127.0.0.1:{other.server_address[1]}/")
        before = len(server.refused)
        browser.value(f"fetch('{server.origin}/api/action', {{method: 'POST', mode: 'no-cors', "
                      "body: '{\"action\":\"add\"}'}).then(() => true)")
        read = browser.value(f"fetch('{server.origin}/api/state', {{headers: "
                             f"{{'X-Rattle-Token': '{server.token}'}}}}).then(() => 'read', () => 'blocked')")
        self.assertEqual(read, "blocked")
        self.assertIn("origin", server.refused[before:])
        self.assertEqual(self.state(), 24)


if __name__ == "__main__":
    unittest.main(verbosity=2)
