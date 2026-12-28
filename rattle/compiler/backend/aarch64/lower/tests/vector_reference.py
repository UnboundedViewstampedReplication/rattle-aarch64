# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""x86-64's operations on the lanes of 128 bits, as the manual gives them, for `reference.py`.

A register holds 128 bits as a Python integer, lane 0 the lowest. A float lane that an arithmetic
operation makes a NaN of is left to any NaN (`X86.nan`): AArch64's NaN has other bits."""
import ctypes
import sys
import math
import struct

M128 = (1 << 128) - 1


def mask(bits):
    return (1 << bits) - 1


def sext(v, bits):
    v &= mask(bits)
    return v - (1 << bits) if v >> (bits - 1) else v


def lanes(v, bits):
    return [(v >> (bits * i)) & mask(bits) for i in range(128 // bits)]


def unlanes(ls, bits):
    out = 0
    for i, l in enumerate(ls):
        out |= (l & mask(bits)) << (bits * i)
    return out


def width_bits(w):
    return int(w[1:])


# ---- floats

def bits_to_float(bits, n):
    if n == 32:
        return struct.unpack('<f', struct.pack('<I', bits & mask(32)))[0]
    return struct.unpack('<d', struct.pack('<Q', bits & mask(64)))[0]


def float_to_bits(f, n):
    if n == 32:
        try:
            return struct.unpack('<I', struct.pack('<f', f))[0]
        except OverflowError:
            return 0xFF800000 if f < 0 else 0x7F800000
    return struct.unpack('<Q', struct.pack('<d', f))[0]


def is_nan_bits(bits, n):
    if n == 32:
        return (bits & 0x7F800000) == 0x7F800000 and (bits & 0x007FFFFF) != 0
    return (bits & 0x7FF0000000000000) == 0x7FF0000000000000 and (bits & 0x000FFFFFFFFFFFFF) != 0


def fdiv(a, b):
    if b == 0:
        if a == 0 or a != a:
            return float('nan')
        neg = (math.copysign(1.0, a) < 0) != (math.copysign(1.0, b) < 0)
        return -math.inf if neg else math.inf
    return a / b


def fmul(a, b):
    if (a == 0 and math.isinf(b)) or (b == 0 and math.isinf(a)):
        return float('nan')
    return a * b


def fadd(a, b):
    if math.isinf(a) and math.isinf(b) and a != b:
        return float('nan')
    return a + b


def fsqrt(a):
    if a != a or a < 0:
        return float('nan') if a == a and a < 0 else a
    return math.sqrt(a)


def fround(kind, a):
    if a != a or math.isinf(a):
        return a
    if kind == 'trunc':
        r = float(math.trunc(a))
    elif kind == 'floor':
        r = float(math.floor(a))
    elif kind == 'ceil':
        r = float(math.ceil(a))
    elif kind == 'roundeven':
        r = float(round(a))
    else:
        # ties away from zero
        r = math.copysign(math.floor(abs(a) + 0.5), a) if abs(a) < 2 ** 52 else a
    # a zero has the sign of the number
    if r == 0:
        r = math.copysign(0.0, a)
    return r


def cvtt32(f):
    """The integer of 32 bits that a conversion by truncation gives, or the most negative one."""
    if f != f or math.isinf(f):
        return 0x80000000
    t = int(f)
    if t < -(2 ** 31) or t > 2 ** 31 - 1:
        return 0x80000000
    return t & mask(32)


# `math.fma` is in Python 3.13. libm's is the same operation, and gives the NaN or the infinity itself.
_libm = ctypes.CDLL('libSystem.B.dylib' if sys.platform == 'darwin' else 'libm.so.6')
_libm.fma.restype = ctypes.c_double
_libm.fma.argtypes = [ctypes.c_double] * 3


def fma(x, y, z):
    return _libm.fma(x, y, z)


_libm.fmaf.restype = ctypes.c_float
_libm.fmaf.argtypes = [ctypes.c_float] * 3


def fma32(x, y, z):
    return _libm.fmaf(x, y, z)


def sat(v, lo, hi):
    return max(lo, min(hi, v))


class Lanes:
    """Applies one form to `a` (the first operand), `b` (the second) and `d` (the destination before)."""

    def __init__(self, machine):
        self.m = machine

    # a float lane: the result as bits, with a NaN marked for any NaN
    def put_floats(self, dst, results, n):
        out = 0
        nan = 0
        for i, f in enumerate(results):
            if isinstance(f, tuple):
                bits = f[0]
            else:
                bits = float_to_bits(f, n)
                if f != f:
                    nan |= mask(n) << (n * i)
            out |= (bits & mask(n)) << (n * i)
        self.m.x[dst] = out
        if nan:
            self.m.nan[dst] = nan
            self.m.nan_bits[dst] = n
        else:
            self.m.nan.pop(dst, None)

    def whole(self, by, dst, a, b):
        kind = by[0]
        m = self.m
        if kind == 'lanes':
            m.x[dst] = self.lane_op(by[1], width_bits(by[2]), a, b)
            m.nan.pop(dst, None)
        elif kind == 'floats':
            self.float_op(by[1], 32 if by[2] == 'f32' else 64, dst, a, b)
        elif kind == 'packed':
            self.packed(by[1], dst, a, b)
        elif kind == 'align':
            m.x[dst] = (((a << 128) | b) >> (8 * by[1])) & M128
            m.nan.pop(dst, None)
        elif kind == 'shiftby':
            w = width_bits(by[2])
            la, lb = lanes(a, w), lanes(b, w)
            out = []
            for x, c in zip(la, lb):
                if by[1] == 'shl':
                    out.append((x << c) & mask(w) if c < w else 0)
                elif by[1] == 'shr':
                    out.append(x >> c if c < w else 0)
                else:
                    out.append((sext(x, w) >> min(c, w - 1)) & mask(w))
            m.x[dst] = unlanes(out, w)
            m.nan.pop(dst, None)
        elif kind == 'shiftall':
            w = width_bits(by[2])
            c = b & mask(64)
            out = []
            for x in lanes(a, w):
                if by[1] == 'shl':
                    out.append((x << c) & mask(w) if c < w else 0)
                elif by[1] == 'shr':
                    out.append(x >> c if c < w else 0)
                else:
                    out.append((sext(x, w) >> min(c, w - 1)) & mask(w))
            m.x[dst] = unlanes(out, w)
            m.nan.pop(dst, None)
        elif kind == 'spread':
            w = width_bits(by[1])
            m.x[dst] = unlanes([b & mask(w)] * (128 // w), w)
            m.nan.pop(dst, None)
        else:
            raise ValueError(kind)

    def lane_op(self, op, w, a, b):
        la, lb = lanes(a, w), lanes(b, w)
        mk = mask(w)
        if op == 'add':
            return unlanes([x + y for x, y in zip(la, lb)], w)
        if op == 'sub':
            return unlanes([x - y for x, y in zip(la, lb)], w)
        if op == 'mul':
            return unlanes([x * y for x, y in zip(la, lb)], w)
        if op == 'eq':
            return unlanes([mk if x == y else 0 for x, y in zip(la, lb)], w)
        if op == 'gt':
            return unlanes([mk if sext(x, w) > sext(y, w) else 0 for x, y in zip(la, lb)], w)
        if op == 'mins':
            return unlanes([min(sext(x, w), sext(y, w)) for x, y in zip(la, lb)], w)
        if op == 'maxs':
            return unlanes([max(sext(x, w), sext(y, w)) for x, y in zip(la, lb)], w)
        if op == 'minu':
            return unlanes([min(x, y) for x, y in zip(la, lb)], w)
        if op == 'maxu':
            return unlanes([max(x, y) for x, y in zip(la, lb)], w)
        if op in ('unpacklow', 'unpackhigh'):
            half = len(la) // 2
            lo = 0 if op == 'unpacklow' else half
            out = []
            for i in range(half):
                out += [la[lo + i], lb[lo + i]]
            return unlanes(out, w)
        if op == 'addclamped':
            return unlanes([min(x + y, mk) for x, y in zip(la, lb)], w)
        if op == 'subclamped':
            return unlanes([max(x - y, 0) for x, y in zip(la, lb)], w)
        lo, hi = -(1 << (w - 1)), (1 << (w - 1)) - 1
        if op == 'addclampedsigned':
            return unlanes([sat(sext(x, w) + sext(y, w), lo, hi) for x, y in zip(la, lb)], w)
        if op == 'subclampedsigned':
            return unlanes([sat(sext(x, w) - sext(y, w), lo, hi) for x, y in zip(la, lb)], w)
        if op == 'magnitude':
            return unlanes([abs(sext(y, w)) for y in lb], w)
        if op == 'extend':
            half = len(lb) // 2
            return unlanes([sext(y, w) & mask(2 * w) for y in lb[:half]], 2 * w)
        raise ValueError(op)

    def float_op(self, op, n, dst, a, b):
        la, lb = lanes(a, n), lanes(b, n)
        fa = [bits_to_float(x, n) for x in la]
        fb = [bits_to_float(y, n) for y in lb]
        full = mask(n)
        if op in ('eq', 'lt', 'le', 'ne'):
            out = []
            for x, y in zip(fa, fb):
                if op == 'eq':
                    t = x == y
                elif op == 'lt':
                    t = x < y
                elif op == 'le':
                    t = x <= y
                else:
                    t = x != y
                out.append(full if t else 0)
            self.m.x[dst] = unlanes(out, n)
            self.m.nan.pop(dst, None)
            return
        if op in ('min', 'max'):
            out = []
            for x, y, bx, by in zip(fa, fb, la, lb):
                if op == 'min':
                    out.append(bx if x < y else by)
                else:
                    out.append(bx if x > y else by)
            self.m.x[dst] = unlanes(out, n)
            self.m.nan.pop(dst, None)
            return
        if op in ('sqrt', 'trunc', 'floor', 'ceil', 'round', 'roundeven'):
            res = []
            for y in fb:
                if op == 'sqrt':
                    res.append(fsqrt(y))
                else:
                    res.append(fround(op, y))
            self.put_floats(dst, res, n)
            return
        res = []
        for x, y in zip(fa, fb):
            if op == 'add':
                res.append(fadd(x, y))
            elif op == 'sub':
                res.append(fadd(x, -y))
            elif op == 'mul':
                res.append(fmul(x, y))
            else:
                res.append(fdiv(x, y))
        self.put_floats(dst, res, n)

    def packed(self, op, dst, a, b):
        m = self.m
        m.nan.pop(dst, None)
        if op in ('packsswb', 'packssdw', 'packuswb', 'packusdw'):
            src_w = 16 if op.endswith('wb') else 32
            out_w = src_w // 2
            signed_out = op.startswith('packss')
            lo, hi = (-(1 << (out_w - 1)), (1 << (out_w - 1)) - 1) if signed_out else (0, (1 << out_w) - 1)
            vals = [sext(x, src_w) for x in lanes(a, src_w)] + [sext(x, src_w) for x in lanes(b, src_w)]
            m.x[dst] = unlanes([sat(v, lo, hi) for v in vals], out_w)
        elif op in ('andps', 'andnps', 'orps', 'xorps'):
            # On the whole register, and `andn` complements its first operand.
            if op == 'andps':
                m.x[dst] = a & b
            elif op == 'andnps':
                m.x[dst] = ~a & b & mask(128)
            elif op == 'orps':
                m.x[dst] = a | b
            else:
                m.x[dst] = a ^ b
        elif op == 'pshufb':
            data, ctrl = lanes(a, 8), lanes(b, 8)
            m.x[dst] = unlanes([0 if c & 0x80 else data[c & 15] for c in ctrl], 8)
        elif op == 'pmulhuw':
            m.x[dst] = unlanes([(x * y) >> 16 for x, y in zip(lanes(a, 16), lanes(b, 16))], 16)
        elif op == 'pmulhw':
            m.x[dst] = unlanes([(sext(x, 16) * sext(y, 16)) >> 16 for x, y in zip(lanes(a, 16), lanes(b, 16))], 16)
        elif op == 'pmuludq':
            m.x[dst] = unlanes([(x & mask(32)) * (y & mask(32)) for x, y in zip(lanes(a, 64), lanes(b, 64))], 64)
        elif op == 'pmuldq':
            m.x[dst] = unlanes([sext(x, 32) * sext(y, 32) for x, y in zip(lanes(a, 64), lanes(b, 64))], 64)
        elif op == 'pmaddwd':
            la, lb = lanes(a, 16), lanes(b, 16)
            m.x[dst] = unlanes([sext(la[2 * i], 16) * sext(lb[2 * i], 16) + sext(la[2 * i + 1], 16) * sext(lb[2 * i + 1], 16)
                                for i in range(4)], 32)
        elif op == 'pmaddubsw':
            la, lb = lanes(a, 8), lanes(b, 8)
            m.x[dst] = unlanes([sat(la[2 * i] * sext(lb[2 * i], 8) + la[2 * i + 1] * sext(lb[2 * i + 1], 8), -32768, 32767)
                                for i in range(8)], 16)
        elif op == 'psadbw':
            la, lb = lanes(a, 8), lanes(b, 8)
            m.x[dst] = unlanes([sum(abs(la[8 * h + i] - lb[8 * h + i]) for i in range(8)) for h in range(2)], 64)
        elif op == 'cvtdq2ps':
            res = [(float_to_bits(float(sext(x, 32)), 32),) for x in lanes(b, 32)]
            self.put_floats(dst, res, 32)
        elif op == 'cvttps2dq':
            m.x[dst] = unlanes([cvtt32(bits_to_float(x, 32)) for x in lanes(b, 32)], 32)
        elif op == 'cvtps2pd':
            res = [bits_to_float(x, 32) for x in lanes(b, 32)[:2]]
            self.put_floats(dst, res, 64)
        elif op == 'cvtpd2ps':
            res = [bits_to_float(x, 64) for x in lanes(b, 64)] + [(0,), (0,)]
            self.put_floats(dst, res, 32)
        elif op == 'cvtdq2pd':
            res = [float(sext(x, 32)) for x in lanes(b, 32)[:2]]
            self.put_floats(dst, res, 64)
        elif op == 'cvttpd2dq':
            m.x[dst] = unlanes([cvtt32(bits_to_float(x, 64)) for x in lanes(b, 64)], 32)
        else:
            raise ValueError(op)

    def shift_lanes(self, op, w, dst, src, count):
        w = width_bits(w)
        out = []
        for x in lanes(self.m.x[src], w):
            if op == 'shl':
                out.append((x << count) & mask(w) if count < w else 0)
            elif op == 'shr':
                out.append(x >> count if count < w else 0)
            else:
                out.append((sext(x, w) >> min(count, w - 1)) & mask(w))
        self.m.x[dst] = unlanes(out, w)
        self.m.nan.pop(dst, None)

    def pshufd(self, dst, src, order):
        ls = lanes(self.m.x[src], 32)
        self.m.x[dst] = unlanes([ls[(order >> (2 * i)) & 3] for i in range(4)], 32)
        self.m.nan.pop(dst, None)

    def signs(self, w, dst, src):
        w = width_bits(w)
        v = 0
        for i, x in enumerate(lanes(self.m.x[src], w)):
            v |= (x >> (w - 1)) << i
        self.m.r[dst] = v

    def mix(self, f, dst, first, b):
        m = self.m
        a, d = m.x[first], m.x[dst]
        if f == 'tops':
            lf, lb, ld = lanes(a, 8), lanes(b, 8), lanes(d, 8)
            m.x[dst] = unlanes([y if dd & 0x80 else x for x, y, dd in zip(lf, lb, ld)], 8)
            m.nan.pop(dst, None)
            return
        n = 32 if f == 'singles' else 64
        res = []
        for x, y, z in zip(lanes(a, n), lanes(b, n), lanes(d, n)):
            fx, fy, fz = bits_to_float(x, n), bits_to_float(y, n), bits_to_float(z, n)
            res.append(fma(fx, fy, fz))
        self.put_floats(dst, res, n)
