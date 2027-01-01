#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Pair typed AArch64 instructions with the staged assembler's actual words."""
from pathlib import Path
import re
import sys

WC = Path(__file__).resolve().parents[1]
GPRS = [f"X{i}" for i in range(31) if i != 18]


def regs(i):
    return tuple(GPRS[(3 * i + j) % len(GPRS)] for j in (0, 1, 2, 4))


def cases():
    # Keep each WC12 case first in its family. All offsets are positive or zero.
    for family, op, first, shift in [("movz", "MovZero", 0x1234, 1), ("movk", "MovKeep", 0xabcd, 2)]:
        fields = [(first, shift), (0, 0), (1, 3), (0xffff, 0), (0xffff, 3), (0x8000, 2),
                  (0x7fff, 1), (255, 0), (256, 1), (0xaaaa, 2), (0x5555, 3)]
        for i, (imm, sh) in enumerate(fields):
            d = regs(i)[0]
            yield family, f"{op}({d}, {imm}, {sh})", f"{op} {d} {imm} {sh}"
    for family, op in [("addi", "Add"), ("subi", "Sub")]:
        for i, imm in enumerate([37, 0, 1, 4095, 16, 2048, 1, 4095, 16, 2047, 2048]):
            d, n, _, _ = regs(i)
            sh = "true" if i >= 6 else "false"
            yield (family, f"AluImm(AluOp::{op}, {d}, {n}, {imm}, {sh})",
                   f"AluImm {op} {d} {n} {imm} {sh}")
    for family, op in [("add", "Add"), ("sub", "Sub"), ("subs", "SubFlags"), ("mul", "Multiply"),
                       ("and", "And"), ("orr", "Or"), ("eor", "Xor")]:
        for i in range(10):
            d, n, m, _ = regs(i)
            if family == "mul":
                # MUL is decoded as MADD with the zero register as addend.
                yield family, f"Mul(MulOp::Multiply, {d}, {n}, {m})", f"MulAdd {d} {n} {m} Zr"
            else:
                yield family, f"Alu(AluOp::{op}, {d}, {n}, {m})", f"Alu {op} {d} {n} {m}"
    words = [8, 0, 1, 7, 15, 255, 256, 2048, 4096, 32752, 32760]
    byte = [3, 0, 1, 7, 8, 127, 255, 256, 2048, 4094, 4095]
    pairs = [16, 0, 8, 24, 64, 128, 248, 256, 496, 504]
    for family, offsets in [("ldr", words), ("str", words), ("ldrb", byte), ("strb", byte),
                            ("stp", pairs), ("ldp", pairs)]:
        for i, offset in enumerate(offsets):
            d, n, _, base = regs(i)
            addr = f"Address {{ base: {base}, offset: {offset} }}"
            term = f"(record {{ base = {base}; offset = pos {offset} }})"
            width = "Bits8" if offsets is byte else "Bits64"
            if offsets is pairs:
                op = "LoadPair" if family == "ldp" else "StorePair"
                yield family, f"{op}(PairMode::Offset, {d}, {n}, {addr})", f"{op} Offset {d} {n} {term}"
            elif family.startswith("ld"):
                yield family, f"Load(Width::{width}, {d}, {addr})", f"Load {width} {d} {term}"
            else:
                yield family, f"Store(Width::{width}, {addr}, {d})", f"Store {width} {term} {d}"
    for i, pages in enumerate([3, 0, 1, 2, 4, 255, 4096, 524288, 1048574, 1048575]):
        d = regs(i)[0]
        yield "adrp", f"Relative(RelativeOp::LoadPage({d}), {pages})", f"Relative (LoadPage {d}) {pages}"
    for family in ["b", "beq", "cbz", "cbnz", "bl"]:
        limit = (1 << (27 if family in ("b", "bl") else 20)) - 4
        for i, offset in enumerate([12, 0, 4, 8, 16, 64, 1024, 65536, limit - 4, limit]):
            n = regs(i)[1]
            native, term = {
                "b": ("Branch", "Branch"),
                "beq": ("BranchIf(Condition::Equal)", "(BranchIf Equal)"),
                "cbz": (f"BranchIfZero({n})", f"(BranchIfZero {n})"),
                "cbnz": (f"BranchIfNonzero({n})", f"(BranchIfNonzero {n})"),
                "bl": ("BranchLink", "BranchLink"),
            }[family]
            yield family, f"Relative(RelativeOp::{native}, {offset})", f"Relative {term} {offset}"
    for n in [5, 0, 1, 7, 8, 16, 17, 19, 28, 30]:
        yield "blr", f"CallIndirect(X{n})", f"CallIndirect X{n}"
    yield "ret", "Ret", "Ret"
    yield "nop", "Nop", "Nop"


def matrix():
    count = {}
    rows = []
    for family, native, term in cases():
        count[family] = count.get(family, 0) + 1
        rows.append((f"{family}{count[family]:03}", native, term))
    if len(rows) != 250 or len(count) != 26 or any(len(set(col)) != 250 for col in zip(*rows)):
        raise ValueError("expected 250 unique cases in 26 families")
    return rows


def source(rows):
    # Reuse WC12's exact emission and finish checks, adding the other GPR names.
    template = (WC / "oracle/encode.rt").read_text()
    header, marker, _ = template.partition("#[unconfined]")
    if not marker:
        raise ValueError("missing WC12 emission helper")
    print(re.sub(r"use a64_assembler::Register::\{[^}]+\};",
                 "use a64_assembler::Register::{" + ", ".join(GPRS) + "};", header))
    print("#[unconfined]\nfn main() {")
    for label, instr, _ in rows:
        print(f'    emit("{label}", Instruction::{instr});')
    print("}")


def join(rows, output):
    words = output.read_text().splitlines()
    if len(words) != len(rows):
        raise ValueError("incomplete assembler output")
    original = dict(line.split() for line in (WC / "records/encoded.txt").read_text().splitlines())
    seen = set()
    tsv = []
    for (label, _, term), line in zip(rows, words):
        name, word = line.split()
        if name != label or not re.fullmatch("[0-9a-f]{8}", word) or word in seen:
            raise ValueError(f"unexpected assembler row {line}")
        if label.endswith("001") and word != original[label[:-3]]:
            raise ValueError(f"WC12 sample changed for {label}")
        seen.add(word)
        tsv.append(f"{label}\t{word}\t{term}")
    print("\n".join(tsv))


if __name__ == "__main__":
    if sys.argv[1:] == ["source"]:
        source(matrix())
    elif len(sys.argv) == 3 and sys.argv[1] == "join":
        join(matrix(), Path(sys.argv[2]))
    else:
        raise SystemExit("usage: vectors.py source | vectors.py join WORDS")
