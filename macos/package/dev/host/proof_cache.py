# SPDX-License-Identifier: Apache-2.0
"""Per-crate proof records, the user's own and a kit's. Only the compiler may issue a verdict."""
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
import zlib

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
    """The same for every place that a kit is installed in: names within it, and digests."""
    logic = share / "logic"
    files = [share / "host/Lib.antt", *sorted((share / "host").glob("*.py"))]
    for path in sorted(logic.rglob("*")):
        if path.is_symlink():
            raise ValueError("unexpected symlink in logic inputs")
        if not path.is_dir():
            files.append(path)
    binaries = [compiler, compiler.with_name("antt-core")]
    return identity([(path.name, digest(path)) for path in binaries]
                    + [(path.relative_to(share).as_posix(), digest(path)) for path in files])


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


def portable(command):
    """A command's words, with the compiler by its name: its digest is in the context."""
    return [Path(command[0]).name, *map(str, command[1:])]


def within(command, crates):
    """A command as it enters the key: of the library names, only those of this crate and below it.

    A job names every library crate that it holds. The others change nothing for this one."""
    words = portable(command)
    at = words.index("--library-crates") + 1
    words[at] = ",".join(n for n in words[at].split(",") if n in crates)
    return words


def note(event, name, detail=""):
    print(f"Proof cache {event} {name} {detail}".rstrip(), file=sys.stderr, flush=True)


def tree(folder):
    """The digest of each file below `folder`, which may hold nothing but files and folders."""
    files = {}
    for root, folders, names in os.walk(folder, onerror=raised):
        for name in (*folders, *names):
            path = Path(root) / name
            mode = path.lstat().st_mode
            if stat.S_ISREG(mode):
                files[path.relative_to(folder).as_posix()] = digest(path)
            elif not stat.S_ISDIR(mode):
                raise ValueError(f"not a regular input: {path}")
    return files


def raised(error):
    raise error


def unpack(source, target):
    """Copy a record's file. A name ending .z holds the zlib stream of the file without it.

    A kit stores its records so. Every digest is of the file as the compiler reads it."""
    source, target = Path(source), Path(target)
    if source.suffix != ".z":
        shutil.copyfile(source, target)
        return
    stream = zlib.decompressobj()
    with source.open("rb") as read, target.with_suffix("").open("xb") as write:
        try:
            while chunk := read.read(1 << 20):
                write.write(stream.decompress(chunk))
            write.write(stream.flush())
        except zlib.error as error:
            raise ValueError(f"damaged compressed file: {source}: {error}") from None
    if not stream.eof or stream.unused_data:
        raise ValueError(f"damaged compressed file: {source}")


# The crates of the release's own library, which a program doesn't prove.
LIBRARIES = ("core", "os", "access", "global", "alloc", "heap", "std")


class NotProved(Exception):
    """A library's proof record is missing or isn't this kit's, and the command may not make it."""


class Cache:
    def __init__(self, root, compiler, share, work, run=None, reuse_only=False):
        self.root, self.work = root, work
        # Stop at the first library that has no record, instead of proving it.
        self.reuse_only = reuse_only
        # A kit may carry records, filled when it was packed. Nothing writes there.
        self.shipped = share / "proofs/v1"
        # The run that proves a record is named in it, and keeps the credit when others reuse it.
        self.run = run or os.environ.get("RATTLE_PROOF_RUN") or f"{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}-{os.getpid()}"
        self.reused, self.proved, self.under, self.steps = {}, [], {}, {}
        self.context = environment(compiler, share)
        self.pins = (share / "logic/hashes").read_bytes()
        self.keys = {}
        self.pending = []
        self.checked = None  # the logic step's folder and record, to be kept

    def logic(self, command, folder, run):
        """The output of the logic step: kept and reused whole, by every program.

        The step reads the logic libraries alone, which are part of the context with the compiler,
        antt-core and these scripts. The crate that the job names changes nothing for it."""
        words = portable(command)
        for option in ("--crate-name", "--library-crates"):
            words[words.index(option) + 1] = ""
        recipe = identity(["logic", self.context, words])
        entry = self.root / identity(["logic"])
        found = self.find("logic", entry.name, lambda kept: self.restore_logic(kept, folder, recipe))
        if found is not None:
            note("hit", "logic", f"checked by {found}")
            return
        if self.reuse_only:
            raise NotProved("logic")
        note("miss", "logic")
        run([command])
        self.checked = (entry, folder, {"recipe": recipe, "outputs": tree(folder)})

    def find(self, name, key, restore):
        """The first record under `key` that `restore` takes: the user's own, then the kit's."""
        for root in (self.root, self.shipped):
            entry = root / key
            if not os.path.lexists(entry):
                continue
            try:
                if root == self.root:
                    private(entry)
                elif not stat.S_ISDIR(entry.lstat().st_mode):
                    raise ValueError(f"expected a directory: {entry}")
                return restore(entry)
            except (OSError, ValueError, RecursionError) as error:
                note("rejected", name, str(error))
        return None

    def restore_logic(self, entry, folder, recipe):
        manifest, kept = entry / "record.json", entry / "tree"
        if set(entry.iterdir()) != {manifest, kept} or not stat.S_ISREG(manifest.lstat().st_mode):
            raise ValueError("damaged record layout")
        if manifest.stat().st_size > 1 << 22:
            raise ValueError("invalid proof manifest")
        record = json.loads(manifest.read_bytes())
        origin = record.pop("run", "unknown") if isinstance(record, dict) else None
        if not isinstance(record, dict) or record.get("recipe") != recipe:
            raise ValueError("compiler, libraries or options changed")
        # The copy is what gets hashed, and what the compiler then reads.
        with tempfile.TemporaryDirectory(dir=self.work) as tmp:
            copy = Path(tmp) / "tree"
            shutil.copytree(kept, copy, symlinks=True, copy_function=unpack)
            if tree(copy) != record.get("outputs"):
                raise ValueError("inputs or artifacts changed")
            copy.rename(folder)
        return origin

    def install(self, entry, write):
        """Puts the folder that `write` fills in the place of `entry`, whole or not at all."""
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            staged = Path(tmp) / "new"
            staged.mkdir(mode=0o700)
            write(staged)
            with (self.root / ".lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                if os.path.lexists(entry):
                    private(entry)
                    entry.rename(Path(tmp) / "old")
                staged.rename(entry)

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
        paths = [entry / f"{name}.{ext}" for ext in SUFFIXES]
        manifest = entry / "record.json"
        stored = [p if os.path.lexists(p) else p.with_name(p.name + ".z") for p in paths]
        if set(entry.iterdir()) != {*stored, manifest} or any(
                not stat.S_ISREG(p.lstat().st_mode) for p in [*stored, manifest]):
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
            for path in stored:
                unpack(path, copy / path.name)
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
        found = self.find(name, entry.name, lambda kept: self.restore(kept, name, recipe))
        if found is not None:
            record, origin = found
            self.keys[name] = identity(record)
            self.reused[name] = origin
            note("hit", name, f"proved by {origin}")
            return
        if self.reuse_only and name in LIBRARIES:
            raise NotProved(name)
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
        if self.checked is not None:
            entry, folder, record = self.checked

            def write(staged):
                shutil.copytree(folder, staged / "tree", symlinks=True)
                (staged / "record.json").write_text(json.dumps({**record, "run": self.run}, sort_keys=True))

            try:
                self.install(entry, write)
            except (OSError, ValueError) as error:
                note("skipped", "logic", str(error))
        for entry, name, record in self.pending:
            def write(staged):
                for ext in SUFFIXES:
                    file = f"{name}.{ext}"
                    shutil.copyfile(self.work / file, staged / file)
                (staged / "record.json").write_text(json.dumps({**record, "run": self.run}, sort_keys=True))

            try:
                self.install(entry, write)
            except (OSError, ValueError) as error:
                note("skipped", name, str(error))
