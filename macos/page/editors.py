# SPDX-License-Identifier: Apache-2.0
"""Editors of a served program, each with its own copy of the source.

An editor changes its copy and asks for a build, which stages a proposal and
nothing more. Only the owner swaps one in, undoes a swap, or writes an editor's
changes back into the owner's files.
"""
from pathlib import Path
import secrets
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
        self.finish_keep()

    def base(self, name):
        """What the owner's files held when the editor last got or gave them. Kept from the editor."""
        return dict(self.app.database_rows("SELECT path,text FROM bases WHERE editor=?", (name,)))

    def rebase(self, name, texts):
        for path, text in texts.items():
            self.app.database_rows("INSERT OR REPLACE INTO bases VALUES (?,?,?)", (name, path, text))

    def add(self, name):
        live.identifier(name)
        if name in self.tokens:
            raise ValueError("that editor exists")
        self.app.current_version()  # A first version has to be there.
        # An editor's code runs when it is staged: from now on everything is confined.
        self.app.confine = True
        live.operate(self.app.arguments("status"))
        workspace = self.folder / name
        workspace.mkdir(parents=True)
        texts = self.app.sources()
        for path, text in texts.items():
            (workspace / path).parent.mkdir(parents=True, exist_ok=True)
            (workspace / path).write_text(text, encoding="utf-8")
        self.rebase(name, texts)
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
            texts = self.files(name)
            source = self.folder / name / self.app.source.name
            digest = live.fingerprint(source)
            args = self.app.arguments("build", source=source, editor=name)
            result = live.build(args, digest)
            self.app.record(digest, texts)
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
                live.install(self.app.arguments("load"), binary, digest)
        self.reject(ticket)

    def reject(self, ticket):
        live.operate(self.app.arguments("reject", ticket=ticket))

    def undo(self):
        with self.app.lock:
            live.operate(self.app.arguments("undo"))

    def keep(self, name):
        """Merge an editor's changes into the owner's files, all of them or none."""
        if name not in self.tokens:
            raise ValueError("no such editor")
        root, base, changes = self.app.source.parent, self.base(name), {}
        theirs = self.files(name)
        for path, text in theirs.items():
            old = base.get(path)
            if text == old:
                continue
            target = root / path
            mine = target.read_text(encoding="utf-8") if target.is_file() else None
            if mine == text:
                continue
            if mine != old:
                if mine is None or old is None:
                    raise ValueError(f"{path} was added or removed on both sides, nothing written")
                text = merge(mine, old, text, path)
            changes[path] = (mine, text)
        for path, (mine, _) in changes.items():
            target = root / path
            if (target.read_text(encoding="utf-8") if target.is_file() else None) != mine:
                raise ValueError(f"{path} was saved while merging, nothing written")
        # Written down first, so that an interrupted write is finished at the next start.
        with self.app.writing() as db:
            db.executemany("INSERT INTO keeping VALUES (?,?,?)",
                           [(path, mine, text) for path, (mine, text) in changes.items()])
        self.finish_keep()
        self.rebase(name, theirs)
        return sorted(changes)

    def finish_keep(self):
        """Write the files of a keep that was decided. A file saved since is left alone."""
        root, saved = self.app.source.parent, []
        for path, mine, text in self.app.database_rows("SELECT path,before,text FROM keeping"):
            target = root / path
            now = target.read_text(encoding="utf-8") if target.is_file() else None
            if now == mine:
                target.parent.mkdir(parents=True, exist_ok=True)
                part = target.with_name(f".{target.name}.keeping")
                part.write_text(text, encoding="utf-8")
                self.fault("keep-written")
                part.replace(target)
                self.fault("keep-renamed")
            elif now != text:
                saved.append(path)
            self.app.database_rows("DELETE FROM keeping WHERE path=?", (path,))
        if saved:
            self.app.problem = f"not written, you saved since: {', '.join(saved)}"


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
