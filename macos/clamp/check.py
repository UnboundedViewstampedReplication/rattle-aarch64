#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""python3 -B macos/clamp/check.py PREFIX [--cache DIR]

Proves the clamp program with an installed hosted kit, compiles and runs it, and compares what was
promised, how the program ends and what was proved. A copy that promises too much is refused, and
so is a copy whose code breaks the promise. A first run proves the whole standard library.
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

SAID = b"clamp: 10 15 20\n"
# What a copy changes, and the change.
REFUSED = {
    "a promise of too much": ("(result ≤ high) }", "(result < high) }"),
    "a body that breaks its promise": ("        high\n    } else {", "        value\n    } else {"),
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

        def build(name, change=None):
            project = work / f"{name}-project"
            shutil.copytree(HERE, project)
            source = project / "src/main.rt"
            if change:
                before = source.read_text()
                if before.count(change[0]) != 1:
                    raise ValueError(f"the program has changed: {change[0]!r}")
                source.write_text(before.replace(*change))
            return subprocess.run(
                [Path(sys.executable).resolve(), "-IB", kit / "share/rattle/host/build.py",
                 project / "app.crates", "--prove", "-o", work / name, "--record", work / f"{name}.json"],
                capture_output=True, stdin=subprocess.DEVNULL,
                env={"PATH": "", "RATTLE_PROOF_CACHE": str(cache)})

        result = build("clamp")
        if result.returncode:
            raise ValueError(f"the build: {result.stderr.decode()[-3000:]}")
        record = json.loads((work / "clamp.json").read_text())
        if record["verified"] != "the program's MIR, under the ARM64 Linux model":
            raise ValueError(f"the record claims something else: {record}")
        ran = subprocess.run([work / "clamp"], capture_output=True, timeout=60)
        if (ran.returncode, ran.stdout) != (0, SAID):
            raise ValueError(f"the program ended with {ran.returncode} and said {ran.stdout}")
        print(f"proved: clamp keeps its promise, for the MIR {record['inputs']['verdict.mir'][:16]}")
        print(f"ran: status 0, {SAID.decode().strip()}")
        for name, (what, change) in enumerate(REFUSED.items()):
            result = build(f"refused-{name}", change)
            said = result.stderr.decode()
            if not result.returncode or (work / f"refused-{name}").exists() \
                    or "main.rt" not in said.partition("\nerror")[2]:
                raise ValueError(f"{what} was not refused at the program: {said[-3000:]}")
            print(f"refused: {what}")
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
