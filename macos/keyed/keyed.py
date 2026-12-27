#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""One state per key, a version switch that waits for nobody.

A request runs outside any database transaction, on the version that was
current when its turn came, and its key takes one request at a time in the
order of arrival. A switch or a rollback only changes the current version.
Each key is migrated by that version's "migrate" at its next turn, so a key
that is busy finishes on the old one first. Programs follow macos/live.py.
"""
from contextlib import closing, contextmanager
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

    def __init__(self, database, timeout=5):
        self.database, self.timeout = Path(database), timeout
        self.keys, self.guard = {}, threading.Lock()
        self.database.touch(mode=0o600, exist_ok=True)
        with self.transaction() as db:
            db.execute("CREATE TABLE IF NOT EXISTS versions "
                       "(id INTEGER PRIMARY KEY AUTOINCREMENT, program BLOB NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS active (position INTEGER PRIMARY KEY, version INTEGER)")
            db.execute("CREATE TABLE IF NOT EXISTS keys "
                       "(key TEXT PRIMARY KEY, version INTEGER, state TEXT, sequence INTEGER)")

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(str(self.database), timeout=30)) as db, db:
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
        return version

    def rollback(self):
        with self.transaction() as db:
            rows = db.execute("SELECT position,version FROM active ORDER BY position DESC LIMIT 2").fetchall()
            if len(rows) < 2:
                raise ValueError("no older version")
            db.execute("DELETE FROM active WHERE position=?", (rows[0][0],))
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
                state = live.transition(program, state, ["migrate"], self.timeout)
            state = live.transition(program, state, [action, *words], self.timeout)
            with self.transaction() as db:
                # Another process that wrote this key meanwhile must not be overwritten.
                found = db.execute("SELECT sequence FROM keys WHERE key=?", (key,)).fetchone()
                if (found[0] if found else 0) != sequence:
                    raise ValueError("the key changed under this request, nothing written")
                db.execute("INSERT OR REPLACE INTO keys VALUES (?,?,?,?)",
                           (key, version, state, sequence + 1))
            return version, state
