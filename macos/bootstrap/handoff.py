#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Produce or check the fixed set of files crossing from Linux to macOS."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from build import HERE, LIB_FILES, compile_project, cross, run

HELLO = HERE.parent / "hello.rt"
EXPECTED = b"Hello from ARM64\n"
FILES = ("bootstrap.s", "hello.s", "hello.rt", "inputs.txt", *("lib/" + f for f in LIB_FILES))


def digest(path):
    if path.is_symlink() or not path.is_file() or not path.stat().st_size:
        raise ValueError(f"missing, empty or non-regular file: {path}")
    sha = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def checksums(root):
    return "".join(f"{digest(root / name)}  {name}\n" for name in FILES)


def verify(root):
    if (root / "lib").is_symlink() or (root / "SHA256SUMS").is_symlink():
        raise ValueError("unexpected symlink in handoff")
    if (root / "SHA256SUMS").read_text() != checksums(root):
        raise ValueError("handoff contents do not match SHA256SUMS")
    if digest(root / "hello.rt") != digest(HELLO):
        raise ValueError("hello.rt differs from this checkout")
    for image in ("bootstrap.s", "hello.s"):
        cross.check_image(root / image)


def check_hello(path):
    result = run(path, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.stdout != EXPECTED or result.stderr:
        raise ValueError(f"{path}: unexpected stdout or stderr {result.stdout!r} {result.stderr!r}")


def produce(stage, dest, seed):
    if dest.exists() or dest.is_symlink():
        raise ValueError(f"choose a new output directory, found {dest}")
    compiler = stage / "bootstrap"
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        root = Path(tmp) / "handoff"
        library = root / "lib"
        library.mkdir(parents=True)
        for name in LIB_FILES:
            shutil.copyfile(stage / name, library / name)
        shutil.copyfile(stage / "bootstrap.link", root / "bootstrap.s")
        shutil.copyfile(HELLO, root / "hello.rt")
        (root / "inputs.txt").write_text(
            f"{digest(seed)}  initial-linux-compiler\n{digest(compiler)}  rebuilt-linux-bootstrap\n")
        # Use distinct work directories so neither run can consume stale outputs.
        for linux in (True, False):
            work = Path(tmp) / ("linux" if linux else "mac")
            work.mkdir()
            image = work / "hello" if linux else root / "hello.s"
            compile_project(compiler, library, root / "hello.rt", work, image, linux=linux)
            if linux:
                check_hello(image)
        (root / "SHA256SUMS").write_text(checksums(root))
        verify(root)
        root.rename(dest)
    print("PASS Linux bootstrap compiled and ran hello, emitted Mac assembly")
    print(f"Handoff {dest} (SHA256SUMS sha256 {digest(dest / 'SHA256SUMS')})")


if __name__ == "__main__":
    produce(*(Path(path).resolve() for path in sys.argv[1:]))
