#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""python3 -B macos/declared/scope.py KIT [--cache DIR]: say what covers a Mac build with declared C
functions, and see that the builds outside that don't get the same answer.

KIT is as for verdict.py. A test of what is said, not a proof."""

import argparse
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]
import verdict as check  # noqa: E402

NAMES = ("getpgid", "declared_widths", "declared_both", "declared_eight")
EXECUTABLE = "no theorem covers this executable"
SPACE = "this verdict is for `--stack-size"
ASSUMED = "assumed C functions, whose contracts nothing checks: "
BUILD = HERE.parent / "bootstrap/build.py"


def notes(said):
    return [line for line in said.splitlines() if line.startswith("note: ")]


def fail(what, said):
    sys.exit(f"FAIL: {what}:\n{said.split('Traceback')[0][-3000:]}")


def no_verdict(kit, folder, cache, name, wanted, **how):
    assembly, said = check.verdict(kit, folder, cache, name, (), **how)
    if assembly or wanted not in said or check.CONDITIONAL in said:
        fail(f"{name} was not refused with {wanted!r}", said)
    print(f"{name}: no verdict: {[line for line in said.splitlines() if wanted in line][0]}")


def scope(kit, cache):
    print(f"macOS {platform.mac_ver()[0]}, {platform.machine()}")
    with tempfile.TemporaryDirectory(prefix="rattle-scope-") as tmp:
        folder = Path(tmp).resolve()
        callee = folder / "callee.o"
        subprocess.run(["xcrun", "clang", "-arch", "arm64", "-mmacosx-version-min=26.0", "-O1", "-c",
                        HERE / "callee.c", "-o", callee], check=True)

        assembly, said = check.verdict(kit, folder, cache, "covered", ())
        if (not assembly or check.CONDITIONAL not in said or EXECUTABLE not in said or SPACE in said
                or any(f"axiom app::{name}," not in said for name in NAMES)):
            fail("the covered build", said)
        print("covered build:")
        for line in notes(said):
            print("  " + line)
        print(f"  assumed, declared names: {', '.join(NAMES)}")
        print("  the Mac theorem mac_declared has premises that no build produces: it isn't claimed of this file")

        assembly, said = check.verdict(kit, folder, cache, "table-space", (),
                                       options=("--baseline", "--table-space", "67108864"))
        if not assembly or SPACE not in said:
            fail("smaller table space got the same answer", said)
        print(f"table-space: another answer: {[line for line in notes(said) if SPACE in line][0]}")
        no_verdict(kit, folder, cache, "thread", "can't start a second thread", source=HERE / "scope/thread.rt")
        no_verdict(kit, folder, cache, "reserved", "is a name of the Mac runtime's", source=HERE / "scope/reserved.rt")
        no_verdict(kit, folder, cache, "o3", "with -O3", options=("-O3",))
        no_verdict(kit, folder, cache, "mir", "--target aarch64-macos", options=("--baseline", "--mir"))

        assembly, said = check.verdict(kit, folder, cache, "missing", (), source=HERE / "scope/missing.rt")
        if not assembly:
            fail("missing: no verdict", said)
        program = folder / "missing-program"
        done = subprocess.run(["/bin/sh", check.LINK, assembly, program], capture_output=True, text=True,
                              env={**os.environ, "RATTLE_OBJECTS": str(callee)})
        wanted = "has the C function declared_absent"
        if not done.returncode or wanted not in done.stderr or program.exists():
            fail("the missing function linked", done.stderr)
        print("missing: a verdict, and no program: "
              + [line for line in done.stderr.splitlines() if wanted in line][0])

        # A proof that fails, and what is left: the same source built without one.
        assembly, said = check.verdict(kit, folder, cache, "fallback", check.WRONG_BODY)
        if assembly or "neither" not in said:
            fail("the wrong body got a verdict", said)
        source = folder / "fallback/src/main.rt"
        program = folder / "fallback-program"
        done = subprocess.run([sys.executable, "-B", BUILD, kit, source, "-o", program], capture_output=True,
                              text=True, env={**os.environ, "RATTLE_OBJECTS": str(callee)})
        if done.returncode or ASSUMED not in done.stderr or check.CONDITIONAL in done.stderr:
            fail("the build without a proof", done.stderr)
        printed = subprocess.check_output([program], text=True).splitlines()
        if printed[2] != "true false false false":
            fail("the program", "\n".join(printed))
        print("fallback: no verdict; the build without one runs, `neither` gives false against its contract, and it says")
        print("  " + [line for line in done.stderr.splitlines() if line.startswith(ASSUMED)][0])
    print("PASS")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    parser.add_argument("--cache", type=Path, help="keep library proofs in this folder")
    args = parser.parse_args()
    scope(args.kit.resolve(), args.cache and args.cache.resolve())


if __name__ == "__main__":
    main()
