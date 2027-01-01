#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""One state per key, a version switch that waits for nobody.

A request runs outside any database transaction, on the version that was
current when its turn came, and its key takes one request at a time in the
order of arrival. A switch or a rollback only changes the current version.
Each key is migrated by that version's "migrate" at its next turn, so a key
that is busy finishes on the old one first. Programs follow macos/live.py.

With effects=True an action prints {"state":..,"effects":[text,..]} and the
program itself does nothing outside. The host commits the effects with the
state and dispatches them afterwards, each at most once without the owner.
"""
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import sqlite3
import sys
import threading

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import live  # noqa: E402


class Turns:
    """A first come, first served lock for one key."""

    def __init__(self):
        self.ready, self.arrived, self.serving = threading.Condition(), 0, 0

    @contextmanager
    def turn(self):
        with self.ready:
            mine = self.arrived
            self.arrived += 1
            while self.serving != mine:
                self.ready.wait()
        try:
            yield
        finally:
            with self.ready:
                self.serving += 1
                self.ready.notify_all()

    def waiting(self):
        with self.ready:
            return max(0, self.arrived - self.serving - 1)


class Keyed:
    """Use one of these per database: the order of requests is kept in memory."""

    def __init__(self, database, timeout=5, effects=False, confine=False):
        self.database, self.timeout, self.effects = Path(database), timeout, effects
        self.keys, self.guard, self.sending = {}, threading.Lock(), threading.Lock()
        self.writing = threading.Lock()  # SQLite's own wait sleeps between tries and can starve one.
        self.fault = lambda stage: None  # for tests that interrupt or slow it
        self.database.touch(mode=0o600, exist_ok=True)
        self.confine = live.confined(self.database) or confine
        if confine:
            with self.transaction() as db:
                db.execute("INSERT OR IGNORE INTO policy VALUES ('confine')")
        with self.transaction() as db:
            db.execute("CREATE TABLE IF NOT EXISTS versions "
                       "(id INTEGER PRIMARY KEY AUTOINCREMENT, program BLOB NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS active (position INTEGER PRIMARY KEY, version INTEGER)")
            db.execute("CREATE TABLE IF NOT EXISTS keys "
                       "(key TEXT PRIMARY KEY, version INTEGER, state TEXT, sequence INTEGER)")
            db.execute("CREATE TABLE IF NOT EXISTS effects (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                       "key TEXT, version INTEGER, payload TEXT, status TEXT, why TEXT)")
        self.doubt("the host stopped before confirming")

    @contextmanager
    def transaction(self):
        with self.writing, closing(sqlite3.connect(str(self.database), timeout=30)) as db, db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            yield db

    def turns(self, key):
        with self.guard:
            return self.keys.setdefault(key, Turns())

    def current(self):
        with self.transaction() as db:
            row = db.execute("SELECT v.id,v.program FROM active a JOIN versions v ON v.id=a.version "
                             "ORDER BY a.position DESC LIMIT 1").fetchone()
        if row is None:
            raise ValueError("no program yet")
        return row

    def switch(self, program):
        """Make an executable current. Requests already running keep theirs."""
        code = Path(program).read_bytes()
        with self.transaction() as db:
            version = db.execute("INSERT INTO versions(program) VALUES (?)", (code,)).lastrowid
            db.execute("INSERT INTO active(version) VALUES (?)", (version,))
            self.fault("switching")
        self.fault("switched")
        return version

    def rollback(self):
        with self.transaction() as db:
            rows = db.execute("SELECT position,version FROM active ORDER BY position DESC LIMIT 2").fetchall()
            if len(rows) < 2:
                raise ValueError("no older version")
            db.execute("DELETE FROM active WHERE position=?", (rows[0][0],))
            self.fault("switching")
        self.fault("switched")
        return rows[1][1]

    def stored(self, key):
        """(version, state, sequence) as last committed."""
        with self.transaction() as db:
            row = db.execute("SELECT version,state,sequence FROM keys WHERE key=?", (key,)).fetchone()
        return row or (None, "null", 0)

    def send(self, key, action, *words):
        """Run one action on one key. Return the version that ran it and the new state."""
        if action == "migrate":
            raise ValueError("expected an application action")
        with self.turns(key).turn():
            version, program = self.current()
            old, state, sequence = self.stored(key)
            if old != version:
                state = live.transition(program, state, ["migrate"], self.timeout, self.confine)
            state = live.transition(program, state, [action, *words], self.timeout, self.confine)
            state, effects = self.split(state)
            self.fault("ran")
            with self.transaction() as db:
                # Another process that wrote this key meanwhile must not be overwritten.
                found = db.execute("SELECT sequence FROM keys WHERE key=?", (key,)).fetchone()
                if (found[0] if found else 0) != sequence:
                    raise ValueError("the key changed under this request, nothing written")
                db.execute("INSERT OR REPLACE INTO keys VALUES (?,?,?,?)",
                           (key, version, state, sequence + 1))
                db.executemany("INSERT INTO effects(key,version,payload,status) VALUES (?,?,?,'pending')",
                               [(key, version, payload) for payload in effects])
                self.fault("committing")
            self.fault("committed")
            return version, state

    def split(self, output):
        """The next state and the effects that an action asked for."""
        if not self.effects:
            return output, []
        value = json.loads(output)
        if not (isinstance(value, dict) and set(value) == {"state", "effects"}
                and isinstance(value["effects"], list)
                and all(isinstance(item, str) for item in value["effects"])):
            raise ValueError('expected {"state":..,"effects":[text,..]}')
        return live.encode(value["state"]), value["effects"]

    def trial(self, program, key, action, *words):
        """What another executable would do with this key. Writes and sends nothing."""
        _, state, _ = self.stored(key)
        code = Path(program).read_bytes()
        state = live.transition(code, state, ["migrate"], self.timeout, self.confine)
        return self.split(live.transition(code, state, [action, *words], self.timeout, self.confine))

    def journal(self):
        with self.transaction() as db:
            return db.execute("SELECT id,key,version,payload,status,why FROM effects ORDER BY id").fetchall()

    def mark(self, number, status, why=None):
        with self.transaction() as db:
            db.execute("UPDATE effects SET status=?, why=? WHERE id=?", (status, why, number))

    def doubt(self, why):
        """Nobody knows whether an unconfirmed effect arrived: only the owner may repeat it."""
        with self.transaction() as db:
            db.execute("UPDATE effects SET status='review', why=? WHERE status='sending'", (why,))

    def claim(self, number):
        """Mark an effect as being sent, unless it has to wait for the owner."""
        with self.transaction() as db:
            version, status = db.execute("SELECT version,status FROM effects WHERE id=?", (number,)).fetchone()
            if status == "pending" and not db.execute(
                    "SELECT 1 FROM active WHERE version=?", (version,)).fetchone():
                # Rolled back since it was queued, and not yet released by the owner.
                db.execute("UPDATE effects SET status='review', why='its version was rolled back' "
                           "WHERE id=?", (number,))
            elif status in ("pending", "approved"):
                db.execute("UPDATE effects SET status='sending', why=NULL WHERE id=?", (number,))
                return True
        return False

    def dispatch(self, sink, checkpoint=lambda stage, number: None):
        """Send what is pending, in order. An effect in review holds back its key."""
        with self.sending:
            self.doubt("an earlier dispatch failed before confirming")
            held = set()
            for number, key, _, payload, status, _ in self.journal():
                if status == "done" or key in held:
                    continue
                checkpoint("before-send", number)
                if not self.claim(number):
                    held.add(key)
                    continue
                sink(number, payload)
                checkpoint("before-confirm", number)
                self.mark(number, "done")

    def decide(self, number, decision):
        """The owner's answer about an effect in review: "resend" or "done"."""
        with self.transaction() as db:
            row = db.execute("SELECT status FROM effects WHERE id=?", (number,)).fetchone()
            if row is None or row[0] != "review" or decision not in ("resend", "done"):
                raise ValueError('only an effect in review can be decided, as "resend" or "done"')
            status = "approved" if decision == "resend" else "done"
            db.execute("UPDATE effects SET status=?, why=NULL WHERE id=?", (status, number))


def receipts(path):
    """An inert sink: one line per effect in a local file."""
    def send(number, payload):
        with open(path, "a", encoding="utf-8") as out:
            out.write(json.dumps({"id": number, "payload": payload}) + "\n")
            out.flush()
            os.fsync(out.fileno())
    return send
