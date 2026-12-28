#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""How far the comparison of Rust, Blood and Rattle depends on the inputs.

  python3 -B macos/bench/inputs/inputs.py build PROGRAMS --kit PREFIX --fetch-blood
  python3 -B macos/bench/inputs/inputs.py check PROGRAMS
  python3 -B macos/bench/inputs/inputs.py time PROGRAMS -o TIMES.json
  python3 -B macos/bench/inputs/inputs.py report TIMES.json ...

build   inputs.rs with rustc and each Rattle generator, and blood/inputs.blood, on a Mac
check   that all programs print the same results for every case and seed, and both sorts too
time    rounds of every case and seed in every program, on a quiet Mac
report  the tables from one or more records. It needs no Mac.
"""

import argparse
import json
import math
import re
import statistics
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "workloads"), str(HERE.parent), str(HERE.parents[1] / "observe")]
import bench  # noqa: E402
import common  # noqa: E402
import hosted  # noqa: E402
import run  # noqa: E402

SEEDS = (11, 2718, 31415)
SORTS = ("random", "few", "nearly", "rising", "falling")
# Each kind of work with its kinds of input, and its sizes with how often one repeat does the work.
CASES = {
    "heap": (SORTS, {10_000: 30, 100_000: 3, 1_000_000: 1}),
    "library": (SORTS, {10_000: 30, 100_000: 3, 1_000_000: 1}),
    "small": (("even", "skewed", "runs"), {10_000: 100, 300_000: 4, 10_000_000: 1}),
    "large": (("even", "skewed", "runs"), {10_000: 100, 300_000: 4, 10_000_000: 1}),
    "sum": (("whole", "wide", "tiny"), {10_000: 100, 300_000: 4, 10_000_000: 1}),
    "matrix": (("unit",), {32: 100, 128: 4, 384: 1}),
    "bodies": (("unit",), {5: 80_000, 40: 1250, 320: 20}),
}
WHAT = {"heap": "heap sort, keys", "library": "library's sort, keys",
        "small": "histogram of 256, keys", "large": "histogram of 2^20, keys",
        "sum": "sum and squares, floats", "matrix": "matrix product, rows",
        "bodies": "step of n bodies, bodies"}
# A process repeats all of it, and its median counts. The baseline takes 5 to 40 times as long.
REPEATS = {"baseline": 1}
USUAL = 3
PROGRAMS = ("rust", "checked", "blood", "baseline", "quick", "O3")
LINE = re.compile(r"(\d+) (\d+) (\d+)")


def cells():
    """(work, kind, size, times) of every case."""
    return [(work, kind, size, times) for work, (kinds, sizes) in CASES.items()
            for kind in kinds for size, times in sizes.items()]


def build(arguments):
    """The programs in a new folder, with a record of what made them."""
    folder = arguments.programs.resolve()
    folder.mkdir(parents=True)
    prefix = Path(arguments.kit).resolve()
    host = prefix / "bin/rattle-host"
    common.need(host.is_file(), f"{prefix} has no bin/rattle-host")
    made = {"host": common.host(), "rattle-host": bench.digest(host),
            "rustc": common.run("rustc", "-V").strip(), "left to the baseline": {}, "programs": {}}
    with common.scratch() as scratch:
        for name in PROGRAMS:
            if name == "blood":
                if not arguments.fetch_blood and not arguments.blood_archive:
                    continue
                program, found = bench.build_blood(arguments, scratch, False, HERE / "blood",
                                                   run.BLOOD)
                made["blood"] = f"{found['compiler']}, {' '.join(found['flags'])}"
            elif name in run.RUST:
                program = scratch / name
                common.run("rustc", "--edition", "2024", "-C", "opt-level=3", *run.RUST[name],
                           f"--remap-path-prefix={HERE}=.", HERE / "inputs.rs", "-o", program)
            else:
                work = scratch / f"build-{name}"
                work.mkdir()
                notes = hosted.build(prefix, HERE / "inputs.crates", work / "image.s",
                                     run.BUILDS[name][0], "macos", notes=True, inside=True)
                program = hosted.link(work / "image.s", scratch / name)
                if name != "baseline":
                    made["left to the baseline"][name] = sorted(set(re.findall(
                        r"note: `(.+?)`.* is left to the baseline generator", notes)))
            (folder / name).write_bytes(program.read_bytes())
            (folder / name).chmod(0o755)
            made["programs"][name] = {"sha256": bench.digest(folder / name),
                                      "bytes": (folder / name).stat().st_size}
    (folder / "made.json").write_text(json.dumps(made, indent=1) + "\n")
    print(json.dumps(made, indent=1))


def once(program, work, kind, size, seed, times, repeats):
    """The result, and for each repeat the nanoseconds of making the input and of the work."""
    done = subprocess.run([program, work, kind, str(size), str(seed), str(times),
                           str(repeats)], stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=1800)
    where = f"{Path(program).name} {work} {kind} {size} {seed}"
    common.need(done.returncode == 0, f"{where} ended with {done.returncode}: {done.stderr[-500:]}")
    lines = [LINE.fullmatch(line) for line in done.stdout.splitlines()]
    common.need(len(lines) == repeats and all(lines), f"{where} printed {done.stdout[:200]}")
    results = {line[1] for line in lines}
    common.need(len(results) == 1, f"{where}: its repeats differ: {results}")
    return results.pop(), [(int(line[2]), int(line[3])) for line in lines]


def programs_in(folder):
    made = json.loads((folder / "made.json").read_text())
    found = {}
    for name, it in made["programs"].items():
        found[name] = folder.resolve() / name
        common.need(bench.digest(found[name]) == it["sha256"], f"{name} isn't the program built")
    return made, found


def check(programs):
    """The results of every case and seed, which have to be the same in all programs."""
    results = {}
    for work, kind, size, times in cells():
        for seed in SEEDS:
            lines = {name: once(program, work, kind, size, seed, times, 1)[0]
                     for name, program in programs.items()}
            common.need(len(set(lines.values())) == 1,
                        f"{work} {kind} {size} {seed}: the results differ: {lines}")
            results[work, kind, size, seed] = next(iter(lines.values()))
    for (work, kind, size, seed), line in results.items():
        if work == "heap":
            common.need(line == results["library", kind, size, seed],
                        f"the two sorts of {kind} {size} {seed} differ")
        others = [results[work, kind, size, it] for it in SEEDS if it != seed]
        common.need(line not in others, f"{work} {kind} {size}: two seeds give the same")
    return results


def short(number):
    """Four digits are more than the clock is good for."""
    return int(float(f"{number:.4g}"))


def summary(samples):
    """Medians of making and of working, and the slowest work, in nanoseconds."""
    return [short(statistics.median(it[0] for it in samples)),
            short(statistics.median(it[1] for it in samples)), short(max(it[1] for it in samples))]


def measure(programs, results, rounds, limit, patience, save):
    """Rounds of every case and seed. Only those that start and end at a low load are kept."""
    names, kept, dropped = list(programs), [], 0
    while len(kept) < rounds and dropped <= rounds:
        before, runs = run.wait_for_quiet(limit, patience), []
        turn = len(kept) + dropped
        for at, (work, kind, size, times) in enumerate(cells()):
            for seed in SEEDS:
                shift = (turn + at) % len(names)
                found = {}
                for name in names[shift:] + names[:shift]:
                    line, samples = once(programs[name], work, kind, size, seed, times,
                                         REPEATS.get(name, USUAL))
                    common.need(line == results[work, kind, size, seed],
                                f"{name} {work} {kind} {size} {seed} prints {line} now")
                    found[name] = summary(samples)
                runs.append([found[name] for name in names])
        after = run.load()
        if after <= limit:
            kept.append({"load": [round(before, 2), round(after, 2)], "runs": runs})
        else:
            dropped += 1
        print(f"round {turn + 1}: load {before:.2f} to {after:.2f}, {len(kept)} kept", flush=True)
        save(kept, dropped)
    common.need(kept, f"all {dropped} rounds ended at a load above {limit}")


def time_all(arguments):
    made, programs = programs_in(arguments.programs)
    host = common.host()
    results = check(programs)
    print(f"{len(results)} inputs give the same result in {', '.join(programs)}", flush=True)

    def save(kept, dropped):
        arguments.output.write_text(json.dumps(
            {"host": host, "made": made, "names": list(programs), "seeds": SEEDS,
             "cells": cells(), "each": ["ns making", "ns working", "ns slowest work"],
             "results": list(results.values()), "left out": dropped, "rounds": kept},
            separators=(",", ":")) + "\n")

    measure(programs, results, arguments.rounds, arguments.quiet, arguments.patience, save)


class Record:
    """One machine's rounds: `made`, `worked` and `slowest` by program and input."""

    def __init__(self, data, letter="a"):
        self.data, self.letter, self.names = data, letter, data["names"]
        self.times = {tuple(it[:3]): it[3] for it in data["cells"]}
        self.inputs = [(work, kind, size, seed) for work, kind, size, _ in data["cells"]
                       for seed in data["seeds"]]
        self.made, self.worked, self.slowest = {}, {}, {}
        for it in data["rounds"]:
            common.need(len(it["runs"]) == len(self.inputs), "a round lacks some inputs")
            for case, row in zip(self.inputs, it["runs"]):
                for name, values in zip(self.names, row):
                    for table, value in zip((self.made, self.worked, self.slowest), values):
                        table.setdefault((name, *case), []).append(value)

    def together(self, name, case):
        """Making an input and using it once, as if the two were not timed apart.

        A sort's inputs are made as often as they are used. The others are made once."""
        uses = 1 if case[0] in ("heap", "library") else self.times[tuple(case[:3])]
        return [a + b / uses for a, b in zip(self.made[(name, *case)], self.worked[(name, *case)])]

    def over(self, name, case, rounds=slice(None)):
        """The median ratio of the work to Rust's in the same round."""
        return over(self.worked[(name, *case)][rounds], self.worked[("rust", *case)][rounds])


def over(ours, rust):
    return statistics.median(a / b for a, b in zip(ours, rust))


def factor(values):
    return max(values) / min(values)


def three(values, form="{:.2f}"):
    """The median, the value that nine in ten don't exceed, and the most."""
    values = sorted(values)
    return "  ".join(form.format(it) for it in (
        statistics.median(values), values[math.ceil(0.9 * len(values)) - 1], values[-1]))


def far(values):
    """The places of the values far from their median: over 5 times the usual distance, and 5%."""
    middle = statistics.median(values)
    usual = 1.4826 * statistics.median(abs(it - middle) for it in values)
    return [at for at, it in enumerate(values) if abs(it - middle) > max(5 * usual, 0.05 * middle)]


def grouped(record, name):
    """The ratios to Rust that differ in one thing only: {thing: {the rest: {value: ratio}}}."""
    groups = {"seed": {}, "size": {}, "kind": {}}
    for case in record.inputs:
        work, kind, size, seed = case
        for what, same, value in (("seed", (work, kind, size), seed), ("size", (work, kind), size),
                                  ("kind", (work, size), kind)):
            groups[what].setdefault(same, {}).setdefault(value, []).append(record.over(name, case))
    return {what: {same: {value: statistics.median(it) for value, it in by.items()}
                   for same, by in group.items() if len(by) > 1} for what, group in groups.items()}


def changes(record, name):
    """By what factor the ratio to Rust changes with one thing, everything else being the same.

    "nothing" is a control: the same input, with the rounds in three parts. It shows what three
    measurements of one thing differ by."""
    parts = [slice(at, None, 3) for at in range(3)]
    found = {"nothing": {case: factor([record.over(name, case, it) for it in parts])
                         for case in record.inputs}}
    for what, group in grouped(record, name).items():
        found[what] = {same: factor(by.values()) for same, by in group.items()}
    return found


def agreement(one, other, name, what):
    """The correlation between two machines of how each value moves the ratio (its logarithm).

    About 1 if the inputs cause what is seen, and about 0 if chance does."""
    moves = []
    for record in (one, other):
        moves.append([])
        for by in grouped(record, name)[what].values():
            logs = [math.log(it) for it in by.values()]
            moves[-1] += [it - statistics.mean(logs) for it in logs]
    if any(max(it) == min(it) for it in moves):
        return math.nan
    return statistics.correlation(*moves)


def ratio_tables(records, names, say):
    """The work, the making of its input, and what both together would have shown."""
    shown = [tuple(it[:3]) for it in records[0].data["cells"]]
    seeds = records[0].data["seeds"]

    def rust(cell, table):
        return statistics.median(value for it in records for seed in seeds
                                 for value in getattr(it, table)[("rust", *cell, seed)])

    def row(cell, series):
        """Of each program: the median ratio, and the least and most by seed and machine."""
        for name in names:
            found = [over(series(it, name, (*cell, seed)), series(it, "rust", (*cell, seed)))
                     for it in records for seed in seeds]
            yield f"{statistics.median(found):.2f} ({min(found):.2f}-{max(found):.2f})"

    def table(title, head, first, series):
        say()
        say(title)
        say(f"{'':24}{'kind':8}{'size':>9}{head:>10}" + "".join(f"{it:>22}" for it in names))
        for cell in shown:
            if (start := first(cell)) is not None:
                say(f"{WHAT[cell[0]]:24}{cell[1]:8}{cell[2]:>9}{start:>10}"
                    + "".join(f"{it:>22}" for it in row(cell, series)))

    def made(cell):
        """Rust's time for making the input. A clock of whole microseconds says nothing of less."""
        return found if (found := rust(cell, "made")) >= 20_000 else None

    def share(cell):
        if made(cell) is None:
            return None
        both = statistics.median(value for it in records for seed in seeds
                                 for value in it.together("rust", (*cell, seed)))
        return f"{rust(cell, 'made') / both:.0%}"

    table("The work alone, over Rust's in the same round: median (least-most by seed and machine)",
          "Rust, us", lambda cell: f"{rust(cell, 'worked') / records[0].times[cell] / 1000:.1f}",
          lambda it, name, case: it.worked[(name, *case)])
    table("Making the input alone, over Rust's, where that takes 20 us or more",
          "Rust, us", lambda cell: made(cell) and f"{made(cell) / 1000:.0f}",
          lambda it, name, case: it.made[(name, *case)])
    table("Making an input and using it once, over Rust's, and the share of making in Rust's time",
          "share", share, lambda it, name, case: it.together(name, case))


def change_tables(records, names, say):
    found = {(it.letter, name): changes(it, name) for it in records for name in names}
    say()
    say("The factor by which a ratio to Rust changes with one thing: median, nine in ten, most")
    say(f"{'':12}" + "".join(f"{it:>20}" for it in names))
    for it in records:
        for what in ("nothing", "seed", "size", "kind"):
            say(f"{it.letter:3}{what:9}" + "".join(
                f"{three(found[it.letter, name][what].values()):>20}" for name in names))
    if len(records) > 1:
        say(f"{'':3}{'machine':9}" + "".join(
            f"{three([factor([it.over(name, case) for it in records]) for case in it.inputs]):>20}"
            for name in names))
        say()
        say("How far machines a and b agree on what each seed, size or kind does to a ratio: 1 if the")
        say("input causes it, about 0 if chance does (correlation of the logarithms)")
        for what in ("seed", "size", "kind"):
            say(f"{'':3}{what:9}" + "".join(
                f"{agreement(*records[:2], name, what):>20.2f}" for name in names))
    for what in ("seed", "size", "kind"):
        say()
        say(f"Where the {what} matters most (the least of the machines' factors)")
        for name in names:
            least = {same: min(found[it.letter, name][what][same] for it in records)
                     for same in found[records[0].letter, name][what]}
            most = sorted(least, key=least.get, reverse=True)[:4]
            say(f"  {name:10}" + "; ".join(f"{' '.join(map(str, it))}: {least[it]:.2f}"
                                           for it in most))


def outlier_tables(records, say):
    say()
    say("Runs far from the median of their program, input and machine (5 times the usual distance "
        "and 5%),")
    say("and the range of an input's runs over their median: median, nine in ten, most")
    say(f"{'':3}{'program':10}{'runs':>7}{'far':>6}{'slower':>8}{'faster':>8}{'range':>24}")
    farthest = []
    for it in records:
        rounds = [0] * len(it.data["rounds"])
        for name in it.names:
            ranges, places = [], []
            for case in it.inputs:
                values = it.worked[(name, *case)]
                middle = statistics.median(values)
                ranges.append((max(values) - min(values)) / middle)
                for at in far(values):
                    rounds[at] += 1
                    places.append(values[at] / middle)
                    farthest.append((values[at] / middle, it.letter, at + 1, name, case))
            slower = sum(at > 1 for at in places)
            say(f"{it.letter:3}{name:10}{len(it.inputs) * len(rounds):>7}{len(places):>6}"
                f"{slower:>8}{len(places) - slower:>8}{three(ranges, '{:.1%}'):>24}")
        say(f"{'':3}by round: {' '.join(map(str, rounds))}")
    say()
    say("The farthest")
    farthest.sort(key=lambda it: max(it[0], 1 / it[0]), reverse=True)
    for times, letter, at, name, case in farthest[:12]:
        say(f"  {times:.2f} of the median: {letter}, round {at}, {name}, {' '.join(map(str, case))}")
    say()
    say("The slowest repeat over the median repeat of its process: median, nine in ten, most")
    for it in records:
        for name in it.names:
            if REPEATS.get(name, USUAL) > 1:
                say(f"{it.letter:3}{name:10}" + three([
                    a / b for case in it.inputs
                    for a, b in zip(it.slowest[(name, *case)], it.worked[(name, *case)])]))


def report(records, say):
    first = records[0]
    common.need(all((it.names, it.inputs, it.data["made"], it.data["results"])
                    == (first.names, first.inputs, first.data["made"], first.data["results"])
                    for it in records), "the records are not of the same programs and inputs")
    common.need(all(len(it.data["rounds"]) >= 3 for it in records), "a record needs three rounds")
    for it in records:
        loads = [load for one in it.data["rounds"] for load in one["load"]]
        say(f"{it.letter}: {it.data['host']}, {len(it.data['rounds'])} rounds at a load of "
            f"{min(loads)} to {max(loads)}, {it.data['left out']} left out")
    say(f"seeds {', '.join(map(str, first.data['seeds']))}: {len(first.inputs)} inputs, each with "
        "the same result in every program and round")
    names = [it for it in first.names if it != "rust"]
    ratio_tables(records, names, say)
    change_tables(records, names, say)
    outlier_tables(records, say)
    made = first.data["made"]
    say()
    say(f"built on {made['host']} with {made['rustc']}, {made.get('blood', 'no Blood')} and "
        f"rattle-host {made['rattle-host'][:12]}, unproved")
    for name, left in made["left to the baseline"].items():
        say(f"{name} left to the baseline: {', '.join(left) or 'nothing'}")
    for name, it in made["programs"].items():
        say(f"  {name:10}{it['bytes']:>9} bytes, SHA-256 {it['sha256']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    actions = parser.add_subparsers(dest="action", required=True)
    make = actions.add_parser("build")
    make.add_argument("programs", type=Path, help="a new folder")
    make.add_argument("--kit", required=True, help="Mac compiler prefix with bin/rattle-host")
    blood = make.add_mutually_exclusive_group()
    blood.add_argument("--blood-archive", type=Path, help="the pinned Mac archive")
    blood.add_argument("--fetch-blood", action="store_true", help=f"download Blood {bench.BLOOD}")
    actions.add_parser("check").add_argument("programs", type=Path)
    timing = actions.add_parser("time")
    timing.add_argument("programs", type=Path)
    timing.add_argument("--rounds", type=int, default=12, help="rounds that count")
    timing.add_argument("--quiet", type=float, default=2.5, help="the most load allowed")
    timing.add_argument("--patience", type=float, default=25, help="minutes to wait for it")
    timing.add_argument("-o", "--output", type=Path, required=True)
    actions.add_parser("report").add_argument("records", type=Path, nargs="+")
    arguments = parser.parse_args()
    try:
        if arguments.action == "build":
            build(arguments)
        elif arguments.action == "check":
            made, programs = programs_in(arguments.programs)
            print(f"{len(check(programs))} inputs give the same result in {', '.join(programs)}")
        elif arguments.action == "time":
            time_all(arguments)
        else:
            report([Record(json.loads(it.read_text()), chr(97 + at))
                    for at, it in enumerate(arguments.records)],
                   lambda line="": print(line.rstrip()))
    except common.Failed as failure:
        sys.exit(f"FAIL: {failure}")


if __name__ == "__main__":
    main()
