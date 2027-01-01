#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Verified projects at baseline and at O3 with no fallback allowed.

An arithmetic and a threaded project are each proved, built at both levels and run. The record of
every build has to name no fallback, and both programs have to print the same and end with the
same status. A project with a function that O3 declines is refused with --no-fallback and nothing
is published. A first run proves the whole standard library.
"""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import boundary
import proved

PROJECTS = Path(__file__).resolve().parent / "strict"


def mixed(x):
    x = x * 0x9E3779B97F4A7C15 % 2 ** 64
    return (x << 13 | x >> 51) % 2 ** 64


def expected():
    return {"arithmetic": (7 + sum(map(mixed, range(1_000_000)))) % 2 ** 64,
            "threads": sum(range(200_000))}


def check(prefix, cache):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        cache = cache or work / "cache"
        cache.mkdir(parents=True, mode=0o700, exist_ok=True)
        # A kept cache holds its kit too: the library's records name the kit's files.
        shutil.rmtree(cache / "kit-work", ignore_errors=True)
        (cache / "kit-work").mkdir()
        kit = proved.assemble(prefix, cache / "kit-work")

        def build(project, name, *flags):
            return subprocess.run(
                [Path(sys.executable).resolve(), "-IB", kit / "share/rattle/host/build.py",
                 PROJECTS / project / "app.crates", "--prove", *flags, "-o", work / name,
                 "--record", work / f"{name}.json"],
                capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL,
                env={"PATH": "", "RATTLE_PROOF_CACHE": str(cache)})

        def accepted(project, name, *flags):
            result = build(project, name, *flags)
            if result.returncode:
                raise ValueError(f"{name}: {result.stderr[-3000:]}")
            return json.loads((work / f"{name}.json").read_text())

        for project, total in expected().items():
            seen = []
            for level, flags in (("baseline", ()), ("o3", ("--o3", "--no-fallback"))):
                record = accepted(project, f"{project}-{level}", *flags)
                if record["fallbacks"] or ("-O3" in record["compiled_by"]) != (level == "o3"):
                    raise ValueError(f"{project} {level}: unexpected report {record}")
                run = boundary.run(work / f"{project}-{level}")
                seen.append((run.returncode, run.stdout))
            if seen[0] != seen[1] or seen[0] != (total % 251, f"total {total}\n".encode()):
                raise ValueError(f"{project}: {seen}, and {total} was expected")
            print(f"PASS {project}: baseline and strict O3 name no fallback, print total {total} "
                  f"and exit with {total % 251}", flush=True)

        named = accepted("declined", "allowed", "--o3")["fallbacks"]
        if not any("down" in line for line in named):
            raise ValueError(f"the declined function isn't named: {named}")
        print(f"PASS declined, fallback allowed: {named[0]}")
        refused = build("declined", "strict", "--o3", "--no-fallback")
        lines = [line for line in refused.stderr.splitlines() if "no-fallback" in line]
        if (not refused.returncode or (work / "strict").exists() or (work / "strict.json").exists()
                or not lines or "down" not in lines[-1]):
            raise ValueError(f"expected a refusal that names it\n{refused.stderr[-3000:]}")
        print(f"PASS declined, strict: refused, nothing published [{lines[-1]}]")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="an installed kit with the hosted compiler")
    parser.add_argument("--cache", type=Path, help="keep library proofs in this folder")
    args = parser.parse_args()
    try:
        check(args.prefix.resolve(), args.cache and args.cache.resolve())
    except (ValueError, OSError) as error:
        parser.exit(1, f"strict: {error}\n")


if __name__ == "__main__":
    main()
