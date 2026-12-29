#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the command blocks of SKILL.md, so that they can't go stale.

    check.py --kit KIT [--slow]      on a Mac: the blocks for a Mac, and the steps for a new system call
    check.py --rattle PATH [--lib DIR]   on ARM64 Linux: the blocks for Linux
    check.py --skill FILE ...        another copy of the text, for a control

A block's first line says where it runs: mac, linux, any, syscall-before, syscall or not-run. With
fails="TEXT" it must end with a status other than 0 and print TEXT. The system call steps are done in a
copy of the checkout, with getpgid as the new call. A test, not a proof.
"""
import argparse
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
KINDS = "mac", "linux", "any", "syscall-before", "syscall", "not-run"
LAYER = "rattle/compiler/backend/aarch64/macos"
# The new call, getpgid: what each step of the text adds. (file, text that is once there, what goes before it)
ANSWER = (f"{LAYER}/shim.c", "    case 124: sched_yield();",
          "    case 155: r = result(getpgid((pid_t)x[0])); break;\n")
ROWS = "call\t155 getpgid\tgetpgid\t-\t-\nfunction\tgetpgid\tint (int)\t-\t-\n"
COUNT = ("macos/declarations/test_audit.py", 'r.kind == "call" for r in rows), 95)',
         'r.kind == "call" for r in rows), 96)')
CASE = ("macos/frames/guest.c", '    RUN("getuid", 174,',
        '    RUN("getpgid", 155, "this process", getpgrp(), getpgrp(), );\n')


def blocks(text):
    """(line, kind, slow, expected failure, commands) of each sh block. Every one has to say where it runs."""
    found = []
    for match in re.finditer(r"(?m)^```sh(.*)\n((?:(?!```).*\n)*)```$", text):
        line = text.count("\n", 0, match.start()) + 1
        head = re.fullmatch(r' (\S+)( slow)?(?: fails="([^"]*)")?', match[1])
        if not head or head[1] not in KINDS:
            sys.exit(f"FAIL: line {line}: a block that doesn't say where it runs")
        found.append((line, head[1], bool(head[2]), head[3], match[2]))
    if len(found) != len(re.findall(r"(?m)^```sh", text)):
        sys.exit("FAIL: a command block that can't be read")
    return found


def links(skill, text):
    missing = [t for t in re.findall(r"\]\((?!https?:)([^)#]+)", text) if not (skill.parent / t).exists()]
    if missing:
        sys.exit(f"FAIL: links to what isn't there: {', '.join(missing)}")


def run(line, commands, fails, folder, environment):
    out = tempfile.mkdtemp(prefix="skill-out-")
    print(f"-- line {line}: {commands.splitlines()[0][:90]}", flush=True)
    done = subprocess.run(["bash", "-euo", "pipefail", "-c", commands], cwd=folder, capture_output=True, text=True,
                          env={**environment, "OUT": out}, stdin=subprocess.DEVNULL)
    said = done.stdout + done.stderr
    if fails is None and done.returncode:
        sys.exit(f"FAIL: the block at line {line} ended with {done.returncode}:\n{said[-3000:]}")
    if fails is not None and (not done.returncode or fails not in said):
        sys.exit(f"FAIL: the block at line {line} had to fail with {fails!r}; it ended with {done.returncode}:\n{said[-3000:]}")
    shutil.rmtree(out)


def put(copy, change, replace=False):
    name, at, text = change
    path = copy / name
    old = path.read_text()
    if old.count(at) != 1:
        sys.exit(f"FAIL: the fixture's place in {name} is there {old.count(at)} times")
    path.write_text(old.replace(at, text if replace else text + at))


def new_call(found, environment):
    """The steps of the text, in a copy: refused without the rows, then passing with them."""
    with tempfile.TemporaryDirectory(prefix="skill-call-") as work:
        copy = Path(work).resolve()
        for part in ("macos", "rattle/compiler/backend/aarch64"):
            shutil.copytree(ROOT / part, copy / part, symlinks=True)
        put(copy, ANSWER)
        for line, kind, _, fails, commands in found:
            if kind == "syscall-before":
                run(line, commands, fails, copy, environment)
        with (copy / "macos/declarations/darwin.tsv").open("a") as table:
            table.write(ROWS)
        put(copy, COUNT, replace=True)
        put(copy, CASE)
        for line, kind, _, fails, commands in found:
            if kind == "syscall":
                run(line, commands, fails, copy, environment)
        if "\tgetpgid\t" not in (copy / "macos/frames/results.tsv").read_text():
            sys.exit("FAIL: the new case isn't in the results")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--kit", type=Path, help="the installed Mac package's folder")
    parser.add_argument("--rattle", type=Path, help="the compiler on ARM64 Linux")
    parser.add_argument("--lib", type=Path, help="its built library crates (default: built/ beside it)")
    parser.add_argument("--slow", action="store_true", help="also the proved build, about an hour")
    parser.add_argument("--skill", type=Path, default=HERE / "SKILL.md")
    args = parser.parse_args()
    mac = platform.system() == "Darwin"
    if (mac and not args.kit) or (not mac and not args.rattle):
        parser.error("give --kit on a Mac, --rattle on ARM64 Linux")
    environment = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    if mac:
        kit = args.kit.resolve(strict=True)
        environment.update(KIT=str(kit), PATH=f"{kit / 'bin'}{os.pathsep}{environment['PATH']}")
    else:
        rattle = args.rattle.resolve(strict=True)
        environment.update(RATTLE=str(rattle), LIB=str((args.lib or rattle.parent / "built").resolve(strict=True)))
    text = args.skill.read_text()
    links(HERE / "SKILL.md", text)
    found = blocks(text)
    ran, left = 0, []
    for line, kind, slow, fails, commands in found:
        if kind in ("any", "mac" if mac else "linux") and (args.slow or not slow):
            run(line, commands, fails, ROOT, environment)
            ran += 1
        elif kind not in ("syscall", "syscall-before") or not mac:
            left.append(f"line {line} ({kind}{' slow' if slow else ''})")
    if mac:
        new_call(found, environment)
        ran += sum(kind.startswith("syscall") for _, kind, *_ in found)
    print(f"PASS {ran} blocks of {len(found)}; not run here: {', '.join(left) or 'none'}")


if __name__ == "__main__":
    main()
