#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Whole-program O3 with no fallback, on a program of three crates that use the seven libraries.

  check.py KIT CONTAINER THERE

KIT is an installed Mac package, CONTAINER a running ARM64 Linux container, THERE a new folder in it. The
program is built on the Mac at baseline and with -O3 --whole-program --no-fallback, and both files run in
the container. Nothing is proved.
"""
import argparse
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent / "static-cross"))
from build import LIBRARY  # noqa: E402

STRICT = ["-O3", "--whole-program", "--no-fallback", "--notes"]
LEVELS = {"baseline": ["--baseline"], "O3": STRICT}
OWN = (("marks", "marks.rt", "core,std"), ("tally", "tally.rt", "core,access,std,marks"),
       ("app", "app.rt", "core,std,marks,tally"))
# Functions that one crate defines and another calls.
ACROSS = ("marks::score", "tally::add", "tally::largest")
# A program that O3 compiles only at its second try.
DECLINED = ROOT / "macos/hosted/modes-example/copies.rt"
SECOND_TRY = ("no specialized copies", "nothing is specialized")


def build(kit, crates, output, flags, libraries=LIBRARY):
    """The compiler's run that builds `crates`, pairs of name, root and dependencies, to `output`."""
    library = kit / "share/rattle/library"
    words = [f"{n}={library / n / 'src/lib.rt'}" + (f",{d}" if d else "") for n, d in libraries]
    words += [f"{n}={root},{d}" for n, root, d in crates]
    return subprocess.run(
        [str(kit / "bin/rattle-host"), "build", "--target", "aarch64-linux", "--unproved", *flags,
         "--library-crates", ",".join(n for n, _ in libraries), "--crate-name", crates[-1][0],
         "--output", str(output), *words], capture_output=True, text=True, timeout=600)


def code_of(data):
    """The names of the functions in an ELF file, and the names that each one calls."""
    table, count = struct.unpack_from("<Q", data, 40)[0], struct.unpack_from("<H", data, 60)[0]
    sections = [struct.unpack_from("<IIQQQQIIQQ", data, table + i * 64) for i in range(count)]
    _, _, _, base, offset, size, *_ = next(s for s in sections if s[1] == 1 and s[2] & 4)
    functions = {}
    for _, kind, _, _, at, length, strings, *_ in sections:
        if kind != 2:
            continue
        for symbol in range(at, at + length, 24):
            name, info, _, _, address, bytes_ = struct.unpack_from("<IBBHQQ", data, symbol)
            if info & 15 == 2 and base <= address < base + size:
                first = sections[strings][4] + name
                functions[address] = (data[first:data.index(b"\0", first)].decode(), bytes_)
    calls = {}
    for address, (name, bytes_) in functions.items():
        for at in range(address, address + bytes_, 4):
            word = struct.unpack_from("<I", data, offset + at - base)[0]
            if word >> 26 == 0b100101:
                field = word & 0x3FFFFFF
                target = at + 4 * (field - (field >> 25 << 26))
                calls.setdefault(name, set()).add(functions.get(target, ("?",))[0])
    return {name for name, _ in functions.values()}, calls


def crate_of(name):
    return name.split("::")[0]


def reached(calls, roots):
    """The shortest chain of calls from a function of `roots` to each library that one leads to."""
    chains = {name: [name] for name in sorted(roots)}
    queue, found = list(chains), {}
    for name in queue:
        for called in sorted(calls.get(name, ())):
            if called not in chains:
                chains[called] = chains[name] + [called]
                queue.append(called)
                found.setdefault(crate_of(called), chains[called])
    return found


def mode(data):
    """What the file itself shows of how it was built: "baseline", "whole program", or a refusal."""
    names, calls = code_of(data)
    across = {(a, b) for a, called in calls.items() for b in called if b in ACROSS and crate_of(a) != crate_of(b)}
    if {b for _, b in across} == set(ACROSS):
        return "baseline"
    if not names & set(ACROSS) and not across:
        return "whole program"
    raise ValueError(f"some calls across crates are kept and some are not: {sorted(across)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("kit", type=Path)
    parser.add_argument("container")
    parser.add_argument("there")
    args = parser.parse_args()
    kit = args.kit.resolve()

    def docker(*words, data=None):
        return subprocess.run(["docker", "exec", "-i", args.container, *words], input=data, capture_output=True,
                              timeout=120)

    if docker("mkdir", args.there).returncode:
        sys.exit(f"FAIL: {args.there} is not a new folder in the container")
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        ran, files = {}, {}
        for level, flags in LEVELS.items():
            done = build(kit, [(n, HERE / root, deps) for n, root, deps in OWN], work / level, flags)
            if done.returncode:
                sys.exit(f"FAIL: {level}: {done.stderr[-3000:]}")
            # With --notes the compiler names every second try and every function that a pass left as it was.
            said = [line for line in done.stderr.splitlines() if line and "no theorem covers it" not in line]
            if any(words in line for line in said for words in SECOND_TRY):
                sys.exit(f"FAIL: {level} needed a second try: {said[:3]}")
            if level == "O3":
                own = [line for line in said if any(f"`{n}::" in line for n, _, _ in OWN)]
                if own:
                    sys.exit(f"FAIL: a pass left one of the program's own functions: {own[:3]}")
                print(f"O3 notes: {len(said)}, none of them a second try or about the three crates")
            files[level] = (work / level).read_bytes()
            there = f"{args.there}/{level}"
            if docker("sh", "-c", f"cat > {there} && chmod +x {there}", data=files[level]).returncode:
                sys.exit("FAIL: the container doesn't take the file")
            run = docker(there)
            ran[level] = (run.returncode, run.stdout.decode())
            print(f"{level}: status {run.returncode}, output {run.stdout.decode()!r}")

        # The same numbers as the program's, worked out here.
        def score(x):
            x = x * 0x9E3779B97F4A7C15 % 2 ** 64
            return (x << 13 | x >> 51) % 2 ** 64

        largest = sum(range(999, 4000, 1000))
        wanted = (0, f"total {sum(map(score, range(4000))) % 2 ** 64}\nmark {largest} and {score(largest)}\n")
        if ran["baseline"] != wanted or ran["O3"] != wanted:
            sys.exit(f"FAIL: wanted status and output {wanted!r}")
        print("both levels: status 0 and the output that Python works out")

        # Each library has to be reached by calls that start in the three crates. `access` has only macros, so
        # no file holds a function of it: what `thread_local!` wrote into tally.rt stands for it.
        names, calls = code_of(files["baseline"])
        crates = [n for n, _, _ in OWN]
        roots = {name for name in names if crate_of(name) in crates}
        chains = reached(calls, roots)
        written = "tally::impl-LAST-LocalKey::replace"
        if written in calls.get("tally::add", ()):
            chains["access"] = ["tally::add", written]
        missing = [n for n, _ in LIBRARY if n not in chains]
        if missing:
            sys.exit(f"FAIL: no chain of calls from the three crates reaches {missing}")
        for library, _ in LIBRARY:
            note = " (a macro's function; access has no other)" if library == "access" else ""
            print(f"reached {library}: {' -> '.join(chains[library])}{note}")

        # Every call of the three crates into another crate, and what the O3 file shows of it.
        left, kept = code_of(files["O3"])
        still = {called for called_by in kept.values() for called in called_by}
        looked = sorted((caller, called) for caller in roots for called in calls.get(caller, ())
                        if called != "_table_0" and crate_of(called) != crate_of(caller))
        for caller, called in looked:
            shown = "still called" if called in still else "no call left" if called in left else "not in the file"
            print(f"cross-crate call at baseline: {caller} -> {called}; at O3: {shown}")
        print(f"{len(looked)} cross-crate calls looked at")

        for level, expected in (("baseline", "baseline"), ("O3", "whole program")):
            shown = mode(files[level])
            if shown != expected:
                sys.exit(f"FAIL: the {level} file shows {shown}")
            print(f"{level} file: {'calls ' + ', '.join(ACROSS) + ' across crates' if shown == 'baseline' else 'none of ' + ', '.join(ACROSS) + ' is left'}")
        # Control: the baseline file offered as the strict O3 one.
        if mode(files["baseline"]) == "whole program":
            sys.exit("FAIL: control: the baseline file passes for the whole-program one")
        print("control refused, the baseline file as the O3 one: its calls across crates are there")

        # Control: a program that O3 declines gets no file.
        declined = [("app", DECLINED, "core")]
        allowed = build(kit, declined, work / "allowed", ["-O3", "--whole-program", "--notes"], LIBRARY[:1])
        second = [line for line in allowed.stderr.splitlines() if any(w in line for w in SECOND_TRY)]
        if allowed.returncode or not second:
            sys.exit(f"FAIL: control: no second try where fallback is allowed: {allowed.stderr[-2000:]}")
        refused = build(kit, declined, work / "refused", STRICT, LIBRARY[:1])
        lines = [line for line in refused.stderr.splitlines() if line.startswith("error")]
        if not refused.returncode or (work / "refused").exists() or not lines or "stack frame" not in lines[0]:
            sys.exit(f"FAIL: control: no refusal: {refused.stderr[-2000:]}")
        print(f"control, fallback allowed: {second[0]}")
        print(f"control refused, the same program with --no-fallback: no file, {lines[0]}")
    print("PASS")


if __name__ == "__main__":
    main()
