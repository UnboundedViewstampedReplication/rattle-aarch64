#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Follow the far jumps of real Rattle functions in signed Mac programs.

  python3 -B macos/checks/reach.py KIT/bin/rattle-host -O3 26213 26214

The generated program has an `if` and a `while` that jump over a body of
SIZE statements. For each size this lists the jumps over a body in the
linked code and compares the output with values computed here. Every build
compiles the library again, which takes about a minute.
"""
import argparse
from bisect import bisect_left
from pathlib import Path
import random
import struct
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import cross
import macho

WORD, SEED = (1 << 64) - 1, 12345
FORMS = (("b", 0xfc000000, 0x14000000, 0, 26), ("b.cond", 0xff000010, 0x54000000, 5, 19),
         ("cbz", 0x7e000000, 0x34000000, 5, 19), ("tbz", 0x7e000000, 0x36000000, 5, 14))


def constants(size):
    rng = random.Random(7)
    return [(rng.getrandbits(64), rng.getrandbits(64) | 1) for _ in range(size)]


def source(size):
    body = "\n".join(f"        a = (a ^ {c:#x}).wrapping_mul({d:#x});" for c, d in constants(size))
    return f"""#![dialect(Rust)]
fn ahead(start: u64, skip: bool) -> u64 {{
    let mut a = start;
    if !skip {{
{body}
    }}
    a
}}
fn back(start: u64, count: u64) -> u64 {{
    let mut a = start;
    let mut i = 0u64;
    while i < count {{
{body}
        i += 1;
    }}
    a
}}
fn main() {{
    let seed = std::env::args().nth(1).unwrap().parse::<u64>().unwrap();
    println!("{{}} {{}} {{}} {{}}", ahead(seed, false), ahead(seed, true), back(seed, 0), back(seed, 3));
}}
"""


def expected(size):
    values, rounds = constants(size), []
    a = SEED
    for _ in range(3):
        for c, d in values:
            a = (a ^ c) * d & WORD
        rounds.append(a)
    return f"{rounds[0]} {SEED} {SEED} {rounds[2]}\n"


def body_jumps(program, size):
    """Name, offset and distance of each jump over one whole body and little else."""
    files = {}
    macho.layout(program, 2, file_ranges=files)
    offset, length = files["__RTEXT"]
    with program.open("rb") as f:
        f.seek(offset)
        words = [word for word, in struct.iter_unpack("<I", f.read(length))]
    # The section also holds tables, and some of their words look like jumps.
    # Every statement has one multiplication of two 64-bit registers.
    products = [4*n for n, word in enumerate(words) if word & 0xffe0fc00 == 0x9b007c00]
    found = []
    for at, word in enumerate(words):
        for name, mask, fixed, low, width in FORMS:
            if word & mask == fixed:
                field = word >> low & (1 << width) - 1
                distance = 4 * (field - (field >> width - 1 << width))
                start, end = sorted((4*at, 4*at + distance))
                first, last = bisect_left(products, start), bisect_left(products, end)
                if last - first == size and products[first] < start + 256 and end < products[last-1] + 256:
                    found.append((name, 4*at, distance))
    return found


def check(args, size, work):
    file, image, program = work / "reach.rt", work / "image.s", work / f"reach{size}"
    file.write_text(source(size))
    image.unlink(missing_ok=True)
    start = time.monotonic()
    subprocess.run(cross.command(args, file, work), check=True, stdin=subprocess.DEVNULL)
    subprocess.run(["/bin/sh", cross.LINK, image, program], check=True, stdin=subprocess.DEVNULL)
    seconds = time.monotonic() - start
    run = subprocess.run([program, str(SEED)], capture_output=True, text=True, timeout=60)
    jumps = body_jumps(program, size)
    program.unlink()
    print(f"{size} statements in {seconds:.0f} s:",
          ", ".join(f"{name} {distance:+} at {at:#x}" for name, at, distance in jumps), flush=True)
    if (run.returncode, run.stdout) != (0, expected(size)):
        raise ValueError(f"{size}: status {run.returncode}, {run.stdout!r} for {expected(size)!r}")
    if {distance > 0 for _, _, distance in jumps} != {True, False}:
        raise ValueError(f"{size}: expected a jump over the body in each direction")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("compiler", type=Path, help="hosted Rattle compiler for this Mac")
    parser.add_argument("sizes", type=int, nargs="+", metavar="SIZE")
    parser.add_argument("--library", type=Path, help="matching library sources")
    group = parser.add_mutually_exclusive_group()
    for flag in ("--baseline", "--quick", "-O3"):
        group.add_argument(flag, dest="mode", action="store_const", const=flag)
    args = parser.parse_args()
    args.compiler, args.image = str(args.compiler.resolve(strict=True)), None
    with tempfile.TemporaryDirectory(prefix="rattle reach ") as tmp:
        work = Path(tmp).resolve()
        try:
            for size in args.sizes:
                check(args, size, work)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            parser.exit(1, f"reach: {error}\n")


if __name__ == "__main__":
    main()
