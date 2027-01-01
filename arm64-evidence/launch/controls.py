#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Alter one thing at a time in a recorded launch, and require that it is refused where it should be.

    controls.py ANTT LAUNCH.json PROGRAM PROJECT OUT

PROJECT is the folder that view.sh wrote. A control passes only if the record without the change is accepted
and the changed one is refused by the named check: by emit.py for the memory that it compares itself, and by
AnTT, at the named declaration of Check.antt, for the rest.
"""
import concurrent.futures
import copy
import json
import os
import re
import shutil
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
antt, launch, program, project, out = map(os.path.abspath, sys.argv[1:])
seen = json.load(open(launch, encoding="ascii"))
sp = seen["sp"]
stack = next(p for p in seen["maps"] if p["name"] == "[stack]")
image = next(p for p in seen["maps"] if p["name"] and not p["name"].startswith("["))
data = next(p for p in seen["maps"] if p["rights"].startswith("rw"))
text = next(p for p in seen["maps"] if p["rights"].startswith("r-x") and p["name"] != "[vdso]")
words = 1 + len(seen["args"]) + 1 + len(seen["env"]) + 1  # up to the auxiliary vector
keys = [k for k, _ in struct.iter_unpack("<QQ", bytes.fromhex(seen["auxv"]))]


def poke(record, address, change):
    """Changes one byte of memory."""
    page = next(p for p in record["maps"] if p["low"] <= address < p["high"])
    memory = bytearray.fromhex(record["memory"]["%x" % page["low"]])
    memory[address - page["low"]] = change(memory[address - page["low"]])
    record["memory"]["%x" % page["low"]] = memory.hex()


def flip(address):
    return lambda r: poke(r, address, lambda b: b ^ 1)


def put(key, value):
    return lambda r: r.__setitem__(key, value)


def item(key, i, value):
    return lambda r: r[key].__setitem__(i, value)


def aux(key, change):
    """Changes an entry both where the kernel reports it and on the stack, so that the two still agree."""
    def alter(r):
        i, vector = keys.index(key), bytearray.fromhex(r["auxv"])
        value, = struct.unpack_from("<Q", vector, 16 * i + 8)
        new = struct.pack("<Q", change(value))
        vector[16 * i + 8:16 * i + 16] = new
        r["auxv"] = vector.hex()
        for j, b in enumerate(new):
            poke(r, sp + 8 * words + 16 * i + 8 + j, lambda _, b=b: b)
    return alter


def rights(page, new):
    def alter(r):
        next(p for p in r["maps"] if p["low"] == page["low"])["rights"] = new
    return alter


def word(i):
    page = bytes.fromhex(seen["memory"]["%x" % stack["low"]])
    return struct.unpack_from("<Q", page, sp - stack["low"] + 8 * i)[0]


first_env = 1 + len(seen["args"]) + 1
CONTROLS = [
    # What the program was given.
    ("argument count", "holdsArgs", flip(sp)),
    ("argument pointer", "holdsArgs", flip(sp + 8 * 2)),
    ("argument byte", "holdsStrings", flip(word(1))),
    ("another argument than was passed", "holdsStrings", item("args", 0, b"bat".hex())),
    ("environment pointer", "holdsArgs", flip(sp + 8 * first_env)),
    ("environment byte", "holdsStrings", flip(word(first_env))),
    ("another environment than was passed", "holdsStrings", item("env", 0, b"B=1".hex())),
    # The auxiliary vector.
    ("auxiliary vector on the stack only", "holdsArgs", flip(sp + 8 * words + 8)),
    ("AT_PHDR", "describes", aux(3, lambda x: x + 8)),
    ("AT_PAGESZ", "describes", aux(6, lambda x: 65536)),
    ("AT_ENTRY", "describes", aux(9, lambda x: x + 4)),
    ("AT_SYSINFO_EHDR", "hasVdso", aux(33, lambda x: x + 4096)),
    ("AT_EXECFN", "path", aux(31, lambda x: x + 1)),
    # Registers.
    ("stack pointer", "holdsArgs", put("sp", sp - 16)),
    ("program counter", "parsed", put("pc", seen["pc"] + 4)),
    ("x0", "registers", item("x", 0, 1)),
    ("v31", "registers", item("v", 31, 1)),
    ("condition flags", "registers", put("pstate", seen["pstate"] | 1 << 30)),
    ("thread pointer", "registers", put("tpidr", 4096)),
    ("floating point control", "registers", put("fpcr", 1 << 22)),
    # Pages.
    ("executable stack", "stackPages", rights(stack, "rwxp")),
    ("writable code", "segments", rights(text, "rwxp")),
    ("read only data", "segments", rights(data, "r--p")),
    ("start of the heap", "heap", put("brk", seen["brk"] + 1)),
    ("stack limit too low", "loads", put("stack_limit", 4096)),
    # Memory that emit.py compares with the program.
    ("byte of the program", "initial memory: byte", flip(image["low"] + 65536)),
    ("byte after the program", "initial memory: a byte past", flip(data["low"] + 4096 + 5)),
    ("byte below the stack pointer", "initial memory: a byte below", flip(sp - 1)),
    ("second thread", "2 threads", put("threads", 2)),
    ("filter on system calls", "a filter on system calls", put("seccomp", 2)),
]


def run(i, name, alter):
    """The checker's exit status, the declarations it refused, and its report."""
    record, folder = copy.deepcopy(seen), "%s/%02d" % (out, i)
    alter(record)
    shutil.copytree(project + "/launch", folder + "/launch")
    for part in "model", "rattle":
        os.symlink(project + "/" + part, folder + "/" + part)
    with open(folder + "/launch.json", "w", encoding="ascii") as f:
        json.dump(record, f)
    emit = subprocess.run([sys.executable, "-I", HERE + "/emit.py", folder + "/launch.json", program,
                           folder + "/launch/src/Observed.antt"], capture_output=True, text=True)
    if emit.returncode:
        return "emit.py", emit.stderr.strip(), []
    check = subprocess.run([antt, "check", "src/Check.antt"], cwd=folder + "/launch", capture_output=True, text=True)
    report = check.stdout + check.stderr
    with open(folder + "/report.txt", "w", encoding="utf-8") as f:
        f.write(report)
    refused = re.findall(r"^src/Check\.antt:\d+:\d+: (?!note|warning)(\w+): in `(\w+)`", report, re.M)
    if check.returncode not in (0, 1) or not re.search(r"^src/Check\.antt: \d+ declaration", report, re.M):
        raise SystemExit("%s: antt did not finish:\n%s" % (name, report[-2000:]))
    return "antt", check.returncode, refused


def main():
    os.mkdir(out)
    if run(0, "unchanged", lambda r: None) != ("antt", 0, []):
        raise SystemExit("the unchanged launch is refused")
    print("accepted  unchanged")
    with concurrent.futures.ThreadPoolExecutor(int(os.environ.get("JOBS", 4))) as pool:
        jobs = [pool.submit(run, i, name, alter) for i, (name, _, alter) in enumerate(CONTROLS, 1)]
    bad = 0
    for (name, expected, _), job in zip(CONTROLS, jobs):
        by, result, refused = job.result()
        names = [at for _, at in refused]
        good = expected in result if by == "emit.py" else result == 1 and expected in names
        bad += not good
        where = result if by == "emit.py" else ", ".join("%s (%s)" % (at, kind) for kind, at in refused)
        print("%s  %s: %s" % ("refused " if good else "MISSED  ", name, where or "accepted"))
    if bad:
        raise SystemExit("%d of %d controls missed" % (bad, len(CONTROLS)))
    print("%d controls, each refused where expected" % len(CONTROLS))


main()
