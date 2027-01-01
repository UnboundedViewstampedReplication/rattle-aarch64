#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Switch and roll back versions while a request is held: nothing is lost or reordered.

  RATTLE_PREFIX=/path/to/rattle python3 -B macos/keyed/test_keyed.py
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from keyed import Keyed  # noqa: E402

PREFIX = os.environ.get("RATTLE_PREFIX")


class Request(threading.Thread):
    def __init__(self, host, order, *send):
        super().__init__(daemon=True)
        self.host, self.order, self.send, self.result = host, order, send, None
        self.start()

    def run(self):
        self.result = self.host.send(*self.send)
        self.order.append(self.send[-1] if len(self.send) > 2 else self.send[0])


@unittest.skipUnless(PREFIX, "set RATTLE_PREFIX to a Rattle installation")
class KeyedMigration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = Path(tempfile.mkdtemp(prefix="rattle-keyed-"))
        cls.addClassCleanup(shutil.rmtree, cls.work, True)
        for name in ("first", "second"):
            subprocess.run([sys.executable, "-B", str(HERE.parent / "bootstrap/build.py"), PREFIX,
                            str(HERE / "demo" / f"{name}.rt"), "-o", str(cls.work / name)],
                           check=True, timeout=900)

    def until(self, condition):
        end = time.monotonic() + 60
        while not condition():
            self.assertLess(time.monotonic(), end)
            time.sleep(0.02)

    def held_switch(self, database, host):
        """Hold a request on key a, change the version, queue another, let b pass."""
        order, gate = [], self.work / (database + ".gate")
        held = Request(host, order, "a", "add", str(gate))
        self.until(Path(f"{gate}.started").exists)  # its program is running
        return order, gate, held

    def test_switch_and_rollback(self):
        host = Keyed(self.work / "state.sqlite", timeout=120)
        one = host.switch(self.work / "first")
        self.assertEqual(host.send("a", "add"), (one, "1"))
        self.assertEqual(host.send("b", "add"), (one, "1"))

        order, gate, held = self.held_switch("switch", host)
        two = host.switch(self.work / "second")
        queued = Request(host, order, "a", "add")
        self.until(lambda: host.turns("a").waiting() == 1)
        self.assertEqual(host.send("b", "add"), (two, "[101]"))  # b does not wait for a
        self.assertTrue(held.is_alive() and queued.is_alive())
        self.assertEqual(host.stored("a")[:2], (one, "1"))
        gate.touch()
        held.join(60)
        queued.join(60)
        self.assertEqual(held.result, (one, "2"))       # pinned to the version it started on
        self.assertEqual(queued.result, (two, "[102]"))  # then migrated, then run
        self.assertEqual(len(order), 2)

        # The same across a rollback: the held request finishes on the newer one.
        third = host.switch(self.work / "first")
        order, gate, held = self.held_switch("rollback", host)
        self.assertEqual(host.rollback(), two)
        queued = Request(host, order, "a", "add")
        self.until(lambda: host.turns("a").waiting() == 1)
        self.assertEqual(host.send("b", "add"), (two, "[201]"))
        gate.touch()
        held.join(60)
        queued.join(60)
        self.assertEqual(held.result, (third, "103"))
        self.assertEqual(queued.result, (two, "[203]"))

        self.assertEqual(host.rollback(), one)
        self.assertEqual(host.send("a", "add"), (one, "204"))
        self.assertEqual(host.send("b", "add"), (one, "202"))

    def test_many_requests_lose_nothing(self):
        host = Keyed(self.work / "load.sqlite", timeout=120)
        host.switch(self.work / "first")
        results, failures = [], []

        def client(key):
            for _ in range(5):
                try:
                    results.append((key, *host.send(key, "add")))
                except ValueError as error:
                    failures.append(error)

        clients = [threading.Thread(target=client, args=(f"key{n % 3}",)) for n in range(9)]
        for thread in clients:
            thread.start()
        for _ in range(3):
            host.switch(self.work / "second")
            time.sleep(0.05)
            host.rollback()
        host.switch(self.work / "second")
        for thread in clients:
            thread.join(300)
        self.assertEqual(failures, [])
        for n in range(3):
            key = f"key{n}"
            served = [100 if state.startswith("[") else 1 for k, _, state in results if k == key]
            self.assertEqual(len(served), 15)
            self.assertEqual(json.loads(host.stored(key)[1].strip("[]")), sum(served))

    def test_a_second_writer_is_refused(self):
        database = self.work / "two.sqlite"
        host, other = Keyed(database, timeout=120), Keyed(database)
        host.switch(self.work / "first")
        order, gate, held = self.held_switch("two", host)
        held.result = None
        self.assertEqual(other.send("a", "add")[1], "1")
        errors = []
        threading.excepthook, hook = lambda args: errors.append(str(args.exc_value)), threading.excepthook
        self.addCleanup(setattr, threading, "excepthook", hook)
        gate.touch()
        held.join(60)
        self.assertEqual(errors, ["the key changed under this request, nothing written"])
        self.assertEqual(host.stored("a")[1], "1")


if __name__ == "__main__":
    unittest.main(verbosity=2)
