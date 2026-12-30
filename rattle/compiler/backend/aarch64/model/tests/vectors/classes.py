# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""classes.py: makes the cases that `record.c` runs on the processor, one file for each class of instructions.

    classes.py OUTDIR [--count N] [--seed S] [--only CLASS,...]

writes OUTDIR/CLASS.cases, one case per line, with these fields separated by tabs:

    id  class  inst  asm  word  in  memin  expect

`inst` is the instruction as `assembler/specs/Instructions.antt` writes it (the notation of
`assembler/tests/encoding/cases.tsv`), `asm` is the same in GNU assembly, and `word` is what the GNU
assembler makes of `asm`. `in` and `memin` are what `record.c` describes. `expect` is `ok`, `fault` or
`any`, and only `verify.py` reads it: it says what the case was meant to do, so a surprise can be told
from a case that was always going to fault.

The classes are the six of README.md: integer, memory, atomic, control, float and vector. A case only
says where to start. It never says what the answer is: that is the processor's, and `record.c` writes it.

Every number is drawn from a fixed seed, so a second run writes the same cases. Each instruction form
(a mnemonic at one width, say `adds x, x, x`) gets an equal share of the class's count, and begins with
the cases that someone chose by hand (the carry out of an add, a division by -1), and goes on with edge
values, values near the edges, and random ones. The registers are picked at random too, and an operand
register is sometimes the same as another, or is register 31.
"""

import os
import struct
import subprocess
import sys
import tempfile
import zlib

M64 = (1 << 64) - 1
M32 = (1 << 32) - 1
I64_MIN = 1 << 63

# Where record.c puts things. These have to agree with its constants.
CODE_BASE = 0x200000000000
SLOT = CODE_BASE + 0x800
ARENA = 0x300000000000
WIN = ARENA + 0x1000  # the 256 bytes that the memory cases keep their accesses in
WIN_LEN = 256
DEFAULT_SP = ARENA + 0x1080
PAD_REACH = (-0x800, 0x7FC)  # the distance from SLOT of the words around it that are `brk`

COUNT = 2000
SEED = 20261221

CLASSES = ['integer', 'memory', 'atomic', 'control', 'float', 'vector']


class Rng:
    """SplitMix64: the same numbers on every machine and every Python."""

    def __init__(self, seed):
        self.s = seed & M64

    def next(self):
        self.s = (self.s + 0x9E3779B97F4A7C15) & M64
        z = self.s
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & M64
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & M64
        return z ^ (z >> 31)

    def below(self, n):
        return self.next() % n

    def chance(self, num, den):
        return self.below(den) < num

    def pick(self, seq):
        return seq[self.below(len(seq))]

    def bits128(self):
        return (self.next() << 64) | self.next()

    def data(self, n):
        out = b''
        while len(out) < n:
            out += self.next().to_bytes(8, 'little')
        return out[:n]


class Case:
    def __init__(self, inst, asm, x=None, v=None, nzcv=0, fpsr=None, sp=None, tpidr=None, mem=None,
                 expect='ok'):
        self.inst, self.asm = inst, asm
        self.x, self.v = dict(x or {}), dict(v or {})
        self.nzcv, self.fpsr, self.sp, self.tpidr = nzcv, fpsr, sp, tpidr
        self.mem = mem  # bytes, which start at WIN
        self.expect = expect
        self.word = None

    def state(self):
        parts = ['x%d=%016x' % (n, self.x[n] & M64) for n in sorted(self.x)]
        if self.sp is not None:
            parts.append('sp=%016x' % (self.sp & M64))
        parts += ['v%d=%032x' % (n, self.v[n]) for n in sorted(self.v)]
        parts.append('nzcv=%x' % self.nzcv)
        if self.fpsr is not None:
            parts.append('fpsr=%08x' % self.fpsr)
        if self.tpidr is not None:
            parts.append('tpidr=%016x' % self.tpidr)
        parts.append('pc=%016x' % SLOT)
        return ' '.join(parts)

    def memin(self):
        return '-' if self.mem is None else '%x:%s' % (WIN, self.mem.hex())


class State:
    """The registers of one case, as operands claim them. A register that two operands name has one
    value, the first one given."""

    def __init__(self, r):
        self.r, self.x, self.v = r, {}, {}

    def src(self, n, value):
        if n != 31 and n not in self.x:
            self.x[n] = value & M64

    def dst(self, n):
        if n != 31 and n not in self.x:
            self.x[n] = self.r.next()

    def vsrc(self, n, value, width):
        """The low `width` bits of the register get `value`, and the rest random bits."""
        if n not in self.v:
            high = self.r.bits128() & ~((1 << width) - 1)
            self.v[n] = high | (value & ((1 << width) - 1))

    def vdst(self, n):
        if n not in self.v:
            self.v[n] = self.r.bits128()


# ---- naming

def X(n, sp=False):  # in the notation of the spec, which has two names for register 31, as `xr` has
    return ('Sp' if sp else 'Zr') if n == 31 else 'X%d' % n


def xr(n, sp=False):
    return ('sp' if sp else 'xzr') if n == 31 else 'x%d' % n


def wr(n, sp=False):
    return ('wsp' if sp else 'wzr') if n == 31 else 'w%d' % n


def V(n):
    return 'V%d' % n


def pos(n):
    return 'pos %d' % n if n >= 0 else 'negsuc %d' % (-n - 1)


def addr_text(base, offset):
    return '(record { base = %s; offset = %s })' % (X(base, sp=True), pos(offset))


def idx_text(base, index, scaled):
    return '(record { base = %s; index = %s; scaled = %s })' % (X(base, sp=True), X(index), 'true' if scaled else 'false')


FP = list(range(0, 8)) + list(range(16, 32))

ALU_ASM = {'Add': 'add', 'AddFlags': 'adds', 'Sub': 'sub', 'SubFlags': 'subs', 'AddCarry': 'adc',
           'AddCarryFlags': 'adcs', 'SubBorrow': 'sbc', 'SubBorrowFlags': 'sbcs', 'And': 'and',
           'AndFlags': 'ands', 'Or': 'orr', 'Xor': 'eor'}
COND_ASM = {'Equal': 'eq', 'NotEqual': 'ne', 'AboveOrEqual': 'hs', 'Below': 'lo', 'Negative': 'mi',
            'NotNegative': 'pl', 'Unordered': 'vs', 'Ordered': 'vc', 'Above': 'hi', 'BelowOrEqual': 'ls',
            'GreaterOrEqual': 'ge', 'Less': 'lt', 'Greater': 'gt', 'LessOrEqual': 'le'}
CONDS = list(COND_ASM)
SHIFT_ASM = {'Left': 'lsl', 'Right': 'lsr', 'RightSigned': 'asr', 'Rotate': 'ror'}
WIDTHS = [('Bits8', 1), ('Bits16', 2), ('Bits32', 4), ('Bits64', 8)]


def pick_regs(r, n, alias=(1, 5)):
    """`n` registers from x0 to x30. Each after the first is, with the chance `alias`, one already picked."""
    out = []
    for _ in range(n):
        if out and r.chance(*alias):
            out.append(r.pick(out))
        else:
            while True:
                c = r.below(31)
                if c not in out:
                    break
            out.append(c)
    return out


def pick_distinct(r, n):
    return pick_regs(r, n, alias=(0, 1))


# ---- values

EDGE64 = [0, 1, 2, 3, 7, 8, 0xF, 0x10, 0x3F, 0x40, 0x7F, 0x80, 0xFF, 0x100, 0x7FFF, 0x8000, 0xFFFF, 0x10000,
          0x7FFFFFFF, 0x80000000, 0xFFFFFFFF, 0x100000000, 0x7FFFFFFFFFFFFFFF, 0x8000000000000000,
          0x8000000000000001, M64, M64 - 1, M64 - 2, 0xFFFFFFFF80000000, 0xFFFFFFFF00000000,
          0x00000000FFFF0000, 0x5555555555555555, 0xAAAAAAAAAAAAAAAA, 0x0123456789ABCDEF,
          0xFEDCBA9876543210, 0x00FF00FF00FF00FF]


def v64(r):
    k = r.below(20)
    if k < 9:
        return r.pick(EDGE64)
    if k < 11:
        return (r.pick(EDGE64) + r.pick([1, 2, 3, M64, M64 - 1, 16, M64 - 15])) & M64
    if k < 13:
        b = r.below(64)
        return r.pick([1 << b, (1 << b) - 1, M64 ^ (1 << b), (M64 << b) & M64])
    if k < 14:
        return r.next() & r.next() & r.next()
    if k < 15:
        return r.next() | r.next() | r.next()
    return r.next()


def w32(r):
    """A register that a 32-bit instruction reads: edge or random low half, and a high half that must not matter."""
    low = v64(r) & M32
    return ((r.next() & M32) << 32 | low) if r.chance(1, 2) else low


def pair(r, mask):
    """Two values for an add, a subtract or a compare, chosen to make carries, borrows and overflows."""
    t = r.below(12)
    a = v64(r) & mask
    if t < 5:
        return a, v64(r) & mask
    if t == 5:
        return a, (-a) & mask
    if t == 6:
        return a, a
    if t == 7:
        return a, (a + r.pick([1, 2, 0xFF, 0x100, mask, mask - 1])) & mask
    if t == 8:
        return a, mask ^ a
    if t == 9:
        return a, r.pick([0, 1, mask, (mask >> 1) + 1, mask >> 1])
    if t == 10:
        return r.pick([0, 1, mask, (mask >> 1) + 1, mask >> 1]), a
    return (mask >> 1) + 1, (mask >> 1) + 1


def finish_forms(forms, count):
    """The number of cases for each form, which share `count`; the first ones get the remainder."""
    total = sum(w for _, _, w in forms)
    quota = [count * w // total for _, _, w in forms]
    for i in range(count - sum(quota)):
        quota[i % len(quota)] += 1
    return quota


def generate(cls, forms, count, seed, fixed=0):
    """All the cases of a class: a list of (form name, case). `fixed` cases are the ones that the forms
    generate on their own, so the other forms share what is left of `count`."""
    out = []
    sharing = [f for f in forms if f[2] > 0]
    quota = finish_forms(sharing, max(count - fixed, 0))
    for i, ((name, fn, weight), q) in enumerate(zip(sharing, quota)):
        r = Rng(seed ^ (zlib.crc32(cls.encode()) << 20) ^ (i * 0x10001))
        for k in range(q):
            out.append((name, fn(r, k)))
    for j, (name, fn, weight) in enumerate([f for f in forms if f[2] == 0]):
        r = Rng(seed ^ (zlib.crc32(cls.encode()) << 20) ^ ((j + 500) * 0x10001))
        for c in fn(r, 0):
            out.append((name, c))
    return out


# ============================================================================================ integer

def alu_form(op, wide):
    mn = ALU_ASM[op]
    mask = M64 if wide else M32
    carry = op in ('AddCarry', 'AddCarryFlags', 'SubBorrow', 'SubBorrowFlags')
    # Hand-picked operands, which every form begins with: the carry and overflow of an add, the borrow of a subtract.
    anchors = [(mask, 1), (mask >> 1, 1), ((mask >> 1) + 1, (mask >> 1) + 1), (0, 0), (mask, mask), (1, mask),
               (0, 1), (5, 5), ((mask >> 1) + 1, 1), (1, (mask >> 1) + 1), (mask, 0), (0xFF, 0x100),
               ((mask >> 1) + 1, (mask >> 1) + 2), (mask, 2), (1, 1)]

    def gen(r, k):
        d, n, m = pick_regs(r, 3)
        if r.chance(1, 20):
            n = 31
        if r.chance(1, 20):
            m = 31
        if r.chance(1, 30):
            d = 31
        if k < len(anchors):
            a, b = anchors[k]
            nzcv = k % 16 if carry else r.below(16)
        else:
            a, b = pair(r, mask)
            nzcv = r.below(16)
        if not wide:
            a, b = a | (r.next() << 32 & M64 if r.chance(1, 2) else 0), b | (r.next() << 32 & M64 if r.chance(1, 2) else 0)
        s = State(r)
        s.src(n, a)
        s.src(m, b)
        s.dst(d)
        name = 'Alu' if wide else 'Alu32'
        reg = xr if wide else wr
        return Case('%s %s %s %s %s' % (name, op, X(d), X(n), X(m)),
                    '%s %s, %s, %s' % (mn, reg(d), reg(n), reg(m)), x=s.x, nzcv=nzcv)
    return gen


def alu_imm_form(op, wide):
    mn = ALU_ASM[op]
    flags = op.endswith('Flags')

    def gen(r, k):
        d, n = pick_regs(r, 2)
        if r.chance(1, 8):
            n = 31
        if r.chance(1, 8):
            d = 31
        imm = r.pick([0, 1, 2, 0xFFF, 0x800, 0x7FF, 0x100, 0x10, r.below(4096), r.below(4096)])
        shifted = r.chance(1, 4)
        a = v64(r) if not (k < 4) else [M64, M64 - 0xFFF, 0xFFF, 0][k]
        s = State(r)
        sp = None
        if n == 31:
            sp = a
        else:
            s.src(n, a)
        if d != 31:
            s.dst(d)
        dsp = d == 31 and not flags  # the destination is the stack pointer
        if dsp and sp is None:
            sp = r.next()
        name = 'AluImm' if wide else 'AluImm32'
        reg = xr if wide else wr
        text = '%s %s, %s, #%d%s' % (mn, reg(d, sp=not flags), reg(n, sp=True), imm, ', lsl #12' if shifted else '')
        return Case('%s %s %s %s %d %s' % (name, op, X(d, sp=not flags), X(n, sp=True), imm, 'true' if shifted else 'false'), text,
                    x=s.x, sp=sp, nzcv=r.below(16))
    return gen


def shift_form(op, wide):
    mn = SHIFT_ASM[op]

    def gen(r, k):
        d, n, m = pick_regs(r, 3)
        a = v64(r) if wide else w32(r)
        amount = r.pick([0, 1, 2, 31, 32, 33, 63, 64, 65, 127, 128, 0xFFFF_FFFF_FFFF_FFC0, M64, r.below(70), r.below(70), v64(r)])
        if k < 4:
            a, amount = [(0x8000000000000001, 1), (0x8000000000000001, 63), (0x8000000000000000, 64), (M64, 32)][k]
        s = State(r)
        s.src(n, a)
        s.src(m, amount)
        s.dst(d)
        reg = xr if wide else wr
        return Case('%s %s %s %s %s' % ('Shift' if wide else 'Shift32', op, X(d), X(n), X(m)),
                    '%s %s, %s, %s' % (mn, reg(d), reg(n), reg(m)), x=s.x, nzcv=r.below(16))
    return gen


def shift_imm_form(op, wide):
    mn = SHIFT_ASM[op]
    limit = 64 if wide else 32

    def gen(r, k):
        d, n = pick_regs(r, 2)
        amount = r.pick([0, 1, limit - 1, limit // 2, limit // 2 - 1, r.below(limit), r.below(limit), r.below(limit)])
        a = v64(r) if wide else w32(r)
        s = State(r)
        s.src(n, a)
        s.dst(d)
        reg = xr if wide else wr
        return Case('%s %s %s %s %d' % ('ShiftImm' if wide else 'ShiftImm32', op, X(d), X(n), amount),
                    '%s %s, %s, #%d' % (mn, reg(d), reg(n), amount), x=s.x, nzcv=r.below(16))
    return gen


MUL_ASM = {'Multiply': 'mul', 'MultiplyHigh': 'umulh', 'MultiplyHighSigned': 'smulh', 'Divide': 'udiv',
           'DivideSigned': 'sdiv'}


def mul_form(op, wide):
    mn = MUL_ASM[op]
    mask = M64 if wide else M32
    top = (mask >> 1) + 1
    div = op in ('Divide', 'DivideSigned')
    anchors = [(7, 2), (-7 & mask, 2), (7, -2 & mask), (-7 & mask, -2 & mask), (5, 0), (top, mask), (top, 1), (mask, mask),
               (0, 0), (mask, 1), (top, top), (1, top), (mask >> 1, 2), (top, 2), (123456789, 1000)] if div else \
              [(mask, mask), (top, 2), (top, top), (mask >> 1, mask >> 1), (0xFFFFFFFF, 0xFFFFFFFF), (mask, 2), (3, 5), (0, mask)]

    def gen(r, k):
        d, n, m = pick_regs(r, 3)
        if r.chance(1, 24):
            n = 31
        if r.chance(1, 24):
            m = 31
        if k < len(anchors):
            a, b = anchors[k]
        else:
            a, b = v64(r) & mask, v64(r) & mask
            if div and r.chance(1, 6):
                b = r.pick([0, 1, mask, 2, mask >> 1])
        if not wide:
            a |= (r.next() << 32 & M64) if r.chance(1, 2) else 0
            b |= (r.next() << 32 & M64) if r.chance(1, 2) else 0
        s = State(r)
        s.src(n, a)
        s.src(m, b)
        s.dst(d)
        reg = xr if wide else wr
        return Case('%s %s %s %s %s' % ('Mul' if wide else 'Mul32', op, X(d), X(n), X(m)),
                    '%s %s, %s, %s' % (mn, reg(d), reg(n), reg(m)), x=s.x, nzcv=r.below(16))
    return gen


def muladd_form(sub, wide):
    def gen(r, k):
        d, n, m, a = pick_regs(r, 4)
        vals = [v64(r), v64(r), v64(r)]
        if k < 3:
            vals = [(M64, M64, 1), (I64_MIN, 2, I64_MIN), (3, 5, M64)][k]
        s = State(r)
        s.src(n, vals[0])
        s.src(m, vals[1])
        s.src(a, vals[2])
        s.dst(d)
        reg = xr if wide else wr
        name = ('MulSub' if sub else 'MulAdd') + ('' if wide else '32')
        return Case('%s %s %s %s %s' % (name, X(d), X(n), X(m), X(a)),
                    '%s %s, %s, %s, %s' % ('msub' if sub else 'madd', reg(d), reg(n), reg(m), reg(a)), x=s.x, nzcv=r.below(16))
    return gen


def bits_form(op, wide):
    mn = {'LeadingZeros': 'clz', 'ReverseBits': 'rbit', 'ReverseBytes': 'rev'}[op]

    def gen(r, k):
        d, n = pick_regs(r, 2)
        a = [0, 1, M64, I64_MIN, 0x00FF00FF00FF00FF][k] if k < 5 else (v64(r) if wide else w32(r))
        s = State(r)
        s.src(n, a)
        s.dst(d)
        reg = xr if wide else wr
        return Case('%s %s %s %s' % ('Bits' if wide else 'BitsOn32', op, X(d), X(n)),
                    '%s %s, %s' % (mn, reg(d), reg(n)), x=s.x, nzcv=r.below(16))
    return gen


def extend_form(signed, width, size):
    def gen(r, k):
        d, n = pick_regs(r, 2)
        a = v64(r) if k > 3 else [0x80, 0x8000, 0x80000000, 0x7F][k] | (r.next() << 32 & M64)
        s = State(r)
        s.src(n, a)
        s.dst(d)
        if signed:
            asm = {1: 'sxtb x%d, w%d', 2: 'sxth x%d, w%d', 4: 'sxtw x%d, w%d', 8: 'mov x%d, x%d'}[size] % (d, n)
        else:
            asm = {1: 'uxtb w%d, w%d', 2: 'uxth w%d, w%d', 4: 'mov w%d, w%d', 8: 'mov x%d, x%d'}[size] % (d, n)
        return Case('%s %s %s %s' % ('SignExtend' if signed else 'ZeroExtend', X(d), X(n), width), asm, x=s.x,
                    nzcv=r.below(16))
    return gen


def alu_shifted_form(op):
    mn = ALU_ASM[op]

    def gen(r, k):
        d, n, m = pick_regs(r, 3)
        if r.chance(1, 20):
            n = 31
        if r.chance(1, 20):
            m = 31
        if r.chance(1, 30):
            d = 31
        amount = r.pick([0, 1, 3, 31, 32, 63, r.below(64), r.below(64)])
        a, b = pair(r, M64)
        s = State(r)
        s.src(n, a)
        s.src(m, b)
        s.dst(d)
        return Case('AluShifted %s %s %s %s %d' % (op, X(d), X(n), X(m), amount),
                    '%s %s, %s, %s, lsl #%d' % (mn, xr(d), xr(n), xr(m), amount), x=s.x, nzcv=r.below(16))
    return gen


def mov_wide_form(kind):
    mn = {'MovZero': 'movz', 'MovKeep': 'movk', 'MovNot': 'movn'}[kind]

    def gen(r, k):
        d, = pick_regs(r, 1)
        imm = r.pick([0, 1, 0xFFFF, 0x8000, 0x7FFF, r.below(65536), r.below(65536)])
        sh = r.below(4)
        s = State(r)
        s.dst(d)
        return Case('%s %s %d %d' % (kind, X(d), imm, sh),
                    '%s x%d, #%d%s' % (mn, d, imm, ', lsl #%d' % (16 * sh) if sh else ''), x=s.x, nzcv=r.below(16))
    return gen


def mov_form(r, k):
    d, n = pick_regs(r, 2)
    kind = r.below(3)  # a register to a register, to sp, or from sp
    s = State(r)
    sp = None
    if kind == 1:
        s.src(n, v64(r))
        sp = r.next()
        return Case('Mov Sp %s' % X(n), 'mov sp, x%d' % n, x=s.x, sp=sp, nzcv=r.below(16))
    if kind == 2:
        s.dst(d)
        sp = v64(r)
        return Case('Mov %s Sp' % X(d), 'mov x%d, sp' % d, x=s.x, sp=sp, nzcv=r.below(16))
    s.src(n, v64(r))
    s.dst(d)
    return Case('Mov %s %s' % (X(d), X(n)), 'mov x%d, x%d' % (d, n), x=s.x, nzcv=r.below(16))


def bfi_form(r, k):
    d, n = pick_regs(r, 2)
    width = r.pick([1, 2, 4, 8, 16, 32, 63, 64, r.below(64) + 1])
    lsb = r.pick([0, 1, 8, 32, 63, r.below(64)])
    if lsb + width > 64:
        lsb = r.below(64 - width + 1)
    if k == 0:
        width, lsb = 8, 56
    s = State(r)
    s.src(n, v64(r))
    s.dst(d)
    return Case('BitfieldInsert %s %s %d %d' % (X(d), X(n), lsb, width), 'bfi x%d, x%d, #%d, #%d' % (d, n, lsb, width),
                x=s.x, nzcv=r.below(16))


def bfx_form(signed):
    def gen(r, k):
        d, n = pick_regs(r, 2)
        width = r.pick([1, 2, 4, 8, 16, 32, 63, 64, r.below(64) + 1])
        lsb = r.pick([0, 1, 8, 32, 63, r.below(64)])
        if lsb + width > 64:
            lsb = r.below(64 - width + 1)
        s = State(r)
        s.src(n, v64(r))
        s.dst(d)
        return Case('BitfieldExtract %s %s %d %d %s' % (X(d), X(n), lsb, width, 'true' if signed else 'false'),
                    '%s x%d, x%d, #%d, #%d' % ('sbfx' if signed else 'ubfx', d, n, lsb, width), x=s.x,
                    nzcv=r.below(16))
    return gen


def read_tp(r, k):
    d, = pick_regs(r, 1)
    s = State(r)
    s.dst(d)
    return Case('ReadThreadPointer %s' % X(d), 'mrs x%d, tpidr_el0' % d, x=s.x, tpidr=v64(r), nzcv=r.below(16))


def write_tp(r, k):
    n, = pick_regs(r, 1)
    s = State(r)
    s.src(n, v64(r))
    return Case('WriteThreadPointer %s' % X(n), 'msr tpidr_el0, x%d' % n, x=s.x, tpidr=r.next(), nzcv=r.below(16))


def stack_immediate_cases(r, k):
    """Fixed cases, in shapes that compiled programs use a lot and the random ones miss: `sp` moved by a number,
    and a compare with a number shifted by 12."""
    out = []
    for op, mn in (('Add', 'add'), ('Sub', 'sub')):
        out.append(Case('AluImm %s Sp Sp 16 false' % op, '%s sp, sp, #16' % mn, sp=WIN + 0x80, nzcv=r.below(16)))
    for a in (64 << 12, (64 << 12) - 1, (64 << 12) + 1, 0, M64):
        out.append(Case('AluImm SubFlags Zr X1 64 true', 'cmp x1, #64, lsl #12', x={1: a}, nzcv=r.below(16)))
    # Register 31 as the source of an add: the address of a local.
    for n in (0, 1, 8, 16, 4095):
        out.append(Case('AluImm Add X9 Sp %d false' % n, 'add x9, sp, #%d' % n, x={9: r.next()}, sp=r.next(),
                        nzcv=r.below(16)))
    return out


def integer_forms():
    f = []
    f.append(('fixed: sp and shifted immediates', stack_immediate_cases, 0))
    for kind in ('MovZero', 'MovKeep', 'MovNot'):
        f.append((kind, mov_wide_form(kind), 1))
    f.append(('Mov', mov_form, 1))
    for wide in (True, False):
        for op in ALU_ASM:
            weight = 3 if op.endswith('Flags') or op in ('AddCarry', 'SubBorrow') else 1
            f.append(('%s %s' % ('Alu' if wide else 'Alu32', op), alu_form(op, wide), weight))
    for wide in (True, False):
        for op in ('Add', 'AddFlags', 'Sub', 'SubFlags'):
            f.append(('%s %s' % ('AluImm' if wide else 'AluImm32', op), alu_imm_form(op, wide), 2 if op.endswith('Flags') else 1))
    for wide in (True, False):
        for op in SHIFT_ASM:
            f.append(('%s %s' % ('Shift' if wide else 'Shift32', op), shift_form(op, wide), 1))
            f.append(('%s %s' % ('ShiftImm' if wide else 'ShiftImm32', op), shift_imm_form(op, wide), 1))
    for op in MUL_ASM:
        f.append(('Mul %s' % op, mul_form(op, True), 2 if 'Divide' in op else 1))
    for op in ('Multiply', 'Divide', 'DivideSigned'):
        f.append(('Mul32 %s' % op, mul_form(op, False), 2 if 'Divide' in op else 1))
    for sub in (False, True):
        for wide in (True, False):
            f.append(('%s%s' % ('MulSub' if sub else 'MulAdd', '' if wide else '32'), muladd_form(sub, wide), 1))
    for op in ('LeadingZeros', 'ReverseBits', 'ReverseBytes'):
        f.append(('Bits %s' % op, bits_form(op, True), 1))
        f.append(('BitsOn32 %s' % op, bits_form(op, False), 1))
    for (w, size) in WIDTHS:
        f.append(('ZeroExtend %s' % w, extend_form(False, w, size), 1))
        f.append(('SignExtend %s' % w, extend_form(True, w, size), 1))
    for op in ('Add', 'AddFlags', 'Sub', 'SubFlags', 'And', 'AndFlags', 'Or', 'Xor'):
        f.append(('AluShifted %s' % op, alu_shifted_form(op), 2 if op.endswith('Flags') else 1))
    f.append(('BitfieldInsert', bfi_form, 1))
    f.append(('BitfieldExtract false', bfx_form(False), 1))
    f.append(('BitfieldExtract true', bfx_form(True), 1))
    f.append(('ReadThreadPointer', read_tp, 1))
    f.append(('WriteThreadPointer', write_tp, 1))
    return f


# ============================================================================================ memory

def enc_ok(offset, size):
    scaled = offset >= 0 and offset % size == 0 and offset // size < 4096
    return scaled or -256 <= offset < 256


def is_scaled(offset, size):
    return offset >= 0 and offset % size == 0 and offset // size < 4096


def pick_offset(r, size):
    for _ in range(50):
        t = r.below(12)
        if t < 5:
            o = 0
        elif t < 8:
            o = size * r.below(16)
        elif t < 10:
            o = -r.below(129)
        elif t < 11:
            o = r.below(256)
        else:
            o = size * r.pick([255, 1024, 4095])
        if enc_ok(o, size):
            return o
    return 0


def in_window(a, size):
    return WIN <= a and a + size <= WIN + WIN_LEN


def access(r, size, unaligned=(1, 12)):
    """(base register, base value, offset, sp) for an access of `size` bytes whose address is in the window.
    The base is sp for one case in eight, and sp is then 16-aligned unless the case is meant to be unaligned."""
    o = pick_offset(r, size)
    unal = r.chance(*unaligned)
    use_sp = r.chance(1, 8)
    if use_sp:
        for _ in range(60):
            sp0 = WIN + 16 * r.below(17) + (r.below(16) if unal and r.chance(1, 2) else 0)
            if in_window(sp0 + o, size):
                return 31, sp0, o, sp0
        o = 0
        return 31, WIN + 16 * r.below(8), 0, None
    for _ in range(60):
        eff = WIN + r.below(WIN_LEN - size + 1)
        if not unal:
            eff -= (eff - WIN) % size
        if in_window(eff, size):
            break
    return None, (eff - o) & M64, o, None


def window(r):
    return r.data(WIN_LEN)


def base_reg(r, taken):
    while True:
        c = r.below(31)
        if c not in taken:
            return c


LOAD_ASM = {1: ('ldrb', 'ldurb', 'w'), 2: ('ldrh', 'ldurh', 'w'), 4: ('ldr', 'ldur', 'w'), 8: ('ldr', 'ldur', 'x')}
STORE_ASM = {1: ('strb', 'sturb', 'w'), 2: ('strh', 'sturh', 'w'), 4: ('str', 'stur', 'w'), 8: ('str', 'stur', 'x')}
LOADS_ASM = {1: ('ldrsb', 'ldursb'), 2: ('ldrsh', 'ldursh'), 4: ('ldrsw', 'ldursw'), 8: ('ldr', 'ldur')}


def fault_base(r):
    """A base for an access that cannot work, with any small offset: nothing is mapped there, or it is an
    address that no process has."""
    return r.pick([0, 8, 0x1000, ARENA - 0x1000, ARENA - 0x100000, ARENA + 0x4000, 1 << 47, M64 - 7])


def mem_case(r, size, wname, store, signed=False, fp=None):
    """A load or a store with an immediate offset. `wname` is the width in the spec's notation."""
    s = State(r)
    t_reg = r.below(31)
    fault = r.chance(1, 40)
    b, base_val, o, _ = access(r, size)
    if b is None:
        b = base_reg(r, [t_reg])
    if fault:
        base_val, o = fault_base(r), size * r.below(4)
        if b == 31:
            b = base_reg(r, [t_reg])
    use_sp = b == 31
    while t_reg == b:
        t_reg = r.below(31)
    if use_sp:
        sp_val = base_val
    else:
        s.src(b, base_val)
        sp_val = None
    unscaled = not is_scaled(o, size)
    expect = 'fault' if fault else ('any' if use_sp and sp_val % 16 else 'ok')
    base = xr(b, sp=True)
    if fp is not None:
        t = r.pick(FP)
        prefix = {'Double': 'd', 'Single': 's', 'Vector': 'q'}[fp]
        if store:
            st = State(r)
            st.vsrc(t, r.bits128() if fp == 'Vector' else r.next(), 128 if fp == 'Vector' else 64)
            v = st.v
        else:
            v = {t: r.bits128()}
        mn = ('stur' if unscaled else 'str') if store else ('ldur' if unscaled else 'ldr')
        text = '%s %s%d, [%s%s]' % (mn, prefix, t, base, ', #%d' % o if o else '')
        if fp == 'Vector':
            inst = ('StoreVector %s %s' % (addr_text(b, o), V(t))) if store else ('LoadVector %s %s' % (V(t), addr_text(b, o)))
        elif store:
            inst = 'StoreFp %s %s %s' % (fp, addr_text(b, o), V(t))
        else:
            inst = 'LoadFp %s %s %s' % (fp, V(t), addr_text(b, o))
        return Case(inst, text, x=s.x, v=v, sp=sp_val, nzcv=r.below(16), mem=window(r), expect=expect)
    if signed:
        a, ua = LOADS_ASM[size]
        mn, reg = (ua if unscaled else a), 'x'
    elif store:
        a, ua, reg = STORE_ASM[size]
        mn = ua if unscaled else a
    else:
        a, ua, reg = LOAD_ASM[size]
        mn = ua if unscaled else a
    if store:
        s.src(t_reg, v64(r))
    else:
        s.dst(t_reg)
    text = '%s %s%d, [%s%s]' % (mn, reg, t_reg, base, ', #%d' % o if o else '')
    if store:
        inst = 'Store %s %s %s' % (wname, addr_text(b, o), X(t_reg))
    elif signed:
        inst = 'LoadSigned %s %s %s' % (wname, X(t_reg), addr_text(b, o))
    else:
        inst = 'Load %s %s %s' % (wname, X(t_reg), addr_text(b, o))
    return Case(inst, text, x=s.x, sp=sp_val, nzcv=r.below(16), mem=window(r), expect=expect)


def load_store_form(store, width, size, signed=False):
    def gen(r, k):
        return mem_case(r, size, width, store, signed=signed)
    return gen


def fp_load_store_form(store, prec):
    size = {'Double': 8, 'Single': 4, 'Vector': 16}[prec]

    def gen(r, k):
        return mem_case(r, size, None, store, fp=prec)
    return gen


def indexed_form(store, width, size, fp=None):
    def gen(r, k):
        s = State(r)
        scaled = r.chance(1, 2)
        shift = {1: 0, 2: 1, 4: 2, 8: 3}[size]
        eff = WIN + r.below(WIN_LEN - size + 1)
        if r.chance(7, 8):
            eff -= (eff - WIN) % size
        idx_val = r.pick([0, 1, 2, 3, 8, M64, M64 - 7, 100, r.below(100), (1 << 40), M64 - 1000])
        step = (idx_val << shift) if scaled else idx_val
        base_val = (eff - step) & M64
        use_sp = r.chance(1, 10)
        t, i = pick_distinct(r, 2)
        b = base_reg(r, [t, i])
        sp = None
        if use_sp:
            # sp has to be 16-aligned, so go to an aligned base and use the index to reach the address.
            sp = WIN + 16 * r.below(16)
            idx_val = ((eff - sp) & M64)
            if scaled:
                # an index that, shifted, gives the distance: only if it divides
                if (eff - sp) % size == 0:
                    idx_val = ((eff - sp) // size) & M64
                else:
                    scaled = False
            b = 31
        if not use_sp:
            s.src(b, base_val)
        s.src(i, idx_val)
        mem = window(r)
        idx = idx_text(b, i, scaled)
        if fp is not None:
            tv = r.pick(FP)
            prefix = 'd' if fp == 'Double' else 's'
            if store:
                st = State(r)
                st.vsrc(tv, r.next(), 64)
                v = st.v
            else:
                v = {tv: r.bits128()}
            lsl = ', lsl #%d' % shift if scaled else ''
            text = '%s %s%d, [%s, x%d%s]' % ('str' if store else 'ldr', prefix, tv, xr(b, sp=True), i, lsl)
            inst = ('StoreFpIndexed %s %s %s' % (fp, idx, V(tv))) if store else ('LoadFpIndexed %s %s %s' % (fp, V(tv), idx))
            return Case(inst, text, x=s.x, v=v, sp=sp, nzcv=r.below(16), mem=mem)
        if store:
            s.src(t, v64(r))
        else:
            s.dst(t)
        a, ua, reg = (STORE_ASM if store else LOAD_ASM)[size]
        lsl = ', lsl #%d' % shift if scaled else ''
        text = '%s %s%d, [%s, x%d%s]' % (a, reg, t, xr(b, sp=True), i, lsl)
        inst = ('StoreIndexed %s %s %s' % (width, idx, X(t))) if store else ('LoadIndexed %s %s %s' % (width, X(t), idx))
        return Case(inst, text, x=s.x, sp=sp, nzcv=r.below(16), mem=mem)
    return gen


def pair_form(store, mode):
    def gen(r, k):
        s = State(r)
        t, t2 = pick_distinct(r, 2)
        o = r.pick([0, 8, 16, 24, 32, -8, -16, -32, -64, 56, 120, 8 * r.below(16), -8 * r.below(16)])
        if mode != 'Offset':
            o = r.pick([16, -16, 8, -8, 32, -32, 48, 8 * (r.below(8) + 1) * (1 if r.chance(1, 2) else -1)])
        if r.chance(1, 24):
            o = r.pick([504, -512, 496, -504])
        use_sp = r.chance(1, 4)
        fault = r.chance(1, 30)
        unal = r.chance(1, 10)
        mem = window(r)
        sp = None
        # The address of the pair: the base for post-indexed, the base plus the offset otherwise.
        for _ in range(100):
            if use_sp:
                base = WIN + 16 * r.below(17) + (r.below(16) if unal else 0)
            else:
                base = WIN + r.below(WIN_LEN) - (r.below(8) if not unal else 0)
                base -= (base - WIN) % (1 if unal else 8)
            eff = base if mode == 'PostIndex' else base + o
            if in_window(eff, 16):
                break
        else:
            o, base = 0, WIN + 16
        if fault:
            base = fault_base(r)
            use_sp = False
        b = 31 if use_sp else base_reg(r, [t, t2])
        if use_sp:
            sp = base
        else:
            s.src(b, base)
        if store:
            s.src(t, v64(r))
            s.src(t2, v64(r))
        else:
            s.dst(t)
            s.dst(t2)
        a = addr_text(b, o)
        reg = xr(b, sp=True)
        if mode == 'Offset':
            addr = '[%s%s]' % (reg, ', #%d' % o if o else '')
        elif mode == 'PreIndex':
            addr = '[%s, #%d]!' % (reg, o)
        else:
            addr = '[%s], #%d' % (reg, o)
        text = '%s x%d, x%d, %s' % ('stp' if store else 'ldp', t, t2, addr)
        inst = '%s %s %s %s %s' % ('StorePair' if store else 'LoadPair', mode, X(t), X(t2), a)
        expect = 'fault' if fault else 'any' if (use_sp and sp % 16) else 'ok'
        return Case(inst, text, x=s.x, sp=sp, nzcv=r.below(16), mem=mem, expect=expect)
    return gen


def acquire_form(store, width, size):
    def gen(r, k):
        s = State(r)
        # No offset: the address is the base. Aligned to the size, but now and then not.
        unal = r.chance(1, 10)
        eff = WIN + r.below(WIN_LEN - size + 1)
        if not unal:
            eff -= (eff - WIN) % size
        t = r.below(31)
        use_sp = r.chance(1, 8)
        fault = r.chance(1, 40)
        sp = None
        if fault:
            eff, use_sp = fault_base(r), False
        if use_sp:
            eff -= eff % 16 if not unal else 0
            if not in_window(eff, size):
                eff = WIN + 16
            sp = eff
            b = 31
        else:
            b = base_reg(r, [t])
            s.src(b, eff)
        if store:
            s.src(t, v64(r))
        else:
            s.dst(t)
        reg = 'x' if size == 8 else 'w'
        mn = {('ld', 1): 'ldarb', ('ld', 2): 'ldarh', ('ld', 4): 'ldar', ('ld', 8): 'ldar',
              ('st', 1): 'stlrb', ('st', 2): 'stlrh', ('st', 4): 'stlr', ('st', 8): 'stlr'}[('st' if store else 'ld', size)]
        text = '%s %s%d, [%s]' % (mn, reg, t, xr(b, sp=True))
        a = addr_text(b, 0)
        inst = ('StoreRelease %s %s %s' % (width, a, X(t))) if store else ('LoadAcquire %s %s %s' % (width, X(t), a))
        expect = 'fault' if fault else 'any' if (unal or (use_sp and sp % 16)) else 'ok'
        return Case(inst, text, x=s.x, sp=sp, nzcv=r.below(16), mem=window(r), expect=expect)
    return gen


def stack_offset_cases(r, k):
    """Fixed cases: a load and a store of 8 bytes at `sp` plus a scaled offset, from the least to the greatest
    that the instruction holds, and a store of the zero register. `sp` is 16-aligned and need not be mapped."""
    out = []
    for offset in (8, 1424, 32760):
        eff = WIN + 0x40 + offset % 16
        sp = eff - offset
        address = addr_text(31, offset)
        out.append(Case('Load Bits64 X30 %s' % address, 'ldr x30, [sp, #%d]' % offset,
                        x={30: r.next()}, sp=sp, nzcv=r.below(16), mem=window(r)))
        out.append(Case('Store Bits64 %s X30' % address, 'str x30, [sp, #%d]' % offset,
                        x={30: r.next()}, sp=sp, nzcv=r.below(16), mem=window(r)))
    out.append(Case('Store Bits64 %s Zr' % addr_text(0, 0), 'str xzr, [x0]',
                    x={0: WIN + 40}, nzcv=r.below(16), mem=window(r)))
    # The zero register stored at every width, through `sp` and through another base.
    for width, mn, reg in (('Bits8', 'strb', 'wzr'), ('Bits16', 'strh', 'wzr'), ('Bits32', 'str', 'wzr'),
                           ('Bits64', 'str', 'xzr')):
        for offset in (0, 8, 24):
            out.append(Case('Store %s %s Zr' % (width, addr_text(31, offset)),
                            '%s %s, [sp, #%d]' % (mn, reg, offset), sp=WIN + 0x40, nzcv=r.below(16), mem=window(r)))
            out.append(Case('Store %s %s Zr' % (width, addr_text(0, offset)),
                            '%s %s, [x0, #%d]' % (mn, reg, offset), x={0: WIN + 40}, nzcv=r.below(16),
                            mem=window(r)))
    return out


def prefetch_form(r, k):
    """A prefetch changes nothing and never faults, so half of them name an address that nothing has."""
    s = State(r)
    b = base_reg(r, [])
    s.src(b, fault_base(r) if r.chance(1, 2) else ARENA + 8 * r.below(64))
    o = 8 * r.below(64)
    text = 'prfm pldl1keep, [%s%s]' % (xr(b, sp=True), ', #%d' % o if o else '')
    return Case('Prefetch %s' % addr_text(b, o), text, x=s.x, nzcv=r.below(16), mem=window(r), expect='ok')


def memory_forms():
    f = []
    f.append(('fixed: scaled offsets from sp', stack_offset_cases, 0))
    for (w, size) in WIDTHS:
        f.append(('Load %s' % w, load_store_form(False, w, size), 1))
        f.append(('Store %s' % w, load_store_form(True, w, size), 1))
        f.append(('LoadSigned %s' % w, load_store_form(False, w, size, signed=True), 1))
        f.append(('LoadIndexed %s' % w, indexed_form(False, w, size), 1))
        f.append(('StoreIndexed %s' % w, indexed_form(True, w, size), 1))
        f.append(('LoadAcquire %s' % w, acquire_form(False, w, size), 1))
        f.append(('StoreRelease %s' % w, acquire_form(True, w, size), 1))
    for mode in ('Offset', 'PreIndex', 'PostIndex'):
        f.append(('LoadPair %s' % mode, pair_form(False, mode), 1))
        f.append(('StorePair %s' % mode, pair_form(True, mode), 1))
    for prec in ('Single', 'Double'):
        f.append(('LoadFp %s' % prec, fp_load_store_form(False, prec), 1))
        f.append(('StoreFp %s' % prec, fp_load_store_form(True, prec), 1))
        f.append(('LoadFpIndexed %s' % prec, indexed_form(False, None, 8 if prec == 'Double' else 4, fp=prec), 1))
        f.append(('StoreFpIndexed %s' % prec, indexed_form(True, None, 8 if prec == 'Double' else 4, fp=prec), 1))
    f.append(('LoadVector', fp_load_store_form(False, 'Vector'), 1))
    f.append(('StoreVector', fp_load_store_form(True, 'Vector'), 1))
    f.append(('Prefetch', prefetch_form, 1))
    return f


# ============================================================================================ atomic

ATOMIC_ASM = {'FetchAdd': 'ldadd', 'FetchClear': 'ldclr', 'FetchXor': 'ldeor', 'FetchSet': 'ldset',
              'Swap': 'swp', 'CompareSwap': 'cas'}


def atomic_form(op, width, size):
    mn = ATOMIC_ASM[op] + 'al' + {1: 'b', 2: 'h', 4: '', 8: ''}[size]
    reg = 'x' if size == 8 else 'w'
    mask = (1 << (8 * size)) - 1

    def gen(r, k):
        s = State(r)
        # The registers: the operand (Rs), the one that gets the old value (Rt), and the address.
        sreg, treg = pick_regs(r, 2, alias=(1, 12))
        b = base_reg(r, [sreg, treg])
        unal = r.chance(1, 10)
        eff = WIN + r.below(WIN_LEN - size + 1)
        if not unal:
            eff -= (eff - WIN) % size
        use_sp = r.chance(1, 10)
        fault = r.chance(1, 50)
        sp = None
        if fault:
            eff, use_sp = fault_base(r), False
        if use_sp:
            eff -= eff % 16 if not unal else 0
            if not in_window(eff, size):
                eff = WIN + 32
            sp = eff
            b = 31
        else:
            s.src(b, eff)
        mem = bytearray(window(r))
        old = int.from_bytes(mem[eff - WIN: eff - WIN + size], 'little') if in_window(eff, size) else 0
        sval = v64(r)
        if op == 'CompareSwap':
            t = r.below(10)
            if t < 5:
                sval = old | ((r.next() << (8 * size)) & M64 if r.chance(1, 3) else 0)  # equal, maybe above the width
            elif t < 6:
                sval = old ^ (1 << r.below(8 * size))  # differs by a bit
            elif t < 7:
                sval = (old ^ (1 << (8 * size))) & M64 if size < 8 else old ^ 1  # differs only above the width
            elif t < 8:
                sval = old + (1 << 8 * size) if size < 8 else old
            else:
                sval = v64(r)
        elif k < 4:
            sval = [1, mask, 0, mask >> 1][k] | (r.next() << (8 * size) & M64 if size < 8 and r.chance(1, 2) else 0)
        s.src(sreg, sval)
        s.src(treg, v64(r))
        mem_bytes = bytes(mem)
        text = '%s %s%d, %s%d, [%s]' % (mn, reg, sreg, reg, treg, xr(b, sp=True))
        inst = 'Atomic %s %s %s %s %s' % (op, width, X(sreg), X(treg), addr_text(b, 0))
        expect = 'fault' if fault else 'any' if (unal or (use_sp and sp % 16)) else 'ok'
        return Case(inst, text, x=s.x, sp=sp, nzcv=r.below(16), mem=mem_bytes, expect=expect)
    return gen


def plain_form(inst, asm):
    def gen(r, k):
        s = State(r)
        for n in pick_distinct(r, 3):
            s.dst(n)
        return Case(inst, asm, x=s.x, nzcv=r.below(16))
    return gen


def atomic_forms():
    f = []
    for op in ATOMIC_ASM:
        for (w, size) in WIDTHS:
            f.append(('Atomic %s %s' % (op, w), atomic_form(op, w, size), 12))
    f.append(('Barrier', plain_form('Barrier', 'dmb ish'), 1))
    f.append(('Prefetch', plain_form('Prefetch (record { base = X0; offset = pos 8 })', 'prfm pldl1keep, [x0, #8]'), 1))
    f.append(('Nop', plain_form('Nop', 'nop'), 1))
    f.append(('Pause', plain_form('Pause', 'yield'), 1))
    return f


# ============================================================================================ control

def two(u):
    return u & M32


def pad_offset(r):
    """A distance in bytes that lands on a `brk` word of the code page, and is not 0 (which loops)."""
    k = r.pick([r.below(512) + 1, -(r.below(512) + 1), 2, 3, -1, -2, 1, 4, 100, -100, 511, -512])
    return 4 * k


def set_form(r, k, state):
    d, = pick_regs(r, 1)
    s = State(r)
    s.dst(d)
    return d, s


def flags_enum(cls_name, make):
    """One case for each condition and each setting of the four flags."""
    def gen(r, k):
        out = []
        for ci, c in enumerate(CONDS):
            for nzcv in range(16):
                out.append(make(r, c, nzcv))
        return out
    return gen


def set_case(r, c, nzcv):
    d, = pick_regs(r, 1)
    s = State(r)
    s.dst(d)
    return Case('Set %s %s' % (c, X(d)), 'cset x%d, %s' % (d, COND_ASM[c]), x=s.x, nzcv=nzcv)


def select_case(r, c, nzcv):
    d, n, m = pick_regs(r, 3, alias=(1, 12))
    if r.chance(1, 20):
        n = 31
    if r.chance(1, 20):
        m = 31
    s = State(r)
    a = v64(r)
    s.src(n, a)
    s.src(m, a ^ r.pick([1, M64, r.next() | 1]))
    s.dst(d)
    return Case('Select %s %s %s %s' % (c, X(d), X(n), X(m)),
                'csel %s, %s, %s, %s' % (xr(d), xr(n), xr(m), COND_ASM[c]), x=s.x, nzcv=nzcv)


def branch_if_case(r, c, nzcv):
    off = pad_offset(r)
    return Case('Relative (BranchIf %s) %d' % (c, off & M32), 'b.%s .%s%d' % (COND_ASM[c], '+' if off > 0 else '-', abs(off)),
                nzcv=nzcv)


def bcond_ends_form(r, k):
    """A conditional branch to either end of its range: `ok` only if it is not taken."""
    c = r.pick(CONDS)
    off = r.pick([(1 << 20) - 4, -(1 << 20)])
    return Case('Relative (BranchIf %s) %d' % (c, off & M32), 'b.%s %s' % (COND_ASM[c], dist_text(off)),
                nzcv=r.below(16), expect='any')


def dist_text(d):
    s = d & M32
    return '.+%d' % s if s < (1 << 31) else '.-%d' % ((1 << 32) - s)


def branch_form(link):
    kind = 'BranchLink' if link else 'Branch'
    mn = 'bl' if link else 'b'

    def gen(r, k):
        s = State(r)
        s.dst(30)
        t = r.below(10)
        if t < 6:
            off = pad_offset(r)
            expect = 'ok'
        else:
            off = r.pick([(1 << 27) - 4, -(1 << 27), (1 << 27) - 8, -(1 << 27) + 4, 0x1000, -0x1000, 0x800, 0x7FC + 4, -0x800 - 4,
                          4096 * 4, -4096 * 4, 1 << 20, -(1 << 20), 4 * r.below(1 << 25) - (1 << 26)])
            off = off if off != 0 else 4
            expect = 'fault' if not (-0x800 <= off <= 0x7FC) else 'ok'
        return Case('Relative %s %d' % (kind, off & M32), '%s %s' % (mn, dist_text(off)), x=s.x, nzcv=r.below(16), expect=expect)
    return gen


def cbz_form(nonzero):
    kind = 'BranchIfNonzero' if nonzero else 'BranchIfZero'
    mn = 'cbnz' if nonzero else 'cbz'

    def gen(r, k):
        n, = pick_regs(r, 1)
        s = State(r)
        val = r.pick([0, 0, 1, M64, 1 << 32, 1 << 63, 0xFFFFFFFF, r.next(), 0x100, 0x80000000])
        s.src(n, val)
        if r.chance(1, 3):
            off = r.pick([(1 << 20) - 4, -(1 << 20), 0x1000, -0x1000, 0x800, -0x804, 0x7FC + 4])
            expect = 'any'
        else:
            off = pad_offset(r)
            expect = 'ok'
        return Case('Relative (%s %s) %d' % (kind, X(n), off & M32), '%s x%d, %s' % (mn, n, dist_text(off)), x=s.x,
                    nzcv=r.below(16), expect=expect)
    return gen


def adr_form(r, k):
    d, = pick_regs(r, 1)
    s = State(r)
    s.dst(d)
    off = r.pick([0, 1, 2, 3, 4, -1, -4, (1 << 20) - 1, -(1 << 20), 4096, -4096, 12345, -12345, r.below(1 << 20), -r.below(1 << 20)])
    return Case('Relative (LoadAddress %s) %d' % (X(d), off & M32), 'adr x%d, %s' % (d, dist_text(off)), x=s.x, nzcv=r.below(16))


def adrp_form(r, k):
    d, = pick_regs(r, 1)
    s = State(r)
    s.dst(d)
    pages = r.pick([0, 1, -1, 2, -2, (1 << 20) - 1, -(1 << 20), 255, 256, -256, r.below(1 << 20), -r.below(1 << 20)])
    # The instruction takes pages, and the assembler's text takes bytes, up to 4 GiB each way: more than 32
    # bits hold, so the text is not `dist_text`'s.
    off = pages * 4096
    asm = '.+%d' % off if off > 0 else '.-%d' % -off if off else '.'
    return Case('Relative (LoadPage %s) %d' % (X(d), pages & M32), 'adrp x%d, %s' % (d, asm), x=s.x, nzcv=r.below(16))


def target(r):
    """An address for a branch through a register, and what the case should do."""
    t = r.below(12)
    if t < 6:
        return SLOT + pad_offset(r), 'ok'
    if t == 6:
        return SLOT + pad_offset(r) + r.pick([1, 2, 3]), 'any'
    if t == 7:
        return r.pick([0, 4, 0x1000, 0x10000, 1 << 47]), 'fault'
    if t == 8:
        return r.pick([CODE_BASE + 0x1000, CODE_BASE - 4, SLOT + 0x800, SLOT - 0x804, CODE_BASE + 0x1000000, CODE_BASE - 0x1000000]), 'fault'
    if t == 9:
        return (1 << 48) | (SLOT + 8), 'fault'
    if t == 10:
        return (0x2A << 56) | (SLOT + 8), 'any'
    return M64 - 3, 'fault'


def indirect_form(kind, mn):
    def gen(r, k):
        n, = pick_regs(r, 1)
        s = State(r)
        tg, expect = target(r)
        s.src(n, tg)
        if kind == 'CallIndirect':
            s.dst(30)
        return Case('%s %s' % (kind, X(n)), '%s x%d' % (mn, n), x=s.x, nzcv=r.below(16), expect=expect)
    return gen


def ret_form(r, k):
    s = State(r)
    tg, expect = target(r)
    s.src(30, tg)
    return Case('Ret', 'ret', x=s.x, nzcv=r.below(16), expect=expect)


def syscall_form(r, k):
    s = State(r)
    nr = r.pick([0x7FFF, 0x1FFF, 57, 57, 0x3FF])
    s.src(8, nr)
    s.src(0, r.pick([M64, 0x7FFFFFFF, 0x80000000 | (r.next() & M32), 0xFFFFFFFF]) if nr == 57 else r.next())
    for n in range(1, 8):
        s.src(n, r.next())
    return Case('Syscall', 'svc #0', x=s.x, nzcv=r.below(16))


def named_syscall_form(r, k):
    """`svc #n` with n not 0, which the recorder does not run either. The form has no share of the class's
    count and comes last, so that the other cases and their ids do not depend on it."""
    numbers = [1, 2, 63, 64, 93, 94, 222, 0x7FF, 0x800, 0x7FFF, 0x8000, 0xFFFE, 0xFFFF]
    for i in range(16):
        n = numbers[i] if i < len(numbers) else 1 + r.below(0xFFFF)
        s = State(r)
        s.src(8, r.pick([0x7FFF, 0x1FFF, 57, 0x3FF]))
        for reg in range(0, 8):
            s.src(reg, r.next())
        yield Case('SyscallNamed %d' % n, 'svc #%d' % n, x=s.x, nzcv=r.below(16))


def undefined_form(r, k):
    s = State(r)
    for n in pick_distinct(r, 2):
        s.dst(n)
    return Case('Undefined', 'udf #0', x=s.x, nzcv=r.below(16), expect='fault')


def breakpoint_form(r, k):
    s = State(r)
    for n in pick_distinct(r, 2):
        s.dst(n)
    return Case('Breakpoint', 'brk #0', x=s.x, nzcv=r.below(16), expect='fault')


def control_forms():
    f = []
    f.append(('Set', flags_enum('Set', set_case), 0))
    f.append(('Select', flags_enum('Select', select_case), 0))
    f.append(('BranchIf', flags_enum('BranchIf', branch_if_case), 0))
    f.append(('Relative BranchIf', bcond_ends_form, 4))
    f.append(('Relative Branch', branch_form(False), 12))
    f.append(('Relative BranchLink', branch_form(True), 12))
    f.append(('Relative BranchIfZero', cbz_form(False), 8))
    f.append(('Relative BranchIfNonzero', cbz_form(True), 8))
    f.append(('Relative LoadAddress', adr_form, 8))
    f.append(('Relative LoadPage', adrp_form, 8))
    f.append(('CallIndirect', indirect_form('CallIndirect', 'blr'), 8))
    f.append(('JumpIndirect', indirect_form('JumpIndirect', 'br'), 8))
    f.append(('Ret', ret_form, 8))
    f.append(('Syscall', syscall_form, 1))
    f.append(('Undefined', undefined_form, 1))
    f.append(('Breakpoint', breakpoint_form, 1))
    f.append(('SyscallNamed', named_syscall_form, 0))
    return f


# ============================================================================================ float

def f64(x):
    return struct.unpack('<Q', struct.pack('<d', x))[0]


def f32(x):
    return struct.unpack('<I', struct.pack('<f', x))[0]


DOUBLES = [0x0, 0x8000000000000000, 0x3FF0000000000000, 0xBFF0000000000000, 0x3FE0000000000000, 0x4000000000000000,
           0x4008000000000000, 0x7FEFFFFFFFFFFFFF, 0xFFEFFFFFFFFFFFFF, 0x0010000000000000, 0x000FFFFFFFFFFFFF,
           0x0000000000000001, 0x8000000000000001, 0x7FF0000000000000, 0xFFF0000000000000, 0x7FF8000000000000,
           0x7FF0000000000001, 0xFFF8000000000000, 0x7FF8000000000123, 0x7FF4000000000000, 0x43E0000000000000,
           0xC3E0000000000000, 0x43DFFFFFFFFFFFFF, 0x43F0000000000000, 0xC3E0000000000001, 0x3FEFFFFFFFFFFFFF,
           0x3FF8000000000000, 0xBFF8000000000000, 0x4004000000000000, 0xC004000000000000, 0x3FE0000000000001,
           0xBFE0000000000000, 0x4330000000000000, 0x433FFFFFFFFFFFFF, 0xFFF0000000000001, 0x7FFFFFFFFFFFFFFF]
for _x in (2147483647.0, 2147483648.0, -2147483648.0, -2147483649.0, 4294967295.0, 4294967296.0, 0.1, 0.3,
           1e300, 1e-300, 3.141592653589793, 2.718281828459045, 1e15 + 0.5, 100.0, -100.0, 255.5, 65535.75):
    DOUBLES.append(f64(_x))

SINGLES = [0x0, 0x80000000, 0x3F800000, 0xBF800000, 0x3F000000, 0x40000000, 0x40400000, 0x7F7FFFFF, 0xFF7FFFFF,
           0x00800000, 0x007FFFFF, 0x00000001, 0x80000001, 0x7F800000, 0xFF800000, 0x7FC00000, 0x7F800001,
           0xFFC00000, 0x7FC00123, 0x7FA00000, 0x4F000000, 0xCF000000, 0x4EFFFFFF, 0x5F000000, 0xDF000000, 0x5EFFFFFF,
           0x4F800000, 0x3F7FFFFF, 0x3FC00000, 0xBFC00000, 0x40200000, 0xC0200000, 0x4B000000, 0x4AFFFFFF, 0x7FFFFFFF]
for _x in (2147483520.0, 2147483648.0, -2147483648.0, 4294967296.0, 0.1, 0.3, 1e30, 1e-30, 3.1415927, 100.0, 255.5, 65535.75):
    SINGLES.append(f32(_x))


def fvalue(r, double):
    k = r.below(10)
    pool = DOUBLES if double else SINGLES
    if k < 6:
        return r.pick(pool)
    if k < 7:
        return r.pick(pool) ^ (1 << (63 if double else 31))
    if k < 8:
        # a random number of a modest size
        if double:
            return (r.below(2) << 63) | ((1023 - 8 + r.below(24)) << 52) | (r.next() & ((1 << 52) - 1))
        return (r.below(2) << 31) | ((127 - 8 + r.below(24)) << 23) | (r.next() & ((1 << 23) - 1))
    if k < 9:
        return r.next() & (M64 if double else M32)
    return r.pick(pool) + r.pick([1, -1]) & (M64 if double else M32)


def fpsr_in(r):
    return r.pick([0, 0, 0, 0, 0, 0, 0, 0x1, 0x10, 0x80, 0x9F, 0x08000000]) if r.chance(1, 4) else 0


FOP_ASM = {'FAdd': 'fadd', 'FSub': 'fsub', 'FMul': 'fmul', 'FDiv': 'fdiv', 'FMax': 'fmax', 'FMin': 'fmin',
           'FSqrt': 'fsqrt', 'FAbs': 'fabs', 'FNegate': 'fneg', 'FRound TiesEven': 'frintn',
           'FRound TowardPositive': 'frintp', 'FRound TowardNegative': 'frintm', 'FRound TowardZero': 'frintz',
           'FRound TiesAway': 'frinta'}


# Where the roundings differ: halves and what is just under them, in both signs, the largest numbers that have halves,
# zeros, infinities, NaNs, the smallest subnormal, and the largest number.
ROUND_ANCHORS = {
    True: [f64(x) for x in (0.5, -0.5, 1.5, -1.5, 2.5, -2.5, 3.5, -3.5, 0.49999999999999994, -0.49999999999999994,
                            2251799813685248.5, -2251799813685248.5, 4503599627370496.0, 1.0000000000000002)]
          + [0x8000000000000000, 0x7FF0000000000000, 0xFFF0000000000000, 0x7FF8000000000000, 0x7FF0000000000001,
             0x0000000000000001, 0x000FFFFFFFFFFFFF, 0x7FEFFFFFFFFFFFFF],
    False: [f32(x) for x in (0.5, -0.5, 1.5, -1.5, 2.5, -2.5, 3.5, -3.5, 0.49999997, -0.49999997, 4194304.5, -4194304.5,
                             8388608.0, 1.0000001)]
           + [0x80000000, 0x7F800000, 0xFF800000, 0x7FC00000, 0x7F800001, 0x00000001, 0x007FFFFF, 0x7F7FFFFF],
}


def float_op_form(op, prec):
    double = prec == 'Double'
    p = 'd' if double else 's'
    one = op in ('FSqrt', 'FAbs', 'FNegate') or op.startswith('FRound')
    bits = 64 if double else 32
    inst_op = '(%s)' % op if op.startswith('FRound') else op

    def gen(r, k):
        d, n, m = [r.pick(FP) for _ in range(3)]
        if r.chance(1, 6):
            n = d
        if not one and r.chance(1, 8):
            m = n
        a, b = fvalue(r, double), fvalue(r, double)
        if op.startswith('FRound') and k < len(ROUND_ANCHORS[double]):
            a = ROUND_ANCHORS[double][k]
        s = State(r)
        s.vsrc(n, a, bits)
        if not one:
            s.vsrc(m, b, bits)
        s.vdst(d)
        text = '%s %s%d, %s%d%s' % (FOP_ASM[op], p, d, p, n, '' if one else ', %s%d' % (p, m))
        return Case('Float %s %s %s %s %s' % (inst_op, prec, V(d), V(n), V(m)), text, v=s.v, nzcv=r.below(16), fpsr=fpsr_in(r))
    return gen


def muladd_float_form(prec):
    double = prec == 'Double'
    p = 'd' if double else 's'
    bits = 64 if double else 32

    def gen(r, k):
        d, n, m, a = [r.pick(FP) for _ in range(4)]
        if r.chance(1, 6):
            d = a
        s = State(r)
        s.vsrc(n, fvalue(r, double), bits)
        s.vsrc(m, fvalue(r, double), bits)
        s.vsrc(a, fvalue(r, double), bits)
        s.vdst(d)
        return Case('FloatMulAdd %s %s %s %s %s' % (prec, V(d), V(n), V(m), V(a)),
                    'fmadd %s%d, %s%d, %s%d, %s%d' % (p, d, p, n, p, m, p, a), v=s.v, nzcv=r.below(16), fpsr=fpsr_in(r))
    return gen


def fcmp_form(prec):
    double = prec == 'Double'
    p = 'd' if double else 's'
    bits = 64 if double else 32

    def gen(r, k):
        n, m = [r.pick(FP) for _ in range(2)]
        a = fvalue(r, double)
        b = a if r.chance(1, 6) else fvalue(r, double)
        s = State(r)
        s.vsrc(n, a, bits)
        s.vsrc(m, b, bits)
        return Case('FloatCompare %s %s %s' % (prec, V(n), V(m)), 'fcmp %s%d, %s%d' % (p, n, p, m), v=s.v, nzcv=r.below(16), fpsr=fpsr_in(r))
    return gen


def int_for_float(r, bits=64):
    k = r.below(12)
    if k < 4:
        return v64(r)
    if k < 6:
        return r.pick([(1 << 53) + 1, (1 << 53) + 3, (1 << 24) + 1, (1 << 24) + 3, (1 << 63) - 1, (1 << 63) - 513, 0xFFFFFFFFFFFFF800 , 0x7FFFFFFF, 0x80000000, 0xFFFFFFFF80000000, 0x20000000000001, M64, (1 << 62) + 1])
    return v64(r) if r.chance(1, 2) else r.next() >> r.below(64)


def int_to_float_form(prec, narrow):
    double = prec == 'Double'
    p = 'd' if double else 's'

    def gen(r, k):
        d = r.pick(FP)
        n, = pick_regs(r, 1)
        a = int_for_float(r)
        s = State(r)
        s.src(n, a)
        s.vdst(d)
        name = 'IntToFloat32' if narrow else 'IntToFloat'
        return Case('%s %s %s %s' % (name, prec, V(d), X(n)), 'scvtf %s%d, %s%d' % (p, d, 'w' if narrow else 'x', n), x=s.x, v=s.v, nzcv=r.below(16), fpsr=fpsr_in(r))
    return gen


def float_to_int_form(prec, narrow):
    double = prec == 'Double'
    p = 'd' if double else 's'
    bits = 64 if double else 32
    anchors = [0x7FF8000000000000, 0x7FF0000000000001, 0x7FF0000000000000, 0xFFF0000000000000, 0x43E0000000000000, 0xC3E0000000000000] if double else \
              [0x7FC00000, 0x7F800001, 0x7F800000, 0xFF800000, 0x5F000000, 0xDF000000]

    def gen(r, k):
        n = r.pick(FP)
        d, = pick_regs(r, 1)
        a = anchors[k] if k < len(anchors) else fvalue(r, double)
        s = State(r)
        s.vsrc(n, a, bits)
        s.dst(d)
        name = 'FloatToInt32' if narrow else 'FloatToInt'
        return Case('%s %s %s %s' % (name, prec, X(d), V(n)), 'fcvtzs %s%d, %s%d' % ('w' if narrow else 'x', d, p, n), x=s.x, v=s.v, nzcv=r.below(16), fpsr=fpsr_in(r))
    return gen


def fcvt_form(prec):
    # `prec` is the precision of the result
    src_double = prec == 'Single'

    def gen(r, k):
        d, n = r.pick(FP), r.pick(FP)
        a = fvalue(r, src_double)
        s = State(r)
        s.vsrc(n, a, 64 if src_double else 32)
        s.vdst(d)
        return Case('FloatToFloat %s %s %s' % (prec, V(d), V(n)),
                    'fcvt %s%d, %s%d' % ('s' if prec == 'Single' else 'd', d, 'd' if src_double else 's', n), v=s.v, nzcv=r.below(16), fpsr=fpsr_in(r))
    return gen


def fmov_form(prec):
    double = prec == 'Double'
    p = 'd' if double else 's'

    def gen(r, k):
        d, n = r.pick(FP), r.pick(FP)
        s = State(r)
        s.vsrc(n, fvalue(r, double), 64 if double else 32)
        s.vdst(d)
        return Case('FloatMove %s %s %s' % (prec, V(d), V(n)), 'fmov %s%d, %s%d' % (p, d, p, n), v=s.v, nzcv=r.below(16), fpsr=fpsr_in(r))
    return gen


def to_fp_form(prec):
    double = prec == 'Double'

    def gen(r, k):
        d = r.pick(FP)
        n, = pick_regs(r, 1)
        s = State(r)
        s.src(n, fvalue(r, double) if r.chance(1, 2) else v64(r) )
        s.vdst(d)
        return Case('ToFp %s %s %s' % (prec, V(d), X(n)), 'fmov %s%d, %s%d' % ('d' if double else 's', d, 'x' if double else 'w', n), x=s.x, v=s.v, nzcv=r.below(16), fpsr=fpsr_in(r))
    return gen


def from_fp_form(prec):
    double = prec == 'Double'

    def gen(r, k):
        n = r.pick(FP)
        d, = pick_regs(r, 1)
        s = State(r)
        s.vsrc(n, fvalue(r, double), 64 if double else 32)
        s.dst(d)
        return Case('FromFp %s %s %s' % (prec, X(d), V(n)), 'fmov %s%d, %s%d' % ('x' if double else 'w', d, 'd' if double else 's', n), x=s.x, v=s.v, nzcv=r.below(16), fpsr=fpsr_in(r))
    return gen


def float_forms():
    f = []
    for prec in ('Single', 'Double'):
        for op in FOP_ASM:
            f.append(('Float %s %s' % (op, prec), float_op_form(op, prec), 1))
        f.append(('FloatMulAdd %s' % prec, muladd_float_form(prec), 1))
        f.append(('FloatCompare %s' % prec, fcmp_form(prec), 2))
        f.append(('IntToFloat %s' % prec, int_to_float_form(prec, False), 2))
        f.append(('IntToFloat32 %s' % prec, int_to_float_form(prec, True), 1))
        f.append(('FloatToInt %s' % prec, float_to_int_form(prec, False), 2))
        f.append(('FloatToInt32 %s' % prec, float_to_int_form(prec, True), 2))
        f.append(('FloatToFloat %s' % prec, fcvt_form(prec), 1))
        f.append(('FloatMove %s' % prec, fmov_form(prec), 1))
        f.append(('ToFp %s' % prec, to_fp_form(prec), 1))
        f.append(('FromFp %s' % prec, from_fp_form(prec), 1))
    return f


# ============================================================================================ vector

def vec_value(r):
    t = r.below(10)
    if t < 4:
        return r.pick([0, M64, 0x0101010101010101, 0x8080808080808080, 0x7F7F7F7F7F7F7F7F, 0x0F0F0F0F0F0F0F0F, 0x00FF00FF00FF00FF,
                       0x0123456789ABCDEF, 0x0000000000000001, 0x8000000000000000, 0xFF00000000000000, 0x00000000000000FF])
    if t < 6:
        return r.next() & r.next()
    if t < 7:
        return r.next() | r.next()
    return r.next()


def vector_form(kind):
    def gen(r, k):
        d, n, m = r.pick(FP), r.pick(FP), r.pick(FP)
        if r.chance(1, 5):
            d = n
        if r.chance(1, 8):
            m = n
        s = State(r)
        if kind in ('CountBytes', 'AddBytes'):
            s.vsrc(n, vec_value(r), 64)
            s.vdst(d)
            if kind == 'CountBytes':
                return Case('CountBytes %s %s' % (V(d), V(n)), 'cnt v%d.8b, v%d.8b' % (d, n), v=s.v, nzcv=r.below(16), fpsr=fpsr_in(r))
            return Case('AddBytes %s %s' % (V(d), V(n)), 'addv b%d, v%d.8b' % (d, n), v=s.v, nzcv=r.below(16), fpsr=fpsr_in(r))
        # The whole 128 bits, which a pattern or random bits fill.
        def wide():
            return (vec_value(r) << 64 | vec_value(r)) if r.chance(1, 2) else r.bits128()
        s.vsrc(n, wide(), 128)
        if kind == 'MoveVector':
            s.vdst(d)
            return Case('MoveVector %s %s' % (V(d), V(n)), 'mov v%d.16b, v%d.16b' % (d, n), v=s.v, nzcv=r.below(16), fpsr=fpsr_in(r))
        s.vsrc(m, wide(), 128)
        s.vdst(d)
        mn = {'VectorAnd': 'and', 'VectorAndNot': 'bic', 'VectorOr': 'orr', 'VectorXor': 'eor'}[kind]
        return Case('VectorBits %s %s %s %s' % (kind, V(d), V(n), V(m)), '%s v%d.16b, v%d.16b, v%d.16b' % (mn, d, n, m),
                    v=s.v, nzcv=r.below(16), fpsr=fpsr_in(r))
    return gen


ARRANGEMENTS = {'Bits8': ('16b', 8), 'Bits16': ('8h', 16), 'Bits32': ('4s', 32), 'Bits64': ('2d', 64)}
LANES_ASM = {'LanesAdd': 'add', 'LanesSub': 'sub', 'LanesMul': 'mul', 'LanesEqual': 'cmeq', 'LanesGreater': 'cmgt',
             'LanesSignedMin': 'smin', 'LanesSignedMax': 'smax', 'LanesUnsignedMin': 'umin',
             'LanesUnsignedMax': 'umax', 'LanesUnsignedAdd': 'uqadd', 'LanesUnsignedSub': 'uqsub',
             'LanesSignedAdd': 'sqadd', 'LanesSignedSub': 'sqsub', 'LanesUnsignedGreater': 'cmhi',
             'LanesShift': 'ushl', 'LanesSignedShift': 'sshl'}
NO_64 = ('LanesMul', 'LanesSignedMin', 'LanesSignedMax', 'LanesUnsignedMin', 'LanesUnsignedMax')
LANE_SHIFT_ASM = {'LaneLeft': 'shl', 'LaneRight': 'ushr', 'LaneRightSigned': 'sshr'}


def lane_values(r, k):
    """128 bits whose lanes of `k` bits are edges or random, with halves that differ."""
    top = 1 << (k - 1)
    while True:
        x = 0
        for i in range(128 // k):
            lane = r.pick([0, 1, top, top - 1, 2 * top - 1, 2 * top - 2]) if r.chance(1, 2) else r.next()
            x |= (lane & (2 * top - 1)) << (i * k)
        if x >> 64 != x & M64:
            return x


def shift_counts(r, k, case):
    """Amounts for `ushl` and `sshl`, which read the low byte of each lane as a signed number: the edges of a
    lane of `k` bits, in every lane in the first cases and mixed after them, under bits that are not read."""
    edges = [0, 1, k - 1, k, k + 1, 127, -1, 1 - k, -k, -k - 1, -128, 255]
    x = 0
    for i in range(128 // k):
        if case < len(edges):
            count = edges[case]
        elif r.chance(3, 4):
            count = r.pick(edges)
        else:
            count = r.below(2 * k + 1) - k
        lane = count & 0xFF
        if k > 8 and r.chance(1, 2):
            lane |= (r.next() & ((1 << k) - 1)) & ~0xFF
        x |= lane << (i * k)
    return x


def lanes_form(op, width):
    arr, k = ARRANGEMENTS[width]

    def gen(r, case):
        d, n, m = r.pick(FP), r.pick(FP), r.pick(FP)
        if r.chance(1, 5):
            d = n
        if r.chance(1, 16):
            m = n
        s = State(r)
        a = lane_values(r, k)
        b = lane_values(r, k)
        if r.chance(1, 3):
            # Some lanes of the two are equal, or one apart.
            keep = 0
            for i in range(128 // k):
                if r.chance(1, 2):
                    keep |= ((1 << k) - 1) << (i * k)
            b = (a & keep) | (b & ~keep)
            b ^= r.pick([0, 1, 1 << 64])
        if op in ('LanesShift', 'LanesSignedShift'):
            b = shift_counts(r, k, case)
        s.vsrc(n, a, 128)
        s.vsrc(m, b, 128)
        s.vdst(d)
        return Case('VectorLanes %s %s %s %s %s' % (op, width, V(d), V(n), V(m)),
                    '%s v%d.%s, v%d.%s, v%d.%s' % (LANES_ASM[op], d, arr, n, arr, m, arr),
                    v=s.v, nzcv=r.below(16), fpsr=fpsr_in(r))
    return gen


def lane_shift_form(op, width):
    arr, k = ARRANGEMENTS[width]

    def gen(r, case):
        d, n = r.pick(FP), r.pick(FP)
        if r.chance(1, 5):
            d = n
        low = 0 if op == 'LaneLeft' else 1
        high = low + k - 1
        amount = [low, high, low + 1, k // 2][case] if case < 4 else low + r.below(k)
        s = State(r)
        s.vsrc(n, lane_values(r, k), 128)
        s.vdst(d)
        return Case('VectorShift %s %s %d %s %s' % (op, width, amount, V(d), V(n)),
                    '%s v%d.%s, v%d.%s, #%d' % (LANE_SHIFT_ASM[op], d, arr, n, arr, amount),
                    v=s.v, nzcv=r.below(16), fpsr=fpsr_in(r))
    return gen


PERMUTE_ASM = {'ZipLow': 'zip1', 'ZipHigh': 'zip2', 'UnzipEven': 'uzp1', 'UnzipOdd': 'uzp2',
               'TransposeEven': 'trn1', 'TransposeOdd': 'trn2'}


def permute_cases(op, width):
    """Fixed cases of a permute: the destination apart, equal to either source and to both, and the sources equal,
    each on lanes that can all be told apart, in order and shuffled."""
    arr = ARRANGEMENTS[width][0]

    def gen(r, k):
        out = []
        for d, n, m in ((1, 2, 3), (2, 2, 3), (3, 2, 3), (2, 2, 2), (1, 2, 2)):
            for shuffled in (False, True):
                if shuffled:
                    pool = [0x00, 0x01, 0x7F, 0x80, 0xFF] + list(range(0x90, 0xAB))
                    data = []
                    while pool:
                        data.append(pool.pop(r.below(len(pool))))
                else:
                    data = list(range(32))
                s = State(r)
                s.vsrc(n, int.from_bytes(bytes(data[:16]), 'little'), 128)
                s.vsrc(m, int.from_bytes(bytes(data[16:]), 'little'), 128)
                s.vdst(d)
                text = '%s v%d.%s, v%d.%s, v%d.%s' % (PERMUTE_ASM[op], d, arr, n, arr, m, arr)
                out.append(Case('VectorPermute %s %s %s %s %s' % (op, width, V(d), V(n), V(m)), text,
                                v=s.v, nzcv=r.below(16)))
        return out
    return gen


FLOAT_LANES_ASM = {'FloatsAdd': 'fadd', 'FloatsSub': 'fsub', 'FloatsMul': 'fmul', 'FloatsDiv': 'fdiv',
                   'FloatsEqual': 'fcmeq', 'FloatsAtLeast': 'fcmge', 'FloatsAbove': 'fcmgt'}
ROUND_WAYS = {'TiesEven': 'frintn', 'TowardNegative': 'frintm', 'TowardPositive': 'frintp',
              'TowardZero': 'frintz', 'TiesAway': 'frinta'}
FLOAT_ARRANGEMENTS = {'Single': ('4s', 32), 'Double': ('2d', 64)}


def float_lanes(r, k):
    """128 bits whose lanes of `k` bits are zeros, ones, halves, infinities, NaNs, subnormals or random."""
    exp = 8 if k == 32 else 11
    frac = k - 1 - exp
    inf = ((1 << exp) - 1) << frac
    one = ((1 << (exp - 1)) - 1) << frac
    edges = [0, 1, one, one | 1 << (frac - 1), one - (1 << frac), inf, inf | 1, inf | 1 << (frac - 1), inf - 1,
             1 << frac]
    x = 0
    for i in range(128 // k):
        if r.chance(1, 2):
            lane = r.pick(edges) | r.below(2) << (k - 1)
        else:
            lane = r.next() & ((1 << k) - 1)
        x |= lane << (i * k)
    return x


def float_lanes_form(kind, op, prec):
    """`kind` is the constructor; `op` is the operation or the way of rounding, where it has one."""
    arr, k = FLOAT_ARRANGEMENTS[prec]

    def gen(r, case):
        d, n, m = r.pick(FP), r.pick(FP), r.pick(FP)
        if r.chance(1, 5):
            d = n
        if r.chance(1, 8):
            m = n
        s = State(r)
        a = float_lanes(r, k)
        s.vsrc(n, a, 128)
        two = kind == 'VectorFloats'
        if two:
            s.vsrc(m, a if r.chance(1, 4) else float_lanes(r, k), 128)
        s.vdst(d)
        if two:
            inst = 'VectorFloats %s %s %s %s %s' % (op, prec, V(d), V(n), V(m))
            text = '%s v%d.%s, v%d.%s, v%d.%s' % (FLOAT_LANES_ASM[op], d, arr, n, arr, m, arr)
        elif kind == 'VectorRoot':
            inst = 'VectorRoot %s %s %s' % (prec, V(d), V(n))
            text = 'fsqrt v%d.%s, v%d.%s' % (d, arr, n, arr)
        else:
            inst = 'VectorRound %s %s %s %s' % (op, prec, V(d), V(n))
            text = '%s v%d.%s, v%d.%s' % (ROUND_WAYS[op], d, arr, n, arr)
        return Case(inst, text, v=s.v, nzcv=r.below(16), fpsr=fpsr_in(r))
    return gen


def fused_form(prec):
    """`fmla`, which adds the product of two lanes to the third and rounds once."""
    arr, k = FLOAT_ARRANGEMENTS[prec]

    def gen(r, case):
        d, n, m = r.pick(FP), r.pick(FP), r.pick(FP)
        if r.chance(1, 5):
            d = n
        if r.chance(1, 8):
            m = n
        s = State(r)
        s.vsrc(d, float_lanes(r, k), 128)
        s.vsrc(n, float_lanes(r, k), 128)
        s.vsrc(m, float_lanes(r, k), 128)
        s.vdst(d)
        return Case('VectorFused %s %s %s %s' % (prec, V(d), V(n), V(m)),
                    'fmla v%d.%s, v%d.%s, v%d.%s' % (d, arr, n, arr, m, arr),
                    v=s.v, nzcv=r.below(16), fpsr=fpsr_in(r))
    return gen


def select_form(r, case):
    d, n, m = r.pick(FP), r.pick(FP), r.pick(FP)
    if r.chance(1, 5):
        d = n
    if r.chance(1, 8):
        m = n
    s = State(r)
    s.vsrc(d, r.bits128(), 128)
    s.vsrc(n, r.bits128(), 128)
    s.vsrc(m, r.bits128(), 128)
    s.vdst(d)
    return Case('VectorSelect %s %s %s' % (V(d), V(n), V(m)), 'bsl v%d.16b, v%d.16b, v%d.16b' % (d, n, m),
                v=s.v, nzcv=r.below(16), fpsr=fpsr_in(r))


LANE_LETTER = {'Bits8': 'b', 'Bits16': 'h', 'Bits32': 's', 'Bits64': 'd'}
NARROW_ASM = {'NarrowLow': 'xtn', 'NarrowHigh': 'xtn2', 'NarrowSigned': 'sqxtn', 'NarrowSignedHigh': 'sqxtn2',
              'NarrowUnsigned': 'sqxtun', 'NarrowUnsignedHigh': 'sqxtun2'}


def moved_form(kind, width):
    """The forms that move, pick or sum lanes. `kind` is the constructor."""
    arr, k = ARRANGEMENTS[width]
    letter = LANE_LETTER[width]

    def gen(r, case):
        d, n, m = r.pick(FP), r.pick(FP), r.pick(FP)
        if r.chance(1, 5):
            d = n
        if r.chance(1, 8):
            m = n
        s = State(r)
        a = lane_values(r, k)
        s.vdst(d)
        x = {}
        if kind == 'VectorDup':
            reg = 31 if case == 0 else r.below(31)
            if reg < 31:
                x[reg] = r.next()
            inst = 'VectorDup %s %s %s' % (width, V(d), X(reg))
            text = 'dup v%d.2d, %s' % (d, xr(reg))
        elif kind == 'VectorElement':
            index = case if case < 128 // k else r.below(128 // k)
            reg = 31 if case == 128 // k else r.below(31)
            s.vsrc(n, a, 128)
            if reg < 31:
                x[reg] = r.next()
            inst = 'VectorElement %s %d %s %s' % (width, index, X(reg), V(n))
            text = 'umov %s, v%d.%s[%d]' % (xr(reg) if k == 64 else wr(reg), n, letter, index)
        elif kind == 'VectorDupLane':
            index = case if case < 128 // k else r.below(128 // k)
            s.vsrc(n, a, 128)
            inst = 'VectorDupLane %s %d %s %s' % (width, index, V(d), V(n))
            text = 'dup v%d.%s, v%d.%s[%d]' % (d, arr, n, letter, index)
        elif kind == 'VectorInsert':
            i, j = (case // 4, case % 4) if case < 16 else (r.below(4), r.below(4))
            s.vsrc(d, r.bits128(), 128)
            s.vsrc(n, a, 128)
            inst = 'VectorInsert %d %d %s %s' % (i, j, V(d), V(n))
            text = 'ins v%d.s[%d], v%d.s[%d]' % (d, i, n, j)
        elif kind == 'VectorExtract':
            number = case if case < 16 else r.below(16)
            s.vsrc(n, a, 128)
            s.vsrc(m, lane_values(r, k), 128)
            inst = 'VectorExtract %d %s %s %s' % (number, V(d), V(n), V(m))
            text = 'ext v%d.16b, v%d.16b, v%d.16b, #%d' % (d, n, m, number)
        else:
            s.vsrc(n, a, 128)
            inst = '%s %s %s %s' % (kind, width, V(d), V(n))
            text = {'VectorReverse': 'rev64 v%d.4s, v%d.4s', 'VectorNegative': 'cmlt v%d.16b, v%d.16b, #0',
                    'VectorSum': 'addv h%d, v%d.8h'}[kind] % (d, n)
        return Case(inst, text, x=x, v=s.v, nzcv=r.below(16), fpsr=fpsr_in(r))
    return gen


def narrow_form(op, width):
    """A narrowing to lanes of `width`, from lanes around the ends of what fits in one of them."""
    arr, k = ARRANGEMENTS[width]
    wide = 2 * k
    source = {8: '8h', 16: '4s', 32: '2d'}[k]
    high = op.endswith('High')
    result = arr if high else {8: '8b', 16: '4h', 32: '2s'}[k]

    def gen(r, case):
        d, n = r.pick(FP), r.pick(FP)
        if r.chance(1, 5):
            d = n
        edges = [0, 1, (1 << (k - 1)) - 1, 1 << (k - 1), (1 << k) - 1, 1 << k, (1 << (wide - 1)) - 1,
                 1 << (wide - 1), (1 << wide) - 1, (1 << wide) - (1 << (k - 1)),
                 (1 << wide) - (1 << (k - 1)) - 1]
        a = 0
        for i in range(128 // wide):
            if case < len(edges):
                lane = edges[(case + i) % len(edges)]
            elif r.chance(2, 3):
                lane = r.pick(edges)
            else:
                lane = r.next() & ((1 << wide) - 1)
            a |= lane << (i * wide)
        if len(edges) <= case < len(edges) + 4:
            a = lane_values(r, k)
        s = State(r)
        s.vsrc(d, r.bits128(), 128)
        s.vsrc(n, a, 128)
        s.vdst(d)
        return Case('VectorNarrow %s %s %s %s' % (op, width, V(d), V(n)),
                    '%s v%d.%s, v%d.%s' % (NARROW_ASM[op], d, result, n, source),
                    v=s.v, nzcv=r.below(16), fpsr=fpsr_in(r))
    return gen


def vector_forms():
    f = [('CountBytes', vector_form('CountBytes'), 2), ('AddBytes', vector_form('AddBytes'), 2),
         ('MoveVector', vector_form('MoveVector'), 1)]
    for op in ('VectorAnd', 'VectorAndNot', 'VectorOr', 'VectorXor'):
        f.append(('VectorBits ' + op, vector_form(op), 2))
    for width in ARRANGEMENTS:
        for op in LANES_ASM:
            if width != 'Bits64' or op not in NO_64:
                f.append(('VectorLanes %s %s' % (op, width), lanes_form(op, width), 1))
        for op in LANE_SHIFT_ASM:
            f.append(('VectorShift %s %s' % (op, width), lane_shift_form(op, width), 1))
        for op in PERMUTE_ASM:
            f.append(('VectorPermute %s %s' % (op, width), permute_cases(op, width), 0))
    for prec in FLOAT_ARRANGEMENTS:
        for op in FLOAT_LANES_ASM:
            f.append(('VectorFloats %s %s' % (op, prec), float_lanes_form('VectorFloats', op, prec), 1))
        f.append(('VectorRoot %s' % prec, float_lanes_form('VectorRoot', None, prec), 1))
        for way in ROUND_WAYS:
            f.append(('VectorRound %s %s' % (way, prec), float_lanes_form('VectorRound', way, prec), 1))
    for prec in FLOAT_ARRANGEMENTS:
        f.append(('VectorFused ' + prec, fused_form(prec), 1))
    f.append(('VectorSelect', select_form, 1))
    for width in ARRANGEMENTS:
        f.append(('VectorDupLane ' + width, moved_form('VectorDupLane', width), 1))
    for width in ('Bits16', 'Bits32', 'Bits64'):
        f.append(('VectorElement ' + width, moved_form('VectorElement', width), 1))
    for kind, width in (('VectorDup', 'Bits64'), ('VectorInsert', 'Bits32'), ('VectorReverse', 'Bits32'),
                        ('VectorExtract', 'Bits8'), ('VectorNegative', 'Bits8'), ('VectorSum', 'Bits16')):
        f.append((kind, moved_form(kind, width), 1))
    for op in NARROW_ASM:
        for width in ('Bits8', 'Bits16', 'Bits32'):
            f.append(('VectorNarrow %s %s' % (op, width), narrow_form(op, width), 1))
    return f


# ============================================================================================ main

FORMS = {'integer': integer_forms, 'memory': memory_forms, 'atomic': atomic_forms, 'control': control_forms,
         'float': float_forms, 'vector': vector_forms}

FIXED = {'control': 3 * 14 * 16}  # the cases that go through every condition and every setting of the flags


def assemble(texts):
    """The word for each of the assembly texts, by the GNU assembler. As `assembler/tests/encoding/check.sh` does,
    it links at address 0, so that the page-relative forms are settled."""
    texts = sorted(set(texts))
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, 'a.s')
        with open(src, 'w') as f:
            f.write('.arch armv8.1-a\n.text\n')
            for t in texts:
                f.write('  %s\n' % t)
        for cmd in (['as', src, '-o', d + '/a.o'], ['ld', '-Ttext=0', '-e', '0', d + '/a.o', '-o', d + '/a.elf'],
                    ['objcopy', '-O', 'binary', '-j', '.text', d + '/a.elf', d + '/a.bin']):
            p = subprocess.run(cmd, capture_output=True, text=True)
            if p.returncode != 0:
                sys.stderr.write(p.stderr)
                sys.exit('classes.py: %s failed' % cmd[0])
        data = open(d + '/a.bin', 'rb').read()
    assert len(data) == 4 * len(texts), (len(data), len(texts))
    return {t: struct.unpack_from('<I', data, 4 * i)[0] for i, t in enumerate(texts)}


def main(argv):
    out_dir, count, seed, only = None, COUNT, SEED, CLASSES
    args = iter(argv[1:])
    for a in args:
        if a == '--count':
            count = int(next(args))
        elif a == '--seed':
            seed = int(next(args))
        elif a == '--only':
            only = next(args).split(',')
        elif out_dir is None:
            out_dir = a
        else:
            sys.exit(__doc__)
    if out_dir is None:
        sys.exit(__doc__)
    os.makedirs(out_dir, exist_ok=True)
    made = {}
    for cls in only:
        made[cls] = generate(cls, FORMS[cls](), count, seed, FIXED.get(cls, 0))
    words = assemble([c.asm for cases in made.values() for _, c in cases])
    for cls, cases in made.items():
        with open(os.path.join(out_dir, cls + '.cases'), 'w') as f:
            for i, (form, c) in enumerate(cases):
                c.word = words[c.asm]
                f.write('\t'.join(['%s-%05d' % (cls, i), cls, c.inst, c.asm, '%08x' % c.word, c.state(), c.memin(), c.expect]) + '\n')
        print('%s: %d cases, %d forms' % (cls, len(cases), len({n for n, _ in cases})))


if __name__ == '__main__':
    main(sys.argv)
