#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Measure the deepest stack of a Mac hosted compiler while it builds the layout programs.

  python3 -B macos/layouts/stack.py MAC_HOSTED_RATTLE [-o results.json]

rattle-native has to lie beside the compiler. The library is compiled beforehand, so that only the
program's build is measured, and `--threads 1` leaves all of it to one worker. `ulimit -s` doesn't
reach that worker, whose stack the compiler maps itself, so stackmark.c, inserted into the compiler,
says how far down the stack was written. Each program's output is checked.
"""
import argparse
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile

import invalidation
import reuse

layouts, latency = reuse.layouts, invalidation.latency
HERE = Path(__file__).resolve().parent
LEVELS = {"quick": (), "o3": ("-O3",)}
CASES = [(f"deep {n}", lambda n=n: layouts.deep(n)) for n in (8, 128, 1024, 4096)]
# A build refuses a library of another type depth, so one that suits every case is used for all.
DEPTH = 4096 + 64
CASES += [(f"{kind} 1024", lambda kind=kind: layouts.many(1024, kind)) for kind in reuse.KINDS]


class Tools(invalidation.Tools):
    def step(self, step, name, output, *args):
        super().step(step, name, output, layouts.TOO_DEEP, str(DEPTH), *args)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("compiler", type=Path, help="a hosted Mac compiler of this checkout's sources")
    parser.add_argument("-o", "--output", type=Path, help="also write the rows to this file")
    args = parser.parse_args()
    rows = []
    with tempfile.TemporaryDirectory(prefix="rattle-stack-") as tmp:
        work = Path(tmp).resolve()
        latency.run(["cc", "-O1", "-dynamiclib", HERE / "stackmark.c", "-o", work / "stackmark.dylib"], work)
        tools = Tools(args.compiler.resolve(strict=True), work)
        invalidation.compile_library(tools)
        # The control: a run that builds nothing has to use far less, or the measure says nothing.
        mark = work / "mark"
        mark.write_text("")
        environment = os.environ | {"DYLD_INSERT_LIBRARIES": str(work / "stackmark.dylib"), "STACKMARK_OUT": str(mark)}
        latency.require(subprocess.run([str(tools.compiler), "--help"], cwd=work, env=environment,
                                       capture_output=True, timeout=60).returncode == 0, "`--help` failed")
        idle = int(mark.read_text().split()[1])
        rows.append({"case": "control: --help", "peak_stack_bytes": idle})
        print(json.dumps(rows[-1]), flush=True)
        for name, program in CASES:
            source, expected = program()
            path = work / (name.replace(" ", "-") + ".rt")
            path.write_text(source)
            for level, flags in LEVELS.items():
                way = latency.Whole(tools, reuse.Project(path), "prebuilt", "quick")
                extra = ["--threads", "1", layouts.TOO_DEEP, str(DEPTH), *flags]
                mark.write_text("")
                way.output.unlink(missing_ok=True)
                done = subprocess.run([str(it) for it in way.command(*extra)], cwd=work, capture_output=True,
                                      text=True, timeout=900, env=environment)
                latency.require(done.returncode == 0, f"{name} {level}: {done.stderr[-2000:]}")
                found = mark.read_text().split()
                latency.require(len(found) == 2 and 0 < int(found[1]) < int(found[0]),
                                f"{name} {level}: the stack wasn't measured: {found}")
                latency.require(idle * 10 < int(found[1]), f"{name} {level}: no more stack than `--help`, {idle}")
                invalidation.checked(tools, way, way.output, f"{expected}\n".encode(), f"{name} {level}")
                rows.append({"case": name, "level": level, "stack_bytes": int(found[0]), "peak_stack_bytes": int(found[1])})
                print(json.dumps(rows[-1]), flush=True)
    if args.output:
        report = {"machine": f"{platform.machine()}, macOS {platform.mac_ver()[0]}", "rows": rows}
        args.output.write_text(json.dumps(report, indent=1) + "\n")
    print(f"PASS: {len(rows)} rows, each program prints what its sources say")


if __name__ == "__main__":
    main()
