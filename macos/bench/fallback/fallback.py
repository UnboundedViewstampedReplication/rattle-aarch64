#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Show what each Rattle generator compiles in five programs, what it leaves to the baseline generator, and the cost.

  fallback.py build HOST ZLIB OUT    on a Mac: every program with each generator and rustc, as Linux and Mac files
  fallback.py earlier HOST OUT       on a Mac: the same programs with the O3 of an earlier compiler, beside the others
  fallback.py code OUT               who made each function, why a function was left, and the size of the code
  fallback.py count OUT QEMU PLUGIN  on Linux: the instructions that run in each generator's code, under QEMU
  fallback.py measure OUT            on a Mac: cycles, instructions and time of each program, in turns
  fallback.py tables                 the README's tables, from results/

ZLIB is zlib-1.4.tar.gz, whose files are the input of compress. `code`, `count` and `measure` write their results
to results/, or to the folder that --results names.
"""
import argparse
import bisect
import collections
import concurrent.futures
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import statistics
import struct
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
MAC = HERE.parents[1]
ROOT = MAC.parent
sys.path[:0] = [str(MAC), str(MAC / "optimizer"), str(MAC / "observe"), str(MAC / "levels"), str(MAC / "compression")]
import common  # noqa: E402
import cross  # noqa: E402
import hosted  # noqa: E402
import levels  # noqa: E402
import mir_replay  # noqa: E402
import build as zlib_example  # noqa: E402
import rust as zlib_in_rust  # noqa: E402

PROGRAMS = ("compress", "decompress", "trees", "numbers", "atomics")
OWN = PROGRAMS[2:]
BUILDS = {"baseline": ("--baseline",), "quick": (), "O3": ("-O3",), "whole": ("-O3", "--whole-program")}
OPTIMIZED = tuple(BUILDS)[1:]
# O3 of another compiler, to see what the same program costs without today's fallbacks.
EARLIER = "earlier O3"
# Each row is one way to run a program: the program, its arguments and the file that it reads.
ROWS = {
    "compress, level 1": ("compress", ("1",), "input"),
    "compress, level 6": ("compress", ("6",), "input"),
    "compress, level 9": ("compress", ("9",), "input"),
    "decompress": ("decompress", (), "stream"),
    "trees": ("trees", ("200000", "1"), None),
    "numbers": ("numbers", ("100000", "1"), None),
    "atomics": ("atomics", ("1000000", "1"), None),
}
ZLIB_SHA = json.loads((MAC / "compression/streams.json").read_text())["zlib_sha256"]
# Who wrote a function: the build's own generator, the baseline generator in its place, or the baseline
# generator as in every build (a thunk is where a call through a pointer enters). The linker's routines are the rest.
MADE = ("own", "fallback", "thunk", "linker")
UNNOTED = "generic code that callers share: the compiler gives no note"
# The code of three x86-64 operations that today's O3 has no proof for (`is_declined` in o3/assemble/src/walk.rt),
# as mask and value of the ARM64 instruction that does the work.
UNPROVED = {"Cvtdq2ps (scvtf)": (0xFFFFFC00, 0x4E21D800), "Pmaddwd (smull)": (0xBFE0FC00, 0x0E60C000),
            "Pmuludq (umull)": (0xBFE0FC00, 0x2EA0C000)}


def digest(data):
    return hashlib.sha256(data if isinstance(data, bytes) else Path(data).read_bytes()).hexdigest()


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=1) + "\n")


def load(path):
    return json.loads(path.read_text())


def file_of(program, build):
    return f"{program}-{build.replace(' ', '-')}"


# Building.

def command(host, program, flags, output):
    """The compiler's command for a Linux file, which names every function."""
    library = [(name, cross.ROOT / "library" / name / "src/lib.rt", deps) for name, deps in cross.LIBRARY.items()]
    if program in OWN:
        crates = [(program, HERE / "programs" / f"{program}.rs", ("core", "std"))]
    else:
        crates = [(name, zlib_example.root(name), ("core", "std", *zlib_example.CRATES[name][1]))
                  for name in zlib_example.needed(program)]
    return [host, "build", "--unproved", "--notes", "--threads", "2", "--target", "aarch64-linux",
            "--library-crates", ",".join(cross.LIBRARY), "--crate-name", program, *flags, "--output", output,
            *(f"{name}=" + ",".join([str(path), *deps]) for name, path, deps in library + crates)]


def compile_one(host, out, program, build):
    """The Mac program is made from the Linux file, by the translator that the compiler's Mac target uses too."""
    name, began = file_of(program, build), time.monotonic()
    elf = out / f"{name}.elf"
    flags = BUILDS["O3"] if build == EARLIER else BUILDS[build]
    done = subprocess.run([str(it) for it in command(host, program, flags, elf)], capture_output=True,
                          text=True, stdin=subprocess.DEVNULL, timeout=3600)
    common.need(done.returncode == 0, f"{program} {build}: {done.stderr[-3000:]}")
    mac = mir_replay.link(out, elf, name)
    (out / f"{name}.s").unlink()
    hosted.same_code(elf, mac)
    print(f"{program} {build}: {time.monotonic() - began:.0f} s", flush=True)
    return {"elf_sha256": digest(elf), "sha256": digest(mac), "notes": levels.notes(done.stderr)}


def build(args):
    host, out, archive = args.host.resolve(), args.out.resolve(), args.zlib.read_bytes()
    common.need(digest(archive) == ZLIB_SHA, "that isn't the pinned zlib-1.4.tar.gz")
    out.mkdir(parents=True)
    (out / "input").write_bytes(gzip.decompress(archive))
    before = Path.cwd()
    os.chdir(out)
    mir_replay.translator(out)
    os.chdir(before)
    record = {"compiler_sha256": digest(host), "commit": args.commit or commit(), "host": common.host(),
              "rustc": common.run("rustc", "-V").strip(), "programs": {it: {} for it in PROGRAMS}}
    zlib_in_rust.build(out / "rust")
    for program in PROGRAMS:
        if program in OWN:
            common.run("rustc", "--edition=2024", "-O", "-Coverflow-checks=on", f"--remap-path-prefix={HERE}=.",
                       HERE / "programs" / f"{program}.rs", "-o", out / f"{program}-rust")
        else:
            shutil.move(out / "rust" / program, out / f"{program}-rust")
    shutil.rmtree(out / "rust")
    compile_all(host, out, BUILDS, args.jobs, record)
    (out / "stream").write_bytes(subprocess.run([out / "compress-O3", "6"], stdin=(out / "input").open("rb"),
                                                capture_output=True, check=True).stdout)
    save(out / "build.json", record)


def compile_all(host, out, builds, jobs, record):
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        waiting = {(program, name): pool.submit(compile_one, host, out, program, name)
                   for program in PROGRAMS for name in builds}
        for (program, name), job in waiting.items():
            record["programs"][program][name] = job.result()


def earlier(args):
    host, out = args.host.resolve(), args.out.resolve()
    record = load(out / "build.json")
    compile_all(host, out, [EARLIER], args.jobs, record)
    save(out / "build.json", record | {"earlier_compiler_sha256": digest(host)})


def commit():
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                          check=True).stdout.strip()


# Who made which function.

def functions(elf, build, noted):
    """[name, address, size, who made it] of each function in a Linux file, by address."""
    data, found = elf.read_bytes(), []
    for name, address, size, at in levels.validate._functions(data):
        code = data[at:at + size]
        if name.endswith(levels.THUNK):
            made = "thunk"
        elif "::" not in name and name.partition("#")[0] not in noted:
            made = "linker"
        elif build != "baseline" and code.startswith(levels.FRAME) and not levels.wraps(code, address):
            made = "fallback"
        else:
            made = "own"
        found.append((name, address, size, made))
    return sorted(found, key=lambda it: it[1])


def noted_as_left(notes):
    return {name: why for name, loss, why in notes if loss == levels.LEFT}


def reason(name, left):
    return left.get(name) or left.get(name.partition("#")[0]) or UNNOTED


def unproved(code):
    words = [word for word, in struct.iter_unpack("<I", code)]
    return [name for name, (mask, value) in UNPROVED.items() if any(word & mask == value for word in words)]


def code_of(elf, build, notes):
    left = noted_as_left(notes)
    rows = functions(elf, build, left)
    sums = {made: [0, 0] for made in MADE}
    for _, _, size, made in rows:
        sums[made][0] += 1
        sums[made][1] += size
    fallbacks = [[name, size, reason(name, left)] for name, _, size, made in rows if made == "fallback"]
    here = {name for name, *_ in rows} | {name.partition("#")[0] for name, *_ in rows}
    others = collections.Counter(loss.split(" in `")[0] for name, loss, _ in notes
                                 if loss != levels.LEFT and name in here)
    # A noted function in the program that doesn't look like the baseline generator's would be a mistake of ours.
    wrong = [name for name, _, _, made in rows if made == "own" and build != "baseline"
             and (name in left or name.partition("#")[0] in left)]
    data = elf.read_bytes()
    vectors = {name: [size, found] for name, _, size, at in levels.validate._functions(data)
               if "::" in name and (found := unproved(data[at:at + size]))}
    return {"functions_and_bytes": sums, "fallbacks": fallbacks, "noted_in_all_crates": len(left),
            "other_notes": dict(others), "noted_but_not_framed": wrong,
            "unproved_vectors": vectors}


def rust_size(program):
    """Bytes of the text section of rustc's program, with the library that it links statically."""
    _, sections = common.sections(program)
    return next(size for segment, name, _, _, size, *_ in sections if (segment, name) == ("__TEXT", "__text"))


def code(args):
    record = load(args.out / "build.json")
    result = {key: value for key, value in record.items() if key != "programs"} | {"programs": {}}
    for program in PROGRAMS:
        result["programs"][program] = {
            name: code_of(args.out / f"{file_of(program, name)}.elf", name, built["notes"])
            for name, built in record["programs"][program].items()}
        result["programs"][program]["rust"] = {"bytes": rust_size(args.out / f"{program}-rust")}
    save(args.results / "code.json", result)


# Which code runs.

def run_input(out, row):
    return (out / ROWS[row][2]).open("rb") if ROWS[row][2] else subprocess.DEVNULL


def sorted_functions(out, program, build, record):
    return functions(out / f"{file_of(program, build)}.elf", build,
                     noted_as_left(record["programs"][program][build]["notes"]))


def fallback_names(out, program, builds, record):
    """The functions that at least one of the builds left to the baseline generator."""
    return {name.partition("#")[0] for build in builds for name, _, _, made in sorted_functions(
        out, program, build, record) if made == "fallback"}


def count_one(args, row, build, record, named):
    """Instructions by who made the code, and those of the named functions: [name, who made it, calls, instructions]."""
    program, words, _ = ROWS[row]
    elf, rows = args.out / f"{file_of(program, build)}.elf", sorted_functions(args.out, program, build, record)
    with tempfile.NamedTemporaryFile("r") as counted:
        done = subprocess.run([args.qemu, "-plugin", f"{args.plugin},output={counted.name}", elf, *words],
                              stdin=run_input(args.out, row), capture_output=True, timeout=1800)
        common.need(done.returncode == 0, f"{row} {build} ended with {done.returncode}: {done.stderr[-1000:]}")
        lines = [line.split() for line in counted.read().splitlines()]
    entry = int(lines[0][1], 16)
    base = entry - int.from_bytes(elf.read_bytes()[24:32], "little")
    starts = [address for _, address, _, _ in rows]
    ran, calls, outside = collections.Counter(), collections.Counter(), 0
    for address, length, runs in lines[1:]:
        address, length, runs = int(address, 16) - base, int(length, 16), int(runs, 16)
        # A block can go on into the next function if no jump ends it, so each instruction is looked up.
        for at in range(address, address + 4 * length, 4):
            index = bisect.bisect_right(starts, at) - 1
            if index < 0 or at >= starts[index] + rows[index][2]:
                outside += runs
                continue
            ran[index] += runs
            if at == starts[index]:
                calls[index] += runs
    sums = dict.fromkeys(MADE, 0) | {"outside": outside}
    for index, instructions in ran.items():
        sums[rows[index][3]] += instructions
    return digest(done.stdout), {
        "instructions": sums, "functions_that_ran": dict(collections.Counter(rows[it][3] for it in ran)),
        "named": sorted(([rows[it][0], rows[it][3], calls[it], n] for it, n in ran.items()
                         if rows[it][0].partition("#")[0] in named), key=lambda it: -it[3])}


def count(args):
    record = load(args.out / "build.json")
    builds = list(record["programs"][PROGRAMS[0]])
    named = {it: fallback_names(args.out, it, builds, record) for it in PROGRAMS}
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        jobs = {(row, name): pool.submit(count_one, args, row, name, record, named[ROWS[row][0]])
                for row in ROWS for name in builds}
        found = {key: job.result() for key, job in jobs.items()}
    result = {}
    for row in ROWS:
        common.need(len({found[row, name][0] for name in builds}) == 1, f"{row}: the outputs differ")
        result[row] = {name: found[row, name][1] for name in builds}
    save(args.results / "count.json", {"qemu": common.run(args.qemu, "--version").splitlines()[0], "rows": result})


# How long it takes.

def once(out, row, build):
    program, words, _ = ROWS[row]
    began = time.perf_counter()
    done = subprocess.run(["/usr/bin/time", "-l", out / file_of(program, build), *words], stdin=run_input(out, row),
                          capture_output=True, timeout=1800)
    seconds, said = time.perf_counter() - began, done.stderr.decode()
    common.need(done.returncode == 0, f"{row} {build} ended with {done.returncode}: {said[-1000:]}")
    counted = [re.search(rf"(\d+)\s+{what}", said) for what in ("cycles elapsed", "instructions retired")]
    return digest(done.stdout), [round(seconds * 1000, 2), *(int(it[1]) if it else 0 for it in counted)]


def measure(args):
    """Every round runs each row in each build once, in an order that turns.

    The baseline build takes about ten times as long as the others together, so it runs in every fourth round.
    `whole` runs nearly the same instructions as O3, and is left out."""
    names = ["rust", *load(args.out / "build.json")["programs"][PROGRAMS[0]]]
    names.remove("whole")
    samples = {row: {name: [] for name in names} for row in ROWS}
    printed, loads = {}, []
    for turn in range(args.rounds):
        loads.append(round(os.getloadavg()[0], 1))
        for row in ROWS:
            for name in names[turn % len(names):] + names[:turn % len(names)]:
                if name == "baseline" and turn % 4:
                    continue
                output, sample = once(args.out, row, name)
                common.need(printed.setdefault(row, output) == output, f"{row}: {name} gives something else")
                samples[row][name].append(sample)
        save(args.results / f"{args.name}.json", {
            "host": common.host(), "each": ["milliseconds", "cycles", "instructions"],
            "load": [*loads, round(os.getloadavg()[0], 1)], "outputs": printed, "samples": samples})


def ratio(samples, name, over, what):
    """The median of a build's ratio to another in the same round, and the least and the most."""
    found = [a[what] / b[what] for a, b in zip(samples[name], samples[over])]
    return statistics.median(found), min(found), max(found)


def middle(samples, name, what):
    return statistics.median(it[what] for it in samples[name])


# The README's tables.

SHOWN = ("quick", "O3", EARLIER)  # `whole` is close to O3 everywhere, so only the results have it.


def percent(part, whole):
    share = 100 * part / whole
    return "0" if not part else f"{share:.1f} %" if share >= 0.05 else "< 0.1 %"


def table(head, rows):
    lines = ["| " + " | ".join(head) + " |", "|" + "|".join([" --- "] + [" ---: "] * (len(head) - 1)) + "|"]
    return "\n".join(lines + ["| " + " | ".join(str(it) for it in row) + " |" for row in rows])


def code_table(found):
    rows = []
    for program, builds in found["programs"].items():
        for name in ("baseline", *SHOWN):
            sums = builds[name]["functions_and_bytes"]
            total = sum(size for _, size in sums.values())
            rows.append([f"`{program}`", name, *(sums[made][0] for made in MADE), f"{total:,}",
                         percent(sums["fallback"][1], total), f"{total / builds['rust']['bytes']:.2f}"])
    return table(["Program", "Build", "Own functions", "Left to the baseline", "Thunks", "Linker's", "Code, bytes",
                  "Left, of the bytes", "Code over rustc's"], rows)


def reason_table(found):
    """Each reason, and the functions that the programs have from the baseline generator for it."""
    where = collections.defaultdict(set)
    for program, builds in found["programs"].items():
        for name in SHOWN:
            for function, _, why in builds[name]["fallbacks"]:
                where[SHOWN.index(name), why].add(function.partition("#")[0])
    return table(["Build", "Reason", "Functions"], [[SHOWN[at], why, len(it)] for (at, why), it in sorted(where.items())])


def run_table(found):
    rows = []
    for row, builds in found["rows"].items():
        for name in SHOWN:
            sums = builds[name]["instructions"]
            total = sum(sums.values())
            rows.append([row, name, f"{total / 1e6:,.0f}", percent(sums["own"], total), percent(sums["fallback"], total),
                         percent(total - sums["own"] - sums["fallback"], total)])
    return table(["Run", "Build", "Million instructions", "Own code", "Left to the baseline", "Linker's and thunks"], rows)


def declined_table(found):
    """What today's O3 leaves to the baseline generator, beside the same function from the earlier O3."""
    rows = {}
    for program, builds in found["programs"].items():
        for function, size, _ in builds["O3"]["fallbacks"]:
            before, operations = builds[EARLIER]["unproved_vectors"].get(function, (0, ["none of the three"]))
            rows.setdefault((function, f"{size:,}", f"{before:,}", ", ".join(operations)), []).append(f"`{program}`")
    return table(["Function", "Bytes", f"Bytes, {EARLIER}", "Operation without a proof", "Programs"],
                 [[f"`{function}`", *rest, ", ".join(where)] for (function, *rest), where in rows.items()])


def cost_table(found):
    """Each fallback that ran at least 1 % of a run's instructions, beside the same function from the earlier O3."""
    rows = []
    for row, builds in found["rows"].items():
        own = {name.partition("#")[0]: count for name, _, _, count in builds[EARLIER]["named"]}
        for build in SHOWN:
            total = sum(builds[build]["instructions"].values())
            for name, made, calls, count in builds[build]["named"]:
                name = name.partition("#")[0]
                if made == "fallback" and count >= total / 100:
                    rows.append([row, build, f"`{name}`", f"{calls:,}", f"{count / 1e6:,.1f}",
                                 f"{own[name] / 1e6:,.1f}" if name in own else "in its callers"])
    return table(["Run", "Left by", "Function", "Calls", "Million instructions", f"From the {EARLIER}"], rows)


def cycle_table(found):
    """Million cycles, and the ratio of the two O3 builds in the same round."""
    names = list(found["samples"][next(iter(ROWS))])
    rows = [[row, *(f"{middle(samples, name, 1) / 1e6:,.0f}" for name in names),
             "{:.2f} ({:.2f}-{:.2f})".format(*ratio(samples, "O3", EARLIER, 1))]
            for row, samples in found["samples"].items()]
    return table(["Run", *names, f"O3 over {EARLIER}"], rows)


def time_table(paths):
    """Milliseconds on GitHub's Macs, whose processor counts nothing: the median over the runs of their medians."""
    runs = [load(path)["samples"] for path in paths]
    names = list(runs[0][next(iter(ROWS))])
    rows = [[row, *(f"{statistics.median(middle(run[row], name, 0) for run in runs):,.0f}" for name in names),
             f"{statistics.median(ratio(run[row], 'O3', EARLIER, 0)[0] for run in runs):.2f}"] for row in ROWS]
    return table(["Run", *names, f"O3 over {EARLIER}"], rows)


def tables(args):
    found, counted = load(args.results / "code.json"), load(args.results / "count.json")
    shown = [code_table(found), reason_table(found), declined_table(found), run_table(counted), cost_table(counted),
             cycle_table(load(args.results / "cycles.json"))]
    if times := sorted(args.results.glob("times-*.json")):
        shown.append(time_table(times))
    print("\n\n".join(shown))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    steps = parser.add_subparsers(dest="step", required=True)

    def add(name, function, *paths):
        step = steps.add_parser(name)
        step.set_defaults(function=function)
        for path in paths:
            step.add_argument(path, type=Path)
        step.add_argument("--results", type=Path, default=HERE / "results")
        return step

    step = add("build", build, "host", "zlib", "out")
    step.add_argument("--jobs", type=int, default=2)
    step.add_argument("--commit", help="the commit of the sources, if this isn't a git checkout")
    add("earlier", earlier, "host", "out").add_argument("--jobs", type=int, default=2)
    add("code", code, "out")
    step = add("count", count, "out", "qemu", "plugin")
    step.add_argument("--jobs", type=int, default=os.cpu_count())
    step = add("measure", measure, "out")
    step.add_argument("--rounds", type=int, default=15)
    step.add_argument("--name", default="cycles", help="the result's file name")
    add("tables", tables)
    args = parser.parse_args()
    if args.step in ("build", "earlier", "measure") and (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        parser.exit(2, "this step needs an Apple Silicon Mac\n")
    try:
        args.function(args)
    except common.Failed as failure:
        parser.exit(1, f"FAIL: {failure}\n")


if __name__ == "__main__":
    main()
