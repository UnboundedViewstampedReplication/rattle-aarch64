#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""python3 -B macos/held/check.py --rattle COMPILER: build held.rt at each level, run it and compare what it
prints with what Rust's layout gives. On Apple Silicon or ARM64 Linux, with the compiler for that machine.
A test, not a proof."""

import argparse
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "levels"))
import levels  # noqa: E402

# `size_of` of T, (T, T), ((T, T), (T, T)) and so on, added up: each pair is twice its half.
EXPECTED = "".join(f"{name} {size * (2 ** (depth + 1) - 1)}\n"
                   for name, size, depth in (("u8", 1, 4), ("u32", 4, 4), ("u64", 8, 9), ("u16x3", 6, 5)))
# Control: the write is dropped, so the first check of the array must fail.
WRITE, DROPPED = "kept[at] = y;\n    let mut below", "kept[at] = x;\n    let mut below"


def build(compiler, source, level):
    path = f"../{source.relative_to(levels.ROOT)}" if source.is_relative_to(levels.ROOT) else str(source)
    case = {"label": levels.corpus.label(path), "sources": [{"path": path}]}
    row = compiler.program(case, level)
    if not row["built"]:
        raise SystemExit(f"FAIL: {level}: {row['step']}: {row['reason']}")
    program = compiler.out / "programs" / level / case["label"]
    return row, subprocess.run([program], capture_output=True, text=True, timeout=60)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rattle", required=True, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder).resolve()
        compiler = levels.Compiler(args.rattle.resolve(strict=True), out)
        for level in levels.LEVELS:
            (out / "programs" / level).mkdir(parents=True)
        if platform.system() == "Darwin":
            levels.mir_replay.translator(out)
        compiler.library(list(levels.LEVELS))
        for level in levels.LEVELS:
            row, done = build(compiler, HERE / "held.rt", level)
            if (done.returncode, done.stdout) != (0, EXPECTED):
                raise SystemExit(f"FAIL: {level}: ended with {done.returncode}, printed {done.stdout!r}")
            # Only the Mac build counts which functions are O3's wrappers of shared code.
            if level == "o3" and platform.system() == "Darwin" and (not row["wrappers"] or row["second_try"]):
                raise SystemExit(f"FAIL: O3 wrote no wrapper, or gave up: {row['second_try']}")
            wrappers = f", {row['wrappers']} wrappers of shared code" if "wrappers" in row else ""
            print(f"{level}: {len(EXPECTED.splitlines())} lines as expected{wrappers}")
        text = (HERE / "held.rt").read_text()
        if WRITE not in text:
            raise SystemExit("FAIL: nothing to plant in")
        planted = out / "planted" / "held.rt"
        planted.parent.mkdir()
        planted.write_text(text.replace(WRITE, DROPPED))
        for level in levels.LEVELS:
            _, done = build(compiler, planted, level)
            if done.returncode == 0:
                raise SystemExit(f"FAIL: {level}: the dropped write wasn't noticed")
            print(f"control: {level}: the dropped write ends the program with {done.returncode}")
    print("PASS")


if __name__ == "__main__":
    main()
