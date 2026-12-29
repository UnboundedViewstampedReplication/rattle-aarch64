#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Time builds that use one closed layout many times against builds that use as many different ones.

  python3 -B macos/layouts/reuse.py MAC_HOSTED_RATTLE [-o results.json]

rattle-native has to lie beside the compiler. The programs are those of run.py, with the library
compiled beforehand, so that its cost doesn't cover theirs. Each build is repeated, and the report
has the median. Each program's output is checked.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import platform
import re
import statistics
import subprocess
import tempfile

import invalidation

# The folders that `invalidation` adds have their own module `run`, so this one is loaded by its path.
_SPEC = importlib.util.spec_from_file_location("layouts_run", Path(__file__).resolve().with_name("run.py"))
layouts = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(layouts)

COUNTS = (256, 1024)
KINDS = ("same", "distinct", "unused")
REPEATS = 3


class Project:
    def __init__(self, path):
        self.path = path

    def crates(self):
        return [("app", self.path, ["core", "std"])]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("compiler", type=Path, help="a hosted Mac compiler of this checkout's sources")
    parser.add_argument("-o", "--output", type=Path, help="also write the rows to this file")
    args = parser.parse_args()
    latency = invalidation.latency
    rows = []
    with tempfile.TemporaryDirectory(prefix="rattle-reuse-") as tmp:
        work = Path(tmp).resolve()
        tools = invalidation.Tools(args.compiler.resolve(strict=True), work)
        invalidation.compile_library(tools)
        for level in latency.LEVELS:
            for count in COUNTS:
                for kind in KINDS:
                    source, expected = layouts.many(count, kind)
                    path = work / f"{level}-{kind}-{count}.rt"
                    path.write_text(source)
                    way = latency.Whole(tools, Project(path), "prebuilt", level)
                    costs, load = [], os.getloadavg()[0]
                    for _ in range(REPEATS):
                        way.output.unlink(missing_ok=True)
                        done = subprocess.run([str(it) for it in ["/usr/bin/time", "-l", *way.command()]],
                                              cwd=work, capture_output=True, text=True, timeout=600)
                        latency.require(done.returncode == 0, done.stderr[-2000:])
                        times = re.search(r"([\d.]+) real\s+([\d.]+) user\s+([\d.]+) sys", done.stderr)
                        memory = re.search(r"(\d+)\s+maximum resident set size", done.stderr)
                        costs.append((float(times[1]), float(times[2]) + float(times[3]), int(memory[1]) >> 20))
                        invalidation.checked(tools, way, way.output, f"{expected}\n".encode(), f"{level} {kind} {count}")
                    wall, cpu, memory = (round(statistics.median(it), 2) for it in zip(*costs))
                    rows.append({"level": level, "count": count, "kind": kind, "wall_s": wall, "cpu_s": cpu,
                                 "peak_rss_mb": memory, "load": round(load, 1)})
                    print(json.dumps(rows[-1]), flush=True)
    if args.output:
        report = {"machine": f"{platform.machine()}, macOS {platform.mac_ver()[0]}",
                  "cpus": os.cpu_count(), "rows": rows}
        args.output.write_text(json.dumps(report, indent=1) + "\n")
    print(f"PASS: {len(rows)} rows, each program prints what its sources say")


if __name__ == "__main__":
    main()
