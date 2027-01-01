#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""python3 -B macos/clamp/check.py PREFIX [--cache DIR]

Proves two programs with an installed hosted kit, one that only computes (clamp) and one that writes and reads a
file on two threads (io/), compiles and runs each with and without the proof, and compares how they end. A copy
that promises too much is refused, and so is a copy whose code breaks the promise. A first run proves the whole
standard library.

The verdict is about the program's MIR under the ARM64 Linux model. Nothing is claimed for the Mac executable.
"""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "native"))
import boundary  # noqa: E402
import proved  # noqa: E402

# Each program: its folder, what it prints, and what its refused copies change.
PROGRAMS = {
    "clamp": (HERE, b"clamp: 10 15 20\n", {
        "a promise of too much": ("(result ≤ high) }", "(result < high) }"),
        "a body that breaks its promise": ("        high\n    } else {", "        value\n    } else {"),
    }),
    "io": (HERE / "io", b"io: 21\n", {
        "a promise of too much": ("ensures { result ≤ 100 }", "ensures { result < 100 }"),
    }),
}


def check(prefix, cache):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        cache = cache or work / "cache"
        cache.mkdir(parents=True, mode=0o700, exist_ok=True)
        # A kept cache holds its kit too: the library's records name the kit's files.
        shutil.rmtree(cache / "kit-work", ignore_errors=True)
        (cache / "kit-work").mkdir()
        kit = proved.assemble(prefix, cache / "kit-work")

        def build(source, name, change=None):
            project = work / f"{name}-project"
            shutil.copytree(source, project)
            main_rt = project / "src/main.rt"
            if change:
                before = main_rt.read_text()
                if before.count(change[0]) != 1:
                    raise ValueError(f"the program has changed: {change[0]!r}")
                main_rt.write_text(before.replace(*change))
            return subprocess.run(
                [Path(sys.executable).resolve(), "-IB", kit / "share/rattle/host/build.py",
                 project / "app.crates", "--prove", "-o", work / name, "--record", work / f"{name}.json"],
                capture_output=True, stdin=subprocess.DEVNULL,
                env={"PATH": "", "RATTLE_PROOF_CACHE": str(cache)})

        def unchecked(source, name):
            """The same program with no proof, built by the prefix's compiler and this checkout's runtime."""
            return subprocess.run([sys.executable, "-B", HERE.parent / "bootstrap/build.py", prefix,
                                   source / "app.crates", "-o", work / name], capture_output=True,
                                  stdin=subprocess.DEVNULL)

        def ran(name):
            folder = work / f"{name}-run"
            folder.mkdir()
            done = subprocess.run([work / name], cwd=folder, capture_output=True, timeout=60)
            return done.returncode, done.stdout

        for label, (source, said, refused) in PROGRAMS.items():
            for name, result in ((label, build(source, label)),
                                 (f"{label}-unchecked", unchecked(source, f"{label}-unchecked"))):
                if result.returncode:
                    raise ValueError(f"the build of {name}: {result.stderr.decode()[-3000:]}")
            record = json.loads((work / f"{label}.json").read_text())
            if record["verified"] != "the program's MIR, under the ARM64 Linux model":
                raise ValueError(f"the record claims something else: {record}")
            if ran(label) != (0, said) or ran(f"{label}-unchecked") != (0, said):
                raise ValueError(f"{label}: a build did not end with status 0 and {said}")
            print(f"{label}: proved for the MIR {record['inputs']['verdict.mir'][:16]}; it and the unchecked build "
                  f"end with status 0 and say {said.decode().strip()!r}")
            for number, (what, change) in enumerate(refused.items()):
                result = build(source, f"refused-{label}-{number}", change)
                error = result.stderr.decode()
                if not result.returncode or (work / f"refused-{label}-{number}").exists() \
                        or "main.rt" not in error.partition("\nerror")[2]:
                    raise ValueError(f"{label}: {what} was not refused at the program: {error[-3000:]}")
                print(f"{label}: refused: {what}")
        print("PASS; the proof is about the MIR under the ARM64 Linux model, not the Mac file")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="an installed kit with the hosted compiler")
    parser.add_argument("--cache", type=Path, help="keep library proofs in this folder")
    args = parser.parse_args()
    try:
        check(args.prefix.resolve(), args.cache and args.cache.resolve())
    except (ValueError, OSError) as error:
        parser.exit(1, f"clamp: {error}\n")


if __name__ == "__main__":
    main()
