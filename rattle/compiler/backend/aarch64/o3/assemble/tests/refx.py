# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""The x86-64 reference of `reference.py` (in `lower/tests`), with floats, vectors, the shared words of `Inst::Sync`
and jumps. An item is a tuple, and `run_items` interprets a list of them, with the labels that `here` names.

A float register is `('v', n)`. Its value is 128 bits. What a case compares of it is `fmt`: the low 32 bits
of a `f32`, the low 64 of a `f64`, and all of a `v`, since a scalar step of AArch64's clears the bits above the float,
where x86-64's three-operand forms keep the first operand's. A NaN that an operation makes has other bits on
AArch64, so two NaNs are the same."""
import math
import os
import struct
import sys
from fractions import Fraction

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'lower', 'tests'))
from reference import *  # noqa: E402,F401,F403

M128 = (1 << 128) - 1


def f64(bits):
    return struct.unpack('<d', struct.pack('<Q', bits & M64))[0]


def bits64(x):
    return struct.unpack('<Q', struct.pack('<d', x))[0]


def f32(bits):
    return struct.unpack('<f', struct.pack('<I', bits & M32))[0]


def bits32(x):
    """The single that is nearest to the double, ties to even."""
    try:
        return struct.unpack('<I', struct.pack('<f', x))[0]
    except OverflowError:
        return 0xFF800000 if x < 0 else 0x7F800000


def is_nan(bits, kind):
    if kind == 'f32':
        return (bits & 0x7F800000) == 0x7F800000 and (bits & 0x7FFFFF) != 0
    return (bits & 0x7FF0000000000000) == 0x7FF0000000000000 and (bits & 0xFFFFFFFFFFFFF) != 0


def same_float(a, b, kind):
    m = M32 if kind == 'f32' else M64
    a, b = a & m, b & m
    return a == b or (is_nan(a, kind) and is_nan(b, kind))


def to_float(bits, kind):
    return f32(bits) if kind == 'f32' else f64(bits)


def from_float(x, kind):
    return bits32(x) if kind == 'f32' else bits64(x)


def frac_to_bits(fr, kind):
    """The nearest float to the number, ties to even, as bits."""
    if kind == 'f64':
        try:
            return bits64(float(fr))
        except OverflowError:
            sign = 1.0 if fr > 0 else -1.0
            # Up to half a unit past the largest number rounds to it.
            if abs(fr) < 2 ** 1024 - 2 ** 970:
                return bits64(sign * sys.float_info.max)
            return bits64(sign * math.inf)
    sign = 1 if fr < 0 else 0
    fr = abs(fr)
    if fr == 0:
        return sign << 31
    e = fr.numerator.bit_length() - fr.denominator.bit_length()
    while Fraction(2) ** e > fr:
        e -= 1
    while Fraction(2) ** (e + 1) <= fr:
        e += 1
    if e < -126:
        e = -126
    scaled = fr / Fraction(2) ** (e - 23)
    q = round(scaled)
    if q >= 1 << 24:
        q >>= 1
        e += 1
    if e > 127:
        return (sign << 31) | 0x7F800000
    if q < 1 << 23:
        return (sign << 31) | q
    return (sign << 31) | ((e + 127) << 23) | (q & 0x7FFFFF)


def int_to_bits(v, kind):
    return frac_to_bits(Fraction(v), kind)


def round_to_int(x, mode):
    """A whole number from a finite float, as a float, with the sign that x86-64's `round` keeps."""
    fr = Fraction(x)
    if mode == 'trunc':
        n = math.trunc(fr)
    elif mode == 'floor':
        n = math.floor(fr)
    elif mode == 'ceil':
        n = math.ceil(fr)
    elif mode == 'even':
        n = round(fr)
    else:
        n = math.floor(abs(fr) + Fraction(1, 2))
        n = n if fr >= 0 else -n
    return math.copysign(float(n), x)


def fused_lane(kind, addend, n, m):
    """What `fmadd` gives for `n * m + addend`, bit by bit: the lane of a vector multiply-add."""
    w, exp = (32, 8) if kind == 'f32' else (64, 11)
    frac = w - 1 - exp
    top = ((1 << exp) - 1) << frac
    quiet = 1 << (frac - 1)
    default = top | quiet

    def nan(v):
        return v & top == top and v & ((1 << frac) - 1) != 0

    a, b, c = (to_float(v, kind) for v in (n, m, addend))
    invalid = (math.isinf(a) and b == 0) or (a == 0 and math.isinf(b))
    for signalling in (True, False):
        for v in (addend, n, m):
            if nan(v) and bool(v & quiet) != signalling:
                if not signalling and v == addend and nan(addend) and invalid:
                    return default
                return v | quiet
    if invalid:
        return default
    if all(math.isfinite(v) for v in (a, b, c)):
        exact = Fraction(a) * Fraction(b) + Fraction(c)
        if exact == 0:
            # A sum that cancels is +0, but where the product and the addend are both zero.
            negative = math.copysign(1.0, a) * math.copysign(1.0, b) < 0 and math.copysign(1.0, c) < 0
            return 1 << (w - 1) if negative and (a == 0 or b == 0) and c == 0 else 0
        return frac_to_bits(exact, kind)
    r = a * b + c
    return from_float(r, kind) if r == r else default


class X86F(X86):
    def __init__(self, regs, xmm):
        super().__init__(regs)
        self.x = list(xmm)
        self.fmt = {}
        self.rfmt = {}
        self.pf = None

    # ---- flags
    def cond(self, c):
        if c in ('p', 'np'):
            if self.pf is None:
                raise Undefined(c)
            return self.pf if c == 'p' else 1 - self.pf
        return super().cond(c)

    # ---- operands
    def xval(self, o, kind):
        """The bits of a float operand: a register, or memory."""
        m = M32 if kind == 'f32' else M64
        if o[0] == 'v':
            return self.x[o[1]] & m
        return self.rd(self.ea(o), 4 if kind == 'f32' else 8)

    def setx(self, n, bits, kind):
        self.x[n] = bits
        self.fmt[n] = kind

    # ---- one item
    def run(self, ins):
        k = ins[0]
        if k == 'fload':
            _, f, d, m = ins
            self.setx(d, self.rd(self.ea(m), 4 if f == 'f32' else 8), f)
        elif k == 'fstore':
            _, f, m, s = ins
            self.wr(self.ea(m), 4 if f == 'f32' else 8, self.x[s] & (M32 if f == 'f32' else M64))
        elif k == 'movaps':
            self.setx(ins[1], self.x[ins[2]], 'v')
        elif k == 'vload':
            self.setx(ins[1], self.rd(self.ea(ins[2]), 16), 'v')
        elif k == 'vstore':
            self.wr(self.ea(ins[1]), 16, self.x[ins[2]])
        elif k == 'toxmm':
            _, s, d, r = ins
            self.setx(d, self.r[r] & (M32 if s == 's32' else M64), 'v')
        elif k == 'fromxmm':
            _, s, r, x = ins
            m = M32 if s == 's32' else M64
            self.r[r] = self.x[x] & m
            self.rfmt[r] = 'f32' if s == 's32' else 'f64'
        elif k == 'farith':
            self.farith(ins)
        elif k == 'fma':
            self.fma(ins)
        elif k == 'vfma':
            _, f, d, first, src = ins
            w = 32 if f == 'f32' else 64
            out = 0
            for at in range(0, 128, w):
                a, b, c = (self.x[r] >> at & ((1 << w) - 1) for r in (first, src, d))
                out |= fused_lane(f, c, a, b) << at
            self.setx(d, out, 'v')
        elif k == 'ucomis':
            self.ucomis(ins)
        elif k == 'i2f':
            _, f, s, d, o = ins
            bits = 32 if s == 's32' else 64
            v = sext(self.get(o, bits), bits)
            self.setx(d, int_to_bits(v, f), f)
        elif k == 'f2i':
            self.f2i(ins)
        elif k == 'f2f':
            _, to, d, s = ins
            frm = 'f32' if to == 'f64' else 'f64'
            b = self.xval(s, frm)
            x = to_float(b, frm)
            self.setx(d, from_float(x, to) if x == x else (0x7FC00000 if to == 'f32' else 0x7FF8000000000000), to)
        elif k == 'vbits':
            _, name, d, f, s = ins
            a = self.x[f]
            b = self.x[s[1]] if s[0] == 'v' else self.rd(self.ea(s), 16)
            res = {'xorps': a ^ b, 'andps': a & b, 'orps': a | b, 'andnps': (~a & M128) & b}[name]
            self.setx(d, res, 'v')
        elif k == 'pause':
            pass
        elif k == 'enter':
            self.r[RSP] = (self.r[RSP] - ins[1]) & M64
        elif k == 'leave':
            self.r[RSP] = (self.r[RSP] + ins[1]) & M64
        elif k == 'movsxd' and ins[2][0] == 'x' and (self.r[ins[2][1]] & M64) in self.tables:
            # A table's entry: the distance from the table to the label.
            t, ls = self.tables[self.r[ins[2][1]] & M64]
            idx = self.r[ins[2][2]] & M64
            self.r[ins[1]] = (label_address(ls[idx]) - label_address(t)) & M64
        elif k == 'sync':
            self.sync(ins)
        elif k == 'set':
            # `set` writes a byte, and `cond` raises on a flag that nothing set.
            super().run(ins)
        else:
            super().run(ins)

    def ucomis(self, ins):
        _, f, a, b = ins
        x, y = to_float(self.x[a] & (M32 if f == 'f32' else M64), f), to_float(self.xval(b, f), f)
        self.of = self.sf = 0
        if x != x or y != y:
            self.zf = self.pf = self.cf = 1
        elif x > y:
            self.zf = self.pf = self.cf = 0
        elif x < y:
            self.zf = self.pf = 0
            self.cf = 1
        else:
            self.pf = self.cf = 0
            self.zf = 1

    def farith(self, ins):
        _, op, f, d, first, src = ins
        b = to_float(self.xval(src, f), f)
        a = to_float(self.x[first] & (M32 if f == 'f32' else M64), f)
        if op in ('add', 'sub', 'mul', 'div'):
            if op == 'add':
                r = a + b
            elif op == 'sub':
                r = a - b
            elif op == 'mul':
                r = a * b
            else:
                if b == 0:
                    if a == 0 or a != a:
                        r = math.nan
                    else:
                        r = math.copysign(math.inf, a) * math.copysign(1.0, b)
                else:
                    r = a / b
        elif op == 'sqrt':
            if b != b or b < 0:
                r = math.nan if (b != b or b < 0) else 0.0
            else:
                r = math.sqrt(b)
        else:
            r = b if (b != b or math.isinf(b)) else round_to_int(b, op)
        self.setx(d, from_float(r, f) if r == r else (0x7FC00000 if f == 'f32' else 0x7FF8000000000000), f)

    def fma(self, ins):
        _, f, d, first, src = ins
        m = M32 if f == 'f32' else M64
        a, b, c = to_float(self.x[first] & m, f), to_float(self.xval(src, f), f), to_float(self.x[d] & m, f)
        if all(math.isfinite(v) for v in (a, b, c)):
            fr = Fraction(a) * Fraction(b) + Fraction(c)
            if fr == 0:
                # A sum that cancels is +0, but where the product and the addend are both zero.
                negative = (math.copysign(1.0, a) * math.copysign(1.0, b) < 0) and math.copysign(1.0, c) < 0
                zero = -0.0 if negative and (a == 0 or b == 0) and c == 0 else 0.0
                self.setx(d, from_float(zero, f), f)
            else:
                self.setx(d, frac_to_bits(fr, f), f)
        else:
            r = a * b + c
            self.setx(d, from_float(r, f) if r == r else (0x7FC00000 if f == 'f32' else 0x7FF8000000000000), f)

    def f2i(self, ins):
        _, f, s, r, src = ins
        x = to_float(self.xval(src, f), f)
        bits = 32 if s == 's32' else 64
        lim = 1 << (bits - 1)
        if x != x or math.isinf(x):
            v = -lim
        else:
            n = math.trunc(Fraction(x))
            v = n if -lim <= n < lim else -lim
        self.r[r] = v & mask(bits)

    def sync(self, ins):
        _, op, w, m, r = ins
        n = int(w[1:]) // 8
        addr = self.ea(m)
        old = self.rd(addr, n)
        mk = mask(8 * n)
        if op == 'load':
            self.r[r] = old
        elif op == 'swap':
            self.wr(addr, n, self.r[r] & mk)
            self.r[r] = old
        elif op == 'add':
            self.wr(addr, n, (old + self.r[r]) & mk)
            self.r[r] = old
        else:
            if old == self.r[RAX] & mk:
                self.wr(addr, n, self.r[r] & mk)
            self.r[RAX] = old
        # Flags, undefined here.
        self.cf = self.zf = self.sf = self.of = None
        self.pf = None


def label_address(n):
    return 0x7000 + 0x100 * n


def run_items(items, regs, xmm):
    """The reference after the items, which end at `ret`. The address of a label is made up, and a table's
    entry is the distance of its target from it."""
    x = X86F(regs, xmm)
    labels = {}
    tables = {}
    for k, it in enumerate(items):
        if it[0] == 'here':
            labels[it[1]] = k
        elif it[0] == 'entry':
            tables.setdefault(it[1], []).append(it[2])
    x.tables = {label_address(t): (t, ls) for t, ls in tables.items()}
    pc = 0
    steps = 0
    while pc < len(items):
        steps += 1
        if steps > 3000000:
            raise RuntimeError('loop')
        it = items[pc]
        k = it[0]
        if k == 'here' or k == 'entry':
            pass
        elif k == 'enter':
            x.r[RSP] = (x.r[RSP] - it[1]) & M64
        elif k == 'leave':
            x.r[RSP] = (x.r[RSP] + it[1]) & M64
        elif k == 'jmp':
            pc = labels[it[1]]
            continue
        elif k == 'jcc':
            if x.cond(it[1]):
                pc = labels[it[2]]
                continue
        elif k == 'ret':
            break
        elif k == 'addrof':
            x.r[it[1]] = label_address(it[2])
        elif k == 'jmpto':
            target = x.r[it[1]]
            pc = labels[(target - 0x7000) // 0x100]
            continue
        else:
            x.run(it)
        pc += 1
    return x
