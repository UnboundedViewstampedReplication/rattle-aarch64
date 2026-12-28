# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""The cases for `x64_lower`, from `run.sh`. Each section is one program that is built and run, and prints a
line of what came of it. The first argument names the sections to run, if there is one."""
import itertools
import os
import random
import struct
import sys

import harness
from harness import *

SEED = int(os.environ.get('SEED', '11'))
random.seed(SEED)

PTR, IDX = 6, 3      # rsi holds a base, rbx an index
SRC, DST = 8, 0      # the registers that arithmetic reads and writes
OUT = [9, 10, 11, 12, 13, 14, 15, 2, 1]
CONDS14 = [c for c in CONDS if c not in ('p', 'np')]


def R(n):
    return ('r', n)


def B(base, disp):
    return ('b', base, disp)


def X(base, index, scale, disp):
    return ('x', base, index, scale, disp)


def S(index, scale, disp):
    return ('s', index, scale, disp)


def I(bits, v):
    return ('i', bits, v if bits == 64 else v & mask(bits))


def upd(d, e):
    out = dict(d)
    out.update(e)
    return out


def bits_of(w):
    return int(w[1:])


def junk(v, bits):
    """The number with garbage above its width."""
    return v if bits >= 64 else (rnd() & ~mask(bits) & M64) | v


def interesting(bits):
    m = mask(bits)
    return [0, 1, 2, 3, m >> 1, (m >> 1) + 1, m, m - 1, 0x5555555555555555 & m, 0xAAAAAAAAAAAAAAAA & m, 0x80, 0x7F]


def pairs(bits, n=8):
    vs = [v & mask(bits) for v in interesting(bits)]
    out = [(0, 0), (1, 1), (mask(bits), 1), (0, mask(bits)), (mask(bits) >> 1, 1), ((mask(bits) >> 1) + 1, 1)]
    combos = list(itertools.product(vs, vs))
    random.shuffle(combos)
    out += combos[:n - 2]
    for _ in range(3):
        out.append((rnd() & mask(bits), rnd() & mask(bits)))
    return out


def two(bits, a=DST, b=SRC, **more):
    """Initial values for two registers."""
    out = []
    for x, y in pairs(bits):
        d = {a: junk(x, bits), b: junk(y, bits)}
        d.update(more)
        out.append(d)
    return out


def pointers(mem):
    """The registers that make a memory operand name a place in the memory, a few ways."""
    out = []
    if mem[0] == 'b':
        for rel in (0, 16, 4096):
            out.append({mem[1]: MID + rel})
    elif mem[0] == 'x':
        for rel, i in ((0, 0), (16, 3), (4096, 5), (0, -1)):
            out.append({mem[1]: MID + rel, mem[2]: i})
    else:
        scale = mem[2]
        for j in (0, 1, 7, -3):
            out.append({mem[1]: (MID // scale + j) & M64})
    return out


def with_ptrs(mem, inits):
    """Each initial value, with each of the ways that the memory operand may be set."""
    ps = pointers(mem)
    out = []
    for k, d in enumerate(inits):
        e = dict(d)
        e.update(ps[k % len(ps)])
        out.append(e)
    return out


def mems():
    out = [B(PTR, 0), B(PTR, 8), B(PTR, 4088), B(PTR, 4096), B(PTR, 4097), B(PTR, -8), B(PTR, -256), B(PTR, -257),
           B(PTR, 100000), B(PTR, -100000), B(PTR, 1 << 20), B(PTR, 3), B(PTR, 32768), B(PTR, 32760)]
    for s in (1, 2, 4, 8):
        out += [X(PTR, IDX, s, 0), X(PTR, IDX, s, 16), X(PTR, IDX, s, -4096), X(PTR, IDX, s, 100000)]
    for s in (1, 2, 4, 8):
        out += [S(IDX, s, 0), S(IDX, s, 24), S(IDX, s, -200000)]
    return out


def few_mems():
    return [B(PTR, 0), B(PTR, 4104), B(PTR, -300), B(PTR, 70000), X(PTR, IDX, 4, 8), X(PTR, IDX, 1, 0),
            X(PTR, IDX, 8, 100000), S(IDX, 8, 16), S(IDX, 2, 0)]


def tag(name):
    return name


SECTIONS = {}


def section(f):
    SECTIONS[f.__name__] = f
    return f


# ---- moves

@section
def moves():
    cs = []
    for s in ('s64', 's32'):
        for src in [R(8), R(RSP)]:
            cs.append(Case(f'mov {s} rax <- {src}', [('mov', s, DST, src)], [{8: v, DST: rnd()} for v in interesting(64)], 'accept'))
        for m in mems():
            cs.append(Case(f'mov {s} rax <- {m}', [('mov', s, DST, m)], with_ptrs(m, [{DST: rnd()}] * 8), 'accept'))
        cs.append(Case(f'mov {s} rsp <- r8', [('mov', s, RSP, R(8))], [{8: SP0 + 64 * k} for k in range(4)], 'accept'))
        cs.append(Case(f'mov {s} rsp <- [rsi]', [('mov', s, RSP, B(PTR, 8))], [{PTR: MID + 8 * k} for k in range(4)], 'accept'))
    consts = interesting(64) + [rnd() for _ in range(30)]
    consts += [(0xFFFF << (16 * i)) | (rnd() & ~(0xFFFF << (16 * i)) & M64) for i in range(4)]
    consts += [M64 ^ (0xFFFF << (16 * i)) for i in range(4)] + [M64 ^ (0xABCD << (16 * i)) for i in range(4)]
    for v in consts:
        cs.append(Case(f'const {v:#x}', [('const', DST, v), ('const', RSP, v)], [{}], 'accept'))
    for w in ('w8', 'w16', 'w32', 'w64'):
        for m in mems():
            cs.append(Case(f'store {w} {m}', [('store', w, m, 8)], with_ptrs(m, [{8: v} for v in (0, M64, rnd(), 0x1122334455667788)]), 'accept'))
    cs.append(Case('store from rsp', [('store', 'w64', B(PTR, 8), RSP)], [{PTR: MID}], 'accept'))
    for bits in (8, 16, 32, 64):
        for v in (0, 1, -1, 127, -128, 255, 0x7FFF, -0x8000, 0x7FFFFFFF, -0x80000000 + 1, 0x12345678):
            if bits == 8 and not -128 <= v <= 255:
                continue
            if bits == 16 and not -32768 <= v <= 65535:
                continue
            for m in few_mems():
                cs.append(Case(f'storeimm {bits} {v} {m}', [('storeimm', m, I(bits, v))], with_ptrs(m, [{}] * 3), 'accept'))
    for n in ('n8', 'n16'):
        for m in mems()[:30]:
            cs.append(Case(f'movzx {n} {m}', [('movzx', n, DST, m)], with_ptrs(m, [{DST: rnd()}] * 4), 'accept'))
            for s in ('s32', 's64'):
                cs.append(Case(f'movsx {n} {s} {m}', [('movsx', n, s, DST, m)], with_ptrs(m, [{DST: rnd()}] * 4), 'accept'))
        cs.append(Case(f'movzx {n} reg', [('movzx', n, DST, R(8))], [{8: v} for v in interesting(64)], 'accept'))
        for s in ('s32', 's64'):
            cs.append(Case(f'movsx {n} {s} reg', [('movsx', n, s, DST, R(8))], [{8: v} for v in interesting(64)], 'accept'))
    for m in mems()[:30]:
        cs.append(Case(f'movsxd {m}', [('movsxd', DST, m)], with_ptrs(m, [{DST: rnd()}] * 4), 'accept'))
    cs.append(Case('movsxd reg', [('movsxd', DST, R(8))], [{8: v} for v in interesting(64)], 'accept'))
    for s in ('s64', 's32'):
        for m in mems():
            cs.append(Case(f'lea {s} {m}', [('lea', s, DST, m)], with_ptrs(m, [{DST: rnd()}] * 4), 'accept'))
        for d in (0, 1, -1, 4095, 4096, 4097, -4096, 0xFFF000, 0x1000000, 0x1000001, -0x1000000, 0x7FFFFFFF, -0x80000000):
            cs.append(Case(f'lea {s} rsp {d}', [('lea', s, RSP, B(RSP, d))] if s == 's64' else [('lea', s, DST, B(RSP, d))],
                           [{}], 'accept'))
            cs.append(Case(f'lea {s} [rsp+{d}]', [('lea', s, DST, B(RSP, d))], [{}], 'accept'))
    cs.append(Case('prefetch', [('prefetch', B(PTR, 8)), ('const', DST, 5)], [{PTR: MID}], 'accept'))
    # A register that the processor doesn't have is refused wherever it is named.
    for ops in ([('mov', 's64', 16, R(1))], [('mov', 's64', 1, R(17))], [('const', 31, 1)], [('store', 'w64', B(20, 0), 1)],
                [('store', 'w64', X(6, 40, 2, 0), 1)], [('alu', 'add', 'w32', 16, R(1))],
                [('lea', 's64', 1, S(30, 4, 8))], [('shift', 'shl', 's64', R(16), 3)], [('set', 'e', R(16))],
                [('wide', 'mul', 's64', R(18))], [('bit', 'test', 's64', 1, 19)]):
        cs.append(Case(f'register past 15 {ops[0][0]}', ops, [{}], 'refuse'))
    return cs


# ---- arithmetic on two operands

def imm_values(bits):
    vs = [0, 1, 2, 5, 0x7F, -1, -2, -5, -128, 0x55, 0xAA]
    if bits >= 16:
        vs += [4095, 4096, 4097, 0x7FFF, -0x8000, 0x1234, -4095, -4096, -4097]
    if bits >= 32:
        vs += [0xFFF000, 0x1000000, 0x1000001, 0x7FFFFFFF, -0x7FFFFFFF, 0x12345678, -0xFFF000, 0xFFFFFF, 0x7FF000]
    lo, hi = -(1 << (bits - 1)), (1 << (bits - 1)) - 1
    if bits == 64:
        lo, hi = -(1 << 31), (1 << 31) - 1
    return [v for v in vs if lo <= v <= hi]


OPS8 = ['add', 'or', 'and', 'sub', 'xor', 'cmp', 'adc', 'sbb']
LOGIC = ('and', 'or', 'xor')


def alu_forms(op, w):
    """The forms of an instruction of two operands, as (label, ops, inits, operand-memory)."""
    bits = bits_of(w)
    out = []
    out.append(('rr', [('alu', op, w, DST, R(SRC))], two(bits), None))
    for m in few_mems()[::2]:
        out.append((f'rm {m}', [('alu', op, w, DST, m)], with_ptrs(m, two(bits)), m))
        out.append((f'mr {m}', [('aluto', op, w, m, SRC)], with_ptrs(m, two(bits)), m))
    out.append(('rr2', [('aluto', op, w, R(DST), SRC)], two(bits), None))
    ivals = imm_values(bits)
    inits = [{DST: junk(x, bits)} for x, _ in pairs(bits)]
    for v in ivals[::2]:
        out.append((f'ri {v}', [('aluimm', op, R(DST), I(bits, v))], inits, None))
    for m in few_mems()[:4]:
        for v in ivals[::5]:
            out.append((f'mi {m} {v}', [('aluimm', op, m, I(bits, v))], with_ptrs(m, inits), m))
    return out


@section
def alu():
    cs = []
    for op in OPS8:
        for w in ('w64', 'w32', 'w16', 'w8'):
            bits = bits_of(w)
            for k, (label, ops, inits, m) in enumerate(alu_forms(op, w)):
                for c in (('b', 'le') if label.startswith('rr') else (('b', 'le')[k % 2],)):
                    carry_first = []
                    if op in ('adc', 'sbb'):
                        # the carry comes from a compare of two registers, which the case sets
                        carry_first = [('alu', 'sub' if op == 'sbb' else 'add', 'w64', 12, R(13))]
                    full = carry_first + ops + [('set', c, R(9))]
                    ii = [upd(d, {12: rnd(), 13: rnd()}) for d in inits]
                    must = 'accept'
                    if op in ('adc', 'sbb') and bits < 32:
                        must = 'refuse'
                    cs.append(Case(f'{op} {w} {label} ; set {c}', full, ii, must))
    return cs


@section
def tests():
    """Each state of the flags, with each test of them."""
    cs = []
    producers = []
    for op in ('add', 'adc', 'sub', 'sbb', 'cmp', 'and', 'or', 'xor'):
        for w in ('w64', 'w32', 'w8'):
            producers.append(([('alu', op, w, DST, R(SRC))], w, op))
    producers.append(([('test', 'w64', R(DST), SRC)], 'w64', 'test'))
    producers.append(([('test', 'w32', R(DST), SRC)], 'w32', 'test'))
    producers.append(([('test', 'w16', R(DST), SRC)], 'w16', 'test'))
    producers.append(([('testimm', R(DST), I(8, 0x80))], 'w8', 'testimm'))
    producers.append(([('testimm', R(DST), I(32, 0x40))], 'w32', 'testimm'))
    producers.append(([('testimm', R(DST), I(64, -2))], 'w64', 'testimm'))
    for w in ('w64', 'w32', 'w16', 'w8'):
        producers.append(([('unary', 'neg', w, R(DST))], w, 'neg'))
        producers.append(([('unary', 'inc', w, R(DST))], w, 'inc'))
        producers.append(([('unary', 'dec', w, R(DST))], w, 'dec'))
    producers.append(([('three', 'andn', 's64', DST, R(SRC), 3)], 'w64', 'andn'))
    producers.append(([('three', 'andn', 's32', DST, R(SRC), 3)], 'w32', 'andn'))
    for pre, w, name in producers:
        bits = bits_of(w)
        carry = []
        if name in ('adc', 'sbb'):
            carry = [('alu', 'add' if name == 'adc' else 'sub', 'w64', 12, R(13))]
        for c in CONDS14:
            ops = carry + pre + [('set', c, R(9))]
            inits = [upd(d, {12: rnd(), 13: rnd(), 3: rnd()}) for d in two(bits)]
            must = 'accept'
            if name in ('inc', 'dec') and c in ('b', 'ae', 'be', 'a'):
                must = 'refuse'
            if name in ('adc', 'sbb') and bits < 32:
                must = None
            cs.append(Case(f'{name} {w} ; set {c}', ops, inits, must))
        for c in ('p', 'np'):
            ops = carry + pre + [('set', c, R(9))]
            cs.append(Case(f'{name} {w} ; set {c}', ops, [upd(d, {12: rnd(), 13: rnd(), 3: rnd()}) for d in two(bits)], 'refuse'))
    return cs


@section
def carries():
    cs = []
    firsts = [
        ('add', [('alu', 'add', 'w64', 12, R(13))], 'accept'),
        ('sub', [('alu', 'sub', 'w64', 12, R(13))], 'accept'),
        ('cmp', [('alu', 'cmp', 'w64', 12, R(13))], 'accept'),
        ('add32', [('alu', 'add', 'w32', 12, R(13))], 'accept'),
        ('cmp32', [('alu', 'cmp', 'w32', 12, R(13))], 'accept'),
        ('and', [('alu', 'and', 'w64', 12, R(13))], 'accept'),
        ('test', [('test', 'w64', R(12), 13)], 'accept'),
        ('neg', [('unary', 'neg', 'w64', R(12))], 'accept'),
        ('bt', [('bit', 'test', 's64', 12, 13)], 'accept'),
        ('imul', [('imul', 's64', 12, R(13))], 'accept'),
        ('mul', [('wide', 'mul', 's64', R(13))], 'accept'),
        ('xor~', [('~alu', 'xor', 'w64', 12, R(13))], 'refuse'),
        ('inc', [('alu', 'add', 'w64', 12, R(13)), ('unary', 'inc', 'w64', R(12))], 'refuse'),
        ('shl', [('shift', 'shl', 's64', R(12), 3)], 'refuse'),
        ('none', [], 'refuse'),
    ]
    for name, first, must in firsts:
        for second in ('adc', 'sbb'):
            for w in ('w64', 'w32'):
                srcs = [('r', 8), I(32 if w == 'w32' else 64, 0), I(32 if w == 'w32' else 64, -1),
                        I(32 if w == 'w32' else 64, 0x12345678), B(PTR, 8), X(PTR, IDX, 8, 16)]
                for s in srcs:
                    if s[0] == 'i':
                        tail = [('aluimm', second, R(DST), s)]
                    else:
                        tail = [('alu', second, w, DST, s)]
                    for c in ('b', 'be', 'l'):
                        ops = first + tail + [('set', c, R(9))]
                        inits = []
                        for _ in range(10):
                            inits.append({12: random.choice([0, 1, M64, 1 << 63, rnd()]),
                                          13: random.choice([0, 1, M64, 1 << 63, rnd()]),
                                          DST: random.choice([0, 1, M64, 1 << 63, rnd()]),
                                          8: random.choice([0, 1, M64, 1 << 63, rnd()])})
                        if s[0] in 'bx':
                            inits = with_ptrs(s, inits)
                        cs.append(Case(f'{name} ; {second} {w} {s} ; set {c}', ops, inits, must))
    return cs


@section
def stack():
    cs = []
    for op in ('add', 'sub'):
        for v in (0, 1, 8, 16, 4095, 4096, 4104, 8192, 0x1000, 0xFFF000, 0x1000000, 0x1000001, 0x7FFFFFFF, -8, -4096, -0x1000001):
            for wanted in ('', '~'):
                cs.append(Case(f'{wanted}{op} rsp {v}', [(wanted + 'aluimm', op, R(RSP), I(64, v))], [{}], 'accept'))
        for wanted in ('', '~'):
            cs.append(Case(f'{wanted}{op} rsp r8', [(wanted + 'alu', op, 'w64', RSP, R(8))], [{8: v} for v in (0, 16, 4096, 1 << 30)], 'accept'))
            cs.append(Case(f'{wanted}{op} rsp r8 aluto', [(wanted + 'aluto', op, 'w64', R(RSP), 8)], [{8: v} for v in (0, 16, 4096, 1 << 30)], 'accept'))
    for c in CONDS14:
        cs.append(Case(f'sub rsp 16 ; set {c}', [('aluimm', 'sub', R(RSP), I(64, 16)), ('set', c, R(9))], [{}], 'accept'))
        cs.append(Case(f'cmp rsp r8 ; set {c}', [('alu', 'cmp', 'w64', RSP, R(8)), ('set', c, R(9))],
                       [{8: SP0 + d} for d in (0, 1, -1, 4096, -4096, 1 << 40)], 'accept'))
    for v in (0, 100, 4096, -1):
        cs.append(Case(f'cmp rsp {v}', [('aluimm', 'cmp', R(RSP), I(64, v)), ('set', 'l', R(9)), ('set', 'b', R(10))], [{}], 'accept'))
    cs.append(Case('mov rax rsp ; add rax 8', [('mov', 's64', DST, R(RSP)), ('aluimm', 'add', R(DST), I(64, 8))], [{}], 'accept'))
    cs.append(Case('add rax rsp', [('alu', 'add', 'w64', DST, R(RSP))], [{}], 'accept'))
    cs.append(Case('rsp memory', [('store', 'w64', B(RSP, 8), 8), ('mov', 's64', DST, B(RSP, 8))], [{}], 'accept'))
    return cs


# ---- one operand

@section
def unary():
    cs = []
    for op in ('not', 'neg', 'inc', 'dec', 'swap'):
        for w in ('w64', 'w32', 'w16', 'w8'):
            bits = bits_of(w)
            if op == 'swap' and bits < 32:
                continue
            inits = [{DST: junk(v & mask(bits), bits)} for v in interesting(bits)] + [{DST: rnd()} for _ in range(4)]
            cs.append(Case(f'{op} {w} reg', [('unary', op, w, R(DST)), ('set', 'b', R(9)), ('set', 'l', R(10))] if op not in ('not', 'swap') else [('unary', op, w, R(DST))],
                           inits, None if op in ('inc', 'dec') else 'accept'))
            if op == 'swap':
                continue
            for m in few_mems():
                ii = with_ptrs(m, [{} for _ in range(6)])
                cs.append(Case(f'{op} {w} {m}', [('unary', op, w, m), ('set', 'e', R(9)), ('set', 'g', R(10))] if op != 'not' else [('unary', op, w, m)],
                               ii, 'accept'))
    return cs


@section
def shifts():
    cs = []
    counts = [0, 1, 2, 3, 7, 8, 15, 16, 31, 32, 33, 63, 64, 65, 255]
    for op in ('shl', 'shr', 'sar', 'rol'):
        for s in ('s64', 's32'):
            for n in counts:
                inits = [{DST: v} for v in interesting(64)] + [{DST: rnd()} for _ in range(6)]
                for flags in ('', '~'):
                    ops = [(flags + 'shift', op, s, R(DST), n)]
                    cs.append(Case(f'{flags}shift {op} {s} {n}', ops, inits, 'accept'))
                if op != 'rol':
                    for c in ('e', 'ne', 's', 'ns'):
                        cs.append(Case(f'shift {op} {s} {n} ; set {c}', [('shift', op, s, R(DST), n), ('set', c, R(9))], inits, 'accept' if n % (64 if s == 's64' else 32) else None))
            for m in few_mems()[:5]:
                for n in (1, 5, 33):
                    cs.append(Case(f'shift {op} {s} {m} {n}', [('shift', op, s, m, n), ('set', 'e', R(9))] if op != 'rol' else [('shift', op, s, m, n)],
                                   with_ptrs(m, [{} for _ in range(6)]), 'accept'))
            for cnt in (0, 1, 2, 31, 32, 63, 64, 100, 255):
                cs.append(Case(f'shiftcl {op} {s} cl={cnt}', [('shiftcl', op, s, R(DST))], [{1: cnt, DST: v} for v in interesting(64)], 'accept'))
            for m in few_mems()[:3]:
                cs.append(Case(f'shiftcl {op} {s} {m}', [('shiftcl', op, s, m)], with_ptrs(m, [{1: c} for c in (0, 1, 5, 33, 64)]), 'accept'))
            cs.append(Case(f'shiftcl {op} {s} rcx', [('shiftcl', op, s, R(1))], [{1: c} for c in (0, 1, 5, 33, 64)], 'accept'))
    for s in ('s64', 's32'):
        for n in (0, 1, 7, 31, 32, 63):
            cs.append(Case(f'rorx {s} {n}', [('rorx', s, DST, R(8), n)], [{8: v} for v in interesting(64)], 'accept'))
        for m in few_mems()[:4]:
            cs.append(Case(f'rorx {s} {m}', [('rorx', s, DST, m, 5)], with_ptrs(m, [{} for _ in range(4)]), 'accept'))
        for op in ('shlx', 'shrx', 'sarx'):
            for by in (0, 1, 31, 32, 63, 64, 200):
                cs.append(Case(f'{op} {s} by {by}', [('three', op, s, DST, R(8), 3)], [{8: v, 3: by} for v in interesting(64)], 'accept'))
            cs.append(Case(f'{op} {s} mem', [('three', op, s, DST, B(PTR, 8), 3)], with_ptrs(B(PTR, 8), [{3: b} for b in (0, 3, 40)]), 'accept'))
        cs.append(Case(f'andn {s}', [('three', 'andn', s, DST, R(8), 3)], two(64, 8, 3), 'accept'))
        cs.append(Case(f'andn {s} mem', [('three', 'andn', s, DST, B(PTR, 8), 3)], with_ptrs(B(PTR, 8), [{3: b} for b in (0, 3, M64)]), 'accept'))
        for op in ('pdep', 'pext'):
            cs.append(Case(f'{op} {s}', [('three', op, s, DST, R(8), 3)], two(64, 8, 3), 'accept'))
            cs.append(Case(f'{op} {s} mem', [('three', op, s, DST, B(PTR, 8), 3)], with_ptrs(B(PTR, 8), [{3: b} for b in (0, 5, M64)]), 'accept'))
            cs.append(Case(f'{op} {s} dst=mask', [('three', op, s, 8, R(8), 3)], two(64, 8, 3), 'accept'))
            cs.append(Case(f'{op} {s} dst=value', [('three', op, s, 3, R(8), 3)], two(64, 8, 3), 'accept'))
    return cs


@section
def counts():
    cs = []
    for s in ('s64', 's32'):
        for op in ('popcnt', 'lzcnt', 'tzcnt', 'blsi', 'blsr'):
            inits = [{8: v} for v in interesting(64)] + [{8: 1 << k} for k in (0, 5, 31, 32, 63)] + [{8: rnd()} for _ in range(8)]
            cs.append(Case(f'{op} {s}', [('bits', op, s, DST, R(8))], inits, 'accept'))
            cs.append(Case(f'{op} {s} dst=src', [('bits', op, s, 8, R(8))], inits, 'accept'))
            for c in (['e', 'ne'] + (['s', 'ns'] if op in ('popcnt', 'blsi', 'blsr') else [])):
                # `lzcnt` and `tzcnt` leave no flags behind, so a test of one is refused.
                must = 'refuse' if op in ('lzcnt', 'tzcnt') else 'accept'
                cs.append(Case(f'{op} {s} ; set {c}', [('bits', op, s, DST, R(8)), ('set', c, R(9))], inits, must))
            cs.append(Case(f'~{op} {s} ; set e', [('~bits', op, s, DST, R(8)), ('set', 'e', R(9))], inits, 'refuse'))
            if op in ('blsi', 'blsr', 'tzcnt', 'lzcnt'):
                cs.append(Case(f'{op} {s} ; set b', [('bits', op, s, DST, R(8)), ('set', 'b', R(9))], inits, 'refuse'))
            cs.append(Case(f'{op} {s} mem', [('bits', op, s, DST, B(PTR, 8))], with_ptrs(B(PTR, 8), [{} for _ in range(6)]), 'accept'))
    for s in ('s64', 's32'):
        for op in ('test', 'set', 'flip'):
            for at in (0, 1, 5, 31, 32, 33, 63, 64, 100):
                inits = [{DST: v, 3: at} for v in interesting(64)] + [{DST: rnd(), 3: at} for _ in range(4)]
                for c in ('b', 'ae'):
                    cs.append(Case(f'bt {op} {s} at {at} ; set {c}', [('bit', op, s, DST, 3), ('set', c, R(9))], inits, 'accept'))
        cs.append(Case(f'bt {s} ; adc', [('bit', 'test', s, DST, 3), ('alu', 'adc', 'w64', 8, R(10))], [{DST: rnd(), 3: k} for k in range(8)], 'accept'))
    return cs


# ---- products and quotients

@section
def products():
    cs = []
    sizes = (('s64', 64), ('s32', 32))
    for s, bits in sizes:
        inits = [{DST: junk(a, bits), 8: junk(b, bits)} for a, b in pairs(bits)]
        for c in ('o', 'no', 'b', 'ae'):
            cs.append(Case(f'imul {s} ; set {c}', [('imul', s, DST, R(8)), ('set', c, R(9))], inits, 'accept'))
            cs.append(Case(f'imul {s} dst=src ; set {c}', [('imul', s, 8, R(8)), ('set', c, R(9))], inits, 'accept'))
        cs.append(Case(f'~imul {s}', [('~imul', s, DST, R(8))], inits, 'accept'))
        cs.append(Case(f'~imul {s} ; set o', [('~imul', s, DST, R(8)), ('set', 'o', R(9))], inits, 'refuse'))
        for c in ('e', 'l', 'be'):
            cs.append(Case(f'imul {s} ; set {c}', [('imul', s, DST, R(8)), ('set', c, R(9))], inits, 'refuse'))
        for m in few_mems()[:5]:
            cs.append(Case(f'imul {s} {m}', [('imul', s, DST, m), ('set', 'o', R(9))], with_ptrs(m, inits), 'accept'))
        for v in (0, 1, -1, 3, -7, 100000, 0x12345678, -0x12345678, 0x7FFFFFFF, -0x80000000):
            cs.append(Case(f'imulimm {s} {v}', [('imulimm', s, DST, R(8), v), ('set', 'o', R(9))], inits, 'accept'))
            cs.append(Case(f'~imulimm {s} {v}', [('~imulimm', s, DST, R(8), v)], inits, 'accept'))
            cs.append(Case(f'imulimm {s} {v} mem', [('imulimm', s, DST, B(PTR, 8), v), ('set', 'b', R(9))], with_ptrs(B(PTR, 8), inits), 'accept'))
        for op in ('mul', 'imul'):
            winit = [{0: junk(a, bits), 8: junk(b, bits), 2: rnd()} for a, b in pairs(bits)]
            for c in ('o', 'no', 'b', 'ae'):
                cs.append(Case(f'wide {op} {s} ; set {c}', [('wide', op, s, R(8)), ('set', c, R(9))], winit, 'accept'))
            cs.append(Case(f'wide {op} {s} src=rax', [('wide', op, s, R(0))], winit, 'accept'))
            cs.append(Case(f'wide {op} {s} src=rdx', [('wide', op, s, R(2))], winit, 'accept'))
            cs.append(Case(f'wide {op} {s} mem', [('wide', op, s, B(PTR, 8))], with_ptrs(B(PTR, 8), winit), 'accept'))
            cs.append(Case(f'~wide {op} {s} ; set o', [('~wide', op, s, R(8)), ('set', 'o', R(9))], winit, 'refuse'))
        cs.append(Case(f'cdq {s}', [('cdq', s)], [{0: v} for v in interesting(64)] + [{0: rnd()} for _ in range(6)], 'accept'))
        for h in ('rdx', 'other'):
            high, low = (2, 9) if h == 'rdx' else (10, 9)
            cs.append(Case(f'mulx {s} {high},{low}', [('mulx', s, high, low, R(8))], [{2: junk(a, bits), 8: junk(b, bits)} for a, b in pairs(bits)], 'accept'))
        cs.append(Case(f'mulx {s} same', [('mulx', s, 9, 9, R(8))], [{2: junk(a, bits), 8: junk(b, bits)} for a, b in pairs(bits)], 'accept'))
        cs.append(Case(f'mulx {s} mem', [('mulx', s, 10, 9, B(PTR, 8))], with_ptrs(B(PTR, 8), [{2: junk(a, bits)} for a, _ in pairs(bits)]), 'accept'))
    return cs


@section
def divides():
    cs = []
    for s, bits in (('s64', 64), ('s32', 32)):
        m = mask(bits)
        # a dividend, and a divisor that isn't 0
        udivs = [(7, 2), (0, 5), (m, 1), (m, 3), (m, m), (1 << (bits - 1), 7), (100, 100), (99, 100), (12345678, 1000)]
        sdivs = [(7, 2), (-7, 2), (7, -2), (-7, -2), (0, 5), (1 << (bits - 1), 7), ((1 << (bits - 1)) - 1, -1),
                 (-(1 << (bits - 1)), 2), (5, 1 << (bits - 1)), (-5, 1 << (bits - 1)), (12345678, -1000)]
        for how in ('const', 'xor'):
            zero = [('const', 2, 0)] if how == 'const' else [('alu', 'xor', 'w32', 2, R(2))]
            inits = [{0: junk(a & m, bits) if bits == 64 else (a & m), 8: b & m, 2: rnd()} for a, b in udivs]
            cs.append(Case(f'div {s} ({how})', zero + [('wide', 'div', s, R(8))], inits, 'accept'))
            cs.append(Case(f'div {s} ({how}) by rax', zero + [('wide', 'div', s, R(0))], [{0: v & m, 2: rnd()} for v in (1, 7, m)], 'accept'))
            cs.append(Case(f'div {s} ({how}) mem', zero + [('wide', 'div', s, B(PTR, 8))], with_ptrs(B(PTR, 8), [{0: (a & m)} for a, _ in udivs]), 'accept'))
        # the whole of `rdx:rax`, with `rdx` below the divisor, so that the quotient fits
        def pair(d):
            return {0: junk(random.getrandbits(bits), bits) if bits == 64 else random.getrandbits(bits), 8: d, 2: random.randrange(d)}
        ds = [1, 2, 3, 7, 100, (1 << (bits - 1)) - 1, 1 << (bits - 1), (1 << (bits - 1)) + 1, m - 1, m]
        inits = [pair(d) for d in ds * 3] + [pair(random.getrandbits(bits) | 1) for _ in range(20)]
        inits += [{0: m, 8: d, 2: d - 1} for d in ds]
        cs.append(Case(f'div {s} of a pair', [('wide', 'div', s, R(8))], inits, 'accept'))
        cs.append(Case(f'div {s} of a pair mem', [('wide', 'div', s, B(PTR, 8))], with_ptrs(B(PTR, 8), [{0: rnd() & m, 2: 0}, {0: 5, 2: 2}]), 'accept'))
        cs.append(Case(f'div {s} of a pair by rax', [('wide', 'div', s, R(0))], [{0: v, 2: v - 1} for v in (1, 7, m)], 'accept'))
        cs.append(Case(f'div {s} rax moved', [('const', 2, 0), ('mov', 's64', 0, R(9)), ('wide', 'div', s, R(8))], [{0: 7, 8: 3, 2: 1, 9: 100}], 'accept'))
        cs.append(Case(f'rem {s}', [('const', 2, 0), ('wide', 'div', s, R(8)), ('mov', 's64', 10, R(2)), ('mov', 's64', 11, R(0))], [{0: a & m, 8: b & m} for a, b in udivs], 'accept'))
        inits = [{0: a & m, 8: b & m, 2: rnd()} for a, b in sdivs if not (b & m == m and (a & m) == 1 << (bits - 1))]
        cs.append(Case(f'idiv {s}', [('cdq', s), ('wide', 'idiv', s, R(8))], inits, 'accept'))
        cs.append(Case(f'idiv {s} mem', [('cdq', s), ('wide', 'idiv', s, B(PTR, 8))], with_ptrs(B(PTR, 8), [{0: a & m} for a, _ in sdivs[:6]]), 'accept'))
        cs.append(Case(f'idiv {s} rem', [('cdq', s), ('wide', 'idiv', s, R(8)), ('mov', 's64', 10, R(2))], inits, 'accept'))
        cs.append(Case(f'idiv {s} no cdq', [('wide', 'idiv', s, R(8))], [{0: 7, 8: 3, 2: 0}], 'refuse'))
        cs.append(Case(f'idiv {s} wrong cdq', [('cdq', 's32' if s == 's64' else 's64'), ('wide', 'idiv', s, R(8))], [{0: 7, 8: 3}], 'refuse'))
        cs.append(Case(f'idiv {s} cdq then rax', [('cdq', s), ('const', 0, 5), ('wide', 'idiv', s, R(8))], [{8: 3}], 'refuse'))
        cs.append(Case(f'idiv {s} after join', [('cdq', s), ('mov', 's64', 10, R(2)), ('wide', 'idiv', s, R(8))], [{0: 9, 8: 4}], 'accept'))
    return cs


# ---- choices and branches

@section
def choices():
    cs = []
    firsts = [
        ('cmp', [('alu', 'cmp', 'w64', 12, R(13))]),
        ('add', [('alu', 'add', 'w64', 12, R(13))]),
        ('test', [('test', 'w64', R(12), 13)]),
        ('cmp32', [('alu', 'cmp', 'w32', 12, R(13))]),
        ('cmp8', [('alu', 'cmp', 'w8', 12, R(13))]),
        ('neg', [('unary', 'neg', 'w64', R(12))]),
        ('imul', [('imul', 's64', 12, R(13))]),
    ]
    inits = [{12: a, 13: b} for a, b in pairs(64)]
    for name, first in firsts:
        cs_ = CONDS14
        for c in cs_:
            for zeroed in (False, True):
                pre = [('const', 9, 0)] if zeroed else []
                cs.append(Case(f'{name} ; set {c} (zeroed {zeroed})', pre + first + [('set', c, R(9))], [upd(d, {9: rnd()}) for d in inits]))
            cs.append(Case(f'{name} ; set {c} mem', first + [('set', c, B(PTR, 8))], with_ptrs(B(PTR, 8), inits)))
            for s in ('s64', 's32'):
                cs.append(Case(f'{name} ; cmov {c} {s}', first + [('cmov', c, s, 9, R(10))], [upd(d, {9: rnd(), 10: rnd()}) for d in inits]))
                cs.append(Case(f'{name} ; cmov {c} {s} mem', first + [('cmov', c, s, 9, B(PTR, 8))], with_ptrs(B(PTR, 8), [upd(d, {9: rnd()}) for d in inits])))
            cs.append(Case(f'{name} ; cmov {c} from rsp', first + [('cmov', c, 's64', 9, R(RSP))], [upd(d, {9: rnd()}) for d in inits]))
            cs.append(Case(f'{name} ; cmov {c} into rsp', first + [('cmov', c, 's64', RSP, R(10))], [upd(d, {10: SP0 + 64}) for d in inits]))
            cs.append(Case(f'{name} ; jcc {c}', first + [('jcc', c), ('const', 9, 1234)], [upd(d, {9: rnd()}) for d in inits]))
            cs.append(Case(f'{name} ; jcc {c} ; jcc {c}', first + [('jcc', c), ('const', 9, 1), ('jcc', c)], [upd(d, {9: rnd()}) for d in inits]))
    for c in ('p', 'np'):
        for name, first in firsts[:2]:
            cs.append(Case(f'{name} ; jcc {c}', first + [('jcc', c)], [{}], 'refuse'))
    # a test with no flags
    cs.append(Case('no flags ; set e', [('set', 'e', R(9))], [{}], 'refuse'))
    cs.append(Case('no flags ; jcc e', [('jcc', 'e')], [{}], 'refuse'))
    cs.append(Case('mov keeps flags', [('alu', 'cmp', 'w64', 12, R(13)), ('mov', 's64', 10, R(8)), ('const', 11, 3), ('lea', 's64', 14, B(15, 4)), ('set', 'b', R(9))], inits, 'accept'))
    return cs


@section
def automatic():
    """The flags that nothing reads are not made, and the ones that something reads are, by the backward pass."""
    cs = []
    two64 = [{12: a, 13: b} for a, b in pairs(64)]
    cmp_ = ('alu', 'cmp', 'w64', 12, R(13))
    cases = []
    for first in ([('imul', 's64', 10, R(11))], [('imul', 's32', 10, R(11))], [('shift', 'shl', 's64', R(10), 3)],
                  [('shift', 'sar', 's32', R(10), 5)], [('bits', 'popcnt', 's64', 10, R(11))], [('bits', 'tzcnt', 's32', 10, R(11))],
                  [('alu', 'or', 'w64', 10, R(11))], [('alu', 'xor', 'w32', 10, R(11))], [('wide', 'mul', 's64', R(11))],
                  [('wide', 'imul', 's32', R(11))], [('imulimm', 's64', 10, R(11), 5)], [('aluimm', 'sub', R(RSP), I(64, 4112))]):
        # killed by the compare: the flags of `first` are not wanted
        cs.append(Case(f'auto {first[0][0]} ; cmp ; set', [('auto',)] + first + [cmp_, ('set', 'b', R(9))], two64, 'accept'))
        # read: they are wanted
        for c in ('o', 'e', 'b', 'l'):
            cs.append(Case(f'auto {first[0][0]} ; set {c}', [('auto',)] + first + [('set', c, R(9))], two64, None))
        # read past a mov and a store
        cs.append(Case(f'auto {first[0][0]} ; mov ; set', [('auto',)] + first + [('mov', 's64', 14, R(11)), ('const', 15, 1), ('set', 'e', R(9))], two64, None))
        # read by a jump
        cs.append(Case(f'auto {first[0][0]} ; jcc', [('auto',)] + first + [('jcc', 'e'), ('const', 9, 1)], two64, None))
    # the flags that are wanted give the same code as with every flag wanted
    return cs


@section
def floatflags():
    """What `ucomis` leaves, and each test of it, with every pair of these, NaNs and zeros of both signs among them."""
    cs = []
    for f, s, pack in (('f64', 's64', lambda v: struct.unpack('<Q', struct.pack('<d', v))[0]),
                       ('f32', 's32', lambda v: struct.unpack('<I', struct.pack('<f', v))[0])):
        vals = [0.0, -0.0, 1.0, 2.5, -1.0, float('inf'), -float('inf'), float('nan'), 1e30, -3.0]
        nan_other = pack(float('nan')) ^ 1
        inits = [{8: pack(a), 9: pack(b)} for a in vals for b in vals]
        inits += [{8: nan_other, 9: pack(1.0)}, {8: pack(1.0), 9: nan_other}]
        for c in CONDS:
            ops = [('toxmm', s, 0, 8), ('toxmm', s, 1, 9), ('ucomis', f, 0, 1)]
            cs.append(Case(f'ucomis {f} ; set {c}', ops + [('set', c, R(10))], inits, 'accept'))
            cs.append(Case(f'ucomis {f} ; jcc {c}', ops + [('jcc', c), ('const', 10, 7)], inits, 'accept'))
            cs.append(Case(f'ucomis {f} ; cmov {c}', ops + [('cmov', c, 's64', 10, R(11))], inits, 'accept'))
            cs.append(Case(f'ucomis {f} ; set {c} ; set {c}', ops + [('set', c, R(10)), ('set', c, R(12))], inits, 'accept'))
        cs.append(Case(f'ucomis {f} ; adc', ops + [('alu', 'adc', 'w64', 10, R(11))], inits, 'accept'))
        cs.append(Case(f'ucomis {f} ; sbb', ops + [('alu', 'sbb', 'w64', 10, R(11))], inits, 'accept'))
    return cs


# ---- vectors

TRIPLES = [(0, 1, 2), (8, 9, 10), (1, 1, 2), (2, 1, 2), (3, 3, 3), (9, 12, 8), (15, 0, 14)]


def f32(v):
    return struct.unpack('<I', struct.pack('<f', v))[0]


def f64(v):
    return struct.unpack('<Q', struct.pack('<d', v))[0]


FLOATS = [0.0, -0.0, 1.0, -1.0, 0.5, 1.5, -2.5, 3.5, 2.0 ** 31, -(2.0 ** 31), 2.0 ** 31 - 128, 2.0 ** 31 + 256, 1e30, -1e30,
          1e-40, float('inf'), -float('inf'), float('nan'), 16777216.0, 123456.0, -0.3, 0.3, 2.7, -2.7, 1.0 / 3.0,
          4503599627370496.5, 2147483647.5, -2147483648.5, -2147483649.0, 2147483647.99, 100.25, -7.0]


def lane_values(w):
    m = mask(w)
    return [0, 1, 2, 3, m >> 1, (m >> 1) + 1, m, m - 1, 0x5555555555555555 & m, 0xAAAAAAAAAAAAAAAA & m, 0x7F & m, 0x80 & m,
            0x7FFF & m, 0x8000 & m, 0xFF & m, 0x100 & m, 0xFFFF & m, (0x7FFFFFFF & m), (0x80000000 & m), 0xFFFFFFFF & m]


def int_vector(w):
    vs = lane_values(w)
    n = 128 // w
    return sum(random.choice(vs if random.random() < 0.8 else [rnd() & mask(w)]) << (w * i) for i in range(n))


def float_vector(n, safe=False):
    pool = [v for v in FLOATS if not safe or (v == v and abs(v) < 1e10)]
    pack = f32 if n == 32 else f64
    return sum(pack(random.choice(pool)) << (n * i) for i in range(128 // n))


def vector_cases(name, by, make, count=10, triples=TRIPLES, mem=True, must='accept', extra=None):
    """One case for each triple of registers, and for memory as the second operand. `make()` gives a vector."""
    cs = []
    for t, (d, f, sr) in enumerate(triples):
        inits = []
        for _ in range(count):
            e = {100 + d: make(), 100 + f: make(), 100 + sr: make()}
            # the registers that name one value have it
            if f == sr:
                e[100 + sr] = e[100 + f]
            inits.append(e)
        cs.append(Case(f'{name} v{d} v{f} v{sr}', [('vec', by, d, f, ('v', sr))], inits, must))
    if mem:
        for m in few_mems():
            inits = [{100 + 1: make(), 100 + 0: make()} for _ in range(count)]
            cs.append(Case(f'{name} v0 v1 {m}', [('vec', by, 0, 1, m)], with_ptrs(m, inits), must))
    return cs


@section
def vlanes():
    cs = []
    valid = {'add': (8, 16, 32, 64), 'sub': (8, 16, 32, 64), 'mul': (16, 32), 'eq': (8, 16, 32, 64), 'gt': (8, 16, 32, 64),
             'mins': (8, 16, 32), 'maxs': (8, 16, 32), 'minu': (8, 16, 32), 'maxu': (8, 16, 32),
             'unpacklow': (8, 16, 32, 64), 'unpackhigh': (8, 16, 32, 64), 'addclamped': (8, 16), 'subclamped': (8, 16),
             'addclampedsigned': (8, 16), 'subclampedsigned': (8, 16), 'magnitude': (8, 16, 32), 'extend': (8, 16, 32)}
    for op, ws in valid.items():
        for w in ws:
            cs += vector_cases(f'lanes {op} w{w}', ('lanes', op, f'w{w}'), lambda w=w: int_vector(w), mem=op not in ('extend',))
    # the forms that x86-64 has no instruction for are refused
    for op, w in (('mul', 8), ('mul', 64), ('mins', 64), ('addclamped', 32)):
        cs.append(Case(f'lanes {op} w{w} refused', [('vec', ('lanes', op, f'w{w}'), 0, 1, ('v', 2))], [{}], 'refuse'))
    return cs


@section
def vfloats():
    cs = []
    for n, f in ((32, 'f32'), (64, 'f64')):
        for op in ('add', 'sub', 'mul', 'div', 'eq', 'lt', 'le', 'ne', 'min', 'max', 'sqrt', 'trunc', 'floor', 'ceil', 'round', 'roundeven'):
            cs += vector_cases(f'floats {op} {f}', ('floats', op, f), lambda n=n: float_vector(n), count=12)
    # fused sums, with numbers that the arithmetic holds exactly
    for f, n in (('singles', 32), ('doubles', 64)):
        for t in TRIPLES:
            d, fi, sr = t
            inits = []
            for _ in range(10):
                pool = [0.0, 1.0, -1.0, 2.0, 0.5, -3.0, 7.0, 100.0, -0.25, 1024.0]
                pack = f32 if n == 32 else f64
                mk = lambda: sum(pack(random.choice(pool)) << (n * i) for i in range(128 // n))
                inits.append({100 + d: mk(), 100 + fi: mk(), 100 + sr: mk()})
            cs.append(Case(f'mix {f} v{d} v{fi} v{sr}', [('mixlanes', f, d, fi, ('v', sr))], inits, 'accept'))
    return cs


@section
def vpacked():
    cs = []
    ints = {'packsswb': 16, 'packssdw': 32, 'packuswb': 16, 'packusdw': 32, 'pshufb': 8, 'pmulhuw': 16, 'pmulhw': 16,
            'pmuludq': 32, 'pmuldq': 32, 'pmaddwd': 16, 'pmaddubsw': 8, 'psadbw': 8, 'andps': 32, 'andnps': 32, 'orps': 32, 'xorps': 32,
            'cvtdq2ps': 32}
    for op, w in ints.items():
        cs += vector_cases(f'packed {op}', ('packed', op), lambda w=w: int_vector(w), count=14)
    # a control byte of pshufb that is 16 to 127, 128 or more, and the index only
    ctl = lambda: sum(random.choice([0, 1, 5, 15, 16, 17, 31, 32, 63, 64, 100, 127, 128, 129, 200, 255]) << (8 * i) for i in range(16))
    cs += vector_cases('packed pshufb controls', ('packed', 'pshufb'), lambda: random.getrandbits(128), count=6)
    inits = [{101: random.getrandbits(128), 102: ctl()} for _ in range(30)]
    cs.append(Case('pshufb controls', [('vec', ('packed', 'pshufb'), 0, 1, ('v', 2))], inits, 'accept'))
    for op in ('cvttps2dq', 'cvtps2pd', 'cvtpd2ps', 'cvtdq2pd', 'cvttpd2dq'):
        n = 64 if op in ('cvtpd2ps', 'cvttpd2dq') else 32
        cs += vector_cases(f'packed {op}', ('packed', op), lambda n=n: float_vector(n), count=16, mem=op in ('cvttps2dq',))
    cs += vector_cases('packed cvtdq2pd ints', ('packed', 'cvtdq2pd'), lambda: int_vector(32), count=10, mem=False)
    cs += vector_cases('packed cvtps2pd', ('packed', 'cvtps2pd'), lambda: float_vector(32), count=10, mem=False)
    return cs


@section
def vmoves():
    cs = []
    for skip in (0, 1, 3, 7, 8, 12, 15, 16, 17, 24, 31, 32, 40, 255):
        cs += vector_cases(f'align {skip}', ('align', skip), lambda: random.getrandbits(128), count=6, triples=TRIPLES[:4])
    for w in (8, 16, 32, 64):
        cs += vector_cases(f'spread w{w}', ('spread', f'w{w}'), lambda w=w: int_vector(w), count=6, mem=False)
    for w, ops in ((32, ('shl', 'shr', 'sar')), (64, ('shl', 'shr'))):
        for op in ops:
            counts = [0, 1, 5, 15, 31, 32, 33, 63, 64, 65, 255, 256, 1 << 32, (1 << 32) + 3, 1 << 63]
            def cnt(w=w, counts=counts):
                return sum(random.choice(counts) << (w * i) for i in range(128 // w))
            cs += vector_cases(f'shiftby {op} w{w}', ('shiftby', op, f'w{w}'), cnt, count=6, triples=TRIPLES[:5])
            # the value is not a count
            vals = [{101: int_vector(w), 102: cnt()} for _ in range(12)]
            cs.append(Case(f'shiftby {op} w{w} values', [('vec', ('shiftby', op, f'w{w}'), 0, 1, ('v', 2))], vals, 'accept'))
    for w, ops in ((16, ('shl', 'shr', 'sar')), (32, ('shl', 'shr', 'sar')), (64, ('shl', 'shr'))):
        for op in ops:
            counts = [0, 1, 5, 15, 16, 17, 31, 32, 33, 63, 64, 65, 255, 1 << 32, 1 << 63, (1 << 64) - 1]
            vals = []
            for c in counts:
                vals.append({101: int_vector(w), 102: c | (random.getrandbits(64) << 64)})
            for t in TRIPLES[:5]:
                d, fi, sr = t
                inits = [{100 + fi: v[101], 100 + sr: v[102]} for v in vals]
                cs.append(Case(f'shiftall {op} w{w} v{d} v{fi} v{sr}', [('vec', ('shiftall', op, f'w{w}'), d, fi, ('v', sr))], inits, 'accept'))
    for w, ops in ((16, ('shl', 'shr', 'sar')), (32, ('shl', 'shr', 'sar')), (64, ('shl', 'shr', 'sar'))):
        for op in ops:
            for by in (0, 1, 2, 7, 15, 16, 17, 31, 32, 33, 63, 64, 255):
                for d, sr in ((0, 1), (3, 3), (9, 10)):
                    cs.append(Case(f'shiftlanes {op} w{w} {by} v{d} v{sr}', [('shiftlanes', op, f'w{w}', d, sr, by)],
                                   [{100 + sr: int_vector(w)} for _ in range(6)], 'accept'))
    for order in range(256):
        cs.append(Case(f'pshufd {order:#04x}', [('pshufd', 0, 1, order)], [{101: random.getrandbits(128)} for _ in range(3)], 'accept'))
    for order in (0x00, 0x55, 0xAA, 0xFF, 0x44, 0xEE, 0xB1, 0x4E, 0x1B, 0xE4, 0x50, 0xFA, 0x88, 0xDD, 0xA0, 0xF5, 0x39, 0x93):
        cs.append(Case(f'pshufd {order:#04x} same', [('pshufd', 2, 2, order)], [{102: random.getrandbits(128)} for _ in range(3)], 'accept'))
        cs.append(Case(f'pshufd {order:#04x} high', [('pshufd', 9, 12, order)], [{112: random.getrandbits(128)} for _ in range(3)], 'accept'))
    for w in (8, 32, 64):
        for d, sr in ((9, 0), (2, 3), (1, 8)):
            cs.append(Case(f'signs w{w} r{d} v{sr}', [('signs', f'w{w}', d, sr)], [{100 + sr: int_vector(w)} for _ in range(30)], 'accept'))
    cs.append(Case('signs w16 refused', [('signs', 'w16', 9, 0)], [{}], 'refuse'))
    return cs


@section
def vflags():
    """A vector instruction doesn't touch the flags."""
    cs = []
    wholes = [('lanes', 'add', 'w32'), ('lanes', 'eq', 'w8'), ('floats', 'add', 'f32'), ('floats', 'min', 'f64'), ('packed', 'pshufb'),
              ('packed', 'pmaddubsw'), ('packed', 'cvttps2dq'), ('packed', 'cvttpd2dq'), ('packed', 'psadbw'), ('packed', 'packsswb'),
              ('shiftall', 'shr', 'w32'), ('shiftby', 'sar', 'w32'), ('align', 3), ('spread', 'w16')]
    for by in wholes:
        for c in ('b', 'l', 'e'):
            cs.append(Case(f'cmp ; {by} ; set {c}', [('alu', 'cmp', 'w64', 12, R(13)), ('vec', by, 0, 1, ('v', 2)), ('set', c, R(9))],
                           [{12: a, 13: b, 101: random.getrandbits(128), 102: random.getrandbits(128) & ((1 << 64) - 1)} for a, b in pairs(64)[:8]], 'accept'))
    for op in (('shiftlanes', 'shl', 'w16', 0, 1, 3), ('pshufd', 0, 1, 0x1B), ('signs', 'w8', 9, 1)):
        cs.append(Case(f'cmp ; {op[0]} ; set b', [('alu', 'cmp', 'w64', 12, R(13)), op, ('set', 'b', R(10))],
                       [{12: a, 13: b, 101: random.getrandbits(128)} for a, b in pairs(64)[:8]], 'accept'))
    cs.append(Case('cmp ; mix tops ; set b', [('alu', 'cmp', 'w64', 12, R(13)), ('mixlanes', 'tops', 0, 1, ('v', 2)), ('set', 'b', R(10))],
                   [{12: a, 13: b, 100: random.getrandbits(128), 101: random.getrandbits(128), 102: random.getrandbits(128)} for a, b in pairs(64)[:8]], 'accept'))
    return cs


@section
def vmix():
    cs = []
    for t in TRIPLES:
        d, fi, sr = t
        inits = [{100 + d: random.getrandbits(128), 100 + fi: random.getrandbits(128), 100 + sr: random.getrandbits(128)} for _ in range(12)]
        cs.append(Case(f'mix tops v{d} v{fi} v{sr}', [('mixlanes', 'tops', d, fi, ('v', sr))], inits, 'accept'))
    for m in few_mems()[:5]:
        inits = [{100 + 0: random.getrandbits(128), 100 + 1: random.getrandbits(128)} for _ in range(8)]
        cs.append(Case(f'mix tops mem {m}', [('mixlanes', 'tops', 0, 1, m)], with_ptrs(m, inits), 'accept'))
    return cs


@section
def scalars():
    cs = []
    edges = [-(1 << 63), (1 << 63) - 1, -(1 << 31), (1 << 31) - 1, 0, 1, -1, (1 << 24) + 1, (1 << 53) + 1,
             (1 << 63) - (1 << 38), (1 << 63) - (1 << 9)]
    def any_float(n):
        if random.random() < 0.7:
            return (f32 if n == 32 else f64)(random.choice(FLOATS))
        return random.getrandbits(n)
    def vectors(*vs, n=64, count=10):
        return [{100 + v: (random.getrandbits(128 - n) << n) | any_float(n) for v in vs} for _ in range(count)]
    for f, n in (('f32', 32), ('f64', 64)):
        for m in few_mems():
            cs.append(Case(f'fload {f} {m}', [('fload', f, 3, m)], with_ptrs(m, vectors(3, n=n, count=4)), 'accept'))
            cs.append(Case(f'fstore {f} {m}', [('fstore', f, m, 9)], with_ptrs(m, vectors(9, n=n, count=4)), 'accept'))
        for d, first, sr in TRIPLES:
            for op in ('add', 'sub', 'mul', 'div', 'sqrt', 'trunc', 'floor', 'ceil', 'round', 'roundeven'):
                cs.append(Case(f'farith {op} {f} v{d} v{first} v{sr}', [('farith', op, f, d, first, ('v', sr))], vectors(d, first, sr, n=n), 'accept'))
            cs.append(Case(f'fma {f} v{d} v{first} v{sr}', [('fma', f, d, first, ('v', sr))], vectors(d, first, sr, n=n, count=16), 'accept'))
            cs.append(Case(f'f2f {f} v{d} v{sr}', [('f2f', f, d, first, ('v', sr))], vectors(d, first, sr, n=96 - n, count=12), 'accept'))
        for m in few_mems()[:5]:
            for op in ('add', 'sub', 'mul', 'div', 'sqrt'):
                cs.append(Case(f'farith {op} {f} mem {m}', [('farith', op, f, 0, 1, m)], with_ptrs(m, vectors(0, 1, n=n, count=6)), 'accept'))
            cs.append(Case(f'fma {f} mem {m}', [('fma', f, 0, 1, m)], with_ptrs(m, vectors(0, 1, n=n, count=6)), 'accept'))
            cs.append(Case(f'f2f {f} mem {m}', [('f2f', f, 0, 1, m)], with_ptrs(m, vectors(0, 1, count=6)), 'accept'))
        for s in ('s32', 's64'):
            ints = [{8: v & M64} for v in edges] + [{8: rnd()} for _ in range(12)]
            cs.append(Case(f'i2f {f} {s} reg', [('i2f', f, s, 2, 2, R(8))], ints, 'accept'))
            for d in (0, 9):
                cs.append(Case(f'f2i {f} {s} v{d}', [('f2i', f, s, DST, ('v', d))], vectors(d, n=n, count=40), 'accept'))
            for m in few_mems()[:5]:
                cs.append(Case(f'i2f {f} {s} mem {m}', [('i2f', f, s, 1, 1, m)], with_ptrs(m, [{} for _ in range(6)]), 'accept'))
                cs.append(Case(f'f2i {f} {s} mem {m}', [('f2i', f, s, DST, m)], with_ptrs(m, [{} for _ in range(6)]), 'accept'))
    for s in ('s32', 's64'):
        for v in (0, 7, 15):
            cs.append(Case(f'fromxmm {s} v{v}', [('fromxmm', s, DST, v)], vectors(v), 'accept'))
    for d, sr in ((0, 1), (9, 8), (15, 15)):
        cs.append(Case(f'movaps v{d} v{sr}', [('movaps', d, sr)], vectors(d, sr), 'accept'))
    for m in few_mems():
        cs.append(Case(f'vload {m}', [('vload', 2, m)], with_ptrs(m, vectors(2, count=4)), 'accept'))
        cs.append(Case(f'vstore {m}', [('vstore', m, 12)], with_ptrs(m, vectors(12, count=4)), 'accept'))
    return cs


def one_condition():
    """One condition after two ways that set the flags differently."""
    cs = []
    cmp_ = lambda w, a, b: [('alu', 'cmp', w, a, R(b))]
    op = lambda o, w, a, b: [('alu', o, w, a, R(b))]
    # name, the first way, the second way, whether one test of AArch64's can stand after both
    ways = [
        ('cmp | cmp', cmp_('w64', DST, SRC), cmp_('w64', 10, 11), 'accept'),
        ('cmp | sub', cmp_('w64', DST, SRC), op('sub', 'w64', 10, 11), 'accept'),
        ('cmp | cmp32', cmp_('w64', DST, SRC), cmp_('w32', 10, 11), 'accept'),
        ('cmp8 | cmp16', cmp_('w8', DST, SRC), cmp_('w16', 10, 11), 'accept'),
        ('add | add32', op('add', 'w64', DST, SRC), op('add', 'w32', 10, 11), 'accept'),
        ('and | test', op('and', 'w64', DST, SRC), [('test', 'w64', R(10), 11)], 'accept'),
        ('or32 | xor', op('or', 'w32', DST, SRC), op('xor', 'w64', 10, 11), 'accept'),
        ('mov | cmp after cmp', [('mov', 's64', 14, R(11))], cmp_('w64', 10, 11), 'accept'),
        ('cmp | add', cmp_('w64', DST, SRC), op('add', 'w64', 10, 11), None),
        ('add | and', op('add', 'w64', DST, SRC), op('and', 'w64', 10, 11), None),
    ]
    consumers = [('set', lambda c: [('set', c, R(9))]), ('cmov', lambda c: [('cmov', c, 's64', 9, R(15))]),
                 ('jcc', lambda c: [('jcc', c), ('const', 9, 1234)])]
    for name, first, second, must in ways:
        inits = [{12: a, 13: b, DST: x, SRC: y, 10: z, 11: w, 9: rnd(), 15: rnd()}
                 for (a, b), (x, y), (z, w) in zip(pairs(64, 40), pairs(32, 40), pairs(64, 40))]
        for c in CONDS14:
            for kind, after in consumers:
                ops = cmp_('w64', 12, 13) + [('fork', 'b')] + first + [('else',)] + second + [('join',)] + after(c)
                cs.append(Case(f'{name} ; {kind} {c}', ops, inits, must))
    return cs


SECTIONS['paths'] = one_condition


def inverted(words):
    """The words with the last condition turned into its opposite: a `b.cond`, or a `csel` or `cset`."""
    words = list(words)
    for i in reversed(range(len(words))):
        if words[i] & 0xFF000010 == 0x54000000:
            words[i] ^= 1
            return words
        if words[i] & 0x1FE00000 == 0x1A800000:
            words[i] ^= 1 << 12
            return words
    raise ValueError('no condition to turn')


def control(cases):
    """A copy of the built code with one condition turned in each case has to be seen in each case."""
    tally = harness.run_all(cases, 'paths_altered', alter=inverted)  # its differences are meant
    accepted = len(cases) - sum(len(v) for v in tally.refused.values())
    seen = len({name for name, _, _ in tally.failed})
    print(f'control: one condition turned in each of {accepted} cases, {seen} of them differ')
    return accepted > 0 and seen == accepted and not tally.errors


def main():
    names = sys.argv[1:] or list(SECTIONS)
    ok = True
    for name in names:
        random.seed(f'{SEED}:{name}')  # a section makes the same cases alone and with the others
        cases = SECTIONS[name]()
        tally = run_all(cases, name)
        ok &= report(name, tally, cases)
        if name == 'paths':
            ok &= control(cases)
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
