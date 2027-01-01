#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Pair the MIR that a verdict accepted with the Mac executable of the same build.

A proved program is built at baseline and at O3, each with --record and --keep-mir. report.py must
accept each record with its own MIR and executable, naming the compiler's revision and the steps that
no theorem covers, and must refuse the MIR of another proved program and a changed executable.
A first run proves the whole standard library.
"""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import boundary
import proved
import report

LEVELS = {"baseline": (), "o3": ("--o3",)}
# What the copy of the project changes, so that it is another program.
OTHER = ('"', '"not ')


def check(prefix, cache):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        cache = cache or work / "cache"
        cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        # A proof is reused only for a kit at the same path, so the kit is kept beside the cache.
        place = cache / "kit-work"
        shutil.rmtree(place, ignore_errors=True)
        place.mkdir()
        kit = proved.assemble(prefix, place)

        def build(name, project, settings):
            result = subprocess.run(
                [Path(sys.executable).resolve(), "-IB", kit / "share/rattle/host/build.py",
                 project / "app.crates", "--prove", *settings, "-o", work / name,
                 "--record", work / f"{name}.json", "--keep-mir", work / f"{name}.mir"],
                capture_output=True, stdin=subprocess.DEVNULL,
                env={"PATH": "", "RATTLE_PROOF_CACHE": str(cache)})
            if result.returncode:
                raise ValueError(f"{name}: {result.stderr.decode()[-3000:]}")

        def said(name, mir, executable):
            return subprocess.run(
                [sys.executable, "-B", Path(report.__file__), work / f"{name}.json", executable, "--mir", mir],
                capture_output=True, text=True)

        other = work / "other-project"
        shutil.copytree(proved.PROJECT, other)
        source = other / "src/main.rt"
        text = source.read_text()
        if OTHER[0] not in text:
            raise ValueError("the program has no string to change")
        source.write_text(text.replace(*OTHER, 1))
        build("other", other, ())
        for level, settings in LEVELS.items():
            build(level, proved.PROJECT, settings)
            program, mir = work / level, work / f"{level}.mir"
            good = said(level, mir, program)
            if good.returncode or "unproved: " not in good.stdout or "not named" in good.stdout:
                raise ValueError(f"{level}: the record with its own files: {good}")
            if boundary.run(program).returncode:
                raise ValueError(f"{level}: the program failed")
            print(f"{level}: accepted\n{good.stdout}", end="")
            changed = work / f"{level}-changed"
            data = program.read_bytes()
            changed.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
            for what, result in (("another program's accepted MIR", said(level, work / "other.mir", program)),
                                 ("a changed executable", said(level, mir, changed))):
                if result.returncode != 1 or not result.stdout.startswith("excluded: ") \
                        or "checked MIR" in result.stdout:
                    raise ValueError(f"{level}: {what} was not refused: {result}")
                print(f"{level}: refused {what}: {result.stdout}", end="")
        print("PASS; the theorem is about the MIR only")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="an installed kit with the hosted compiler")
    parser.add_argument("--cache", type=Path, help="keep library proofs in this folder")
    args = parser.parse_args()
    try:
        check(args.prefix.resolve(), args.cache and args.cache.resolve())
    except (ValueError, OSError) as error:
        parser.exit(1, f"receipt: {error}\n")


if __name__ == "__main__":
    main()
