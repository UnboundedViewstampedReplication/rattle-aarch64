# SPDX-License-Identifier: Apache-2.0
"""Private per-crate proof records. Only the compiler may issue a verdict."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile
import time

from proof_inputs import tracked


SUFFIXES = ("interface", "rtc", "contracts", "contracts.below", "contracts.layouts",
            "contracts.records", "theorem", "typing")


def identity(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def digest(path):
    if not stat.S_ISREG(path.stat().st_mode):
        raise ValueError(f"not a regular input: {path}")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def environment(compiler, share):
    logic = share / "logic"
    files = [compiler, compiler.with_name("antt-core"), share / "host/Lib.antt",
             *sorted((share / "host").glob("*.py"))]
    for path in sorted(logic.rglob("*")):
        if path.is_symlink():
            raise ValueError("unexpected symlink in logic inputs")
        if not path.is_dir():
            files.append(path)
    return identity([(str(path), digest(path)) for path in files])


def closure(folder, work, name, pins):
    """Use the compiler's input lists, including included text and absent rival modules."""
    files, missing = set(), set()
    for extension in ("contracts", "theorem"):
        read, rivals = tracked(folder / f"{name}.{extension}", pins)
        files.update(read)
        missing.update(rivals)
    if any((work / path).is_file() for path in missing):
        raise ValueError("a second module file appeared")
    return identity([[(path, digest(work / path)) for path in sorted(files)], sorted(missing)])


def private(folder):
    info = folder.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError(f"expected a private, user-owned directory: {folder}")


def directory():
    root = os.environ.get("RATTLE_PROOF_CACHE")
    if root == "off":
        return None
    root = Path(root) if root else Path.home() / "Library/Caches/rattle/proofs"
    if not root.is_absolute():
        raise ValueError("RATTLE_PROOF_CACHE must be absolute or off")
    for folder in (root, root / "v1"):
        folder.mkdir(parents=True, mode=0o700, exist_ok=True)
        private(folder)
    return root / "v1"


def within(command, crates):
    """A command as it enters the key: of the library names, only those of this crate and below it.

    A job names every library crate that it holds. The others change nothing for this one."""
    words = list(map(str, command))
    at = words.index("--library-crates") + 1
    words[at] = ",".join(n for n in words[at].split(",") if n in crates)
    return words


def note(event, name, detail=""):
    print(f"Proof cache {event} {name} {detail}".rstrip(), file=sys.stderr, flush=True)


class Cache:
    def __init__(self, root, compiler, share, work, run=None):
        self.root, self.work = root, work
        # The run that proves a record is named in it, and keeps the credit when others reuse it.
        self.run = run or os.environ.get("RATTLE_PROOF_RUN") or f"{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}-{os.getpid()}"
        self.reused, self.proved, self.under, self.steps = {}, [], {}, {}
        self.context = environment(compiler, share)
        self.pins = (share / "logic/hashes").read_bytes()
        self.keys = {}
        self.pending = []

    def recipe(self, name, deps, commands, policy):
        parents = [(dep, self.keys[dep]) for dep in deps]
        crates = self.under[name]
        return identity([self.context, parents, [within(cmd, crates) for cmd in commands],
                         digest(policy) if policy else None])

    def record(self, folder, name, recipe):
        files = {ext: digest(folder / f"{name}.{ext}") for ext in SUFFIXES}
        inputs = closure(folder, self.work, name, self.pins)
        return {"recipe": recipe, "inputs": inputs, "outputs": files}

    def restore(self, entry, name, recipe):
        private(entry)
        paths = [entry / f"{name}.{ext}" for ext in SUFFIXES]
        manifest = entry / "record.json"
        if set(entry.iterdir()) != {*paths, manifest} or any(
                not stat.S_ISREG(p.lstat().st_mode) for p in [*paths, manifest]):
            raise ValueError("damaged record layout")
        if manifest.stat().st_size > 8192:
            raise ValueError("invalid proof manifest")
        record = json.loads(manifest.read_bytes())
        origin = record.pop("run", "unknown") if isinstance(record, dict) else None
        if not isinstance(record, dict) or record.get("recipe") != recipe:
            raise ValueError("dependency or options changed")
        # Work only on private copies. A crash or bad digest cannot leave
        # part of a crate's cached outputs in the active compiler directory.
        with tempfile.TemporaryDirectory(dir=self.work) as tmp:
            copy = Path(tmp)
            for path in paths:
                shutil.copyfile(path, copy / path.name)
            if self.record(copy, name, recipe) != record:
                raise ValueError("inputs or artifacts changed")
            for path in paths:
                (copy / path.name).rename(self.work / path.name)
        return record, origin

    def dependency(self, name, source, deps, commands, policy, run):
        entry = self.root / identity([name, str(source)])
        if any(dep not in self.keys for dep in deps):
            run(commands)
            return
        self.under[name] = {name}.union(*(self.under[dep] for dep in deps))
        self.steps[name] = len(commands)
        recipe = self.recipe(name, deps, commands, policy)
        if os.path.lexists(entry):
            try:
                record, origin = self.restore(entry, name, recipe)
            except (OSError, ValueError, RecursionError) as error:
                note("rejected", name, str(error))
            else:
                self.keys[name] = identity(record)
                self.reused[name] = origin
                note("hit", name, f"proved by {origin}")
                return
        note("miss", name)
        self.proved.append(name)
        run(commands)
        try:
            record = self.record(self.work, name, recipe)
        except (OSError, ValueError) as error:
            note("skipped", name, str(error))
            return
        self.keys[name] = identity(record)
        self.pending.append((entry, name, record))

    def summary(self):
        kept = sum(self.steps[name] for name in self.reused)
        origins = ", ".join(f"{name} by {run}" for name, run in self.reused.items())
        note("reused", f"{len(self.reused)} of {len(self.reused) + len(self.proved)} crates, {kept} steps",
             f"({origins})" if origins else "")

    def publish(self):
        # Install only complete records from a successful program verdict.
        for entry, name, record in self.pending:
            try:
                with tempfile.TemporaryDirectory(dir=self.root) as tmp:
                    staged = Path(tmp) / "new"
                    staged.mkdir(mode=0o700)
                    for ext in SUFFIXES:
                        file = f"{name}.{ext}"
                        shutil.copyfile(self.work / file, staged / file)
                    (staged / "record.json").write_text(json.dumps({**record, "run": self.run}, sort_keys=True))
                    with (self.root / ".lock").open("a") as lock:
                        fcntl.flock(lock, fcntl.LOCK_EX)
                        if os.path.lexists(entry):
                            private(entry)
                            entry.rename(Path(tmp) / "old")
                        staged.rename(entry)
            except (OSError, ValueError) as error:
                note("skipped", name, str(error))
