#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Kill a busy host in every phase, with slow storage, and account for everything.

  RATTLE_PREFIX=/path/to/rattle python3 -B macos/stress/test_stress.py

A host takes payments on several keys while versions are switched and receipts
are sent. It is killed when it reaches the named phase, restarted, and what it
acknowledged is compared with what is there. The page's write-back of an
editor's files is killed in its two phases too.
"""
from collections import Counter
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
MACOS = HERE.parent
sys.path[:0] = [str(MACOS / "keyed"), str(MACOS / "page")]
from keyed import Keyed, receipts  # noqa: E402

PREFIX = os.environ.get("RATTLE_PREFIX")
KEYS = ("ada", "bo", "cy", "di")
PHASES = ("ran", "committing", "committed", "switching", "switched", "before-send", "before-confirm")
SLOW = 0.05  # seconds added inside every transaction and every write of the sink


def note(path, *words):
    """An acknowledgement, on disk before anything else happens."""
    with open(path, "a", encoding="utf-8") as out:
        out.write(json.dumps(words) + "\n")
        out.flush()
        os.fsync(out.fileno())


def lines(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines()]


def child(folder, program, phase, after):
    """Work until the after-th time the phase is reached, then die without warning."""
    folder = Path(folder)
    seen, guard = Counter(), threading.Lock()

    def reached(stage, *_):
        if stage in ("committing", "switching"):
            time.sleep(SLOW)  # slow storage: the database stays locked
        with guard:
            seen[stage] += 1
            if stage == phase and seen[stage] == int(after):
                os.kill(os.getpid(), signal.SIGKILL)

    host = Keyed(folder / "state.sqlite", timeout=120, effects=True)
    host.fault = reached
    sink = receipts(folder / "receipts")

    def slow_sink(number, payload):
        time.sleep(SLOW)
        sink(number, payload)

    def pay(key):
        while True:
            _, state = host.send(key, "pay")
            note(folder / "acknowledged", key, int(state))

    def switch():
        while True:
            time.sleep(0.2)
            note(folder / "switches", host.switch(program))

    def dispatch():
        while True:
            host.dispatch(slow_sink, reached)
            time.sleep(0.02)

    workers = [threading.Thread(target=pay, args=(key,), daemon=True) for key in KEYS]
    workers += [threading.Thread(target=job, daemon=True) for job in (switch, dispatch)]
    for worker in workers:
        worker.start()
    time.sleep(600)


def reconcile(folder):
    """Every difference between what was acknowledged and what is there."""
    host = Keyed(folder / "state.sqlite", timeout=120, effects=True)
    found = []
    journal = host.journal()
    acknowledged = {key: [] for key in KEYS}
    for key, count in lines(folder / "acknowledged"):
        acknowledged[key].append(count)
    for key in KEYS:
        count = int(json.loads(host.stored(key)[1]) or 0)
        answers = acknowledged[key]
        if len(answers) != len(set(answers)):
            found.append(f"{key}: two requests got the same answer")
        if answers and count < max(answers):
            found.append(f"{key}: lost, acknowledged {max(answers)}, stored {count}")
        if count > max(answers, default=0) + 1:
            found.append(f"{key}: {count - max(answers, default=0)} requests stored without an answer")
        queued = [payload for _, k, _, payload, _, _ in journal if k == key]
        if queued != [f"receipt {n}" for n in range(1, count + 1)]:
            found.append(f"{key}: the state says {count}, the journal asks for {queued}")
    sent = Counter(entry["id"] for entry in lines(folder / "receipts"))
    for number, key, _, payload, status, _ in journal:
        if sent[number] > 1:
            found.append(f"{key}: {payload} sent {sent[number]} times")
        if status == "done" and not sent[number]:
            found.append(f"{key}: {payload} marked done and never sent")
        if status != "done" and sent[number] and status != "review":
            found.append(f"{key}: {payload} sent and still {status}")
    with host.transaction() as db:
        versions = [row[0] for row in db.execute("SELECT version FROM active ORDER BY position")]
    switched = [version for version, in lines(folder / "switches")]
    if [v for v in switched if v not in versions]:
        found.append(f"acknowledged versions missing from history: {set(switched) - set(versions)}")
    if len(versions) != len(set(versions)) or len(versions) > 1 + len(switched) + 1:
        found.append(f"version history {versions} does not fit {switched}")
    return found


@unittest.skipUnless(PREFIX, "set RATTLE_PREFIX to a Rattle installation")
class Stress(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = Path(tempfile.mkdtemp(prefix="rattle-stress-"))
        cls.addClassCleanup(shutil.rmtree, cls.work, True)
        cls.program = cls.work / "payments"
        subprocess.run([sys.executable, "-B", str(MACOS / "bootstrap/build.py"), PREFIX,
                        str(MACOS / "keyed/demo/payments.rt"), "-o", str(cls.program)],
                       check=True, timeout=900)

    def test_killed_in_every_phase(self):
        for phase in PHASES:
            with self.subTest(phase=phase):
                folder = self.work / phase
                folder.mkdir()
                Keyed(folder / "state.sqlite", effects=True).switch(self.program)
                after = 3 if phase.startswith("switch") else 12
                done = subprocess.run([sys.executable, "-B", __file__, "child", str(folder),
                                       str(self.program), phase, str(after)], timeout=900)
                self.assertEqual(done.returncode, -signal.SIGKILL)
                self.assertEqual(reconcile(folder), [])
                # The restarted host finishes what was pending, once.
                host = Keyed(folder / "state.sqlite", timeout=120, effects=True)
                sink = receipts(folder / "receipts")
                host.dispatch(sink)
                self.assertEqual(reconcile(folder), [])
                statuses = Counter(row[4] for row in host.journal())
                self.assertLessEqual(statuses["review"], 1, statuses)
                print(f"{phase}: {len(lines(folder / 'acknowledged'))} acknowledged, "
                      f"{len(host.journal())} effects ({dict(statuses)}), "
                      f"{len(lines(folder / 'switches'))} switches, no loss, no duplicate",
                      file=sys.stderr)
        self.planted(folder)

    def planted(self, folder):
        """The control: a lost commit and a repeated receipt have to be reported."""
        first = (folder / "receipts").read_text().splitlines()[0]
        with open(folder / "receipts", "a", encoding="utf-8") as out:
            out.write(first + "\n")
        host = Keyed(folder / "state.sqlite", effects=True)
        with host.transaction() as db:
            db.execute("UPDATE keys SET state='1' WHERE key='ada'")
        found = "\n".join(reconcile(folder))
        self.assertIn("sent 2 times", found)
        self.assertIn("ada: lost", found)

    def test_write_back_killed_midway(self):
        for phase in ("keep-written", "keep-renamed"):
            with self.subTest(phase=phase):
                folder = self.work / phase
                shutil.copytree(MACOS / "page/demo", folder / "project")
                done = subprocess.run([sys.executable, "-B", __file__, "keep", str(folder), phase],
                                      timeout=900)
                self.assertEqual(done.returncode, -signal.SIGKILL)
                half = changed(folder)
                self.assertEqual(sum(half), 0 if phase == "keep-written" else 1, half)
                done = subprocess.run([sys.executable, "-B", __file__, "restart", str(folder)],
                                      timeout=900)
                self.assertEqual(done.returncode, 0)
                self.assertEqual(changed(folder), [True, True])


FILES = ("main.rt", "widgets/lib.rt")
MARK = "// kept from the editor\n"


def changed(folder):
    return [(folder / "project" / path).read_text().endswith(MARK) for path in FILES]


def keep(folder, phase):
    """An editor changes two files, and the host dies while writing them back."""
    import serve
    folder = Path(folder)
    server = serve.start(folder / "project/app.crates", folder / "page.sqlite", PREFIX)
    editors = server.app.editors
    deadline = time.monotonic() + 600
    while server.app.current() is None:
        assert time.monotonic() < deadline, server.app.problem
        time.sleep(0.2)
    copy = Path(editors.add("ada")["workspace"])
    for path in FILES:
        (copy / path).write_text((copy / path).read_text() + MARK)

    def die(stage):
        if stage == phase:
            os.kill(os.getpid(), signal.SIGKILL)
    editors.fault = die
    editors.keep("ada")


def restart(folder):
    import serve
    folder = Path(folder)
    server = serve.start(folder / "project/app.crates", folder / "page.sqlite", PREFIX)
    serve.stop(server)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] in ("child", "keep", "restart"):
        {"child": child, "keep": keep, "restart": restart}[sys.argv[1]](*sys.argv[2:])
    else:
        unittest.main(verbosity=2)
