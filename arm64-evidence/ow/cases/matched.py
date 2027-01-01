#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Generate a fresh comparison workload for this repository's model and recorder."""
from itertools import product
from pathlib import Path
import struct
import subprocess
import sys

sys.path.insert(0, str(Path("rattle/compiler/backend/aarch64/model/tests/vectors").resolve()))
import classes as a

SEED = 20261227


def control(rng):
    for condition, flags in product(a.CONDS, range(16)):
        yield a.set_case(rng, condition, flags)
        for offset in (-8, 8):
            yield a.Case(f"Relative (BranchIf {condition}) {offset & a.M32}",
                         f"b.{a.COND_ASM[condition]} {a.dist_text(offset)}", nzcv=flags)
    for value, offset in product((0, 1, 1 << 63), (-8, 8)):
        for branch, mnemonic in (("Branch", "b"), ("BranchLink", "bl"), ("(BranchIf Equal)", "b.eq"),
                                 ("(BranchIfZero X4)", "cbz x4,"), ("(BranchIfNonzero X4)", "cbnz x4,")):
            yield a.Case(f"Relative {branch} {offset & a.M32}", f"{mnemonic} {a.dist_text(offset)}",
                         x={4: value}, nzcv=0)


def integer(rng):
    for name, make, weight in a.integer_forms():
        if not weight:
            continue
        if ((name.startswith("Alu ") and name != "Alu AndFlags") or
                name in ("Mul Multiply", "Mul MultiplyHigh", "Mul Divide",
                         "Shift Left", "Shift Right", "Shift RightSigned")):
            for index in range(36):
                yield make(rng, index)
    limits = sorted({0, 1, 2, 63, 64, a.M64, a.M64 - 1, 0xff7f, 1 << 32,
                     (1 << 63) + 1} |
                    {v for bits in (8, 16, 32, 64) for v in
                     ((1 << (bits - 1)) - 1, 1 << (bits - 1), (1 << bits) - 1)})
    operations = {"Bits LeadingZeros X2 X1": "clz x2, x1", "Bits ReverseBits X2 X1": "rbit x2, x1"}
    for width in (8, 16, 32):
        operations[f"ZeroExtend X2 X1 Bits{width}"] = f"ubfx x2, x1, #0, #{width}"
        operations[f"SignExtend X2 X1 Bits{width}"] = f"sbfx x2, x1, #0, #{width}"
    for source in limits:
        for inst, asm in operations.items():
            yield a.Case(inst, asm, x={1: source}, nzcv=rng.below(16))


# Magnitudes include values on each side of the normal/subnormal boundary,
# half an ulp at one, overflow rounding thresholds, and both NaN classes.
def magnitudes(width):
    p, e = (23, 8) if width == 32 else (52, 11)
    scale = 1 << p
    exponent = (1 << (e - 1)) - 1
    infinity = ((1 << e) - 1) << p
    threshold = infinity - ((p + 2) << p)
    quiet = infinity + (scale >> 1)
    return sorted({0, 1, 3, scale - 1, scale, infinity, infinity - 1,
                   (exponent << p) + 1, threshold - 1, threshold,
                   infinity + 1, quiet - 1, quiet, quiet + scale // 6} |
                  {(exponent + k) << p for k in (-p-1, -1, 0, 1)})


def around_float_ties():
    # The midpoint of two adjacent binary32 numbers is exact in binary64.
    def widen(bits):
        return struct.unpack("<f", struct.pack("<I", bits))[0]
    for low in magnitudes(32):
        if low >= 0x7f800000:
            break
        upper = widen(low + 1) if low < 0x7f7fffff else 2.0 ** 128
        half = struct.pack("<d", (widen(low) + upper) * 0.5)
        for shift in (-1, 0, 1):
            yield int.from_bytes(half, "little") + shift


def floating(rng):
    for width, precision, reg, target, to in ((32, "Single", "s", "Double", "d"),
                                              (64, "Double", "d", "Single", "s")):
        values = magnitudes(width)
        sign = 1 << (width - 1)
        pairs = list(product(values, repeat=2))
        one = 0x3f800000 if width == 32 else 0x3ff0000000000000
        pairs.extend((one + rng.below(4096), one - rng.below(4096)) for _ in range(60))
        for x, y in pairs:
            registers = {2: x | (rng.next() & sign), 3: y | (rng.next() & sign)}
            yield a.Case(f"FloatCompare {precision} V2 V3", f"fcmp {reg}2, {reg}3",
                         v=registers, nzcv=rng.below(16))
            for op in ("FAdd", "FSub", "FMul", "FDiv"):
                yield a.Case(f"Float {op} {precision} V1 V2 V3", f"{op.lower()} {reg}1, {reg}2, {reg}3",
                             v=registers, nzcv=rng.below(16))
        if width == 64:
            values.extend(around_float_ties())
        for value, bit in product(values, (0, sign)):
            yield a.Case(f"FloatToFloat {target} V1 V2", f"fcvt {to}1, {reg}2", v={2: value | bit})
    yield a.to_fp_form("Double")(rng, 0)
    yield a.from_fp_form("Double")(rng, 0)


def randomized(rng):
    # Keep only forms with a guaranteed next instruction, and use no synthetic SVC.
    for group in ("integer", "memory", "control", "float", "atomic"):
        forms = a.FORMS[group]()
        pool = [case for _, case in a.generate(group, forms, 1000, SEED)
                if case.expect == "ok" and not case.asm.startswith("svc")]
        for _ in range(120):
            index = rng.below(len(pool))
            yield group, pool.pop(index)


def shared(rng):
    for width, size in a.WIDTHS:
        suffix = {1: "b", 2: "h", 4: "", 8: ""}[size]
        reg = "x" if size == 8 else "w"
        for row in range(16):
            data = a.window(rng)
            offset = size * rng.below(len(data) // size)
            address = a.addr_text(3, 0)
            old = int.from_bytes(data[offset:offset+size], "little")
            x = {1: old ^ (row % 2), 2: rng.next(), 3: a.WIN + offset}
            for op, mnemonic in (("FetchAdd", "ldaddal"), ("Swap", "swpal"), ("CompareSwap", "casal")):
                yield "atomic", a.Case(f"Atomic {op} {width} X1 X2 {address}",
                    f"{mnemonic}{suffix} {reg}1, {reg}2, [x3]", x=x, mem=data)
            for op, mnemonic in (("LoadAcquire", "ldar"), ("LoadRcpc", "ldapr")):
                yield "memory", a.Case(f"{op} {width} X2 {address}",
                    f"{mnemonic}{suffix} {reg}2, [x3]", x=x, mem=data)
            yield "memory", a.Case(f"StoreRelease {width} {address} X2",
                f"stlr{suffix} {reg}2, [x3]", x=x, mem=data)


def make(out):
    rng = a.Rng(SEED)
    parts = [(group, [(group, case) for case in fn(rng)]) for group, fn in
             (("control", control), ("integer", integer), ("float", floating))]
    parts.extend([("random", list(randomized(rng))), ("ordered", list(shared(rng)))])
    print("seed", SEED, {label: len(items) for label, items in parts})
    if [len(items) for _, items in parts] != [702, 780, 3992, 600, 384]:
        raise ValueError("unexpected workload sizes")
    rows = [row for _, items in parts for row in items]
    out.mkdir()
    assembly = out / "ops.s"
    assembly.write_text(".arch armv8.3-a\n.text\n" + "".join(case.asm + "\n" for _, case in rows))
    subprocess.run(["as", assembly, "-o", out / "ops.o"], check=True)
    subprocess.run(["objcopy", "-O", "binary", "-j", ".text", out / "ops.o", out / "ops.bin"], check=True)
    data = (out / "ops.bin").read_bytes()
    if len(data) != 4 * len(rows):
        raise ValueError("expected one word per instruction")
    files = {}
    for index, (group, case) in enumerate(rows):
        word = struct.unpack_from("<I", data, 4 * index)[0]
        record = [f"{group}-{index:05}", group, case.inst, case.asm, f"{word:08x}",
                  case.state(), case.memin(), case.expect]
        files.setdefault(group, []).append("\t".join(record) + "\n")
    for group, records in files.items():
        (out / (group + ".cases")).write_text("".join(records))


if __name__ == "__main__":
    make(Path(sys.argv[1]))
