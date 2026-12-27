#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a native live state transition using the direct u32 LLVM backend."""
import argparse
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "llvm"))
from lower import Lower


def compile_step(source, out):
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise ValueError("the LLVM live backend requires an Apple Silicon Mac")
    if source.suffix != ".rt" or os.path.lexists(out):
        raise ValueError("use a .rt source and a fresh output")
    schema = json.loads(source.with_suffix(".state.json").read_text())
    if schema not in ({"schema": "u32"}, {"schema": "score"}):
        raise ValueError('state schema must be {"schema":"u32"} or {"schema":"score"}')
    ir = Lower(source.read_text(encoding="ascii")).lower()
    flag = "-DOBJECT_STATE=" + str(int(schema["schema"] == "score"))
    clang = ["/usr/bin/xcrun", "clang", "-arch", "arm64", "-mmacosx-version-min=15.0", "-O3"]
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        work = Path(tmp).resolve()
        obj = work / "step.o"
        subprocess.run([*clang, "-Wno-override-module", "-c", "-x", "ir", "-", "-o", obj],
                       input=ir.encode("ascii"), check=True, timeout=60)
        subprocess.run([*clang, "-std=c11", "-Wall", "-Wextra", "-Werror", flag,
                        HERE / "step.c", obj, "-o", work / "app"], check=True, timeout=60)
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", work / "app"],
                       check=True, timeout=30)
        os.link(work / "app", out)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("-o", type=Path, required=True)
    args = cli.parse_args()
    try:
        compile_step(args.source, args.o)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        cli.exit(1, f"LLVM live build: {error}\n")
