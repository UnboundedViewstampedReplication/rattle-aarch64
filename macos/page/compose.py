# SPDX-License-Identifier: Apache-2.0
"""A trial of several editors' built changes together, gated on a proof.

The changes of every contributor are merged onto the source of the active
version and the project's proof.crates is checked. A newer build cancels the
proof in progress. A contributor that does not merge, or that fails the proof,
is left out. What is left becomes active only when the owner approves exactly
that revision, and only once it is proved.
"""
import contextlib
import hashlib
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading

import editors as editing
import live

HERE = Path(__file__).resolve().parent


class Cancelled(Exception):
    pass


def end(process):
    """End a proof with all that it started."""
    # macOS says EPERM for a group whose processes have ended.
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, signal.SIGKILL)


class Composer:
    def __init__(self, app, manifest="proof.crates", timeout=3600):
        self.app, self.manifest, self.timeout = app, manifest, timeout
        self.ready = threading.Condition()
        self.members, self.removed = {}, {}
        self.bases = {}  # what an editor's next change is counted from, after an approval
        self.revision, self.status, self.tree, self.base = 0, "empty", None, None
        self.proof, self.verdicts, self.cancelled, self.failure = None, {}, 0, None
        self.thread = None

    def submit(self, name):
        """An editor built: its change joins the trial, and older proofs are void."""
        with self.ready:
            self.members.pop(name, None)  # The newest comes last.
            base = self.bases.get(name) or self.app.editors.base(name)
            self.members[name] = (base, self.app.editors.built[name])
            self.removed.pop(name, None)
            self.changed()

    def changed(self):
        self.revision += 1
        self.status, self.tree = "proving" if self.members else "empty", None
        if self.proof is not None:
            end(self.proof)  # Our own proof, now obsolete.
            self.cancelled += 1
            self.proof = None
        if self.thread is None:
            self.thread = threading.Thread(target=self.work, daemon=True)
            self.thread.start()
        self.ready.notify_all()

    def report(self):
        with self.ready:
            return {"revision": self.revision, "status": self.status, "members": list(self.members),
                    "removed": dict(self.removed), "cancelled_proofs": self.cancelled, "failure": self.failure}

    def active(self):
        """The active version and the source it was built from."""
        version = self.app.current_version()
        rows = self.app.database_rows("SELECT s.path,s.text FROM sources s JOIN versions v "
                                      "ON v.digest=s.digest WHERE v.id=?", (version,))
        return version, dict(rows)

    def merged(self, source, members):
        tree = dict(source)
        for name, (base, built) in members:
            added = dict(tree)
            try:
                for path, text in built.items():
                    old, mine = base.get(path), added.get(path)
                    if text == old or text == mine:
                        continue
                    if mine != old:
                        if mine is None or old is None:
                            raise ValueError(f"{path} was added or removed on both sides")
                        text = editing.merge(mine, old, text, path)
                    added[path] = text
            except ValueError as error:
                self.leave_out(name, str(error))
                continue
            tree = added
        return tree

    def leave_out(self, name, why):
        with self.ready:
            self.members.pop(name, None)
            self.removed[name] = why

    def proves(self, revision, tree):
        """Whether the tree has a verdict. Remembered, so that nothing is proved twice."""
        digest = hashlib.sha256(repr(sorted(tree.items())).encode()).hexdigest()
        if digest in self.verdicts:
            return self.verdicts[digest]
        with tempfile.TemporaryDirectory(prefix="rattle-trial-") as work:
            write(Path(work), tree)
            with tempfile.TemporaryFile() as log:
                with self.ready:
                    if revision != self.revision:
                        raise Cancelled
                    process = self.proof = subprocess.Popen(
                        [sys.executable, "-B", str(HERE / "prove.py"), self.app.native,
                         str(Path(work) / self.manifest)],
                        stdout=log, stderr=log, start_new_session=True)
                late = False
                try:
                    status = process.wait(self.timeout)
                except subprocess.TimeoutExpired:
                    end(process)
                    status, late = process.wait(), True
                with self.ready:
                    if revision != self.revision:
                        raise Cancelled
                    self.proof = None
                if late:  # No verdict, so nobody's change is at fault.
                    raise ValueError(f"the proof took more than {self.timeout} seconds")
                log.seek(0)
                if status:
                    self.failure = log.read().decode("utf-8", "replace")[-3000:]
        self.verdicts[digest] = not status
        return not status

    def work(self):
        done = 0
        while not self.app.stop.is_set():
            with self.ready:
                if done == self.revision:
                    self.ready.wait(1)
                    continue
                revision = done = self.revision
            try:
                self.compose(revision)
            except Cancelled:
                pass
            except live.ERRORS as error:
                with self.ready:
                    if revision == self.revision:
                        self.status, self.failure = "failed", str(error)

    def compose(self, revision):
        base, source = self.active()
        while True:
            with self.ready:
                members = list(self.members.items())
            tree = self.merged(source, members)
            members = [(n, m) for n, m in members if n in self.members]
            if not members:
                result, tree = "empty", None
                break
            if self.proves(revision, tree):
                result = "proved"
                break
            alone = [n for n, m in members if not self.proves(revision, self.merged(source, [(n, m)]))]
            # If each passes alone, the newest is the one that does not fit.
            for name in alone or [members[-1][0]]:
                self.leave_out(name, "the proof fails with its change" if alone
                               else "the proof fails when combined with the others")
        with self.ready:
            if revision == self.revision:
                self.status, self.tree, self.base = result, tree, base

    def approve(self, revision):
        """The owner's word on one proved revision: build it and make it active."""
        with self.ready:
            if revision != self.revision:
                raise ValueError("the trial has changed since, look again")
            if self.status != "proved":
                raise ValueError(f"nothing to activate while the trial is {self.status}")
            tree, base = self.tree, self.base
            if base != self.app.current_version():
                self.changed()
                raise ValueError("another version became active, proving again")
            self.status = "activating"
        try:
            with tempfile.TemporaryDirectory(prefix="rattle-approved-") as work:
                write(Path(work), tree)
                source = Path(work) / self.app.source.name
                digest = live.fingerprint(source)
                live.build(self.app.arguments("build", source=source,
                                              within=lambda db: self.app.record(db, digest, tree)),
                           digest, self.app.commit)
        except live.ERRORS:
            with self.ready:
                self.status = "proved"
            raise
        with self.ready:
            self.bases.update({name: built for name, (_, built) in self.members.items()})
            self.members, self.tree, self.status = {}, None, "empty"
            self.revision += 1


def write(folder, tree):
    for path, text in tree.items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_text(text, encoding="utf-8")
