#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Measure what each call of the Mac layer does to registers and stacks.

Builds guest.c twice on Apple Silicon: for the gate as it is, and for a copy of
it that also records what each C function returned with. Prints one line for
each case. No Rattle compiler is needed.
"""
import argparse
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
RUNTIME = HERE.parents[1] / "rattle/compiler/backend/aarch64/macos"
CFLAGS = ["-O1", "-Wall", "-Wextra", "-Wno-missing-field-initializers", "-Werror"]
FIELDS = ["mode", "number", "call", "case", "reply", "expected", "registers", "below", "arguments",
          "above", "native", "least", "most", "room"]
RESULT = ["number", "call", "case", "x19-x30", "v8-v15", "other registers", "stack arguments",
          "below sp", "C: x19-x29", "C: d8-d15", "written", "written, thread", "room"]


def command(args, cwd, **kwargs):
    result = subprocess.run(args, cwd=cwd, capture_output=True, text=True, stdin=subprocess.DEVNULL, **kwargs)
    if result.returncode or result.stderr:
        raise RuntimeError(f"{args[0]} ended with {result.returncode}\n{result.stdout[-2000:]}{result.stderr[-4000:]}")
    return result.stdout


def build(work, runtime=RUNTIME):
    """Link the guest as the image of a compiled program is."""
    image = work / "guest.s"
    command(["xcrun", "clang", "-arch", "arm64", *CFLAGS, "-S", HERE / "guest.c", "-o", image], work, timeout=120)
    # A compiled program's image names no macOS version, and link.sh chooses it. link.sh also keeps local
    # labels as symbols, and Clang then refuses short branches in split sections.
    code = re.sub(r"(?m)^[ \t]*\.(build_version .*|subsections_via_symbols)\n", "", image.read_text())
    image.write_text(code + (HERE / "probe.s").read_text())
    command(["/bin/sh", runtime / "link.sh", image, work / "guest"], work, timeout=120)


def watching(runtime, copy):
    """A copy of the layer whose gate reports the registers after each C function that it calls."""
    shutil.copytree(runtime, copy)
    gate = copy / "gate.s"
    code, calls = re.subn(r"(?m)^    bl (_\w+)$", r"    bl \1\n    bl _rat_seen", gate.read_text())
    if calls != 7:
        raise RuntimeError(f"expected 7 C calls in gate.s, found {calls}")
    gate.write_text(code)
    return copy


def run(work, room=False):
    """The rows of one run, and the size of each thread's stack with the part that C calls get."""
    env = {k: v for k, v in os.environ.items() if k != "FRAMES_ROOM"} | ({"FRAMES_ROOM": "1"} if room else {})
    with tempfile.TemporaryDirectory(dir=work) as folder:
        output = command([work / "guest"], folder, env=env, umask=0o022, timeout=900)
    lines = [line.split("\t") for line in output.splitlines()]
    if lines.pop() != ["done"]:
        raise RuntimeError("the guest ended early")
    stacks = {line[0]: (int(line[2]), int(line[3])) for line in lines if line[1] == "stack"}
    rows = [dict(zip(FIELDS, line, strict=True)) for line in lines if line[1] != "stack"]
    for row in rows:
        for field in ("below", "arguments", "above", "least", "most", "room"):
            row[field] = None if row[field] == "-" else int(row[field])
    return rows, stacks


def supported(runtime=RUNTIME):
    """The numbers that the gate and the shim have a case for."""
    shim, gate, process = ((runtime / name).read_text() for name in ("shim.c", "gate.s", "process.h"))
    switch = shim[shim.index("void rat_linux_call"):shim.index("    default:\n    unknown:")]
    numbers = {int(n) for n in re.findall(r"\bcase (\d+):", switch)}
    numbers |= {int(n) for n in re.findall(r"cmp x8, #(\d+)", gate)}
    return numbers | {int(n, 16) for n in re.findall(r"RAT_MAC_\w+ = (0x\w+)", process)}


def lost(names, low, high, kind):
    """Those of the changed registers that lie in a range."""
    if names in ("-", "kept"):
        return names
    return " ".join(n for n in names.split() if n[0] == kind and n[1:].isdigit() and low <= int(n[1:]) <= high) or "kept"


def table(shipped, watched):
    """One row for each case from the main thread, the spawned thread and the watching gate."""
    def index(rows, mode):
        return {(r["number"], r["call"], r["case"]): r for r in rows if r["mode"] == mode}
    thread, native = index(shipped, "thread"), index(watched, "main")
    result = []
    for key, row in index(shipped, "main").items():
        kept = lost(row["registers"], 19, 30, "x"), lost(row["registers"], 8, 15, "v")
        other = " ".join(n for n in row["registers"].split() if n not in f"{kept[0]} {kept[1]}".split()) or "kept"
        seen = native[key]["native"]
        values = [*key, *kept, other, "kept" if row["arguments"] is None else f"changed at {row['arguments']}",
                  row["below"], lost(seen, 19, 29, "x"), lost(seen, 8, 15, "d"), row["most"],
                  thread[key]["most"], row["room"]]
        result.append(["-" if v is None else str(v) for v in values])
    return result


def measure(runtime=RUNTIME, room=True):
    with tempfile.TemporaryDirectory(prefix="rattle frames ") as temp:
        plain, other = Path(temp).resolve() / "plain", Path(temp).resolve() / "watching"
        plain.mkdir()
        other.mkdir()
        build(plain, runtime)
        build(other, watching(runtime, other / "runtime"))
        return *run(plain, room), run(other)[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--output", type=Path, help="write the table to this file")
    opts = parser.parse_args()
    rows, stacks, watched = measure()
    text = "".join("\t".join(line) + "\n" for line in [RESULT, *table(rows, watched)])
    if opts.output:
        opts.output.write_text(text)
    else:
        print(text, end="")
    for mode, (size, left) in stacks.items():
        deepest = max((r for r in rows if r["mode"] == mode and r["most"] is not None), key=lambda r: r["most"])
        print(f"{mode}: a stack of {size} bytes with {left} for C calls. "
              f"{deepest['call']}, {deepest['case']}, wrote deepest: {deepest['most']}")
    wrong = [r for r in rows + watched if r["expected"] != "expected"]
    for row in wrong:
        print("unexpected answer:", row)
    return int(bool(wrong))


if __name__ == "__main__":
    raise SystemExit(main())
