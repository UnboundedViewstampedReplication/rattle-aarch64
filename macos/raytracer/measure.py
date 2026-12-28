#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build the ray tracer demo at each level of optimization, render two large pictures, and record what that takes.

  python3 -B macos/raytracer/measure.py run RATTLE_HOST NEW.json [--rustc PROGRAM]
  python3 -B macos/raytracer/measure.py show RECORD.json...

Every picture has to be the independent build's of pictures.json, and every build of a level has to
give the same assembly. The runs of a round take turns, and the record keeps each with the load
before it.
"""
import argparse
import json
import os
from pathlib import Path
import re
import signal
import statistics
import subprocess
import sys
import tempfile
import time

import check
import demo

TIME = ["/usr/bin/time", "-l", "-o"]
TIMES = {"seconds": r"([\d.]+) real", "user": r"([\d.]+) user", "system": r"([\d.]+) sys",
         "most_resident": r"(\d+)\s+maximum resident set size"}
# time -l takes these from the process that it starts, and not from that one's children.
COUNTS = {"most_memory": r"(\d+)\s+peak memory footprint", "instructions": r"(\d+)\s+instructions retired",
          "cycles": r"(\d+)\s+cycles elapsed"}
RUSTC = "rustc"


def spend(command, fields, out=subprocess.DEVNULL, silent=False, wait=3600):
    """Run a command that has to succeed, and say what it took. A virtual Mac may count no instructions."""
    with tempfile.NamedTemporaryFile("r") as report, tempfile.TemporaryFile() as errors:
        child = subprocess.Popen([*TIME, report.name, *command], stdin=subprocess.DEVNULL, stdout=out,
                                 stderr=errors if silent else None, env={**os.environ, "LC_ALL": "C"},
                                 start_new_session=True)
        try:
            child.wait(wait)
        finally:
            if child.returncode is None:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()
        errors.seek(0)
        said, text = errors.read(), report.read()
    if child.returncode or said:
        raise ValueError(f"{command[0]}: exit status {child.returncode}, {said[:500]!r}")
    found = {name: re.search(pattern, text) for name, pattern in fields.items()}
    if any(found[name] is None for name in TIMES):
        raise ValueError(f"unknown report of time: {text[:500]!r}")
    return {name: float(it[1]) if name in ("seconds", "user", "system") else int(it[1])
            for name, it in found.items() if it and (name in TIMES or int(it[1]))}


def build(compiler, folder, threads, times, levels=tuple(demo.LEVELS)):
    """Each level's program, and what its builds took."""
    programs, made = {}, {}
    for level in levels:
        runs, reports = [], []
        for turn in range(times):
            steps = [os.getloadavg()[0]]

            def call(words):
                steps.append(spend(words, TIMES if len(steps) > 1 else TIMES | COUNTS))

            place = folder / f"{level}-{turn}"
            reports.append(demo.build(compiler, place, threads, level, call))
            runs.append(dict(zip(("load", "compile", "link"), steps, strict=True)))
            print(f"PASS build {level}, {runs[-1]['compile']['seconds']} s", file=sys.stderr, flush=True)
        if len({it["assembly_sha256"] for it in reports}) != 1:
            raise ValueError(f"{level}: {times} builds gave different assembly")
        programs[level] = folder / f"{level}-0/demo"
        made[level] = {**{name: reports[0][name] for name in ("options", "assembly_sha256", "sha256")},
                       "bytes": programs[level].stat().st_size, "runs": runs}
    return programs, {**{name: reports[0][name] for name in ("compiler_sha256", "sources_sha256")},
                      "threads": threads, "levels": made}


def render(programs, rounds, wanted, folder, cases=check.FULL, save=lambda runs: None):
    """`save` gets the runs so far after each one, so that a long measurement can be cut short."""
    runs, names = [], list(programs)
    for turn in range(rounds):
        for kind, scene, width, height, _ in cases:
            for level in names[turn % len(names):] + names[:turn % len(names)]:
                name, place = f"{kind} {scene} {width}x{height}", folder / f"{scene}-{level}.ppm"
                load = os.getloadavg()[0]
                with place.open("wb") as out:
                    took = spend([programs[level], kind, scene, str(width), str(height)], TIMES | COUNTS, out, True)
                picture = place.read_bytes()
                check.check_size(name, picture, width, height)
                if check.digest(picture) != wanted[name]:
                    kept = Path(tempfile.mkdtemp()) / place.name
                    kept.write_bytes(picture)
                    raise ValueError(f"{name} at {level}: other pixels than the independent build's, see {kept}")
                runs.append({"round": turn + 1, "picture": name, "level": level, "load": load, **took})
                save(runs)
                print(f"PASS {name} at {level}, {took['seconds']} s", file=sys.stderr, flush=True)
    return runs


def host():
    def ask(*words):
        return subprocess.run(words, check=True, capture_output=True, text=True).stdout.strip()

    return {"processor": ask("sysctl", "-n", "machdep.cpu.brand_string"),
            "cores": int(ask("sysctl", "-n", "hw.ncpu")), "memory": int(ask("sysctl", "-n", "hw.memsize")),
            "macos": ask("sw_vers", "-productVersion")}


def show(record):
    """The medians, as Markdown. Processor time is the user's and the system's together."""
    def middle(runs, name, unit=1, form=".1f"):
        found = [it["user"] + it["system"] if name == "cpu" else it.get(name) for it in runs]
        return "" if None in found else format(statistics.median(found) / unit, form)

    def row(*cells):
        print("| " + " | ".join(cells) + " |")

    at, loads = record["host"], [it["load"] for it in record["renders"]]
    print(f"{at['processor']}, {at['cores']} cores, macOS {at['macos']}, load {min(loads):.1f} to {max(loads):.1f}\n")
    row("Build", "Compile s", "CPU s", "Memory MB", "Link s", "Program MB")
    row("---", *["---:"] * 5)
    for level, it in record["builds"]["levels"].items():
        compiles, links = ([run[step] for run in it["runs"]] for step in ("compile", "link"))
        row(level, middle(compiles, "seconds"), middle(compiles, "cpu"), middle(compiles, "most_memory", 1e6, ".0f"),
            middle(links, "seconds"), f"{it['bytes'] / 1e6:.1f}")
    print()
    row("Picture", "Level", "Render s", "CPU s", "Memory MB", "Instructions, billions", "Cycles, billions")
    row("---", "---", *["---:"] * 5)
    for picture, level in dict.fromkeys((it["picture"], it["level"]) for it in record["renders"]):
        runs = [it for it in record["renders"] if (it["picture"], it["level"]) == (picture, level)]
        row(picture, level, middle(runs, "seconds"), middle(runs, "cpu"), middle(runs, "most_memory", 1e6, ".0f"),
            middle(runs, "instructions", 1e9), middle(runs, "cycles", 1e9))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="what", required=True)
    runs = commands.add_parser("run", help="measure on this Mac")
    runs.add_argument("compiler", type=Path, help="trusted native hosted rattle executable")
    runs.add_argument("output", type=Path, help="new file for the record")
    runs.add_argument("--rustc", type=Path, help="also render with the demo of reference.py")
    runs.add_argument("--levels", nargs="+", choices=demo.LEVELS, default=list(demo.LEVELS), help="(default: all)")
    runs.add_argument("--builds", type=int, default=3, help="of each level (default: 3)")
    runs.add_argument("--rounds", type=int, default=3, help="of every picture at every level (default: 3)")
    runs.add_argument("--threads", type=int, default=4, help="of the compiler (default: 4)")
    commands.add_parser("show", help="print a record's medians").add_argument("records", type=Path, nargs="+")
    args = parser.parse_args()
    if args.what == "show":
        for path in args.records:
            show(json.loads(path.read_text()))
        return
    try:
        if args.output.exists():
            raise ValueError("choose a new output file")
        wanted = json.loads(check.PICTURES.read_text())["pictures"]
        record = {"date": time.strftime("%Y-%m-%d", time.gmtime()), "host": host(), "proved": False}
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            programs, record["builds"] = build(args.compiler.resolve(strict=True), folder, args.threads, args.builds,
                                               args.levels)
            if args.rustc:
                programs[RUSTC] = args.rustc.resolve(strict=True)

            def save(runs):
                record["renders"] = runs
                args.output.write_text(json.dumps(record, indent=1) + "\n")

            render(programs, args.rounds, wanted, folder, save=save)
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f"ray tracer measurement: {error}\n")
    show(record)


if __name__ == "__main__":
    main()
