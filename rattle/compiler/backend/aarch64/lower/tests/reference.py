# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""An x86-64 reference for the instructions that `x64_lower` lowers: registers, flags and memory, with the
widths and the flags that the processor's manual gives. A flag that the manual leaves undefined is
`None`, and a test that reads one raises, so a case can't pass by luck.

An instruction is a tuple. An operand is `('r', n)` for a register, `('b', base, disp)` for
`[base + disp]`, `('x', base, index, scale, disp)` for `[base + index * scale + disp]` or `('s', index,
scale, disp)` for `[index * scale + disp]`. A number is `('i', bits, value)`."""

import struct
import sys

from vector_reference import Lanes, lanes as vlanes, bits_to_float, float_to_bits, fma, fma32

SCALARS = ('fload', 'fstore', 'movaps', 'vload', 'vstore', 'fromxmm', 'farith', 'fma', 'i2f', 'f2i', 'f2f')


def rounded(v, digits):
    """The integer `v` rounded to `digits` binary digits, ties to even."""
    drop = max(abs(v).bit_length() - digits, 0)
    if not drop:
        return v
    q, rest = divmod(abs(v), 1 << drop)
    q += rest > 1 << (drop - 1) or (rest == 1 << (drop - 1) and q & 1)
    return (q << drop) * (1 if v > 0 else -1)

M64 = (1 << 64) - 1
M32 = (1 << 32) - 1

# The address that offset 0 of the memory stands for, and the stack pointer at the start.
# A Mac process has no memory below 4 GiB, and keeps the range up to 512 GiB for itself.
MID = 1 << 40 if sys.platform == 'darwin' else 1 << 32
SP0 = MID + 0x800000

REGS = list(range(16))
RAX, RCX, RDX, RBX, RSP, RBP, RSI, RDI = 0, 1, 2, 3, 4, 5, 6, 7

CONDS = ['o', 'no', 'b', 'ae', 'e', 'ne', 'be', 'a', 's', 'ns', 'p', 'np', 'l', 'ge', 'le', 'g']


def mask(bits):
    return (1 << bits) - 1


def sext(v, bits):
    v &= mask(bits)
    return v - (1 << bits) if v >> (bits - 1) else v


def signed64(v):
    return sext(v, 64)


def mem_byte(rel):
    return ((((rel & M64) * 0x9E3779B1) & M64) >> 5) & 0xFF


class Undefined(Exception):
    pass


class Taken(Exception):
    pass


class X86:
    def __init__(self, regs, xmm=None):
        self.r = list(regs)
        self.over = {}
        self.written = set()
        # CF, ZF, SF and OF; a flag that nothing has set is None
        self.cf = self.zf = self.sf = self.of = self.pf = None
        self.taken = False
        # the vector registers, as numbers of 128 bits, and the lanes of each whose NaN may have any bits
        self.x = {n: v for n, v in enumerate(xmm)} if xmm else {}
        self.nan = {}
        self.nan_bits = {}
        self.free = {}  # bits of a vector register that may hold anything
        self.vl = Lanes(self)

    # ---- memory
    def ea(self, o):
        r = self.r
        if o[0] == 'b':
            return (r[o[1]] + o[2]) & M64
        if o[0] == 'x':
            return (r[o[1]] + r[o[2]] * o[3] + o[4]) & M64
        return (r[o[1]] * o[2] + o[3]) & M64

    def rd(self, addr, n):
        v = 0
        for i in range(n):
            a = (addr + i) & M64
            v |= self.over.get(a, mem_byte(a - MID)) << (8 * i)
        return v

    def wr(self, addr, n, v):
        for i in range(n):
            a = (addr + i) & M64
            self.over[a] = (v >> (8 * i)) & 0xFF
            self.written.add(a)

    # ---- operands
    def xm(self, o):
        """The value of a second operand of a vector instruction: a register, or 16 bytes of memory."""
        if o[0] == 'v':
            return self.x[o[1]]
        return self.rd(self.ea(o), 16)

    def get(self, o, bits):
        if o[0] == 'r':
            return self.r[o[1]] & mask(bits)
        return self.rd(self.ea(o), bits // 8)

    def put(self, o, bits, v):
        v &= mask(bits)
        if o[0] == 'r':
            n = o[1]
            if bits == 64:
                self.r[n] = v
            elif bits == 32:
                self.r[n] = v
            else:
                self.r[n] = (self.r[n] & ~mask(bits) & M64) | v
        else:
            self.wr(self.ea(o), bits // 8, v)

    def imm(self, i, bits):
        """The number as the instruction of this width takes it, which a 64-bit one sign-extends."""
        return sext(i[2], i[1]) & mask(bits)

    # ---- flags
    def set_result(self, res, bits):
        self.zf = int(res & mask(bits) == 0)
        self.sf = (res >> (bits - 1)) & 1

    def cond(self, c):
        def need(*xs):
            if any(x is None for x in xs):
                raise Undefined(c)
        cf, zf, sf, of = self.cf, self.zf, self.sf, self.of
        if c == 'o':
            need(of)
            return of
        if c == 'no':
            need(of)
            return 1 - of
        if c == 'b':
            need(cf)
            return cf
        if c == 'ae':
            need(cf)
            return 1 - cf
        if c == 'e':
            need(zf)
            return zf
        if c == 'ne':
            need(zf)
            return 1 - zf
        if c == 'be':
            need(cf, zf)
            return cf | zf
        if c == 'a':
            need(cf, zf)
            return (1 - cf) & (1 - zf)
        if c == 's':
            need(sf)
            return sf
        if c == 'ns':
            need(sf)
            return 1 - sf
        if c == 'l':
            need(sf, of)
            return int(sf != of)
        if c == 'ge':
            need(sf, of)
            return int(sf == of)
        if c == 'le':
            need(zf, sf, of)
            return zf | int(sf != of)
        if c == 'g':
            need(zf, sf, of)
            return (1 - zf) & int(sf == of)
        if c == 'p':
            need(self.pf)
            return self.pf
        if c == 'np':
            need(self.pf)
            return 1 - self.pf
        raise Undefined(c)

    # ---- arithmetic
    def arith(self, op, bits, a, b):
        m = mask(bits)
        top = bits - 1
        if op in ('add', 'adc'):
            c = 0
            if op == 'adc':
                if self.cf is None:
                    raise Undefined('cf')
                c = self.cf
            t = a + b + c
            res = t & m
            self.cf = int(t > m)
            self.of = ((a ^ res) & (b ^ res)) >> top & 1
        elif op in ('sub', 'sbb', 'cmp'):
            c = 0
            if op == 'sbb':
                if self.cf is None:
                    raise Undefined('cf')
                c = self.cf
            res = (a - b - c) & m
            self.cf = int(a < b + c)
            self.of = ((a ^ b) & (a ^ res)) >> top & 1
        else:
            res = {'and': a & b, 'or': a | b, 'xor': a ^ b}[op]
            self.cf = self.of = 0
        self.set_result(res, bits)
        return res

    # ---- one instruction
    def run(self, ins):
        if self.taken:
            return
        k = ins[0]
        r = self.r
        if k == 'auto':
            pass
        elif k == 'jcc':
            if self.cond(ins[1]):
                self.taken = True
        elif k == 'mov':
            bits = 64 if ins[1] == 's64' else 32
            r[ins[2]] = self.get(ins[3], bits)
        elif k == 'const':
            r[ins[1]] = ins[2] & M64
        elif k == 'store':
            bits = int(ins[1][1:])
            self.wr(self.ea(ins[2]), bits // 8, r[ins[3]] & mask(bits))
        elif k == 'storeimm':
            i = ins[2]
            bits = i[1]
            v = sext(i[2], bits) & mask(bits)
            if bits == 64:
                bits = 64
            self.wr(self.ea(ins[1]), bits // 8, v)
        elif k == 'movzx':
            r[ins[2]] = self.get(ins[3], int(ins[1][1:]))
        elif k == 'movsx':
            n = int(ins[1][1:])
            v = sext(self.get(ins[4], n), n)
            r[ins[3]] = v & (M64 if ins[2] == 's64' else M32)
        elif k == 'movsxd':
            r[ins[1]] = sext(self.get(ins[2], 32), 32) & M64
        elif k == 'lea':
            a = self.ea(ins[3])
            r[ins[2]] = a & (M64 if ins[1] == 's64' else M32)
        elif k == 'prefetch':
            pass
        elif k == 'alu':
            op, bits = ins[1], int(ins[2][1:])
            a, b = self.get(('r', ins[3]), bits), self.get(ins[4], bits)
            res = self.arith(op, bits, a, b)
            if op != 'cmp':
                self.put(('r', ins[3]), bits, res)
        elif k == 'aluto':
            op, bits = ins[1], int(ins[2][1:])
            a, b = self.get(ins[3], bits), self.get(('r', ins[4]), bits)
            res = self.arith(op, bits, a, b)
            if op != 'cmp':
                self.put(ins[3], bits, res)
        elif k == 'aluimm':
            op, i = ins[1], ins[3]
            bits = i[1]
            a, b = self.get(ins[2], bits), self.imm(i, bits)
            res = self.arith(op, bits, a, b)
            if op != 'cmp':
                self.put(ins[2], bits, res)
        elif k == 'test':
            bits = int(ins[1][1:])
            self.arith('and', bits, self.get(ins[2], bits), self.get(('r', ins[3]), bits))
        elif k == 'testimm':
            i = ins[2]
            self.arith('and', i[1], self.get(ins[1], i[1]), self.imm(i, i[1]))
        elif k == 'unary':
            self.unary(ins[1], int(ins[2][1:]), ins[3])
        elif k in ('shift', 'shiftcl'):
            self.shift(ins)
        elif k == 'imul':
            bits = 64 if ins[1] == 's64' else 32
            a, b = sext(r[ins[2]], bits), sext(self.get(ins[3], bits), bits)
            self.imul(bits, ins[2], a, b)
        elif k == 'imulimm':
            bits = 64 if ins[1] == 's64' else 32
            a, b = sext(self.get(ins[3], bits), bits), sext(ins[4], 32)
            self.imul(bits, ins[2], a, b)
        elif k == 'wide':
            self.wide(ins)
        elif k == 'cdq':
            bits = 64 if ins[1] == 's64' else 32
            r[RDX] = mask(bits) if (r[RAX] >> (bits - 1)) & 1 else 0
        elif k == 'set':
            t = self.cond(ins[1])
            self.put(ins[2], 8, t)
        elif k == 'cmov':
            bits = 64 if ins[2] == 's64' else 32
            t = self.cond(ins[1])
            src = self.get(ins[4], bits)
            r[ins[3]] = src if t else r[ins[3]] & mask(bits)
        elif k == 'bits':
            self.bits(ins)
        elif k == 'three':
            self.three(ins)
        elif k == 'rorx':
            bits = 64 if ins[1] == 's64' else 32
            v, n = self.get(ins[3], bits), ins[4] % bits
            r[ins[2]] = ((v >> n) | (v << (bits - n))) & mask(bits) if n else v
        elif k == 'mulx':
            bits = 64 if ins[1] == 's64' else 32
            t = (r[RDX] & mask(bits)) * self.get(ins[4], bits)
            lo, hi = t & mask(bits), t >> bits
            r[ins[3]] = lo
            r[ins[2]] = hi
        elif k == 'bit':
            self.bit(ins)
        elif k == 'toxmm':
            self.x[ins[2]] = r[ins[3]] & (M64 if ins[1] == 's64' else M32)
            self.nan.pop(ins[2], None)
        elif k in SCALARS:
            self.scalar(ins)
        elif k == 'vec':
            self.vl.whole(ins[1], ins[2], self.x[ins[3]], self.xm(ins[4]))
        elif k == 'shiftlanes':
            self.vl.shift_lanes(ins[1], ins[2], ins[3], ins[4], ins[5])
        elif k == 'pshufd':
            self.vl.pshufd(ins[1], ins[2], ins[3])
        elif k == 'signs':
            self.vl.signs(ins[1], ins[2], ins[3])
        elif k == 'mixlanes':
            self.vl.mix(ins[1], ins[2], ins[3], self.xm(ins[4]))
        elif k == 'ucomis':
            a, b = self.fval(ins[1], self.x[ins[2]]), self.fval(ins[1], self.x[ins[3]])
            if a != a or b != b:
                self.zf = self.pf = self.cf = 1
            elif a > b:
                self.zf = self.pf = self.cf = 0
            elif a < b:
                self.zf = self.pf = 0
                self.cf = 1
            else:
                self.pf = self.cf = 0
                self.zf = 1
            self.sf = self.of = 0
        else:
            raise ValueError(k)

    # ---- one float, in the low bits of a vector register

    def put_scalar(self, v, n, bits, nan):
        self.x[v] = bits & mask(n)
        self.free[v] = mask(128) & ~mask(n)
        if nan:
            self.nan[v], self.nan_bits[v] = mask(n), n
        else:
            self.nan.pop(v, None)

    def scalar(self, ins):
        k = ins[0]
        width = {'f32': 32, 'f64': 64}
        if k in ('fload', 'vload'):
            f, v, m = (ins[1], ins[2], ins[3]) if k == 'fload' else (None, ins[1], ins[2])
            self.x[v] = self.rd(self.ea(m), width[f] // 8 if f else 16)
            self.nan.pop(v, None)
        elif k in ('fstore', 'vstore'):
            f, m, v = (ins[1], ins[2], ins[3]) if k == 'fstore' else (None, ins[1], ins[2])
            self.wr(self.ea(m), width[f] // 8 if f else 16, self.x[v])
        elif k == 'movaps':
            self.x[ins[1]] = self.x[ins[2]]
            self.nan.pop(ins[1], None)
        elif k == 'fromxmm':
            self.r[ins[2]] = self.x[ins[3]] & (M64 if ins[1] == 's64' else M32)
        elif k == 'farith':
            _, op, f, d, first, src = ins
            n = width[f]
            self.vl.whole(['floats', op, f], d, self.x[first], self.xm(src))
            self.put_scalar(d, n, self.x[d], self.nan.get(d, 0) & mask(n))
        elif k == 'fma':
            _, f, d, first, src = ins
            n = width[f]
            a, b, c = (bits_to_float(v, n) for v in (self.x[first], self.xm(src), self.x[d]))
            r = fma32(a, b, c) if n == 32 else fma(a, b, c)
            self.put_scalar(d, n, float_to_bits(r, n), r != r)
        elif k == 'i2f':
            _, f, s, d, _first, src = ins
            n, bits = width[f], 64 if s == 's64' else 32
            v = rounded(sext(self.get(src, bits), bits), 24 if n == 32 else 53)
            self.put_scalar(d, n, float_to_bits(float(v), n), False)
        elif k == 'f2i':
            _, f, s, d, src = ins
            bits = 64 if s == 's64' else 32
            v = bits_to_float(self.xm(src), width[f])
            low, high = -(1 << (bits - 1)), (1 << (bits - 1)) - 1
            t = int(v) if v == v and abs(v) != float('inf') else None
            self.r[d] = (t if t is not None and low <= t <= high else low) & mask(bits)
        else:
            _, to, d, _first, src = ins
            n = width[to]
            v = bits_to_float(self.xm(src), 96 - n)
            self.put_scalar(d, n, float_to_bits(v, n), v != v)

    @staticmethod
    def fval(f, bits):
        if f == 'f32':
            return struct.unpack('<f', struct.pack('<I', bits & M32))[0]
        return struct.unpack('<d', struct.pack('<Q', bits & M64))[0]

    def unary(self, op, bits, o):
        a = self.get(o, bits)
        m = mask(bits)
        if op == 'not':
            self.put(o, bits, ~a & m)
        elif op == 'neg':
            res = self.arith('sub', bits, 0, a)
            self.put(o, bits, res)
        elif op == 'swap':
            self.put(o, bits, int.from_bytes(a.to_bytes(bits // 8, 'little'), 'big'))
        else:
            cf = self.cf
            res = self.arith('add' if op == 'inc' else 'sub', bits, a, 1)
            self.cf = cf
            self.put(o, bits, res)

    def shift(self, ins):
        if ins[0] == 'shift':
            op, bits, o, n = ins[1], 64 if ins[2] == 's64' else 32, ins[3], ins[4] % (64 if ins[2] == 's64' else 32)
            counted = n
        else:
            op, bits, o = ins[1], 64 if ins[2] == 's64' else 32, ins[3]
            n = self.r[RCX] & (bits - 1)
            counted = n
        a = self.get(o, bits)
        m = mask(bits)
        if n == 0:
            self.put(o, bits, a)
            return
        if op == 'shl':
            res = (a << n) & m
            cf = (a >> (bits - n)) & 1
            of = ((res >> (bits - 1)) & 1) ^ cf
        elif op == 'shr':
            res = a >> n
            cf = (a >> (n - 1)) & 1
            of = (a >> (bits - 1)) & 1
        elif op == 'sar':
            res = (sext(a, bits) >> n) & m
            cf = (sext(a, bits) >> (n - 1)) & 1
            of = 0
        else:
            n %= bits
            res = ((a << n) | (a >> (bits - n))) & m if n else a
            cf = res & 1
            of = ((res >> (bits - 1)) & 1) ^ cf
        self.put(o, bits, res)
        if ins[0] == 'shiftcl':
            # The flags depend on the count, which is only known at run time.
            self.cf = self.zf = self.sf = self.of = None
            return
        if op == 'rol':
            self.cf = cf
            self.of = of if counted == 1 else None
            return
        self.cf = cf
        self.of = of if counted == 1 else None
        self.set_result(res, bits)

    def imul(self, bits, dst, a, b):
        t = a * b
        m = mask(bits)
        res = t & m
        over = int(t != sext(res, bits))
        self.r[dst] = res
        self.cf = self.of = over
        self.zf = self.sf = None

    def wide(self, ins):
        op, bits = ins[1], 64 if ins[2] == 's64' else 32
        r = self.r
        m = mask(bits)
        b = self.get(ins[3], bits)
        if op in ('mul', 'imul'):
            if op == 'mul':
                t = (r[RAX] & m) * b
                over = int(t >> bits != 0)
            else:
                t = sext(r[RAX], bits) * sext(b, bits)
                over = int(t != sext(t & m, bits))
            r[RAX] = t & m
            r[RDX] = (t >> bits) & m
            self.cf = self.of = over
            self.zf = self.sf = None
            return
        if bits == 64:
            n = (r[RDX] << 64) | r[RAX]
        else:
            n = ((r[RDX] & M32) << 32) | (r[RAX] & M32)
        if op == 'div':
            q, rem = n // b, n % b
        else:
            nn = sext(n, 2 * bits)
            d = sext(b, bits)
            q = abs(nn) // abs(d)
            if (nn < 0) != (d < 0):
                q = -q
            rem = nn - q * d
        r[RAX] = q & m
        r[RDX] = rem & m
        self.cf = self.zf = self.sf = self.of = None

    def bits(self, ins):
        op, bits, dst = ins[1], 64 if ins[2] == 's64' else 32, ins[3]
        v = self.get(ins[4], bits)
        m = mask(bits)
        sf = None
        if op == 'popcnt':
            res = bin(v).count('1')
            self.cf = self.of = 0
            self.sf = 0
            self.zf = int(v == 0)
        elif op == 'lzcnt':
            res = bits - v.bit_length()
            self.cf = int(v == 0)
            self.zf = int(res == 0)
            self.sf = self.of = None
        elif op == 'tzcnt':
            res = bits if v == 0 else (v & -v).bit_length() - 1
            self.cf = int(v == 0)
            self.zf = int(res == 0)
            self.sf = self.of = None
        elif op == 'blsi':
            res = v & (-v & m)
            self.cf = int(v != 0)
            self.zf = int(res == 0)
            self.sf = (res >> (bits - 1)) & 1
            self.of = 0
        else:
            res = v & ((v - 1) & m)
            self.cf = int(v == 0)
            self.zf = int(res == 0)
            self.sf = (res >> (bits - 1)) & 1
            self.of = 0
        self.r[dst] = res

    def three(self, ins):
        op, bits, dst = ins[1], 64 if ins[2] == 's64' else 32, ins[3]
        v, by = self.get(ins[4], bits), self.r[ins[5]] & mask(bits)
        m = mask(bits)
        if op == 'andn':
            res = (~by & m) & v
            self.cf = self.of = 0
            self.set_result(res, bits)
        elif op in ('pdep', 'pext'):
            # `v` is the mask and `by` the value. No flag changes.
            res, rest, place = 0, v, 0
            while rest:
                low = rest & -rest
                rest ^= low
                if op == 'pext':
                    res |= (1 << place) if by & low else 0
                else:
                    res |= low if (by >> place) & 1 else 0
                place += 1
        elif op == 'shlx':
            res = (v << (by & (bits - 1))) & m
        elif op == 'shrx':
            res = v >> (by & (bits - 1))
        else:
            res = (sext(v, bits) >> (by & (bits - 1))) & m
        self.r[dst] = res

    def bit(self, ins):
        op, bits, dst, at = ins[1], 64 if ins[2] == 's64' else 32, ins[3], ins[4]
        v = self.r[dst] & mask(bits)
        n = self.r[at] & (bits - 1)
        self.cf = (v >> n) & 1
        # The other flags are undefined or unchanged: nothing reads them.
        self.zf = self.sf = self.of = None
        if op == 'set':
            self.r[dst] = v | (1 << n)
        elif op == 'flip':
            self.r[dst] = v ^ (1 << n)
