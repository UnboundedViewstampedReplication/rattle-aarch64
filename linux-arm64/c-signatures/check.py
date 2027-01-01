#!/usr/bin/env python3
"""Builds the program that gen.py writes, at baseline and at O3, on AArch64 Linux, and runs it.
See README.md."""

import argparse
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gen

LIBRARIES = ["core", "os", "access", "heap", "global", "alloc", "std"]


def build(args, library, work, seed, plant):
    """The two executables of one seed, by level."""
    folder = Path(tempfile.mkdtemp(prefix=f"seed{seed}-", dir=work))
    source, c = gen.emit(seed, args.signatures, plant)
    (folder / "main.rt").write_text(source)
    (folder / "oracle.c").write_text(c)

    def file(crate, extension):
        flat = library / f"{crate}.{extension}"
        return str(flat if flat.exists() else library / crate / f"{crate}.{extension}")

    def step(*words):
        done = subprocess.run([str(args.rattle), *words], cwd=folder, capture_output=True, text=True, timeout=900)
        if done.returncode != 0:
            sys.exit(f"rattle {words[0]} of seed {seed} failed in {folder}:\n{done.stdout[-3000:]}{done.stderr[-3000:]}")

    common = ["--crate-name", "signatures", "--library-crates", ",".join(LIBRARIES)]
    below = []
    for crate in LIBRARIES:
        below += ["--interface", file(crate, "rti"), "--codegen-interface", file(crate, "rtc")]
    step("object", "--baseline", *common, *below, "--output", "baseline.rto", "main.rt")
    step("bodies", *common, *below, "--export-output", "main.rtg", "--output", "main.rtb", "main.rt")
    step("object", "-O3", *common, "main.rtb", *[file(c, "rtg") for c in LIBRARIES], "--output", "o3.rts")
    programs = {}
    for level, extension, own in [("baseline", "rto", "baseline.rto"), ("O3", "rts", "o3.rts")]:
        objects = [file(c, extension) for c in LIBRARIES] + [own]
        step("imports", *common, *objects, "--output", f"{level}.o")
        subprocess.run([args.cc, "-O2", "-Wall", "-Wno-unused", "-o", f"{level}.image", f"{level}.o", "oracle.c",
                        "-lpthread"], cwd=folder, check=True)
        step("link", "--unproved", *common, "--image", f"{level}.image", *objects, "--output", level)
        programs[level] = folder / level
    return programs


def run(program, rounds):
    done = subprocess.run([str(program), str(rounds)], capture_output=True, text=True, timeout=1800,
                          stdin=subprocess.DEVNULL)
    return done.returncode, done.stdout + done.stderr


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rattle", required=True, type=Path)
    parser.add_argument("--library", type=Path, help="folder of the library's built files "
                        "(default: built/ beside the compiler)")
    parser.add_argument("--cc", default="gcc")
    parser.add_argument("--seeds", default="1,2,3")
    parser.add_argument("--signatures", type=int, default=120)
    parser.add_argument("--rounds", type=int, default=500)
    args = parser.parse_args()
    if platform.machine() != "aarch64" or platform.system() != "Linux":
        sys.exit("this check needs AArch64 Linux")
    args.rattle = args.rattle.resolve()
    library = (args.library or args.rattle.parent / "built").resolve()
    work = Path(tempfile.mkdtemp(prefix="signatures-"))

    failed = False
    for seed in [int(s) for s in args.seeds.split(",")]:
        for level, program in build(args, library, work, seed, None).items():
            code, output = run(program, args.rounds)
            lines = output.strip().splitlines()
            print(f"seed {seed} {level}: exit {code}; " + "; ".join(lines[-6:]))
            calls = f"{4 * args.signatures * args.rounds} calls, 0 wrong"
            failed |= code != 0 or output.count(calls) != 2
    seed = int(args.seeds.split(",")[0])
    for level, program in build(args, library, work, seed, 0).items():
        code, output = run(program, args.rounds)
        caught = code == 1 and all(f"mismatch: {way}, signature 0," in output
                                   for way in ["Rattle calls C", "C calls Rattle"])
        wrong = [line for line in output.splitlines() if line.endswith("wrong")]
        print(f"control {level}: C takes signature 0's arguments exchanged: "
              f"{'refused' if caught else 'NOT CAUGHT'}; " + "; ".join(wrong))
        failed |= not caught
    compiler = subprocess.run([args.cc, "--version"], capture_output=True, text=True).stdout.splitlines()[0]
    print(f"kernel {os.uname().release}, {os.sysconf('SC_PAGE_SIZE')}-byte pages, {compiler}")
    print("FAIL" if failed else "PASS")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
