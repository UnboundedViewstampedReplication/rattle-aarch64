#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""Runs words, floats and flags on this AArch64 core, and compares them with x86-64's meaning.

usage: semantics.py rust       writes src/semantics.rt, the cases that `tests:cases` writes
       semantics.py run OUT    runs each case of that file's names on the vectors below, with the
                               output OUT of `tests:cases`

Each case is a function of four arguments, `x0` to `x3` (`rdi`, `rsi`, `rdx`, `rcx`), that returns `x0`. Here
is what it is to return for each vector, worked out with Python's integers and floats, from the
definition of x86-64's instructions: their flags, their widths, and what they leave in `rax` and `rdx`.
A case that the encoder declines has to be one that this file says it declines. Needs `gcc`.
"""

import itertools
import math
import os
import random
import struct
import subprocess
import sys
import tempfile
from fractions import Fraction

HERE = os.path.dirname(os.path.abspath(__file__))
M64 = (1 << 64) - 1
M32 = (1 << 32) - 1

# Rust: registers, as the generator names them.
RAX, RCX, RDX, RSI, RDI, R8, R11 = "RAX", "RCX", "RDX", "RSI", "RDI", "R8", "R11"


def signed(value, bits):
    value &= (1 << bits) - 1
    return value - (1 << bits) if value >> (bits - 1) else value


class Case:
    def __init__(self, name, rust, vectors, declined=False):
        self.name = name
        self.rust = rust  # a list of statements
        self.vectors = vectors  # (args, expected): the arguments are up to four numbers
        self.declined = declined


cases = []


def case(name, rust, vectors=(), declined=False):
    if isinstance(rust, str):
        rust = [rust]
    cases.append(Case(name, rust, list(vectors), declined))


rng = random.Random(2026)

EDGES64 = [0, 1, 2, 3, 0x7F, 0x80, 0xFF, 0x100, 0x7FFF, 0x8000, 0xFFFF, 0x10000, 0x7FFFFFFF, 0x80000000,
           0xFFFFFFFF, 0x100000000, 0x7FFFFFFFFFFFFFFF, 0x8000000000000000, 0xFFFFFFFFFFFFFFFF,
           0xFFFFFFFFFFFFFFFE, 0x8000000000000001, 0x00000000FFFFFFFE, 0x123456789ABCDEF0]


def pairs64(count=150):
    out = [(a, b) for a in EDGES64 for b in EDGES64]
    out += [(rng.getrandbits(64), rng.getrandbits(64)) for _ in range(count)]
    out += [(rng.getrandbits(64), rng.getrandbits(rng.choice([4, 8, 16, 33]))) for _ in range(count)]
    return out


def x86_flags(op, bits, a, b):
    """CF, ZF, SF, OF, PF after `op` on `bits` bits."""
    mask = (1 << bits) - 1
    a &= mask
    b &= mask
    if op in ("cmp", "sub"):
        r = (a - b) & mask
        cf = int(a < b)
        of = ((a ^ b) & (a ^ r)) >> (bits - 1) & 1
    elif op == "add":
        full = a + b
        r = full & mask
        cf = int(full > mask)
        of = (~(a ^ b) & (a ^ r)) >> (bits - 1) & 1
    else:
        r = {"and": a & b, "or": a | b, "xor": a ^ b, "test": a & b}[op] & mask
        cf = of = 0
    zf = int(r == 0)
    sf = r >> (bits - 1) & 1
    pf = int(bin(r & 0xFF).count("1") % 2 == 0)
    return {"CF": cf, "ZF": zf, "SF": sf, "OF": of, "PF": pf}


def holds(cond, f):
    return int({
        0: f["OF"], 1: not f["OF"], 2: f["CF"], 3: not f["CF"], 4: f["ZF"], 5: not f["ZF"],
        6: f["CF"] or f["ZF"], 7: not f["CF"] and not f["ZF"], 8: f["SF"], 9: not f["SF"],
        10: f["PF"], 11: not f["PF"], 12: f["SF"] != f["OF"], 13: f["SF"] == f["OF"],
        14: f["ZF"] or f["SF"] != f["OF"], 15: not f["ZF"] and f["SF"] == f["OF"],
    }[cond])


# ---------------------------------------------------------------------------- flags

# name: (rust, flag source class, op, bits, immediate or None)
INT_SOURCES = {
    "cmp8": ("words::alu(out, CMP, 8, RAX, direct(RCX));", "sub", "cmp", 64, None),
    "cmp4": ("words::alu(out, CMP, 4, RAX, direct(RCX));", "sub", "cmp", 32, None),
    "sub8": ("words::alu(out, SUB, 8, RAX, direct(RCX));", "sub", "sub", 64, None),
    "sub4": ("words::alu(out, SUB, 4, RAX, direct(RCX));", "sub", "sub", 32, None),
    "cmpi8": ("words::immediate(out, CMP, 8, direct(RAX), 100);", "sub", "cmp", 64, 100),
    "cmpi8n": ("words::immediate(out, CMP, 8, direct(RAX), (-3i64) as u64);", "sub", "cmp", 64, -3),
    "cmpi4n": ("words::immediate(out, CMP, 4, direct(RAX), (-3i64) as u64);", "sub", "cmp", 32, -3),
    "cmpi8big": ("words::immediate(out, CMP, 8, direct(RAX), 0x12345678);", "sub", "cmp", 64, 0x12345678),
    "subi8n": ("words::immediate(out, SUB, 8, direct(RAX), (-5i64) as u64);", "sub", "sub", 64, -5),
    "add8": ("words::alu(out, ADD, 8, RAX, direct(RCX));", "add", "add", 64, None),
    "add4": ("words::alu(out, ADD, 4, RAX, direct(RCX));", "add", "add", 32, None),
    "addi8n": ("words::immediate(out, ADD, 8, direct(RAX), (-5i64) as u64);", "add", "add", 64, -5),
    "addi4": ("words::immediate(out, ADD, 4, direct(RAX), 7);", "add", "add", 32, 7),
    "and8": ("words::alu(out, AND, 8, RAX, direct(RCX));", "logic", "and", 64, None),
    "or8": ("words::alu(out, OR, 8, RAX, direct(RCX));", "logic", "or", 64, None),
    "xor4": ("words::alu(out, XOR, 4, RAX, direct(RCX));", "logic", "xor", 32, None),
    "test8": ("words::test(out, 8, RAX);", "logic", "test", 64, "self"),
    "test4": ("words::test(out, 4, RAX);", "logic", "test", 32, "self"),
}

FLOAT_SOURCES = {
    "ucomis8": ("floats::to_xmm(out, 8, 16, RDI);\nfloats::to_xmm(out, 8, 17, RSI);\n"
                "floats::compare_floats(out, 8, 16, direct(1));", 8),
    "ucomis4": ("floats::to_xmm(out, 4, 16, RDI);\nfloats::to_xmm(out, 4, 17, RSI);\n"
                "floats::compare_floats(out, 4, 16, direct(1));", 4),
}

# What is declined, by the kind of flags and the condition, which is x86-64's number for it: the test of
# the parity flag, but after `ucomis`, and a jump on `above` after an add, which has to go over a jump of
# its own.
def declines(kind, cond, variant):
    if kind == "float":
        return False
    if cond in (10, 11):
        return True
    return variant == "jump" and kind == "add" and cond == 7


def int_vectors(bits):
    vals = [v for v in EDGES64]
    out = [(a, b) for a in vals for b in vals]
    out += [(rng.getrandbits(64), rng.getrandbits(64)) for _ in range(300)]
    out += [(x, x) for x in vals]
    out += [(x, (x + d) & M64) for x in vals[:12] for d in (1, -1, 2 ** 31, -(2 ** 31))]
    return out


def float_bits(value, width):
    if width == 8:
        return struct.unpack("<Q", struct.pack("<d", value))[0]
    return struct.unpack("<I", struct.pack("<f", value))[0]


FLOATS = [0.0, -0.0, 1.0, -1.0, 2.5, -2.5, 0.1, 1e300, -1e300, 5e-324, math.inf, -math.inf, math.nan,
          3.0, 3.0000000000000004, 16777216.0, 16777217.0, 1e-40, 3.4028234663852886e38, 1e39, 2.0 ** 63,
          -(2.0 ** 63), 2.0 ** 64, 9223372036854774784.0, 4294967296.5, -0.5, 0.5, 1.5, -1.5, 2.5, 123456.789]


def to_width(value, width):
    """The value as a float of that width: its bits, and what they mean."""
    if width == 4:
        try:
            return struct.unpack("<f", struct.pack("<f", value))[0]
        except OverflowError:
            return math.copysign(math.inf, value)
    return value


def float_pairs(width):
    vals = [to_width(v, width) for v in FLOATS]
    return [(a, b) for a in vals for b in vals]


def float_flags(a, b):
    if math.isnan(a) or math.isnan(b):
        return {"CF": 1, "ZF": 1, "SF": 0, "OF": 0, "PF": 1}
    if a > b:
        return {"CF": 0, "ZF": 0, "SF": 0, "OF": 0, "PF": 0}
    if a < b:
        return {"CF": 1, "ZF": 0, "SF": 0, "OF": 0, "PF": 0}
    return {"CF": 0, "ZF": 1, "SF": 0, "OF": 0, "PF": 0}


def prologue():
    return ["words::mov(out, 8, RAX, direct(RDI));", "words::mov(out, 8, RCX, direct(RSI));"]


def flag_cases():
    for source, (rust, kind, op, bits, imm) in INT_SOURCES.items():
        vectors = int_vectors(bits)
        for cond in range(16):

            def flags_of(a, b):
                if imm == "self":
                    return x86_flags(op, bits, a, a)
                if imm is not None:
                    return x86_flags(op, bits, a, imm)
                return x86_flags(op, bits, a, b)

            def expect_set(v, c=cond):
                return holds(c, flags_of(*v))

            set_rust = prologue() + [rust, "words::constant(out, RDX, 0);", f"words::set_byte(out, {cond}, RDX);",
                                     "words::mov(out, 8, RDI, direct(RDX));", "control::ret(out);"]
            case(f"sem_set_{source}_{cond}", set_rust, [((a, b), expect_set((a, b))) for a, b in vectors],
                 declines(kind, cond, "set"))
            jump_rust = prologue() + [rust, f"out.jump({cond}, 0);", "words::constant(out, RDI, 0);", "control::ret(out);",
                                      "out.bind(0);", "words::constant(out, RDI, 1);", "control::ret(out);"]
            case(f"sem_jump_{source}_{cond}", jump_rust, [((a, b), expect_set((a, b))) for a, b in vectors],
                 declines(kind, cond, "jump"))
            move_rust = prologue() + [rust, "words::constant(out, RDX, 7);", f"words::move_if(out, {cond}, RDX, direct(RSI));",
                                      "words::mov(out, 8, RDI, direct(RDX));", "control::ret(out);"]
            case(f"sem_move_{source}_{cond}", move_rust,
                 [((a, b), b if expect_set((a, b)) else 7) for a, b in vectors], declines(kind, cond, "move"))
    for source, (rust, width) in FLOAT_SOURCES.items():
        pairs = float_pairs(width)
        vectors = [((float_bits(a, width), float_bits(b, width)), (a, b)) for a, b in pairs]
        for cond in range(16):
            set_declined = jump_declined = False
            expected = [(args, holds(cond, float_flags(*ab))) for args, ab in vectors]
            case(f"sem_set_{source}_{cond}", [rust, "words::constant(out, RAX, 0);", f"words::set_byte(out, {cond}, RAX);",
                                              "words::mov(out, 8, RDI, direct(RAX));", "control::ret(out);"], expected,
                 set_declined)
            case(f"sem_jump_{source}_{cond}", [rust, f"out.jump({cond}, 0);", "words::constant(out, RDI, 0);", "control::ret(out);",
                                               "out.bind(0);", "words::constant(out, RDI, 1);", "control::ret(out);"],
                 expected, jump_declined)
            moves = [(args, args[1] if holds(cond, float_flags(*ab)) else 7) for args, ab in vectors]
            case(f"sem_move_{source}_{cond}", [rust, "words::constant(out, RDX, 7);",
                                               f"words::move_if(out, {cond}, RDX, direct(RSI));",
                                               "words::mov(out, 8, RDI, direct(RDX));", "control::ret(out);"],
                 moves, set_declined)
            # `set_byte` keeps bits 8 to 63, and `set_word` gives the whole word.
            kept = [(args, (M64 & ~0xFF) | holds(cond, float_flags(*ab))) for args, ab in vectors]
            case(f"sem_keep_{source}_{cond}", [rust, "words::constant(out, RAX, u64::MAX);", f"words::set_byte(out, {cond}, RAX);",
                                               "words::mov(out, 8, RDI, direct(RAX));", "control::ret(out);"], kept)
            case(f"sem_word_{source}_{cond}", [rust, "words::constant(out, RAX, u64::MAX);", f"words::set_word(out, {cond}, RAX);",
                                               "words::mov(out, 8, RDI, direct(RAX));", "control::ret(out);"], expected)


# ---------------------------------------------------------------------------- carries

def carry_cases():
    """`adc` and `sbb` after each setter of the flags, with a register and with a number."""
    for source, (rust, kind, op, bits, imm) in INT_SOURCES.items():
        vectors = int_vectors(bits)[:600]
        for name, number, function in (("adc", 2, lambda c, b, cf: c + b + cf), ("sbb", 3, lambda c, b, cf: c - b - cf)):
            for width in (8, 4):
                mask = (1 << (8 * width)) - 1
                triples = []
                for a, b in vectors:
                    f = x86_flags(op, bits, a, a if imm == "self" else (imm if imm is not None else b))
                    c = rng.getrandbits(64)
                    triples.append(((a, b, c), function(c & mask, b & mask, f["CF"]) & mask))
                rust_with = prologue() + [rust, f"words::alu(out, {number}, {width}, RDX, direct(RSI));",
                                          "words::mov(out, 8, RDI, direct(RDX));", "control::ret(out);"]
                case(f"sem_{name}_{source}_{width}", rust_with, triples)
                for number_imm in (0, 5):
                    triples = []
                    for a, b in vectors:
                        f = x86_flags(op, bits, a, a if imm == "self" else (imm if imm is not None else b))
                        c = rng.getrandbits(64)
                        triples.append(((a, b, c), function(c & mask, number_imm, f["CF"]) & mask))
                    rust_imm = prologue() + [rust, f"words::immediate(out, {number}, {width}, direct(RDX), {number_imm});",
                                             "words::mov(out, 8, RDI, direct(RDX));", "control::ret(out);"]
                    case(f"sem_{name}i_{source}_{width}_{number_imm}", rust_imm, triples)


# ---------------------------------------------------------------------------- division

def divide_cases():
    for signed_, width, remainder in itertools.product((False, True), (8, 4), (False, True)):
        bits = 8 * width
        mask = (1 << bits) - 1
        name = f"sem_div_{'s' if signed_ else 'u'}{width}_{'r' if remainder else 'q'}"
        rust = []
        if width == 8:
            rust.append("words::mov(out, 8, RAX, direct(RDI));")
        elif signed_:
            rust.append("words::extend(out, RAX, direct(RDI), 4, true);")
        else:
            rust.append("words::mov(out, 4, RAX, direct(RDI));")
        rust.append(f"words::mov(out, {width}, R11, direct(RSI));")
        rust.append("words::spread_sign(out);" if signed_ else "words::constant(out, RDX, 0);")
        rust.append(f"words::wide(out, {7 if signed_ else 6}, {width}, direct(R11));")
        rust.append(f"words::mov(out, 8, RDI, direct({'RDX' if remainder else 'RAX'}));")
        rust.append("control::ret(out);")
        vectors = []
        for a, b in pairs64(200):
            if b & mask == 0:
                vectors.append(((a, b), "trap"))
                continue
            if signed_:
                sa, sb = signed(a, bits), signed(b, bits)
                if sa == -(1 << (bits - 1)) and sb == -1:
                    vectors.append(((a, b), "trap"))
                    continue
                q = abs(sa) // abs(sb) * (1 if (sa < 0) == (sb < 0) else -1)
                r = sa - q * sb
                value = (r if remainder else q) & mask
            else:
                value = ((a & mask) % (b & mask)) if remainder else ((a & mask) // (b & mask))
            vectors.append(((a, b), value))
        case(name, rust, vectors)


def long_cases():
    """`divide_long`, x86-64's `div` of 8 bytes: `rdx:rax` by `r11`, which traps unless the quotient fits."""
    start = ["words::mov(out, 8, RAX, direct(RDI));", "words::mov(out, 8, RCX, direct(RSI));",
             "words::mov(out, 8, R11, direct(RDX));", "words::mov(out, 8, RDX, direct(RCX));",
             "words::divide_long(out, R11);"]
    divisors = [1, 2, 3, 2 ** 32, 2 ** 63 - 1, 2 ** 63, 2 ** 63 + 1, M64 - 1, M64]
    vectors = [(low, high, b) for b in divisors for high in sorted({0, b - 1, b, M64}) for low in (0, 1, 2 ** 63, M64)]
    for _ in range(400):
        b = rng.getrandbits(rng.choice([2, 8, 33, 63, 64])) or 1
        vectors.append((rng.getrandbits(64), rng.randrange(b), b))
    for name, result in (("q", "RAX"), ("r", "RDX"), ("kept", "RCX")):
        expected = []
        for low, high, b in vectors:
            if high >= b:
                expected.append(((low, high, b), "trap"))
                continue
            q, r = divmod(high << 64 | low, b)
            expected.append(((low, high, b), {"q": q, "r": r, "kept": high}[name]))
        case(f"sem_divl_{name}", start + [f"words::mov(out, 8, RDI, direct({result}));", "control::ret(out);"], expected)


def wide_cases():
    for signed_, high in itertools.product((False, True), (False, True)):
        rust = ["words::mov(out, 8, RAX, direct(RDI));", "words::mov(out, 8, R11, direct(RSI));",
                f"words::wide(out, {5 if signed_ else 4}, 8, direct(R11));",
                f"words::mov(out, 8, RDI, direct({'RDX' if high else 'RAX'}));", "control::ret(out);"]
        vectors = []
        for a, b in pairs64(200):
            product = signed(a, 64) * signed(b, 64) if signed_ else a * b
            vectors.append(((a, b), (product >> 64 if high else product) & M64))
        case(f"sem_wide_{'s' if signed_ else 'u'}_{'hi' if high else 'lo'}", rust, vectors)


# ---------------------------------------------------------------------------- shifts, counts

def shift_cases():
    for op, name in ((4, "shl"), (5, "shr"), (7, "sar")):
        for width, where in itertools.product((8, 4), ("reg", "mem")):
            bits = 8 * width
            mask = (1 << bits) - 1
            rust = ["words::mov(out, 8, RCX, direct(RSI));"]
            if where == "reg":
                rust.append(f"words::shift_by(out, {op}, {width}, RAX, direct(RDI), RCX);")
            else:
                rust += ["control::push(out, RDI);", f"words::shift_by(out, {op}, {width}, RAX, memory(RSP, 0), RCX);",
                         "control::pop(out, RDX);"]
            rust += ["words::mov(out, 8, RDI, direct(RAX));", "control::ret(out);"]
            vectors = []
            for a, b in pairs64(100):
                count = b & (bits - 1)
                x = a & mask
                if name == "shl":
                    v = (x << count) & mask
                elif name == "shr":
                    v = x >> count
                else:
                    v = (signed(x, bits) >> count) & mask
                vectors.append(((a, b), v))
            case(f"sem_shiftby_{name}{width}_{where}", rust, vectors)
    # By a number, in place.
    for op, name in ((4, "shl"), (5, "shr"), (7, "sar"), (0, "rol")):
        for width in (8, 4):
            bits = 8 * width
            mask = (1 << bits) - 1
            for count in (1, 3, bits // 2, bits - 1):
                rust = ["words::mov(out, 8, RAX, direct(RDI));", f"words::shift(out, {op}, {width}, RAX, {count});",
                        "words::mov(out, 8, RDI, direct(RAX));", "control::ret(out);"]
                vectors = []
                for a, b in pairs64(60):
                    x = a & mask
                    if name == "shl":
                        v = (x << count) & mask
                    elif name == "shr":
                        v = x >> count
                    elif name == "sar":
                        v = (signed(x, bits) >> count) & mask
                    else:
                        v = ((x << count) | (x >> (bits - count))) & mask
                    vectors.append(((a, b), v))
                case(f"sem_shift_{name}{width}_{count}", rust, vectors)


def count_cases():
    for which, name in ((0xB8, "ones"), (0xBC, "tz"), (0xBD, "lz")):
        for width, where in itertools.product((8, 4), ("reg", "mem")):
            bits = 8 * width
            mask = (1 << bits) - 1
            if where == "reg":
                rust = [f"words::count(out, {which:#x}, {width}, RAX, direct(RDI));"]
            else:
                rust = ["control::push(out, RDI);", f"words::count(out, {which:#x}, {width}, RAX, memory(RSP, 0));",
                        "control::pop(out, RDX);"]
            rust += ["words::mov(out, 8, RDI, direct(RAX));", "control::ret(out);"]
            vectors = []
            for a, _ in pairs64(80):
                x = a & mask
                if name == "ones":
                    v = bin(x).count("1")
                elif name == "tz":
                    v = bits if x == 0 else (x & -x).bit_length() - 1
                else:
                    v = bits - x.bit_length()
                vectors.append(((a, 0), v))
            case(f"sem_count_{name}{width}_{where}", rust, vectors)
    for width in (8, 4):
        bits = 8 * width
        mask = (1 << bits) - 1
        rust = ["words::mov(out, 8, RAX, direct(RDI));", f"words::swap_bytes(out, {width}, RAX);",
                "words::mov(out, 8, RDI, direct(RAX));", "control::ret(out);"]
        vectors = [((a, 0), int.from_bytes((a & mask).to_bytes(width, "little"), "big")) for a, _ in pairs64(80)]
        case(f"sem_swap_bytes{width}", rust, vectors)


# ---------------------------------------------------------------------------- narrow compares

def narrow_cases():
    values = {1: [0, 1, 0x55, 0x7F, 0x80, 0xFF], 2: [0, 1, 0x7FFF, 0x8000, 0xFFFF, 0x1234]}
    for width in (1, 2):
        bits = 8 * width
        mask = (1 << bits) - 1
        vectors_a = [(a,) for a in values[width]] + [(rng.getrandbits(bits),) for _ in range(40)]
        # The bits above the width are of no matter.
        vectors_a += [(rng.getrandbits(64),) for _ in range(40)]
        for where in ("reg", "mem"):
            for imm in values[width]:
                for cond in range(16):
                    if cond in (10, 11):
                        continue
                    rust = ["words::mov(out, 8, RAX, direct(RDI));"]
                    if where == "reg":
                        rust += [f"words::immediate(out, CMP, {width}, direct(RAX), {imm});"]
                    else:
                        rust += ["control::push(out, RDI);", f"words::immediate(out, CMP, {width}, memory(RSP, 0), {imm});"]
                    rust += ["words::constant(out, RDX, 0);", f"words::set_byte(out, {cond}, RDX);"]
                    if where == "mem":
                        rust += ["control::pop(out, RAX);"]
                    rust += ["words::mov(out, 8, RDI, direct(RDX));", "control::ret(out);"]
                    vectors = [((a, 0), holds(cond, x86_flags("cmp", bits, a, imm))) for (a,) in vectors_a]
                    case(f"sem_cmp{'b' if width == 1 else 'h'}_{where}_{imm}_{cond}", rust, vectors)
    for cond in range(16):
        declined = cond in (10, 11)
        rust = ["words::mov(out, 8, RAX, direct(RDI));", "words::test(out, 1, RAX);", "words::constant(out, RDX, 0);",
                f"words::set_byte(out, {cond}, RDX);", "words::mov(out, 8, RDI, direct(RDX));", "control::ret(out);"]
        vectors = [((a, 0), holds(cond, x86_flags("test", 8, a, a))) for a, _ in pairs64(60)]
        case(f"sem_testb_{cond}", rust, vectors, declined)
    # A word in memory, with a number.
    imms = [0, 5, -1, 0x7FFFFFFF, 0x1000, 0x123456, -0x80000000]
    for width in (8, 4):
        bits = 8 * width
        for imm in imms:
            for cond in range(16):
                if cond in (10, 11):
                    continue
                rust = ["control::push(out, RDI);", f"words::immediate(out, CMP, {width}, memory(RSP, 0), (({imm}i64) as u64));",
                        "words::constant(out, RDX, 0);", f"words::set_byte(out, {cond}, RDX);", "control::pop(out, RAX);",
                        "words::mov(out, 8, RDI, direct(RDX));", "control::ret(out);"]
                vectors = [((a, 0), holds(cond, x86_flags("cmp", bits, a, imm))) for a, _ in pairs64(30)]
                n = str(imm).replace("-", "n")
                case(f"sem_cmpm{width}_{n}_{cond}", rust, vectors)


# ---------------------------------------------------------------------------- memory

PATTERN = [0x0102030405060708, 0x1112131415161718, 0x2122232425262728, 0x3132333435363738,
           0x4142434445464748, 0x5152535455565758, 0x6162636465666768, 0x7172737475767778]
MEMORY = b"".join(p.to_bytes(8, "little") for p in PATTERN)


def fill():
    rust = ["words::immediate(out, SUB, 8, direct(RSP), 64);"]
    for i, p in enumerate(PATTERN):
        rust += [f"words::constant(out, RAX, {p:#x});", f"words::store(out, 8, memory(RSP, {8 * i}), RAX);"]
    return rust


def drop():
    return ["words::immediate(out, ADD, 8, direct(RSP), 64);"]


def memory_cases():
    for scale, offset in itertools.product(range(4), (0, 8, 16)):
        rm = f"Rm {{ base: RSP, index: RSI, scale: {scale}, offset: {offset} }}"
        vectors_of = lambda f: [((0, i), f(i)) for i in range(4)]
        at = lambda i: (i << scale) + offset
        for width, bits in ((8, 64), (4, 32)):
            case(f"sem_load{width}_s{scale}_o{offset}", fill() + [f"words::mov(out, {width}, RAX, {rm});"] + drop() +
                 ["words::mov(out, 8, RDI, direct(RAX));", "control::ret(out);"],
                 vectors_of(lambda i: int.from_bytes(MEMORY[at(i):at(i) + width], "little")))
        for width, signed_ in itertools.product((1, 2, 4), (False, True)):
            def value(i, width=width, signed_=signed_):
                v = int.from_bytes(MEMORY[at(i):at(i) + width], "little")
                return signed(v, 8 * width) & M64 if signed_ else v
            case(f"sem_extend{width}{'s' if signed_ else 'u'}_s{scale}_o{offset}",
                 fill() + [f"words::extend(out, RAX, {rm}, {width}, {str(signed_).lower()});"] + drop() +
                 ["words::mov(out, 8, RDI, direct(RAX));", "control::ret(out);"], vectors_of(value))
        for width in (8, 4, 2, 1):
            def stored(i, width=width):
                cell = bytearray(MEMORY)
                cell[at(i):at(i) + width] = (0xA1B2C3D4E5F60718 & ((1 << (8 * width)) - 1)).to_bytes(width, "little")
                return int.from_bytes(cell[0:8], "little") ^ int.from_bytes(cell[8:16], "little") ^ \
                    int.from_bytes(cell[16:24], "little") ^ int.from_bytes(cell[24:32], "little") ^ \
                    int.from_bytes(cell[32:40], "little") ^ int.from_bytes(cell[40:48], "little")
            xor_all = []
            for i in range(0, 48, 8):
                xor_all += [f"words::alu(out, XOR, 8, RDX, memory(RSP, {i}));"]
            case(f"sem_store{width}_s{scale}_o{offset}",
                 fill() + ["words::constant(out, RAX, 0xA1B2C3D4E5F60718);",
                           f"words::store(out, {width}, {rm}, RAX);", "words::constant(out, RDX, 0);"] + xor_all + drop() +
                 ["words::mov(out, 8, RDI, direct(RDX));", "control::ret(out);"], vectors_of(stored))
    # An address, as a number that wraps, with an index and an offset.
    for scale, offset in itertools.product(range(4), (0, 8, -8, 4095, 4096, 100000, -100000, 0x7FFFFFFF)):
        rm = f"Rm {{ base: RDI, index: RSI, scale: {scale}, offset: ({offset}i32) as u32 }}"
        for width in (8, 4):
            mask = (1 << (8 * width)) - 1
            vectors = [((a, b), (a + (b << scale) + offset) & mask) for a, b in pairs64(30)]
            n = str(offset).replace("-", "n")
            case(f"sem_lea{width}_s{scale}_o{n}", [f"words::lea(out, {width}, RAX, {rm});", "words::mov(out, 8, RDI, direct(RAX));",
                                                   "control::ret(out);"], vectors)
    # With the stack pointer as the base, which a shifted register can't name.
    for scale, offset in itertools.product(range(4), (0, 8, 4096)):
        rm = f"Rm {{ base: RSP, index: RSI, scale: {scale}, offset: {offset} }}"
        case(f"sem_lea8_sp_s{scale}_o{offset}",
             [f"words::lea(out, 8, RAX, {rm});", "words::alu(out, SUB, 8, RAX, direct(RSP));",
              "words::mov(out, 8, RDI, direct(RAX));", "control::ret(out);"],
             [((0, b), ((b << scale) + offset) & M64) for b in (0, 1, 5, 1000, 2 ** 40)])
    for offset in (0, 8, -8, 4095, 4096, 100000, -100000):
        rm = f"memory(RDI, ({offset}i32) as u32)"
        vectors = [((a, b), (a + offset) & M64) for a, b in pairs64(30)]
        n = str(offset).replace("-", "n")
        case(f"sem_lea8_o{n}", [f"words::lea(out, 8, RAX, {rm});", "words::mov(out, 8, RDI, direct(RAX));", "control::ret(out);"], vectors)
    for width in (8, 4, 2, 1):
        mask = (1 << (8 * width)) - 1
        for imm in ([0, 5, 0x7FFFFFFF, -2] if width == 8 else [0, 5, 0x7F, 0x1234, 0x7FFFFFFF]):
            if width == 1:
                imm &= 0xFF
            if width == 2:
                imm &= 0xFFFF
            word = imm & M64
            vectors = [((a, 0), (a & ~mask & M64) | (word & mask)) for a, _ in pairs64(20)]
            rust = ["control::push(out, RDI);", f"words::store_constant(out, {width}, memory(RSP, 0), (({imm}i64) as u64));",
                    "words::mov(out, 8, RAX, memory(RSP, 0));", "control::pop(out, RDX);", "words::mov(out, 8, RDI, direct(RAX));",
                    "control::ret(out);"]
            n = str(imm).replace("-", "n")
            case(f"sem_store_constant{width}_{n}", rust, vectors)
    # A vector of 16 bytes moves from anywhere to anywhere, as a copy of memory does.
    for src, dst in itertools.product((0, 4, 8, 16), (48, 52, 56, 64)):
        memory = lambda a, b, c, d: (a.to_bytes(8, "little") + b.to_bytes(8, "little") + c.to_bytes(8, "little") + d.to_bytes(8, "little"))
        for half in (0, 1):
            rust = ["words::immediate(out, SUB, 8, direct(RSP), 96);",
                    "words::store(out, 8, memory(RSP, 0), RDI);", "words::store(out, 8, memory(RSP, 8), RSI);",
                    "words::store(out, 8, memory(RSP, 16), RDX);", "words::store(out, 8, memory(RSP, 24), RCX);",
                    f"floats::load_vector(out, 31, memory(RSP, {src}));", f"floats::store_vector(out, memory(RSP, {dst}), 31);",
                    f"words::mov(out, 8, RAX, memory(RSP, {dst + 8 * half}));", "words::immediate(out, ADD, 8, direct(RSP), 96);",
                    "words::mov(out, 8, RDI, direct(RAX));", "control::ret(out);"]
            vectors = []
            for a, b in pairs64(20):
                c, d = rng.getrandbits(64), rng.getrandbits(64)
                mem = memory(a, b, c, d) + bytes(64)
                vectors.append(((a, b, c, d), int.from_bytes(mem[src + 8 * half:src + 8 * half + 8], "little")))
            case(f"sem_vector_copy_{src}_{dst}_{half}", rust, vectors)
    case("sem_exchange_a", ["words::mov(out, 8, RAX, direct(RDI));", "words::mov(out, 8, RCX, direct(RSI));",
                            "words::exchange(out, RAX, RCX);", "words::mov(out, 8, RDI, direct(RAX));", "control::ret(out);"],
         [((a, b), b) for a, b in pairs64(20)])
    case("sem_exchange_b", ["words::mov(out, 8, RAX, direct(RDI));", "words::mov(out, 8, RCX, direct(RSI));",
                            "words::exchange(out, RAX, RCX);", "words::mov(out, 8, RDI, direct(RCX));", "control::ret(out);"],
         [((a, b), a) for a, b in pairs64(20)])
    # Whole 64-bit arithmetic with registers that hold large numbers, with a memory operand.
    for op, name, function in ((0, "add", lambda a, b: a + b), (5, "sub", lambda a, b: a - b),
                                (4, "and", lambda a, b: a & b), (1, "or", lambda a, b: a | b), (6, "xor", lambda a, b: a ^ b)):
        for width in (8, 4):
            mask = (1 << (8 * width)) - 1
            for where in ("reg", "mem"):
                rust = ["words::mov(out, 8, RAX, direct(RDI));"]
                if where == "reg":
                    rust += [f"words::alu(out, {op}, {width}, RAX, direct(RSI));"]
                else:
                    rust += ["control::push(out, RSI);", f"words::alu(out, {op}, {width}, RAX, memory(RSP, 0));",
                             "control::pop(out, RDX);"]
                rust += ["words::mov(out, 8, RDI, direct(RAX));", "control::ret(out);"]
                case(f"sem_alu_{name}{width}_{where}", rust, [((a, b), function(a & mask, b & mask) & mask) for a, b in pairs64(60)])
    for width in (8, 4):
        mask = (1 << (8 * width)) - 1
        for where in ("reg", "mem"):
            rust = ["words::mov(out, 8, RAX, direct(RDI));"]
            if where == "reg":
                rust += [f"words::multiply(out, {width}, RAX, direct(RSI));"]
            else:
                rust += ["control::push(out, RSI);", f"words::multiply(out, {width}, RAX, memory(RSP, 0));", "control::pop(out, RDX);"]
            rust += ["words::mov(out, 8, RDI, direct(RAX));", "control::ret(out);"]
            case(f"sem_multiply{width}_{where}", rust, [((a, b), ((a & mask) * (b & mask)) & mask) for a, b in pairs64(60)])
        for imm in (3, 5, 9, 7, 1000, -1, -100000, 0x7FFFFFFF):
            for where in ("reg", "mem"):
                rust = []
                if where == "reg":
                    rust += [f"words::multiply_by(out, {width}, RAX, direct(RDI), (({imm}i64) as u64));"]
                else:
                    rust += ["control::push(out, RDI);", f"words::multiply_by(out, {width}, RAX, memory(RSP, 0), (({imm}i64) as u64));",
                             "control::pop(out, RDX);"]
                rust += ["words::mov(out, 8, RDI, direct(RAX));", "control::ret(out);"]
                n = str(imm).replace("-", "n")
                case(f"sem_multiply_by{width}_{n}_{where}", rust, [((a, 0), ((a & mask) * (imm & mask)) & mask) for a, _ in pairs64(30)])


def atomic_cases():
    for width in (8, 4):
        bits = 8 * width
        mask = (1 << bits) - 1
        cell = lambda a, new: (a & ~mask & M64) | (new & mask)
        # Swap: the old value comes back, and the new one is in memory.
        for what in ("old", "cell"):
            rust = ["control::push(out, RDI);", "words::mov(out, 8, RAX, direct(RSI));",
                    f"words::sync(out, 2, {width}, memory(RSP, 0), RAX);", "words::mov(out, 8, RDX, memory(RSP, 0));",
                    "control::pop(out, R8);", f"words::mov(out, 8, RDI, direct({'RAX' if what == 'old' else 'RDX'}));",
                    "control::ret(out);"]
            case(f"sem_sync_swap{width}_{what}", rust,
                 [((a, b), (a & mask) if what == "old" else cell(a, b)) for a, b in pairs64(60)])
        for what in ("old", "cell"):
            rust = ["control::push(out, RDI);", "words::mov(out, 8, RAX, direct(RSI));",
                    f"words::sync(out, 3, {width}, memory(RSP, 0), RAX);", "words::mov(out, 8, RDX, memory(RSP, 0));",
                    "control::pop(out, R8);", f"words::mov(out, 8, RDI, direct({'RAX' if what == 'old' else 'RDX'}));",
                    "control::ret(out);"]
            case(f"sem_sync_add{width}_{what}", rust,
                 [((a, b), (a & mask) if what == "old" else cell(a, (a & mask) + (b & mask))) for a, b in pairs64(60)])
        for what in ("old", "cell", "flag"):
            # Nothing is known of the flags after it, so a test of them is declined.
            rust = ["control::push(out, RDI);", "words::mov(out, 8, RAX, direct(RSI));", "words::mov(out, 8, RCX, direct(RDX));",
                    f"words::sync(out, 4, {width}, memory(RSP, 0), RCX);"] + \
                   (["words::constant(out, R8, 0);", "words::set_byte(out, EQUAL, R8);"] if what == "flag" else []) + [
                    "words::mov(out, 8, RDX, memory(RSP, 0));", "control::pop(out, R11);",
                    f"words::mov(out, 8, RDI, direct({ {'old': 'RAX', 'cell': 'RDX', 'flag': 'R8'}[what] }));", "control::ret(out);"]
            vectors = []
            for a, b in pairs64(60):
                c = rng.getrandbits(64)
                for expected in (b, a):
                    old = a & mask
                    equal = old == (expected & mask)
                    new_cell = cell(a, c) if equal else a
                    vectors.append(((a, expected, c), old if what == "old" else new_cell if what == "cell" else int(equal)))
            case(f"sem_sync_cas{width}_{what}", rust, vectors, what == "flag")
    for width in (8, 4, 2, 1):
        mask = (1 << (8 * width)) - 1
        rust = ["control::push(out, RDI);", f"words::sync(out, 0, {width}, memory(RSP, 0), RAX);", "control::pop(out, RDX);",
                "words::mov(out, 8, RDI, direct(RAX));", "control::ret(out);"]
        case(f"sem_sync_load{width}", rust, [((a, 0), a & mask) for a, _ in pairs64(40)])
        rust = ["control::push(out, RDI);", "words::mov(out, 8, RAX, direct(RSI));", f"words::store_release(out, {width}, memory(RSP, 0), RAX);",
                "words::mov(out, 8, RAX, memory(RSP, 0));", "control::pop(out, RDX);", "words::mov(out, 8, RDI, direct(RAX));",
                "control::ret(out);"]
        case(f"sem_store_release{width}", rust, [((a, b), (a & ~mask & M64) | (b & mask)) for a, b in pairs64(40)])


# ---------------------------------------------------------------------------- floats

def bits_of(value, width):
    return float_bits(value, width)


def same_float(got, want, width):
    """Whether the bits are the same, or both are a NaN: the bits of a NaN are the machine's."""
    bits = 8 * width
    exponent = ((1 << (11 if width == 8 else 8)) - 1) << (52 if width == 8 else 23)
    mantissa = (1 << (52 if width == 8 else 23)) - 1
    def is_nan(x):
        return (x & exponent) == exponent and (x & mantissa) != 0
    return got == want or (is_nan(got) and is_nan(want))


def float_cases():
    ops = {"add": (0x58, lambda a, b: a + b), "sub": (0x5C, lambda a, b: a - b), "mul": (0x59, lambda a, b: a * b),
           "div": (0x5E, None)}

    def divide(a, b):
        if b == 0:
            if math.isnan(a) or a == 0:
                return math.nan
            sign = math.copysign(1, a) * math.copysign(1, b)
            return math.copysign(math.inf, sign)
        return a / b

    for name, (opcode, f) in ops.items():
        f = f or divide
        for width, where in itertools.product((8, 4), ("reg", "mem")):
            rust = [f"floats::to_xmm(out, {width}, 16, RDI);", f"floats::to_xmm(out, {width}, 17, RSI);"]
            if where == "reg":
                rust += [f"floats::on_floats(out, {opcode:#x}, {width}, 16, direct(1));"]
            else:
                rust += ["control::push(out, RSI);", f"floats::on_floats(out, {opcode:#x}, {width}, 16, memory(RSP, 0));",
                         "control::pop(out, RDX);"]
            rust += [f"floats::from_xmm(out, {width}, RAX, 16);", "words::mov(out, 8, RDI, direct(RAX));", "control::ret(out);"]
            vectors = []
            for a, b in float_pairs(width):
                value = to_width(f(a, b), width)
                vectors.append(((bits_of(a, width), bits_of(b, width)), ("float", bits_of(value, width), width)))
            case(f"sem_float_{name}{width}_{where}", rust, vectors)
        # Three operands, which leave both.
        for width in (8, 4):
            rust = [f"floats::to_xmm(out, {width}, 16, RDI);", f"floats::to_xmm(out, {width}, 17, RSI);",
                    f"floats::of_floats(out, {opcode:#x}, {width}, 18, 16, direct(1));", f"floats::from_xmm(out, {width}, RAX, 18);",
                    "words::mov(out, 8, RDI, direct(RAX));", "control::ret(out);"]
            vectors = []
            for a, b in float_pairs(width):
                value = to_width(f(a, b), width)
                vectors.append(((bits_of(a, width), bits_of(b, width)), ("float", bits_of(value, width), width)))
            case(f"sem_float3_{name}{width}", rust, vectors)
    for width in (8, 4):
        rust = [f"floats::to_xmm(out, {width}, 17, RDI);", f"floats::on_floats(out, 0x51, {width}, 16, direct(1));",
                f"floats::from_xmm(out, {width}, RAX, 16);", "words::mov(out, 8, RDI, direct(RAX));", "control::ret(out);"]
        vectors = []
        for a, _ in float_pairs(width):
            if math.isnan(a) or a < 0:
                value = math.nan
            elif math.isinf(a):
                value = a
            else:
                value = math.sqrt(a)
            vectors.append(((bits_of(a, width), 0), ("float", bits_of(to_width(value, width), width), width)))
        case(f"sem_float_sqrt{width}", rust, vectors)
    for width in (8, 4):
        other = 4 if width == 8 else 8
        rust = [f"floats::to_xmm(out, {width}, 17, RDI);", f"floats::on_floats(out, 0x5A, {width}, 16, direct(1));",
                f"floats::from_xmm(out, {other}, RAX, 16);", "words::mov(out, 8, RDI, direct(RAX));", "control::ret(out);"]
        vectors = []
        for a, _ in float_pairs(width):
            vectors.append(((bits_of(a, width), 0), ("float", bits_of(to_width(a, other), other), other)))
        case(f"sem_float_convert{width}", rust, vectors)
    for way, name in ((8, "even"), (9, "down"), (10, "up"), (11, "zero")):
        for width in (8, 4):
            rust = [f"floats::to_xmm(out, {width}, 16, RDI);", f"floats::round(out, {way}, {width}, 16);",
                    f"floats::from_xmm(out, {width}, RAX, 16);", "words::mov(out, 8, RDI, direct(RAX));", "control::ret(out);"]
            vectors = []
            for a, _ in float_pairs(width):
                if math.isnan(a) or math.isinf(a):
                    value = a
                else:
                    value = {"even": lambda x: float(round(x)), "down": lambda x: float(math.floor(x)),
                             "up": lambda x: float(math.ceil(x)), "zero": lambda x: float(math.trunc(x))}[name](a)
                    if value == 0:
                        value = math.copysign(0.0, a)
                vectors.append(((bits_of(a, width), 0), ("float", bits_of(to_width(value, width), width), width)))
            case(f"sem_float_round_{name}{width}", rust, vectors)
    for width in (8, 4):
        rust = [f"floats::to_xmm(out, {width}, 16, RDX);", f"floats::to_xmm(out, {width}, 17, RDI);",
                f"floats::to_xmm(out, {width}, 18, RSI);", f"floats::add_product(out, {width}, 16, 17, direct(2));",
                f"floats::from_xmm(out, {width}, RAX, 16);", "words::mov(out, 8, RDI, direct(RAX));", "control::ret(out);"]
        vectors = []
        if width == 8:
            triples = [(a, b, c) for a in (1.5, 3.0000000000000004, -2.0, 0.1, 1e308) for b in (2.0, 3.0, 0.1, 1e-308, -1.0)
                       for c in (0.0, -1.0, 1e-300, 0.30000000000000004, 1e308)]
        else:
            triples = [(a, b, c) for a in (1.5, -2.0, 3.0, 0.75) for b in (2.0, 0.5, -1.0, 4.0) for c in (0.0, -1.0, 0.25, 8.0)]
        for a, b, c in triples:
            a, b, c = to_width(a, width), to_width(b, width), to_width(c, width)
            if any(math.isinf(v) for v in (a, b, c)):
                continue
            exact = Fraction(a) * Fraction(b) + Fraction(c)
            try:
                value = float(exact) if width == 8 else struct.unpack("<f", struct.pack("<f", float(exact)))[0]
            except OverflowError:
                value = math.inf if exact > 0 else -math.inf
            if exact == 0 and not (a == 0 or b == 0):
                value = 0.0
            if value == 0:
                continue
            vectors.append(((bits_of(a, width), bits_of(b, width), bits_of(c, width)), ("float", bits_of(value, width), width)))
        case(f"sem_float_fma{width}", rust, vectors)
    for width in (8, 4):
        for where in ("reg", "mem"):
            rust = [f"floats::to_xmm(out, {width}, 17, RDI);"]
            if where == "reg":
                rust += [f"floats::to_integer(out, {width}, RAX, direct(1));"]
            else:
                rust += ["control::push(out, RDI);", f"floats::to_integer(out, {width}, RAX, memory(RSP, 0));", "control::pop(out, RDX);"]
            rust += ["words::mov(out, 8, RDI, direct(RAX));", "control::ret(out);"]
            vectors = []
            for a, _ in float_pairs(width):
                if math.isnan(a) or math.isinf(a) or abs(a) >= 2.0 ** 63:
                    v = 1 << 63
                else:
                    v = int(a) & M64
                vectors.append(((bits_of(a, width), 0), v))
            case(f"sem_float_to_integer{width}_{where}", rust, vectors)
        for where in ("reg", "mem"):
            rust = []
            if where == "reg":
                rust += [f"floats::to_float(out, {width}, 16, direct(RDI));"]
            else:
                rust += ["control::push(out, RDI);", f"floats::to_float(out, {width}, 16, memory(RSP, 0));", "control::pop(out, RDX);"]
            rust += [f"floats::from_xmm(out, {width}, RAX, 16);", "words::mov(out, 8, RDI, direct(RAX));", "control::ret(out);"]
            vectors = []
            for a, _ in pairs64(30):
                a = signed(a, 64)
                if width == 4:
                    a = signed(a, 40)
                vectors.append(((a & M64, 0), ("float", bits_of(to_width(float(a), width), width), width)))
            case(f"sem_float_from_integer{width}_{where}", rust, vectors)
    for width in (8, 4):
        rust = [f"floats::to_xmm(out, {width}, 16, RDI);", "floats::move_float(out, 17, 16);", "floats::clear_float(out, 16);",
                f"floats::from_xmm(out, {width}, RAX, 17);", f"floats::from_xmm(out, {width}, RDX, 16);",
                "words::alu(out, OR, 8, RAX, direct(RDX));", "words::mov(out, 8, RDI, direct(RAX));", "control::ret(out);"]
        case(f"sem_float_move{width}", rust, [((a & ((1 << (8 * width)) - 1), 0), a & ((1 << (8 * width)) - 1))
                                              for a, _ in pairs64(30)])


def build():
    flag_cases()
    carry_cases()
    divide_cases()
    long_cases()
    wide_cases()
    shift_cases()
    count_cases()
    narrow_cases()
    memory_cases()
    atomic_cases()
    float_cases()


# ---------------------------------------------------------------------------- Rust

def write_rust():
    lines = ["// Copyright 2026 Anthropic PBC", "// SPDX-License-Identifier: Apache-2.0", "",
             "//! The cases that `semantics.py` runs. Written by `semantics.py rust`: change that.", "",
             "use crate::show;", "use a64_encode::*;", ""]
    size = 60
    chunks = [cases[i:i + size] for i in range(0, len(cases), size)]
    lines.append("pub fn all(out: &mut Encoder) {")
    for n in range(len(chunks)):
        lines.append(f"    chunk_{n}(out);")
    lines.append("}")
    for n, chunk in enumerate(chunks):
        lines += ["", f"fn chunk_{n}(out: &mut Encoder) {{"]
        for c in chunk:
            lines.append(f"    // {c.name}")
            for statement in c.rust:
                for line in statement.split("\n"):
                    lines.append("    " + line)
            lines.append(f'    show("{c.name}", out);')
        lines.append("}")
    with open(os.path.join(HERE, "src", "semantics.rt"), "w") as f:
        f.write("\n".join(lines) + "\n")
    print(len(cases), "cases,", sum(len(c.vectors) for c in cases), "vectors")


# ---------------------------------------------------------------------------- running

C = r"""
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>

typedef uint64_t (*code_t)(uint64_t, uint64_t, uint64_t, uint64_t);

/* usage: vexec CODE VECTORS. A vector is `a b c d expected` or `a b c d trap`; FLOAT W also needs the
   same bits, or both NaN. Prints the first failures, and `ok N`. */
static int is_nan(uint64_t x, int width) {
  if (width == 8) return ((x >> 52) & 0x7FF) == 0x7FF && (x & ((1ULL << 52) - 1)) != 0;
  return ((x >> 23) & 0xFF) == 0xFF && (x & ((1ULL << 23) - 1)) != 0;
}

int main(int argc, char **argv) {
  FILE *f = fopen(argv[1], "rb");
  if (!f) return 3;
  fseek(f, 0, SEEK_END);
  long size = ftell(f);
  fseek(f, 0, SEEK_SET);
  void *m = mmap(0, size + 4096, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
  if (m == MAP_FAILED || fread(m, 1, size, f) != (size_t)size) return 4;
  __builtin___clear_cache((char *)m, (char *)m + size);
  FILE *v = fopen(argv[2], "r");
  if (!v) return 5;
  char kind[16];
  unsigned long long a, b, c, d, want;
  int width, shown = 0, count = 0, bad = 0;
  while (fscanf(v, "%15s", kind) == 1) {
    width = 0;
    if (!strcmp(kind, "float")) {
      if (fscanf(v, "%d", &width) != 1) return 6;
    }
    if (fscanf(v, "%llu %llu %llu %llu", &a, &b, &c, &d) != 4) return 6;
    int trap = 0;
    char word[32];
    if (fscanf(v, "%31s", word) != 1) return 6;
    if (!strcmp(word, "trap")) trap = 1; else want = strtoull(word, 0, 10);
    count++;
    if (trap) {
      pid_t pid = fork();
      if (pid == 0) {
        ((code_t)m)(a, b, c, d);
        _exit(0);
      }
      int status = 0;
      waitpid(pid, &status, 0);
      if (!(WIFSIGNALED(status) && WTERMSIG(status) == SIGTRAP)) {
        bad++;
        if (shown++ < 4) printf("  %llu %llu: expected a trap, status %d\n", a, b, status);
      }
      continue;
    }
    uint64_t got = ((code_t)m)(a, b, c, d);
    int same = got == want || (width && is_nan(got, width) && is_nan(want, width));
    if (!same) {
      bad++;
      if (shown++ < 4) printf("  args %llu %llu %llu %llu: got %llu (%llx), expected %llu (%llx)\n", a, b, c, d, (unsigned long long)got,
                              (unsigned long long)got, want, want);
    }
  }
  printf("%s %d of %d\n", bad ? "bad" : "ok", bad ? bad : count, count);
  return bad ? 1 : 0;
}
"""


def read_output(path):
    got = {}
    name = None
    for line in open(path):
        line = line.rstrip("\n")
        if line.startswith("case "):
            name = line[5:]
            got[name] = {"words": None, "declined": False}
        elif line in ("declined", "refused"):
            got[name]["declined"] = True
            got[name]["refused"] = line == "refused"
        elif line.startswith("reloc "):
            pass
        elif name is not None and got[name]["words"] is None:
            words = []
            for item in line.split():
                if "*" in item:
                    word, count = item.split("*")
                    words += [int(word, 16)] * int(count)
                else:
                    words.append(int(item, 16))
            got[name]["words"] = words
    return got


def number(x):
    return x & M64 if isinstance(x, int) else x


def run(path):
    got = read_output(path)
    failures = 0
    ran = 0
    vectors_run = 0
    with tempfile.TemporaryDirectory() as work:
        source, program = os.path.join(work, "vexec.c"), os.path.join(work, "vexec")
        open(source, "w").write(C)
        subprocess.run(["gcc", "-O1", "-o", program, source], check=True)
        for c in cases:
            have = got.get(c.name)
            if have is None:
                print(f"{c.name}: the program wrote no such case")
                failures += 1
                continue
            if have["declined"] != c.declined:
                how = "refused by virtual" if have.get("refused") else "declined"
                print(f"{c.name}: {how if have['declined'] else 'not declined'}, expected the opposite")
                failures += 1
                continue
            if c.declined:
                continue
            code = os.path.join(work, "code.bin")
            with open(code, "wb") as f:
                for word in have["words"]:
                    f.write(word.to_bytes(4, "little"))
            vectors = os.path.join(work, "vectors")
            with open(vectors, "w") as f:
                for args, expected in c.vectors:
                    padded = [number(x) for x in tuple(args) + (0, 0, 0, 0)][:4]
                    if isinstance(expected, tuple):
                        _, bits, width = expected
                        f.write("float %d %d %d %d %d %d\n" % (width, *padded, bits))
                    elif expected == "trap":
                        f.write("word %d %d %d %d trap\n" % tuple(padded))
                    else:
                        f.write("word %d %d %d %d %d\n" % (*padded, number(int(expected))))
            try:
                done = subprocess.run([program, code, vectors], capture_output=True, text=True, timeout=60)
            except subprocess.TimeoutExpired:
                print(f"{c.name}: it did not return")
                failures += 1
                continue
            ran += 1
            vectors_run += len(c.vectors)
            if done.returncode != 0:
                print(f"{c.name}: {done.stdout.strip()}{done.stderr.strip()} (status {done.returncode})")
                failures += 1
    extra = [name for name in got if name.startswith("sem_") and name not in {c.name for c in cases}]
    for name in extra:
        print(f"{name}: no reference in semantics.py")
        failures += 1
    if failures:
        print(f"error: {failures} of {len(cases)} cases went wrong")
        sys.exit(1)
    declined = sum(1 for c in cases if c.declined)
    print(f"{ran} cases ran on {vectors_run} vectors and {declined} are declined, as they should be")


if __name__ == "__main__":
    build()
    if sys.argv[1] == "rust":
        write_rust()
    else:
        run(sys.argv[2])
