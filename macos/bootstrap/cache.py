# SPDX-License-Identifier: Apache-2.0
"""Private, content-addressed baseline crate cache. Trust its owner as the compiler.

Each entry contains one crate's complete intermediate files. SHA-256 detects
damage and misplaced entries, not a malicious writer. The final link always runs.
"""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import struct
import sys
import tempfile
import time


def identity(value):
    return hashlib.sha256(json.dumps(value, separators=(",", ":")).encode()).hexdigest()


def read(path):
    # Never follow a cache entry, source file or tool symlink. Nonblocking
    # avoids hanging if another process replaces a plain file with a FIFO.
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError(f"expected a regular file: {path}")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise ValueError(f"expected a regular file: {path}")
        return f.read()


def tree(directory):
    for path in sorted(directory.iterdir()):
        if path.is_symlink():
            raise ValueError(f"unexpected symlink in source tree: {path}")
        if path.is_dir():
            yield from tree(path)
        else:
            yield path


def location(directory, source, prefix):
    if directory.is_symlink():
        raise ValueError("the cache directory must not be a symlink")
    directory = directory.resolve()
    for path in (source.parent.resolve(), prefix.resolve()):
        if path == directory or path in directory.parents:
            raise ValueError("keep the cache outside the project and compiler directories")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    return directory


class Cache:
    def __init__(self, directory, source, units, compiler, library, lib_files, work):
        self.directory = directory
        self.source = source
        self.roots = sorted({root.parent for _, root, _ in units})
        self.tools = {"bin/rattle-bootstrap": compiler}
        self.tools.update({"lib/" + name: library / name for name in lib_files})
        self.inputs = self.snapshot(work)
        self.tool_id = identity([(name, self.inputs[name]) for name in self.tools])
        self.keys = {}

    def snapshot(self, work=None):
        """Hash exactly the bytes the compiler will see, keeping relative paths.

        The driver permits arbitrary include_str! files under each crate root.
        Hash whole root directories, even if an adjacent file isn't used.
        """
        # Resolve manifest-selected directories, keeping their logical paths in
        # the snapshot. Never follow links encountered while scanning a crate.
        base = self.source.parent
        files = self.tools.copy()
        sources = {Path(self.source.name): self.source}
        for root in self.roots:
            physical = (base / root).resolve(strict=True)
            if not physical.is_relative_to(base):
                raise ValueError(f"crate directory outside the project: {root}")
            for path in tree(physical):
                sources[root / path.relative_to(physical)] = path
        for relative, path in sorted(sources.items()):
            files["src/" + str(relative)] = path
        hashes = {}
        for name, path in files.items():
            data = read(path)
            hashes[name] = hashlib.sha256(data).hexdigest()
            if work:
                dst = work / name
                dst.parent.mkdir(exist_ok=True, parents=True)
                with dst.open("xb") as f:
                    f.write(data)
                if name == "bin/rattle-bootstrap":
                    dst.chmod(0o700)
        return hashes

    def check(self):
        if self.snapshot() != self.inputs:
            raise ValueError("build inputs changed during compilation")

    def key(self, name, root, deps, flags):
        folder = Path("src") / root.parent
        source = [(k, v) for k, v in self.inputs.items() if folder in Path(k).parents]
        parents = [(d, self.keys.get(d, self.tool_id)) for d in deps]
        key = identity(["baseline-v1", self.tool_id, flags, name, str(root), source, parents])
        self.keys[name] = key
        return key

    @contextmanager
    def lock(self, name, key, cancelled):
        """Keep the inode between builds. Only the kernel lock denotes ownership."""
        locks = self.directory / ".locks"
        locks.mkdir(mode=0o700, exist_ok=True)
        if locks.is_symlink():
            raise ValueError(f"unexpected cache lock symlink: {locks}")
        path = locks / key
        fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError(f"expected a regular lock file: {path}")
            start = report = time.monotonic()
            while True:
                if cancelled.is_set():
                    raise KeyboardInterrupt
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    now = time.monotonic()
                    if now >= report:
                        pid = os.pread(fd, 24, 0)
                        owner = int(pid) if pid.isdigit() else "unknown"
                        print(f"cache: waiting for {name} lock {path} (pid {owner}, "
                              f"{now - start:.1f}s elapsed, Ctrl+C to cancel)",
                              file=sys.stderr, flush=True)
                        report = now + 1
                    cancelled.wait(0.05)
            os.ftruncate(fd, 0)
            os.write(fd, str(os.getpid()).encode())
            yield
        finally:
            os.close(fd)

    def restore(self, key, outputs):
        try:
            entry = read(self.directory / key)
        except FileNotFoundError:
            return False
        digest = hashlib.sha256(key.encode())
        body = memoryview(entry)[32:]
        digest.update(body)
        header = struct.Struct(">" + "Q" * len(outputs))
        if digest.digest() != entry[:32] or len(body) < header.size:
            return False
        lengths = header.unpack_from(body)
        if not all(lengths) or header.size + sum(lengths) != len(body):
            return False
        pos = header.size
        for path, length in zip(outputs, lengths):
            with path.open("xb") as f:
                f.write(body[pos:pos + length])
            pos += length
        return True

    def publish(self, key, outputs):
        # One rename publishes the entire set, including for lock-free readers.
        parts = [read(path) for path in outputs]
        header = struct.pack(">" + "Q" * len(parts), *map(len, parts))
        digest = hashlib.sha256(key.encode())
        digest.update(header)
        for part in parts:
            digest.update(part)
        # The scratch folder may live on a different volume than the cache.
        with tempfile.TemporaryDirectory(dir=self.directory) as tmp:
            with tempfile.NamedTemporaryFile(dir=tmp, delete=False) as f:
                f.write(digest.digest())
                f.write(header)
                for part in parts:
                    f.write(part)
                f.flush()
                os.fsync(f.fileno())
            os.replace(f.name, self.directory / key)
