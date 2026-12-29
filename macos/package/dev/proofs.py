#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the installed kit's libraries once and pack the proof records for a release.

  python3 proofs.py PREFIX OUTPUT.tar.xz [--library NAME]... [--records FOLDER]

The program that is checked with PREFIX/bin/rattle-mac is an empty main, so that nothing of its own
can fail the proof. It uses std and so every library crate, or those that --library names. It is
built with --unproved first, which finds a kit that cannot build it in seconds. The records are
filled into FOLDER, by default OUTPUT.tar.xz.records, which stays if a later step fails, and the
same command then goes on from it. A FOLDER that --records names is never removed. The archive
holds the records as they are, for `rattle-mac --install-proofs`. It is written only after a copy of
PREFIX that has installed it, with no records of the user's own, has proved no library crate and not
run the logic step. OUTPUT.tar.xz.sha256 is the line for the kit's share/rattle/proofs.sha256, without
which the kit installs nothing.
"""
import argparse
import json
import os
from pathlib import Path
import re
import resource
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent / "host"))
from install_proofs import MANIFEST, PLACE, sha256  # noqa: E402
from proof_cache import environment  # noqa: E402

PROGRAM = "fn main() {}\n"


def build(prefix, source, work, output, *options, env=None):
    return subprocess.run([prefix / "bin/rattle-mac", source, *options, "-o", work / output], cwd=work, env=env,
                          stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace")


def check(prefix, source, cache, work, output):
    """Run a checked build. Returns what it printed about its records."""
    env = dict(os.environ, RATTLE_PROOF_CACHE=str(cache), RATTLE_PROOF_RUN="packing")
    done = build(prefix, source, work, output, "--prove", env=env)
    sys.stderr.write(done.stderr)
    done.check_returncode()
    return [line for line in done.stderr.splitlines() if line.startswith("Proof cache ")]


def size(folder):
    return sum(path.stat().st_size for path in folder.rglob("*") if path.is_file())


def owned_by_nobody(entry):
    entry.uid = entry.gid = entry.mtime = 0
    entry.uname = entry.gname = ""
    return entry


def manifest(prefix, records):
    """What the installer checks: the kit that made the records, when, and the size of each file."""
    files = {path.relative_to(records).as_posix(): path.stat().st_size
             for path in records.rglob("*") if path.is_file() and path.parent != records}
    context = environment(prefix / "bin/rattle-host", prefix / "share/rattle")
    return {"context": context, "made": int(time.time()), "files": files}


def pack(prefix, output, libraries=(), records=None):
    if output.exists() or output.is_symlink():
        raise ValueError(f"choose a new output file: {output}")
    if (prefix / "share/rattle/proofs").exists():
        raise ValueError("the kit has proof records already, so they would not be proved again")
    named = records is not None
    records = records or output.with_name(output.name + ".records")
    start = time.monotonic()
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp).resolve()
        source = work / "app.rt"
        source.write_text(PROGRAM)
        if libraries:
            source = work / "app.crates"
            source.write_text(f"app app.rt {' '.join(libraries)}\n")
        plain = build(prefix, source, work, "plain", "--unproved")
        sys.stderr.write(plain.stderr)
        plain.check_returncode()
        try:
            check(prefix, source, records, work, "first")
            proved = records / "v1"
            archive = work / "proofs.tar.xz"
            (work / MANIFEST).write_text(json.dumps(manifest(prefix, proved), sort_keys=True))
            with tarfile.open(archive, "x:xz", preset=2) as tar:
                tar.add(work / MANIFEST, PLACE + MANIFEST, filter=owned_by_nobody)
                for path in sorted(proved.iterdir()):
                    if path.is_dir():
                        tar.add(path, PLACE + path.name, filter=owned_by_nobody)
            digest = sha256(archive)
            moved = work / "moved"
            subprocess.run(["/bin/cp", "-cR", prefix, moved], check=True)
            (moved / "share/rattle").mkdir(parents=True, exist_ok=True)
            (moved / "share/rattle/proofs.sha256").write_text(f"{digest}  {output.name}\n")
            # The second check reads the records as the installer leaves them.
            subprocess.run([moved / "bin/rattle-mac", "--install-proofs", archive], check=True,
                           stdin=subprocess.DEVNULL)
            installed = size(moved / "share/rattle/proofs")
            lines = check(moved, source, work / "empty", work, "second")
            counts = [m for line in lines if (m := re.match(r"Proof cache reused (\d+) of (\d+) crates", line))]
            if (len(counts) != 1 or counts[0][1] != counts[0][2] or counts[0][1] == "0"
                    or not any(line.startswith("Proof cache hit logic ") for line in lines)):
                raise ValueError("a moved kit did not take every library record; no archive written")
            os.link(archive, output)
            output.with_name(output.name + ".sha256").write_text(f"{digest}  {output.name}\n")
        except BaseException:
            if records.is_dir():
                print(f"the records stay in {records}; the same command goes on from them", file=sys.stderr)
            raise
        unpacked = size(proved)
        if not named:
            shutil.rmtree(records)
        cpu = resource.getrusage(resource.RUSAGE_CHILDREN)
        print(f"{output.name}: {output.stat().st_size} bytes, {installed} installed, {unpacked} of records; "
              f"{counts[0][1]} crates and the logic libraries; "
              f"{time.monotonic() - start:.0f} s, {cpu.ru_utime + cpu.ru_stime:.0f} s CPU")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("prefix", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--library", action="append", default=[], help="a library crate to check, in place of std")
    cli.add_argument("--records", type=Path, help="where the records are filled, and go on from")
    args = cli.parse_args()
    pack(args.prefix.resolve(strict=True), args.output.absolute(), args.library,
         args.records and args.records.absolute())
