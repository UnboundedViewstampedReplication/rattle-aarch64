#!/usr/bin/env python3
"""Runs calls.rt and calls.c on this AArch64 Linux machine, each in an empty folder, and compares
what they print. See README.md."""

import argparse
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIBRARIES = ["core", "os", "access", "heap", "global", "alloc", "std"]

# Lines that differ by the runtime's own design, with the reason. Each is printed; any other
# difference fails the check.
KNOWN = {
    "openat2_too_big": "the runtime copies an open_how to turn its flags and refuses one over 256 "
                       "bytes (E2BIG); Linux takes any size up to a page if the rest is zero",
    "select_billion_micros": "compilers from 28 Dec 2026 on refuse 10^9 microseconds and more "
                             "(EINVAL), which Linux adds to the seconds; earlier ones add them too",
}

# Each control takes one translation out of the Rattle program, so that it asks for what AArch64
# means by the number or looks where AArch64 has the field. The named line then has to differ.
CONTROLS = {
    "flag": ("const DIRECTORY: u32 = 0o200000;", "const DIRECTORY: u32 = 0o40000;",
             "open_directory_on_file"),
    "stat": ("const STAT_MODE: usize = 24;", "const STAT_MODE: usize = 16;", "stat_file#2"),
}


def build_rattle(rattle, library, source, work, name):
    command = [str(rattle), "build", "--unproved", "--crate-name", "calls", "--output", str(work / name),
               "--library-crates", ",".join(LIBRARIES)]
    for crate in LIBRARIES:
        flat = library / f"{crate}.rti"
        command.append(f"{crate}={flat if flat.exists() else library / crate / (crate + '.rti')}")
    command.append(f"calls={source},core,std")
    subprocess.run(command, check=True, capture_output=True, timeout=600)
    return work / name


def run(program, work, semaphores):
    folder = Path(tempfile.mkdtemp(dir=work))
    done = subprocess.run([str(program), semaphores], cwd=folder, capture_output=True, text=True,
                          timeout=60, stdin=subprocess.DEVNULL)
    if done.returncode != 0:
        sys.exit(f"{program.name} ended with {done.returncode}: {done.stderr[-2000:]}")
    lines = {}
    for line in done.stdout.splitlines():
        name, _, rest = line.partition(" ")
        key, count = name, 1
        while key in lines:
            count += 1
            key = f"{name}#{count}"
        lines[key] = rest
    return lines


def differences(rattle, native):
    names = list(native) + [n for n in rattle if n not in native]
    return {n: (rattle.get(n), native.get(n)) for n in names if rattle.get(n) != native.get(n)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rattle", required=True, type=Path)
    parser.add_argument("--library", type=Path, help="folder of the library's .rti files "
                        "(default: built/ beside the compiler; bazel-bin/library also works)")
    parser.add_argument("--cc", default="gcc")
    parser.add_argument("--show", help="lines of the reference to print, separated by commas")
    args = parser.parse_args()
    if platform.machine() != "aarch64" or platform.system() != "Linux":
        sys.exit("this check needs AArch64 Linux")
    rattle = args.rattle.resolve()
    library = (args.library or rattle.parent / "built").resolve()
    work = Path(tempfile.mkdtemp(prefix="calls-"))

    subprocess.run([args.cc, "-O1", "-Wall", "-o", str(work / "native"), str(HERE / "calls.c")], check=True)
    source = HERE / "calls.rt"
    program = build_rattle(rattle, library, source, work, "rattle")
    made = subprocess.run([str(work / "native"), "make-set"], capture_output=True, text=True, check=True)
    semaphores = made.stdout.strip()
    try:
        native = run(work / "native", work, semaphores)
        found = differences(run(program, work, semaphores), native)
        for name, (ours, theirs) in found.items():
            tag = "known" if name in KNOWN else "DIFFERENT"
            print(f"{tag} {name}: rattle [{ours}] native [{theirs}]"
                  + (f" ({KNOWN[name]})" if name in KNOWN else ""))
        unexpected = [n for n in found if n not in KNOWN]
        if args.show:
            for name in args.show.split(","):
                print(f"show {name}: [{native.get(name)}]")
        print(f"compared {len(native)} lines: {len(native) - len(found)} equal, {len(found)} different "
              f"({len(found) - len(unexpected)} known)")
        failed = bool(unexpected)
        for control, (old, new, expected) in CONTROLS.items():
            text = source.read_text()
            if text.count(old) != 1:
                sys.exit(f"control {control}: its line isn't in calls.rt")
            planted = work / f"{control}.rt"
            planted.write_text(text.replace(old, new))
            program = build_rattle(rattle, library, planted, work, control)
            caught = expected in differences(run(program, work, semaphores), native)
            print(f"control {control}: {'refused at' if caught else 'NOT CAUGHT at'} {expected}")
            failed |= not caught
    finally:
        subprocess.run([str(work / "native"), "remove-set", semaphores], check=True)
    release = os.uname().release
    compiler = subprocess.run([args.cc, "--version"], capture_output=True, text=True).stdout.splitlines()[0]
    print(f"kernel {release}, {os.sysconf('SC_PAGE_SIZE')}-byte pages, {platform.libc_ver()[1]} glibc, {compiler}")
    print("FAIL" if failed else "PASS")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
