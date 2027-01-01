# SPDX-License-Identifier: Apache-2.0
"""End-to-end live tests with native .rt state transitions compiled directly to LLVM."""
import json
from pathlib import Path
import platform
import signal
import subprocess
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import test_live


@unittest.skipUnless((platform.system(), platform.machine()) == ("Darwin", "arm64"),
                     "requires Apple Silicon")
class NativeStep(unittest.TestCase):
    setUp = test_live.LiveTests.setUp
    cli = test_live.LiveTests.cli
    state_after = test_live.LiveTests.state_after

    def scaffold(self):
        new = self.cli("new", "--llvm", "demo")
        self.assertEqual(new["event"], "created")
        self.source = self.work / new["path"]
        self.initial = self.source.read_text()
        self.schema = self.source.with_suffix(".state.json")
        self.assertEqual(json.loads(self.schema.read_text()), {"schema": "u32"})
        self.assertIn("x.wrapping_add(10u32)", self.initial)
        return ("--llvm", str(self.source))

    def test_watch(self):
        args = self.scaffold()
        log = self.work / "watch.jsonl"
        offset = 0

        def wait(name):
            nonlocal offset
            end = time.monotonic() + 40
            while time.monotonic() < end:
                for line in log.read_bytes()[offset:].splitlines(keepends=True):
                    if not line.endswith(b"\n"):
                        break
                    offset += len(line)
                    data = json.loads(line)
                    if data["event"] == name:
                        return data
                    if data["event"] == "rejected":
                        self.fail(data)
                time.sleep(0.08)
            self.fail(log.read_text())

        with log.open("wb") as stream:
            watch = subprocess.Popen([*test_live.CLI, "watch", "--interval", "0.12", *args],
                                     cwd=self.work, stdout=stream)
            try:
                first = wait("activated")
                self.assertEqual(self.state_after(self.cli("send", "step")), 10)
                self.source.write_text(self.initial.replace("10u32", "bogus"))
                self.assertIn("build failed", wait("rejected")["error"])
                self.assertEqual(self.cli("status")["version"], first["version"])
                self.assertEqual(self.state_after(self.cli("send", "step")), 20)
                self.source.write_text(self.initial.replace("10u32", "7u32"))
                next_version = wait("activated")
                self.assertNotEqual(first["source"], next_version["source"])
                self.assertEqual(self.state_after(next_version), 20)
                self.assertEqual(self.state_after(self.cli("send", "step")), 27)
                self.schema.write_text('{"schema":"score"}')
                self.assertEqual(self.state_after(wait("activated")), {"score": 27})
                self.schema.write_text('{"schema":"unknown"}')
                self.assertIn("schema", wait("rejected")["error"])
                self.assertEqual(self.state_after(self.cli("send", "step")), {"score": 34})
            finally:
                watch.send_signal(signal.SIGINT)
                try:
                    self.assertEqual(watch.wait(timeout=10), 130)
                finally:
                    if watch.poll() is None:
                        watch.kill()
                        watch.wait()

    def test_session_migrations(self):
        args = self.scaffold()
        self.assertEqual(self.state_after(self.cli("build", *args)), 0)
        self.assertEqual(self.state_after(self.cli("send", "step")), 10)
        other = ["--session", "scene"]
        editor = ["--editor", "writer"]
        self.cli("fork", "scene")
        same = self.cli(*other, *editor, "build", *args)["ticket"]
        test = self.cli(*other, "trial", same, "step")
        self.assertTrue(test["identical_input"] and test["match"])
        self.cli(*other, "reject", same)
        self.source.write_text(self.initial.replace("10u32", "20u32"))
        ticket = self.cli(*other, *editor, "build", *args)["ticket"]
        test = self.cli(*other, "trial", ticket, "step")
        self.assertTrue(test["identical_input"])
        self.assertFalse(test["match"])
        self.assertEqual(self.state_after(test), 10)
        self.cli(*other, *editor, "approve", ticket, status=1)
        self.cli("approve", ticket, status=1)
        self.schema.write_text('{"schema":"score"}')
        ticket = self.cli(*other, *editor, "build", *args)["ticket"]
        self.assertEqual(self.state_after(self.cli(*other, "approve", ticket)), {"score": 10})
        self.assertEqual(self.state_after(self.cli(*other, "send", "step")), {"score": 30})
        self.assertEqual(self.state_after(self.cli("status")), 10)
        self.assertEqual(self.state_after(self.cli("build", *args)), {"score": 10})
        self.assertEqual(self.state_after(self.cli("send", "step")), {"score": 30})
        # Terminate after deleting the active row and before committing its replacement.
        code = ("import os,sys; sys.path.insert(0,sys.argv.pop(1)); import live; "
                "live.transition=lambda *args: os._exit(79); live.main()")
        proc = subprocess.run([sys.executable, "-B", "-c", code, str(test_live.HERE),
                               *other, "undo"], cwd=self.work, timeout=10)
        self.assertEqual(proc.returncode, 79)
        self.assertEqual(self.state_after(self.cli(*other, "status")), {"score": 30})
        self.assertEqual(self.state_after(self.cli(*other, "undo")), 30)
        self.assertEqual(self.state_after(self.cli(*other, "send", "step")), 40)
        self.assertEqual(self.state_after(self.cli("send", "step")), {"score": 50})
        self.assertEqual(self.state_after(self.cli("undo")), 50)
        self.assertEqual(self.state_after(self.cli(*other, "status")), 40)
        events = self.cli(*other, "trace")["events"]
        self.assertTrue({"staged", "trial", "approved", "applied", "undone"} <=
                        {e["event"] for e in events})
        self.assertTrue(all("state" not in e and e["session"] == "scene" for e in events))
        ids = [e["sequence"] for e in events]
        self.assertEqual(ids, sorted(set(ids)))
        self.assertEqual(self.cli(*other, "trace", "--after", str(ids[-2]))["events"], events[-1:])


if __name__ == "__main__":
    unittest.main()
