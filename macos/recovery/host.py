#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The process that check.py kills: the served page and the keyed store on one folder.

The page is used over HTTP. For everything else it reads one JSON command per
line and answers each when its work has returned, so that an answer is an
acknowledgment. A build copies a program that check.py compiled before: what the
hosts do with programs is under test here, not the compiler.
"""
import ctypes
import json
import os
from pathlib import Path
import re
import shutil
import signal
import sqlite3
import sys
import threading
import time

sys.dont_write_bytecode = True
MACOS = Path(sys.argv[1])
sys.path[:0] = [str(MACOS / "keyed"), str(MACOS / "page")]
import serve  # noqa: E402
import keyed  # noqa: E402
from serve import live  # noqa: E402

PEOPLE = ("owner", "ada", "bob")
FILES = ("main.rt", "part/lib.rt")


def marks(folder):
    """Each file's edit numbers, one for each person, or None for a file that is not whole."""
    found = {}
    for path in FILES:
        try:
            text = (folder / path).read_text()
        except OSError:
            text = ""
        numbers = re.findall(r"// (owner|ada|bob) (\d+)\n", text)
        whole = [name for name, _ in numbers] == list(PEOPLE) and text.endswith("// end\n")
        found[path] = [int(n) for _, n in numbers] if whole else None
    return found


def variant(numbers):
    return "".join(str(n % 2) for n in numbers)


def die(stage, _):
    if stage == "before-confirm":
        os.kill(os.getpid(), signal.SIGKILL)


class Host:
    def __init__(self, root, programs, patience):
        self.root, self.programs, self.looks = root, programs, 0
        run, look = live.run, live.fingerprint
        done = run("prepared", ["/usr/bin/true"], b"", 60)

        def build(label, command, *rest, **named):
            if label != "build":
                return run(label, command, *rest, **named)
            numbers = marks(Path(command[-3]).parent)["part/lib.rt"]
            if numbers is None:
                raise ValueError("the source is not whole")
            shutil.copy(programs / variant(numbers), command[-1])
            return done

        def fingerprint(*arguments):
            self.looks += 1
            return look(*arguments)

        live.run, live.fingerprint = build, fingerprint
        if patience:
            # A disk can stall for longer than the 30 seconds that a host waits for a lock.
            # Here both are short.
            connect = sqlite3.connect
            sqlite3.connect = lambda name, **named: connect(name, **{**named, "timeout": patience})
        self.server = serve.start(root / "project/app.crates", root / "page.sqlite", "prepared")
        self.app = self.server.app
        often = self.app.stop.wait
        self.app.stop.wait = lambda seconds: often(seconds / 6)  # The watcher's pause, to save time.
        self.keyed = keyed.Keyed(root / "keyed.sqlite", timeout=120, effects=True)
        self.sink = keyed.receipts(root / "receipts")

    def settle(self):
        """Wait until the watcher has nothing left to do."""
        end = time.monotonic() + 600
        while True:
            if time.monotonic() > end and self.app.current() is None:
                # The watcher tries a source once, so a first build that failed never comes.
                raise RuntimeError(f"no first version after 10 minutes: {self.app.problem}")
            before, looks = self.app.current(), self.looks
            while self.looks < looks + 5:
                time.sleep(0.02)
            if before and self.app.current()[0] == before[0]:
                return before[0]

    def back(self, name):
        """Give an editor a token again, as an owner would after a restart."""
        try:
            while True:
                try:
                    return self.app.editors.add(name)["token"]
                except sqlite3.OperationalError:
                    pass  # Slow storage. The owner tries again.
        finally:
            # Carry on with the other checks, also if that was refused.
            if name not in self.app.editors.tokens:
                self.app.editors.tokens[name] = "lent-" + name
                self.app.editors.building[name] = threading.Lock()

    def sent(self):
        """The effects, and then the receipts that have arrived."""
        effects, receipts = self.keyed.journal(), self.root / "receipts"
        lines = receipts.read_text().splitlines() if receipts.exists() else []
        return {"effects": effects, "receipts": [json.loads(line)["payload"] for line in lines]}

    def report(self, replay=True):
        app = self.app
        rows = app.database_rows
        version, state, _ = app.current()
        try:
            replayed = app.replay() if replay else 0
        except live.ERRORS as error:
            replayed = str(error)
        sources = {}
        for number, digest, program in rows("SELECT id,digest,program FROM versions") + rows(
                "SELECT ticket,digest,program FROM proposals"):
            texts = dict(rows("SELECT path,text FROM sources WHERE digest=?", (digest,)))
            found = re.findall(r"// (?:owner|ada|bob) (\d+)\n", texts.get("part/lib.rt", ""))
            sources[number] = len(found) == 3 and program == (
                self.programs / variant(map(int, found))).read_bytes()
        store = self.keyed
        with store.transaction() as db:
            keys = dict(db.execute("SELECT key,state FROM keys"))
            versions = db.execute("SELECT count(*) FROM versions").fetchone()[0]
            active = db.execute("SELECT count(*) FROM active").fetchone()[0]
        return {
            **self.sent(), "version": version, "log": json.loads(state).split(), "replayed": replayed,
            "steps": [a for a, in rows("SELECT action FROM journal ORDER BY id")], "sources": sources,
            "history": [json.loads(r) for r, in rows("SELECT record FROM history ORDER BY id")],
            "proposals": app.editors.proposals(), "owner": live.fingerprint(app.source),
            "files": marks(self.root / "project"),
            "copies": {name: marks(app.editors.folder / name) for name in PEOPLE[1:]},
            "keys": {key: json.loads(state).split() for key, state in keys.items()},
            "versions": versions, "active": active}

    def command(self, name, *arguments):
        store = self.keyed
        return {
            "settle": self.settle, "report": self.report, "sent": self.sent, "back": self.back, "pay":
            lambda key, number: store.send(key, "pay", number)[1],
            "switch": lambda marks: store.switch(self.programs / marks), "rollback": store.rollback,
            "dispatch": lambda: store.dispatch(self.sink), "decide": store.decide,
            "die sending": lambda: store.dispatch(self.sink, die),
            "calls": storage.storage_calls,
            "arm": lambda kill: storage.storage_start(bytes(self.root), kill, 0, 0, 0, note),
        }[name](*arguments)


def say(reply):
    os.write(1, (json.dumps(reply) + "\n").encode())


def answer(host, line):
    number, name, *arguments = json.loads(line)
    try:
        reply = [number, "acked", host.command(name, *arguments)]
    except live.ERRORS as error:
        reply = [number, "refused", str(error)]
    say(reply)


if __name__ == "__main__":
    library, folder, programs, log = map(Path, sys.argv[2:6])
    kill, slow, stalled, every = map(int, sys.argv[6:])
    storage = ctypes.CDLL(str(library))
    storage.storage_calls.restype = ctypes.c_long
    note = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND)
    storage.storage_start.argtypes = [ctypes.c_char_p] + [ctypes.c_long] * 4 + [ctypes.c_int]
    storage.storage_start(bytes(folder), kill, slow, stalled, every, note)
    sys.stdout = sys.stderr  # Standard output is for answers. live.py prints its events there.
    running = Host(folder, programs, stalled / 1.5e6)
    say([0, "acked", [running.server.server_address[1], running.server.token]])
    for line in sys.stdin:
        threading.Thread(target=answer, args=(running, line), daemon=True).start()
