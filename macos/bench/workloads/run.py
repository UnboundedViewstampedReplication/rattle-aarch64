#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build work.rs with rustc and with each Rattle generator, and measure it on this Mac.

  python3 -B macos/bench/workloads/run.py compare|seeds|profile --kit PREFIX [--report FILE]

compare  fifteen workloads, two Rust builds, four Rattle builds and, given --fetch-blood or
         --blood-archive, one of blood/work.blood: time, instructions, cycles, memory.
         It waits for a quiet Mac and leaves out a round that something else disturbed.
         --busy takes any load and reports only the counts, which depend far less on it.
seeds    sort, histogram and floating point over three sizes and three seeds, generation apart
profile  compression, trees, numbers and atomics: fallbacks, code size and time per generator
"""

import argparse
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / "observe"), str(HERE.parent)]
import bench  # noqa: E402
import common  # noqa: E402
import hosted  # noqa: E402

SIZES = {"loops": 20_000_000, "sort": 1_000_000, "maps": 1_000_000, "lookup": 1_000_000,
         "parse": 1_000_000, "hash": 2_000_000, "tree": 500_000, "queue": 1_000_000,
         "files": 400, "sieve": 10_000_000, "compress": 4_000_000, "decompress": 1_000_000,
         "atomics": 2_000_000, "histogram": 10_000_000, "floats": 4_000_000}
# The ten that the comparison is about. The other five are extra.
NAMED = ("loops", "sort", "maps", "lookup", "parse", "hash", "tree", "queue", "files", "sieve")
RUST = {"rust": (), "checked": ("-C", "overflow-checks=on")}
BLOOD = ("--opt", "3", "--lto", "thin")
BUILDS = {"rust": None, "baseline": ("baseline", ()), "quick": ("quick", ()),
          "O3": ("O3", ()), "whole": ("O3", ("--whole-program",))}


def build(prefix, folder, name):
    """The program, and the compiler's notes."""
    program = folder / f"work-{name}"
    if name in RUST:
        common.run("rustc", "--edition", "2024", "-C", "opt-level=3", *RUST[name],
                   f"--remap-path-prefix={HERE}=.", HERE / "work.rs", "-o", program)
        return program, ""
    generator, extra = BUILDS[name]
    work = folder / name
    work.mkdir()
    said = hosted.build(prefix, HERE / "work.crates", work / "image.s", generator, "macos",
                        notes=True, extra=extra, inside=True)
    return hosted.link(work / "image.s", program), said


def once(program, folder, workload, size, seed):
    """One run: what it printed, and its seconds, instructions, cycles and bytes of memory."""
    command = ["/usr/bin/time", "-l", program, workload, str(size), str(seed)]
    began = time.perf_counter()
    done = subprocess.run(command, cwd=folder, capture_output=True, text=True, timeout=1800)
    seconds = time.perf_counter() - began
    common.need(done.returncode == 0,
                f"{program.name} {workload} ended with {done.returncode}: {done.stderr[-1000:]}")
    counted = [re.search(rf"(\d+)\s+{what}", done.stderr)
               for what in ("instructions retired", "cycles elapsed", "peak memory footprint")]
    return done.stdout.strip(), seconds, *(int(it[1]) if it else 0 for it in counted)


def measure(programs, folder, workload, size, seed, runs):
    """Each program `runs` times, taking turns. All have to print the same line."""
    samples = {name: [] for name in programs}
    names = list(programs)
    for turn in range(runs):
        for name in names[turn % len(names):] + names[:turn % len(names)]:
            samples[name].append(once(programs[name], folder, workload, size, seed))
    printed = {name: {sample[0] for sample in found} for name, found in samples.items()}
    lines = set().union(*printed.values())
    common.need(len(lines) == 1, f"{workload} {size} {seed}: outputs differ: {printed}")
    return lines.pop(), {
        name: {"ms": statistics.median(s[1] for s in found) * 1000,
               "low": min(s[1] for s in found) * 1000, "high": max(s[1] for s in found) * 1000,
               "instructions": statistics.median(s[2] for s in found),
               "cycles": statistics.median(s[3] for s in found),
               "least": min(s[3] for s in found), "most": max(s[3] for s in found)}
        for name, found in samples.items()}


def text_size(program):
    """Bytes of the compiled code: the Rattle program's own segment, or Rust's text section."""
    _, sections = common.sections(program)
    sizes = {segment: size for segment, name, _, _, size, *_ in sections if name == "__text"}
    return sizes.get("__RTEXT", sizes["__TEXT"])


def compiler_of(prefix):
    return "rattle-host " + bench.digest(prefix / "bin/rattle-host")[:12]


def say(out, line=""):
    print(line, flush=True)
    out.append(line)


def load():
    return os.getloadavg()[0]


def wait_for_quiet(limit, minutes):
    """The load over the last minute, once it is at most `limit`."""
    until = time.monotonic() + 60 * minutes
    while (now := load()) > limit:
        common.need(time.monotonic() < until,
                    f"the load stayed above {limit} for {minutes} minutes: {now:.1f}")
        time.sleep(15)
    return now


def rounds(programs, folder, sizes, wanted, limit, patience):
    """Rounds of every workload in every build, and how many had to be left out.

    A round counts only if the load was at most `limit` before and after it. All builds
    have to print the same line for a workload, in rounds that don't count too. If the
    Mac gets busy for good, three rounds or more are kept and reported."""
    kept, dropped, lines, names = [], 0, {}, list(programs)
    while len(kept) < wanted and dropped <= 2 * wanted:
        try:
            before, runs = wait_for_quiet(limit, patience), {}
        except common.Failed:
            if len(kept) < 3:
                raise
            break
        turn = len(kept) + dropped
        for workload, size in sizes.items():
            for name in names[turn % len(names):] + names[:turn % len(names)]:
                line, *counted = once(programs[name], folder, workload, size, 1)
                common.need(lines.setdefault(workload, line) == line,
                            f"{workload}: {name} prints {line}, not {lines[workload]}")
                runs.setdefault(workload, {})[name] = counted
        after = load()
        if after <= limit:
            kept.append({"load": [round(before, 2), round(after, 2)], "runs": runs})
        else:
            dropped += 1
    common.need(kept, f"all {dropped} rounds ended at a load above {limit}")
    return kept, dropped, lines


def stops(programs, folder, out):
    """What each build does with an index out of range and with a sum that overflows."""
    for what, arguments in (("index 0 of nothing", ("generate-sort", "0", "1")),
                            ("2^64 - 1 plus 1", ("sieve", str(2**64 - 1), "1"))):
        for name, program in programs.items():
            done = subprocess.run([program, *arguments], cwd=folder, capture_output=True,
                                  text=True, errors="replace", timeout=60)
            common.need(done.returncode, f"{name} accepted {what}: {done.stdout}")
            said = [line for line in done.stderr.splitlines()
                    if re.search("index|overflow|bounds", line)]
            say(out, f"{what:20}{name:>10}  exit {done.returncode}  {said[0][:90] if said else ''}")


def compare(programs, notes, folder, out, arguments):
    sizes = {name: size * arguments.scale for name, size in SIZES.items()}
    for workload, size in SIZES.items():
        first, second = (once(programs["rust"], folder, workload, size, seed)[0] for seed in (1, 2))
        common.need(first != second, f"{workload} prints the same for two seeds")
        for name, program in programs.items():
            common.need(once(program, folder, workload, size, 2)[0] == second,
                        f"{workload}: {name} prints something else for the second seed")
    sizes["start"] = 0  # no such workload, so the program only starts and prints 0
    limit = math.inf if arguments.busy else arguments.quiet
    kept, dropped, lines = rounds(programs, folder, sizes, arguments.runs, limit,
                                  arguments.patience)
    if arguments.samples:
        arguments.samples.write_text(json.dumps(
            {"each": ["seconds", "instructions", "cycles", "bytes at most"], "sizes": sizes,
             "lines": lines, "left out": dropped, "rounds": kept},
            separators=(",", ":")) + "\n")
    loads = [value for it in kept for value in it["load"]]
    say(out, f"{len(kept)} of {arguments.runs} rounds at a load of {min(loads)} to {max(loads)}")
    say(out, "at any load, so no times" if arguments.busy else
        f"{dropped} left out for a load above {limit}")
    if not arguments.busy:
        tables(kept, sizes, list(programs), out, "milliseconds", 0, 1e-3, ".1f")
    if kept[0]["runs"]["sort"]["rust"][1]:
        tables(kept, sizes, list(programs), out, "million cycles", 2, 1e6, ".0f")
        tables(kept, sizes, list(programs), out, "million instructions", 1, 1e6, ".0f")
    else:
        say(out)
        say(out, "this Mac counts neither instructions nor cycles")
    tables(kept, sizes, list(programs), out, "most memory in MiB", 3, 2**20, ".1f", ratios=False)
    say(out)
    say(out, "size of the file, KiB " + "  ".join(
        f"{n} {p.stat().st_size / 1024:.0f}" for n, p in programs.items()))
    say(out)
    stops(programs, folder, out)


def tables(kept, sizes, names, out, title, what, unit, form, ratios=True):
    """The median of each build, and its ratio to Rust's in the same round."""
    def table(title, cell, width):
        say(out)
        say(out, title)
        say(out, f"{'workload':11}{'size':>10}" + "".join(f"{n:>{width}}" for n in names))
        for workload, size in sizes.items():
            say(out, f"{workload:11}{size:>10}" + "".join(
                f"{cell(workload, name):>{width}}" for name in names))

    def middle(workload, name):
        found = statistics.median(it["runs"][workload][name][what] for it in kept)
        return format(found / unit, form)

    table(f"{title}, median", middle, 10)
    if not ratios:
        return
    over = {(w, n): [it["runs"][w][n][what] / it["runs"][w]["rust"][what] for it in kept]
            for w in SIZES for n in names}

    def ratio(workload, name):
        if workload not in SIZES:
            return "-"
        found = over[workload, name]
        return f"{statistics.median(found):.2f} ({min(found):.2f}-{max(found):.2f})"

    table(f"{title} over Rust's in the same round: median (least-most)", ratio, 21)
    for line, of in (("ten named", NAMED), ("all fifteen", SIZES)):
        say(out, f"{line:21}" + "".join(
            f"{statistics.geometric_mean(statistics.median(over[w, n]) for w in of):>21.2f}"
            for n in names))


def seeds(programs, notes, folder, out, arguments):
    runs = arguments.runs
    say(out, "millions of CPU cycles, which move far less with load than the clock does:")
    say(out, "work is the median run less the median run of its input generation alone")
    say(out, f"{'workload':11}{'size':>9}{'seed':>6}{'build':>10}{'work':>9}{'generate':>10}"
             f"{'low':>9}{'high':>9}{'spread':>8}{'median ms':>11}")
    outliers = rows = 0
    for workload, sizes in (("sort", (100_000, 400_000, 1_600_000)),
                            ("histogram", (1_000_000, 4_000_000, 16_000_000)),
                            ("floats", (500_000, 2_000_000, 8_000_000))):
        for size in sizes:
            for seed in (11, 2718, 31415):
                _, work = measure(programs, folder, workload, size, seed, runs)
                _, made = measure(programs, folder, f"generate-{workload}", size, seed, runs)
                for name in programs:
                    it, alone = work[name], made[name]["cycles"]
                    spread = (it["most"] - it["least"]) / it["cycles"]
                    mark = "  outlier" if spread > 0.25 else ""
                    outliers, rows = outliers + bool(mark), rows + 1
                    say(out, f"{workload:11}{size:>9}{seed:>6}{name:>10}"
                             f"{(it['cycles'] - alone) / 1e6:>9.1f}{alone / 1e6:>10.1f}"
                             f"{it['least'] / 1e6:>9.1f}{it['most'] / 1e6:>9.1f}{spread:>8.0%}"
                             f"{it['ms']:>11.1f}{mark}")
    say(out, f"{outliers} of {rows} rows spread over more than a quarter of their median")


def profile(programs, notes, folder, out, arguments):
    runs = arguments.runs
    say(out, f"{'build':10}{'code bytes':>12}{'left to baseline':>18}{'partly or not optimized':>25}")
    reasons = {}
    for name, program in programs.items():
        lines = [line[len("note: "):] for line in notes[name].splitlines()
                 if line.startswith("note: `")]
        left = [line for line in lines if "is left to the baseline generator" in line]
        say(out, f"{name:10}{text_size(program):>12}{len(left):>18}{len(lines) - len(left):>25}")
        reasons[name] = lines
    for name, lines in reasons.items():
        for line in lines:
            say(out, f"  {name}: {line}")
    say(out)
    say(out, f"{'workload':11}" + "".join(f"{n:>17}" for n in programs) + "   (ms / M instr)")
    for workload in ("compress", "decompress", "tree", "floats", "loops", "parse", "atomics"):
        _, found = measure(programs, folder, workload, SIZES[workload], 1, runs)
        say(out, f"{workload:11}" + "".join(
            f"{found[n]['ms']:>8.0f} /{found[n]['instructions'] / 1e6:>7.0f}" for n in programs))


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=("compare", "seeds", "profile"))
    parser.add_argument("--kit", help="installed Mac compiler prefix, with rattle-host")
    parser.add_argument("--runs", type=int, default=3, help="for compare, rounds that count")
    parser.add_argument("--scale", type=int, default=1, help="compare: times every size")
    parser.add_argument("--quiet", type=float, default=3.0, help="compare: the most load allowed")
    parser.add_argument("--patience", type=float, default=10, help="compare: minutes to wait")
    parser.add_argument("--busy", action="store_true", help="compare: any load, and no times")
    parser.add_argument("--keep", type=Path, help="compare: put the programs in this new folder")
    parser.add_argument("--programs", type=Path,
                        help="compare: take the Rust and Rattle programs that --keep put there")
    parser.add_argument("--samples", type=Path, help="compare: write every run to this JSON file")
    blood = parser.add_mutually_exclusive_group()
    blood.add_argument("--blood-archive", type=Path, help="compare: the pinned Mac archive")
    blood.add_argument("--fetch-blood", action="store_true",
                       help=f"compare: download verified Blood {bench.BLOOD}")
    parser.add_argument("--report", type=Path, help="also write the lines to this file")
    arguments = parser.parse_args()
    out = []
    try:
        say(out, common.host())
        say(out, "load before: " + common.run("sysctl", "-n", "vm.loadavg").strip())
        say(out, " ".join(common.run("pmset", "-g", "batt").split()))
        with common.scratch() as folder:
            wanted = list(BUILDS)
            if arguments.what == "compare":
                wanted.insert(1, "checked")
            if arguments.programs:
                tools = (arguments.programs / "tools.txt").read_text().strip()
                built = {name: (arguments.programs.resolve() / f"work-{name}", "")
                         for name in wanted}
            else:
                prefix = common.kit(arguments.kit).resolve()
                tools = (common.run("rustc", "-V").strip() + " at opt-level=3; Rattle builds "
                         "unproved; " + compiler_of(prefix))
                built = {name: build(prefix, folder, name) for name in wanted}
            say(out, tools)
            if arguments.keep:
                arguments.keep.mkdir(parents=True)
                (arguments.keep / "tools.txt").write_text(tools + "\n")
                for program, _ in built.values():
                    shutil.copy(program, arguments.keep)
            for name, (program, _) in built.items():
                say(out, f"  work-{name} SHA-256 {bench.digest(program)}")
            if arguments.fetch_blood or arguments.blood_archive:
                common.need(arguments.what == "compare", "only compare has Blood")
                work = folder / "blood"
                work.mkdir()
                program, made = bench.build_blood(arguments, work, False, HERE / "blood", BLOOD)
                built["blood"] = program, ""
                say(out, f"{made['compiler']}, {' '.join(made['flags'])}, archive SHA-256 "
                         f"{made['archive_sha256']}")
            programs = {name: it[0] for name, it in built.items()}
            notes = {name: it[1] for name, it in built.items()}
            {"compare": compare, "seeds": seeds, "profile": profile}[arguments.what](
                programs, notes, folder, out, arguments)
        say(out, "load after: " + common.run("sysctl", "-n", "vm.loadavg").strip())
    except common.Failed as failure:
        sys.exit(f"FAIL: {failure}")
    finally:
        if arguments.report:
            arguments.report.write_text("\n".join(out) + "\n")


if __name__ == "__main__":
    main()
