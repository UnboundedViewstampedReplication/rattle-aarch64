#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Kill the host around a dispatch: pending work is sent, doubtful work is not repeated.

  RATTLE_PREFIX=/path/to/rattle python3 -B macos/keyed/test_effects.py
"""
import json
import os
from pathlib import Path
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from keyed import Keyed, receipts  # noqa: E402

PREFIX = os.environ.get("RATTLE_PREFIX")


def host(database):
    return Keyed(database, timeout=120, effects=True)


def child(database, sink, stage):
    """Pay once, dispatch, and die without warning at the given stage."""
    def die(reached, _):
        if reached == stage:
            os.kill(os.getpid(), signal.SIGKILL)
    running = host(database)
    running.send("alice", "pay")
    running.dispatch(receipts(sink), die)


@unittest.skipUnless(PREFIX, "set RATTLE_PREFIX to a Rattle installation")
class Effects(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = Path(tempfile.mkdtemp(prefix="rattle-effects-"))
        cls.addClassCleanup(shutil.rmtree, cls.work, True)
        cls.program = cls.work / "payments"
        subprocess.run([sys.executable, "-B", str(HERE.parent / "bootstrap/build.py"), PREFIX,
                        str(HERE / "demo/payments.rt"), "-o", str(cls.program)], check=True, timeout=900)

    def setUp(self):
        self.database = self.work / f"{self.id()}.sqlite"
        self.sink = self.work / f"{self.id()}.receipts"
        host(self.database).switch(self.program)

    def killed(self, stage):
        done = subprocess.run([sys.executable, "-B", __file__, "child", str(self.database),
                               str(self.sink), stage], timeout=600)
        self.assertEqual(done.returncode, -signal.SIGKILL)

    def sent(self):
        if not self.sink.exists():
            return []
        return [json.loads(line)["payload"] for line in self.sink.read_text().splitlines()]

    def statuses(self, running):
        return [(payload, status) for _, _, _, payload, status, _ in running.journal()]

    def test_killed_before_dispatch_is_recovered(self):
        self.killed("before-send")
        self.assertEqual(self.sent(), [])
        running = host(self.database)
        self.assertEqual(self.statuses(running), [("receipt 1", "pending")])
        running.dispatch(receipts(self.sink))
        running.dispatch(receipts(self.sink))
        self.assertEqual(self.sent(), ["receipt 1"])

    def test_killed_before_confirmation_waits_for_the_owner(self):
        self.killed("before-confirm")
        self.assertEqual(self.sent(), ["receipt 1"])
        running = host(self.database)
        running.send("alice", "pay")
        running.send("bob", "pay")
        running.dispatch(receipts(self.sink))
        # The doubtful one is not repeated and holds back alice, not bob.
        self.assertEqual(self.sent(), ["receipt 1", "receipt 1"])
        self.assertEqual([(k, s) for _, k, _, _, s, _ in running.journal()],
                         [("alice", "review"), ("alice", "pending"), ("bob", "done")])
        number = running.journal()[0][0]
        running.decide(number, "done")
        running.dispatch(receipts(self.sink))
        self.assertEqual(self.sent(), ["receipt 1", "receipt 1", "receipt 2"])
        with self.assertRaisesRegex(ValueError, "only an effect in review"):
            running.decide(number, "resend")

    def test_a_failed_confirmation_waits_for_the_owner(self):
        """The host lives on, but its storage refused the confirmation."""
        running = host(self.database)
        running.send("alice", "pay")
        mark = running.mark

        def refuse(number, status, why=None):
            if status == "done":
                raise sqlite3.OperationalError("database is locked")
            mark(number, status, why)

        with mock.patch.object(running, "mark", refuse), self.assertRaises(sqlite3.OperationalError):
            running.dispatch(receipts(self.sink))
        running.dispatch(receipts(self.sink))
        self.assertEqual(self.sent(), ["receipt 1"])
        self.assertEqual(self.statuses(running), [("receipt 1", "review")])

    def test_a_rollback_just_before_the_send_holds_it(self):
        running = host(self.database)
        running.switch(self.program)
        running.send("alice", "pay")
        running.dispatch(receipts(self.sink), lambda stage, _: stage == "before-send" and running.rollback())
        self.assertEqual(self.sent(), [])
        self.assertEqual(self.statuses(running), [("receipt 1", "review")])

    def test_owner_may_send_again(self):
        self.killed("before-confirm")
        running = host(self.database)
        running.decide(running.journal()[0][0], "resend")
        running.dispatch(receipts(self.sink))
        self.assertEqual(self.sent(), ["receipt 1", "receipt 1"])

    def test_trials_send_nothing(self):
        running = host(self.database)
        self.assertEqual(running.trial(self.program, "alice", "pay"), ("1", ["receipt 1"]))
        running.dispatch(receipts(self.sink))
        self.assertEqual((self.sent(), running.journal(), running.stored("alice")),
                         ([], [], (None, "null", 0)))

    def test_rolled_back_effects_are_held(self):
        running = host(self.database)
        running.switch(self.program)
        running.send("alice", "pay")
        running.rollback()
        running.dispatch(receipts(self.sink))
        self.assertEqual(self.sent(), [])
        self.assertEqual(self.statuses(running), [("receipt 1", "review")])


if __name__ == "__main__":
    if sys.argv[1:2] == ["child"]:
        child(*sys.argv[2:])
    else:
        unittest.main(verbosity=2)
