#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build work.rs with rustc and with each Rattle generator, and measure it on this Mac.

  python3 -B macos/bench/workloads/run.py compare|seeds|profile --kit PREFIX [--report FILE]

compare  fifteen workloads, Rust and four Rattle builds: time, instructions, cycles
seeds    sort, histogram and floating point over three sizes and three seeds, generation apart
profile  compression, trees, numbers and atomics: fallbacks, code size and time per generator
"""

import argparse
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "observe"))
import common  # noqa: E402
import hosted  # noqa: E402

SIZES = {"loops": 20_000_000, "sort": 1_000_000, "maps": 1_000_000, "lookup": 1_000_000,
         "parse": 1_000_000, "hash": 2_000_000, "tree": 500_000, "queue": 1_000_000,
         "files": 400, "sieve": 10_000_000, "compress": 4_000_000, "decompress": 1_000_000,
         "atomics": 2_000_000, "histogram": 10_000_000, "floats": 4_000_000}
BUILDS = {"rust": None, "baseline": ("baseline", ()), "quick": ("quick", ()),
          "O3": ("O3", ()), "whole": ("O3", ("--whole-program",))}


def build(prefix, folder, name):
    """The program, and the compiler's notes."""
    program = folder / f"work-{name}"
    if name == "rust":
        common.run("rustc", "--edition", "2024", "-C", "opt-level=3", HERE / "work.rs",
                   "-o", program)
        return program, ""
    generator, extra = BUILDS[name]
    work = folder / name
    work.mkdir()
    said = hosted.build(prefix, HERE / "work.crates", work / "image.s", generator, "macos",
                        notes=True, extra=extra)
    return hosted.link(work / "image.s", program), said


def once(program, folder, workload, size, seed):
    """One run: what it printed, and its seconds, instructions, cycles."""
    command = ["/usr/bin/time", "-l", program, workload, str(size), str(seed)]
    began = time.perf_counter()
    done = subprocess.run(command, cwd=folder, capture_output=True, text=True, timeout=1800)
    seconds = time.perf_counter() - began
    common.need(done.returncode == 0,
                f"{program.name} {workload} ended with {done.returncode}: {done.stderr[-1000:]}")
    counted = {what: int(re.search(rf"(\d+)\s+{what}", done.stderr)[1])
               for what in ("instructions retired", "cycles elapsed")}
    return done.stdout.strip(), seconds, *counted.values()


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


def source_of(prefix):
    info = prefix / "BUILDINFO.json"
    found = re.search(r'[0-9a-f]{40}', info.read_text()) if info.is_file() else None
    return found[0][:12] if found else "unknown"


def say(out, line=""):
    print(line, flush=True)
    out.append(line)


def compare(programs, notes, folder, out, runs):
    say(out, f"{'workload':11}{'size':>9}  " + "".join(f"{n:>17}" for n in programs) + "   blood")
    say(out, f"{'':22}" + "".join(f"{'ms / M instr':>17}" for _ in programs))
    totals = {}
    for workload, size in SIZES.items():
        line, found = measure(programs, folder, workload, size, 1, runs)
        other, _ = measure({"rust": programs["rust"]}, folder, workload, size, 2, 1)
        common.need(line != other or workload in ("sieve", "files"),
                    f"{workload} prints the same for two seeds, so its line shows little")
        say(out, f"{workload:11}{size:>9}  " + "".join(
            f"{found[n]['ms']:>8.0f} /{found[n]['instructions'] / 1e6:>7.0f}" for n in programs)
            + "   not run")
        totals[workload] = found
    say(out)
    say(out, "cycles, millions")
    for workload, found in totals.items():
        say(out, f"{workload:22}" + "".join(f"{found[n]['cycles'] / 1e6:>17.0f}" for n in programs))


def seeds(programs, notes, folder, out, runs):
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


def profile(programs, notes, folder, out, runs):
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
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--report", type=Path, help="also write the lines to this file")
    arguments = parser.parse_args()
    prefix, out = common.kit(arguments.kit), []
    try:
        say(out, common.host())
        say(out, "load before: " + common.run("sysctl", "-n", "vm.loadavg").strip())
        say(out, common.run("rustc", "-V").strip() + " at opt-level=3; Rattle builds unproved; "
            "kit source " + source_of(prefix) + "; Blood: not installed, not run")
        with common.scratch() as folder:
            built = {name: build(prefix, folder, name) for name in BUILDS}
            programs = {name: it[0] for name, it in built.items()}
            notes = {name: it[1] for name, it in built.items()}
            {"compare": compare, "seeds": seeds, "profile": profile}[arguments.what](
                programs, notes, folder, out, arguments.runs)
        say(out, "load after: " + common.run("sysctl", "-n", "vm.loadavg").strip())
    except common.Failed as failure:
        sys.exit(f"FAIL: {failure}")
    finally:
        if arguments.report:
            arguments.report.write_text("\n".join(out) + "\n")


if __name__ == "__main__":
    main()
