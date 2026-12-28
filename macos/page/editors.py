# SPDX-License-Identifier: Apache-2.0
"""Editors of a served program, each with its own copy of the source.

An editor changes its copy and asks for a build, which stages a proposal and
nothing more. Only the owner swaps one in, undoes a swap, or writes an editor's
changes back into the owner's files.
"""
from contextlib import suppress
import ctypes
import errno
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile
import threading

import live
import notices

SUFFIXES = (".rt", ".rs", ".crates", ".antt")


class Editors:
    def __init__(self, app, folder=None):
        self.app = app
        root = app.source.parent
        self.folder = Path(folder or root.parent / f"{root.name}.editors").resolve()
        if root == self.folder or root in self.folder.parents:
            raise ValueError("editors' copies have to lie outside the project")
        self.tokens, self.building = {}, {}
        self.built = {}  # the sources of each editor's last successful build
        self.fault = lambda stage: None  # for tests that interrupt

    def base(self, name):
        """What the owner's files held when the editor last got or gave them. Kept from the editor."""
        return dict(self.app.database_rows("SELECT path,text FROM bases WHERE editor=?", (name,)))

    def rebase(self, db, name, texts):
        db.executemany("INSERT OR REPLACE INTO bases VALUES (?,?,?)",
                       [(name, path, text) for path, text in texts.items()])

    def add(self, name):
        """Give a new editor a copy, or one from before a restart a new token for the copy it has."""
        live.identifier(name)
        if name in self.tokens:
            raise ValueError("that editor exists")
        self.app.current_version()  # A first version has to be there.
        # An editor's code runs when it is staged: from now on everything is confined.
        self.app.confine = True
        live.operate(self.app.arguments("status"))
        workspace = self.folder / name
        if not workspace.exists():
            texts = self.app.sources()
            with self.app.writing() as db:
                db.execute("DELETE FROM bases WHERE editor=?", (name,))
                self.rebase(db, name, texts)
            # The folder gets its name when it is complete.
            started = self.folder / f".{name}"
            shutil.rmtree(started, ignore_errors=True)
            for path, text in texts.items():
                (started / path).parent.mkdir(parents=True, exist_ok=True)
                (started / path).write_text(text, encoding="utf-8")
            started.rename(workspace)
        elif not self.base(name):
            raise ValueError(f"{workspace} is there already, and not from this program")
        self.tokens[name] = secrets.token_urlsafe(32)
        self.building[name] = threading.Lock()
        return {"editor": name, "token": self.tokens[name], "workspace": str(workspace)}

    def who(self, token):
        import hmac
        found = [n for n, t in self.tokens.items() if hmac.compare_digest(t.encode(), token.encode())]
        return found[0] if found else None

    def files(self, name):
        """The editor's sources. A link could name any file of the owner, so none is followed."""
        workspace, texts = self.folder / name, {}
        for path in sorted(workspace.rglob("*")):
            if path.is_symlink():
                raise ValueError(f"links are not allowed in an editor's copy: {path.name}")
            if path.suffix in SUFFIXES and path.is_file():
                texts[path.relative_to(workspace).as_posix()] = path.read_text(encoding="utf-8")
        return texts

    def build(self, name):
        with self.building[name]:
            source = self.folder / name / self.app.source.name
            digest, texts = live.fingerprint(source), self.files(name)
            args = self.app.arguments("build", source=source, editor=name,
                                      within=lambda db: self.app.record(db, digest, texts))
            result = live.build(args, digest)
            self.built[name] = texts
            if (self.app.source.parent / self.app.trial.manifest).is_file():
                self.app.trial.submit(name)
            return {"ticket": result["ticket"]}

    def notices(self, name):
        """Changes of others that my changes use. Only text that built is ever shown."""
        try:
            mine = self.files(name)
            notices.declarations(mine)
        except ValueError:
            mine = self.built.get(name, self.base(name))  # My copy is mid-edit.
        found = []
        for other, built in sorted(self.built.items()):
            if other != name:
                found += notices.notices(self.base(name), mine, other, self.base(other), built)
        return found

    def proposals(self):
        current = self.app.current_version()
        rows = self.app.database_rows("SELECT editor,ticket,base FROM proposals WHERE session='main' "
                                      "ORDER BY editor")
        return [{"editor": e, "ticket": t, "stale": b != current} for e, t, b in rows]

    def swap(self, ticket):
        """Activate a proposal on the state as it is now, if no other version came in between."""
        rows = self.app.database_rows("SELECT base,program,digest FROM proposals "
                                      "WHERE session='main' AND ticket=?", (ticket,))
        if not rows:
            raise ValueError("no such proposal")
        base, program, digest = rows[0]
        with tempfile.TemporaryDirectory(prefix="rattle-swap-") as work:
            binary = Path(work) / "app"
            binary.write_bytes(program)
            binary.chmod(0o700)
            with self.app.lock:
                if base != self.app.current_version():
                    raise ValueError("another version came in since this was built, build again")
                live.install(self.app.arguments("load", within=lambda db: db.execute(
                    "DELETE FROM proposals WHERE ticket=?", (ticket,))), binary, digest)

    def reject(self, ticket):
        live.operate(self.app.arguments("reject", ticket=ticket))

    def undo(self):
        with self.app.lock:
            live.operate(self.app.arguments("undo"))

    def keep(self, name):
        """Merge an editor's changes into the owner's files, all of them or none."""
        if name not in self.tokens:
            raise ValueError("no such editor")
        with self.app.files:
            self.finish_keep()
            theirs = self.files(name)
            changes = self.changes(name, theirs)
            # Written down first, so that an interrupted write is finished at the next start.
            with self.app.writing() as db:
                self.rebase(db, name, {path: text for path, text in theirs.items() if path not in changes})
                db.executemany("INSERT INTO writes VALUES (?,?,?,?,?)",
                               [(path, mine, text, name, theirs[path])
                                for path, (mine, text) in changes.items()])
            with suppress(OSError, live.sqlite3.Error):  # The watcher goes on with it.
                self.finish_keep()
        return sorted(changes)

    def changes(self, name, theirs):
        """path -> (the owner's text, the merged text), for each file that has to change."""
        root, base, changes = self.app.source.parent, self.base(name), {}
        for path, text in theirs.items():
            old = base.get(path)
            if text == old:
                continue
            mine = read(root / path)
            if mine == text:
                continue
            if mine != old:
                if mine is None or old is None:
                    raise ValueError(f"{path} was added or removed on both sides, nothing written")
                text = merge(mine, old, text, path)
            if mine != text:
                changes[path] = (mine, text)
        return changes

    def finish_keep(self):
        """Write the files of a keep that was decided, also by a server that is gone."""
        overlaps = []
        for path, mine, text, name, theirs in self.app.database_rows("SELECT * FROM writes ORDER BY path"):
            try:
                self.write(path, mine, text)
                written = {path: theirs}
            except ValueError as error:
                overlaps.append(str(error))
                written = {}
            with self.app.writing() as db:
                self.rebase(db, name, written)
                db.execute("DELETE FROM writes WHERE path=?", (path,))
        if overlaps:
            raise ValueError("; ".join(overlaps))

    def write(self, path, mine, text):
        """Put `text` where the owner had `mine`. A save that comes in between is merged, not lost."""
        target = (self.app.source.parent / path).resolve()
        spare = target.with_name(f".{target.name}.keeping")
        target.parent.mkdir(parents=True, exist_ok=True)
        while True:
            here = read(target)
            if here != text or not spare.exists():
                if here == text:
                    return
                if here != mine:
                    spare.unlink(missing_ok=True)
                    mine, text = here, merge(here or "", mine or "", text, path)
                    self.app.database_rows("UPDATE writes SET before=?, text=? WHERE path=?",
                                           (mine, text, path))
                spare.write_text(text, encoding="utf-8")
                self.fault("keep-written")
                if here is None:
                    with suppress(FileExistsError):
                        os.link(spare, target)
                    continue
                shutil.copymode(target, spare)
                exchange(spare, target)
                self.fault("keep-renamed")
            # What was there until now is in `spare`, also after a crash.
            found, there = read(spare), text
            if found in (mine, text, None):
                spare.unlink(missing_ok=True)
                return
            while True:  # A save came in just before. Put it back, or a later one, and start again.
                exchange(spare, target)
                last = read(spare)
                if last == there:
                    break
                found, there = last, found


def read(path):
    return path.read_text(encoding="utf-8") if path.is_file() else None


def exchange(one, other):
    """Swap two files in one step. Whatever was saved until then is in one of them."""
    library = ctypes.CDLL(None, use_errno=True)
    if library.renamex_np(os.fsencode(one), os.fsencode(other), 2):  # RENAME_SWAP
        if ctypes.get_errno() != errno.ENOTSUP:
            raise OSError(ctypes.get_errno(), f"cannot exchange {one} and {other}")
        os.replace(one, other)  # Such a volume can't tell us of a save in the last moment.


def merge(mine, base, theirs, path):
    with tempfile.TemporaryDirectory(prefix="rattle-merge-") as work:
        files = []
        for name, text in (("mine", mine), ("base", base), ("theirs", theirs)):
            files.append(Path(work) / name)
            files[-1].write_text(text, encoding="utf-8")
        done = subprocess.run(["git", "merge-file", "-p", *map(str, files)],
                              capture_output=True, timeout=30)
    if done.returncode:
        raise ValueError(f"{path}: your save and the editor's change overlap, nothing written")
    return done.stdout.decode("utf-8")
