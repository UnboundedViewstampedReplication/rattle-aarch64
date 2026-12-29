#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the installed kit's libraries once and pack the proof records for a release.

  python3 proofs.py PREFIX OUTPUT.tar.xz [--source PROGRAM]

PROGRAM is checked with PREFIX/bin/rattle-mac, by default one that uses std and so every library
crate. The archive holds share/rattle/proofs, to unpack over an install prefix. It is written only
after a copy of PREFIX that carries it, with no records of the user's own, has proved no library
crate and not run the logic step.
"""
import argparse
import os
from pathlib import Path
import re
import resource
import subprocess
import sys
import tarfile
import tempfile
import time

HELLO = 'fn main() { println!("Hello from ARM64"); }\n'


def check(prefix, source, cache, work, output):
    """Run a checked build. Returns what it printed about its records."""
    env = dict(os.environ, RATTLE_PROOF_CACHE=str(cache), RATTLE_PROOF_RUN="packing")
    done = subprocess.run([prefix / "bin/rattle-mac", source, "--prove", "-o", work / output], cwd=work, env=env,
                          stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace")
    sys.stderr.write(done.stderr)
    done.check_returncode()
    return [line for line in done.stderr.splitlines() if line.startswith("Proof cache ")]


def size(folder):
    return sum(path.stat().st_size for path in folder.rglob("*") if path.is_file())


def owned_by_nobody(entry):
    entry.uid = entry.gid = entry.mtime = 0
    entry.uname = entry.gname = ""
    return entry


def pack(prefix, output, source=None):
    if output.exists() or output.is_symlink():
        raise ValueError(f"choose a new output file: {output}")
    if (prefix / "share/rattle/proofs").exists():
        raise ValueError("the kit has proof records already, so they would not be proved again")
    start = time.monotonic()
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp).resolve()
        if source is None:
            source = work / "hello.rt"
            source.write_text(HELLO)
        filled = work / "filled"
        check(prefix, source, filled, work, "first")
        records = filled / "v1"
        archive = work / "proofs.tar.xz"
        with tarfile.open(archive, "x:xz", preset=2) as tar:
            for path in sorted(records.iterdir()):
                if path.is_dir():
                    tar.add(path, f"share/rattle/proofs/v1/{path.name}", filter=owned_by_nobody)
        moved = work / "moved"
        subprocess.run(["/bin/cp", "-cR", prefix, moved], check=True)
        with tarfile.open(archive) as tar:
            tar.extractall(moved, filter="data")
        lines = check(moved, source, work / "empty", work, "second")
        counts = [m for line in lines if (m := re.match(r"Proof cache reused (\d+) of (\d+) crates", line))]
        if (len(counts) != 1 or counts[0][1] != counts[0][2] or counts[0][1] == "0"
                or not any(line.startswith("Proof cache hit logic ") for line in lines)):
            raise ValueError("a moved kit did not take every library record; no archive written")
        os.link(archive, output)
        cpu = resource.getrusage(resource.RUSAGE_CHILDREN)
        print(f"{output.name}: {output.stat().st_size} bytes, {size(records)} unpacked; "
              f"{counts[0][1]} crates and the logic libraries; "
              f"{time.monotonic() - start:.0f} s, {cpu.ru_utime + cpu.ru_stime:.0f} s CPU")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("prefix", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--source", type=Path, help="a .rt or .crates program to check")
    args = cli.parse_args()
    pack(args.prefix.resolve(strict=True), args.output.absolute(),
         args.source and args.source.resolve(strict=True))
