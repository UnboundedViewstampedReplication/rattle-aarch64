# SPDX-License-Identifier: Apache-2.0
"""Real stdio requests to a fresh server and a disposable local project."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
SERVER = [sys.executable, "-B", str(HERE / "mcp.py")]
OWNER = [sys.executable, "-B", str(HERE.parent / "live.py")]
APP = """#!/usr/bin/env python3
import json, sys
entry = json.load(sys.stdin)
if entry is None:
    entry = {"secret": "private-marker", "points": 0}
if sys.argv[1] == "play":
    entry["points"] += AWARD
if sys.argv[1] == "refuse":
    sys.exit("private-stderr")
print(json.dumps(entry))
"""


def request(number, method, **params):
    return {"jsonrpc": "2.0", "id": number, "method": method, "params": params}


def call(number, name, **args):
    return request(number, "tools/call", name=name, arguments=args)


INIT = request(1, "initialize", protocolVersion="2025-06-18", capabilities={},
               clientInfo={"name": "local-test", "version": "1"})
READY = {"jsonrpc": "2.0", "method": "notifications/initialized"}


class ProtocolTests(unittest.TestCase):
    @classmethod
    def owner(cls, *words):
        p = subprocess.run([*OWNER, *words], cwd=cls.root, capture_output=True,
                           check=True, text=True, timeout=15)
        return json.loads(p.stdout)

    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.db = cls.root / ".rattle-live.sqlite"
        binary = cls.root / "game"
        binary.write_text(APP.replace("AWARD", "1"))
        binary.chmod(0o700)
        cls.owner("load", str(binary))
        cls.owner("fork", "other")
        binary.write_text(APP.replace("AWARD", "2"))
        cls.ticket = cls.owner("--editor", "one", "load", str(binary))["ticket"]
        cls.foreign = cls.owner("--editor", "two", "load", str(binary))["ticket"]
        cls.separate = cls.owner("--session", "other", "--editor", "one",
                                 "load", str(binary))["ticket"]

    def exchange(self, *messages):
        lines = [m if isinstance(m, str) else json.dumps(m) for m in messages]
        p = subprocess.run([*SERVER, "--db", str(self.db), "--editor", "one"],
                           input="\n".join(lines) + "\n", text=True, capture_output=True,
                           check=True, timeout=20)
        self.assertEqual(p.stderr, "")
        for forbidden in ("private-marker", "private-stderr", self.foreign, self.separate):
            self.assertNotIn(forbidden, p.stdout)
        replies = [json.loads(line) for line in p.stdout.splitlines()]
        self.assertTrue(all(r["jsonrpc"] == "2.0" for r in replies))
        return replies

    def test_lifecycle_and_tools(self):
        early, init, waiting, listing, ping = self.exchange(
            request(0, "tools/list"), INIT, request(2, "tools/list"), READY,
            request(3, "tools/list"), request("last", "ping"))
        self.assertEqual(early["error"]["code"], -32002)
        self.assertEqual(waiting["error"]["code"], -32002)
        self.assertEqual(init["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(ping, {"jsonrpc": "2.0", "id": "last", "result": {}})
        tools = listing["result"]["tools"]
        self.assertEqual({tool["name"] for tool in tools},
                         {"live_status", "live_trace", "live_pending", "live_trial"})
        self.assertTrue(all(t["inputSchema"]["additionalProperties"] is False for t in tools))

    def test_side_by_side_and_isolation(self):
        before = self.owner("status", "--show-state")
        replies = self.exchange(INIT, READY, call(2, "live_status"), call(3, "live_pending"),
                                call(4, "live_trial", ticket=self.ticket, action="play"),
                                call(5, "live_trace", after=0))
        status, pending, trial, trace = [json.loads(r["result"]["content"][0]["text"])
                                         for r in replies[1:]]
        self.assertEqual(status["version"], before["version"])
        self.assertNotIn("state", status)
        self.assertEqual([p["ticket"] for p in pending["proposals"]], [self.ticket])
        self.assertFalse(trial["match"])
        self.assertTrue(trial["identical_input"])
        self.assertIn("trial", {e["event"] for e in trace["events"]})
        self.assertEqual(before, self.owner("status", "--show-state"))
        self.assertEqual(len(self.owner("pending")["proposals"]), 2)

    def test_cannot_inject_context_or_authorize(self):
        attempts = [call(2, "live_status", session="other"),
                    call(3, "live_pending", editor="two"),
                    call(4, "live_status", show_state=True), call(5, "live_approve"),
                    call(6, "live_trial", action="play", ticket=self.ticket, executable="/bin/false"),
                    call(7, "live_trial", action="play", ticket=self.ticket, words="args"),
                    call(8, "live_trace", after=True),
                    call(9, "live_trial", ticket=self.ticket, action="play", migrated=1)]
        responses = self.exchange(INIT, READY, *attempts)[1:]
        self.assertEqual([r["error"]["code"] for r in responses], [-32602] * len(attempts))

    def test_refused_trials_do_not_disclose_data(self):
        before = self.owner("status", "--show-state")
        replies = self.exchange(INIT, READY,
                                call(2, "live_trial", ticket=self.foreign, action="play"),
                                call(3, "live_trial", ticket=self.separate, action="play"),
                                call(4, "live_trial", ticket=self.ticket, action="refuse"))
        self.assertTrue(all(r["result"]["isError"] for r in replies[1:]))
        self.assertEqual(before, self.owner("status", "--show-state"))

    def test_bad_messages_then_valid_request(self):
        replies = self.exchange("bad JSON", "x" * 70000, [], "NaN", INIT, READY,
                                request(2, "unknown"), request(3, "tools/list"))
        self.assertEqual([r["error"]["code"] for r in replies[:4]],
                         [-32700, -32600, -32600, -32700])
        self.assertEqual(replies[-2]["error"]["code"], -32601)
        self.assertIn("tools", replies[-1]["result"])


if __name__ == "__main__":
    unittest.main()
