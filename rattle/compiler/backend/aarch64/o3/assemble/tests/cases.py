# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""The cases for `x64_assemble`, from `run.sh`: floats, shared words, jumps and what the flags are at labels.
Each section is one program that is built and run, and prints a line of what came of it. The first
arguments name the sections to run."""
import itertools
import random
import struct
import sys

from harness import *

random.seed(23)

PTR, IDX = 6, 3          # rsi holds a base, rbx an index
RAXN, OUT = 0, 9         # a result goes in r9, which is x5


def R(n):
    return ('r', n)


def V(n):
    return ('v', n)


def B(base, disp):
    return ('b', base, disp)


def X(base, index, scale, disp):
    return ('x', base, index, scale, disp)


def S(index, scale, disp):
    return ('s', index, scale, disp)


F64_SPECIAL = [0.0, -0.0, 1.0, -1.0, 0.5, -0.5, 1.5, -1.5, 2.5, -2.5, 3.5, 0.3, -0.3, 123456789.75, 1e300, -1e300,
               5e-324, 2.0 ** 63, -(2.0 ** 63), 2.0 ** 63 - 1024, 2.0 ** 64, 2.0 ** 31, -(2.0 ** 31),
               2.0 ** 31 - 1, 2147483647.5, -2147483648.5, math.inf, -math.inf, math.nan]
F32_SPECIAL = [0.0, -0.0, 1.0, -1.0, 0.5, -0.5, 1.5, -1.5, 2.5, -2.5, 3.5, 0.3, -0.3, 16777217.0, 3e38, -3e38,
               1e-45, 2.0 ** 31, -(2.0 ** 31), 2.0 ** 31 - 128, 2.0 ** 63, 2.0 ** 64, math.inf, -math.inf,
               math.nan]


def bits_of(x, kind):
    return bits32(x) if kind == 'f32' else bits64(x)


def values(kind, n=6):
    special = F32_SPECIAL if kind == 'f32' else F64_SPECIAL
    out = [bits_of(x, kind) for x in special]
    # Random bit patterns: any float, a NaN now and then.
    m = 32 if kind == 'f32' else 64
    out += [random.getrandbits(m) for _ in range(n)]
    return out


def pairs(kind, n=40):
    vs = values(kind)
    out = []
    for _ in range(n):
        out.append((random.choice(vs), random.choice(vs)))
    out += [(vs[0], vs[0]), (vs[2], vs[2]), (vs[-4], vs[-4])]
    # a NaN with each
    nan = bits_of(math.nan, kind)
    out += [(nan, vs[2]), (vs[2], nan), (nan, nan)]
    return out


def upd(d, e):
    out = dict(d)
    out.update(e)
    return out


def vec(lo, hi=0):
    return (lo, hi)


# ---- the sections

def compares():
    """Every test of x86-64 that follows `ucomis`, as a jump, a `set` and a `cmov`."""
    cases = []
    tests = ['a', 'ae', 'b', 'be', 'e', 'ne', 'p', 'np', 'g', 'le', 's', 'ns', 'o', 'no', 'l', 'ge']
    for kind in ('f64', 'f32'):
        prs = pairs(kind, 12)
        for c in tests:
            inits = [{('v', 0): vec(a), ('v', 1): vec(b)} for a, b in prs]
            jump = [('ucomis', kind, 0, V(1)), ('jcc', c, 1), ('const', OUT, 0), ('jmp', 2), ('here', 1),
                    ('const', OUT, 1), ('here', 2), ('ret',)]
            cases.append(Case(f'jcc {c} after {kind}', jump, inits))
            setcc = [('const', OUT, 0), ('ucomis', kind, 0, V(1)), ('set', c, R(OUT)), ('ret',)]
            cases.append(Case(f'set {c} after {kind}', setcc, inits))
            cmov = [('const', OUT, 7), ('const', 10, 8), ('ucomis', kind, 0, V(1)), ('cmov', c, 's64', OUT, R(10)),
                    ('ret',)]
            cases.append(Case(f'cmov {c} after {kind}', cmov, inits))
    # The pair that selection writes for equality: the first test may jump, and then the second.
    for kind in ('f64', 'f32'):
        prs = pairs(kind, 20)
        inits = [{('v', 0): vec(a), ('v', 1): vec(b)} for a, b in prs]
        either = [('ucomis', kind, 0, V(1)), ('jcc', 'ne', 1), ('jcc', 'p', 1), ('const', OUT, 1), ('ret',),
                  ('here', 1), ('const', OUT, 0), ('ret',)]
        cases.append(Case(f'ne then p, {kind}', either, inits))
    # With a number in memory.
    for kind in ('f64', 'f32'):
        inits = [{PTR: MID + 0x2000, ('v', 0): vec(a)} for a, _ in pairs(kind, 12)]
        for c in ('a', 'b', 'e', 'p'):
            m = [('ucomis', kind, 0, B(PTR, 8)), ('jcc', c, 1), ('const', OUT, 0), ('ret',), ('here', 1),
                 ('const', OUT, 1), ('ret',)]
            cases.append(Case(f'{c} after {kind} with memory', m, inits))
    return cases


ARITH = ['add', 'sub', 'mul', 'div']
ROUND = ['sqrt', 'trunc', 'floor', 'ceil', 'round', 'even']


def arith():
    cases = []
    for kind in ('f64', 'f32'):
        prs = pairs(kind, 30)
        inits = [{('v', 1): vec(a), ('v', 2): vec(b)} for a, b in prs]
        for op in ARITH:
            # xmm0 = xmm1 op xmm2, a high register, and the same register as the first.
            cases.append(Case(f'{op} {kind}', [('farith', op, kind, 0, 1, V(2)), ('ret',)], inits))
            cases.append(Case(f'{op} {kind} to xmm9', [('farith', op, kind, 9, 1, V(2)), ('ret',)], inits))
            cases.append(Case(f'{op} {kind} in place', [('farith', op, kind, 1, 1, V(2)), ('ret',)], inits))
            cases.append(Case(f'{op} {kind} twice', [('farith', op, kind, 1, 1, V(1)), ('ret',)], inits))
            mem = [('farith', op, kind, 0, 1, B(PTR, 16)), ('ret',)]
            cases.append(Case(f'{op} {kind} with memory', mem,
                              [upd(d, {PTR: MID + 0x3000}) for d in inits]))
        for op in ROUND:
            cases.append(Case(f'{op} {kind}', [('farith', op, kind, 0, 1, V(2)), ('ret',)], inits))
            cases.append(Case(f'{op} {kind} with memory', [('farith', op, kind, 0, 1, B(PTR, 8)), ('ret',)],
                              [upd(d, {PTR: MID + 0x3000}) for d in inits]))
        # fma: first * src + dst, in the register of dst. Where the answer is not zero.
        fin = [d for d in inits]
        cases.append(Case(f'fma {kind}', [('fma', kind, 0, 1, V(2)), ('ret',)],
                          [upd(d, {('v', 0): vec(random.choice(values(kind)))}) for d in fin]))
    return cases


def convert():
    cases = []
    for kind in ('f64', 'f32'):
        vs = values(kind, 30)
        inits = [{('v', 1): vec(a)} for a in vs]
        for s in ('s64', 's32'):
            cases.append(Case(f'{kind} to {s}', [('f2i', kind, s, OUT, V(1)), ('ret',)], inits))
            cases.append(Case(f'{kind} to {s} in the register of rax', [('f2i', kind, s, 0, V(1)), ('ret',)], inits))
            cases.append(Case(f'{kind} to {s} with memory', [('f2i', kind, s, OUT, B(PTR, 0)), ('ret',)],
                              [{PTR: MID + 0x2000} for a in vs]))
        ints = [0, 1, -1, 2, 7, 1 << 24, (1 << 24) + 1, (1 << 31) - 1, -(1 << 31), 1 << 31, (1 << 53) + 1,
                (1 << 62) + 12345, (1 << 63) - 1, -(1 << 63), 0xFFFFFFFF, 0x80000001, 123456789012345]
        ints += [random.getrandbits(64) for _ in range(12)] + [random.getrandbits(32) for _ in range(6)]
        iinits = [{3: v & M64} for v in ints]
        for s in ('s64', 's32'):
            cases.append(Case(f'{s} to {kind}', [('i2f', kind, s, 0, R(3)), ('ret',)], iinits))
            cases.append(Case(f'{s} to {kind}, xmm13', [('i2f', kind, s, 13, R(3)), ('ret',)], iinits))
            cases.append(Case(f'{s} to {kind} from memory', [('i2f', kind, s, 0, B(PTR, 8)), ('ret',)],
                              [{PTR: MID + 0x2000} for _ in ints]))
    for to in ('f64', 'f32'):
        frm = 'f32' if to == 'f64' else 'f64'
        vs = values(frm, 30)
        cases.append(Case(f'{frm} to {to}', [('f2f', to, 0, V(1)), ('ret',)], [{('v', 1): vec(a)} for a in vs]))
        cases.append(Case(f'{frm} to {to} with memory', [('f2f', to, 0, B(PTR, 8)), ('ret',)],
                          [{PTR: MID + 0x2000} for _ in vs]))
    return cases


def moves():
    cases = []
    # Loads and stores at each form of address.
    forms = [
        ('plain', B(PTR, 0)), ('small', B(PTR, 40)), ('negative', B(PTR, -24)), ('unaligned', B(PTR, 13)),
        ('large', B(PTR, 4100)), ('huge', B(PTR, 300000)), ('wide', B(PTR, -70000)),
        ('indexed 8', X(PTR, IDX, 8, 0)), ('indexed 4', X(PTR, IDX, 4, 0)), ('indexed 1', X(PTR, IDX, 1, 0)),
        ('indexed 2', X(PTR, IDX, 2, 0)), ('indexed with disp', X(PTR, IDX, 8, 24)),
        ('scaled', S(IDX, 8, 0x1000)), ('scaled 1', S(IDX, 1, 0)), ('scaled 4 with disp', S(IDX, 4, -8)),
    ]
    for kind in ('f64', 'f32'):
        for name, m in forms:
            if m[0] == 's':
                # The index times the scale is an address.
                inits = [{IDX: (MID + 0x10000) // m[2]}]
            else:
                inits = [{PTR: MID + 0x10000, IDX: i} for i in (0, 3, 5, 100)]
            cases.append(Case(f'fload {kind} {name}', [('fload', kind, 0, m), ('ret',)], inits))
            cases.append(Case(f'fload {kind} {name} xmm10', [('fload', kind, 10, m), ('ret',)], inits))
            cases.append(Case(f'fstore {kind} {name}', [('fstore', kind, m, 3), ('ret',)],
                              [upd(d, {('v', 3): vec(random.getrandbits(64))}) for d in inits]))
            if kind == 'f64':
                cases.append(Case(f'vload {name}', [('vload', 0, m), ('ret',)], inits))
                cases.append(Case(f'vstore {name}', [('vstore', m, 3), ('ret',)],
                                  [upd(d, {('v', 3): vec(random.getrandbits(64), random.getrandbits(64))})
                                   for d in inits]))
    gp = [{3: v, 0: v ^ M64} for v in (0, 1, 0x7FC00000, 0xFFFFFFFF, 0x123456789ABCDEF0, M64)]
    for s in ('s64', 's32'):
        cases.append(Case(f'toxmm {s}', [('toxmm', s, 2, 0), ('ret',)], gp))
        cases.append(Case(f'toxmm {s} xmm12', [('toxmm', s, 12, 0), ('ret',)], gp))
        cases.append(Case(f'fromxmm {s}', [('fromxmm', s, 5, 2), ('ret',)],
                          [{('v', 2): vec(a, b)} for a, b in [(0, 0), (M64, M64), (0x123456789ABCDEF0, 77),
                                                              (0x7FC00001, 1)]]))
        cases.append(Case(f'fromxmm {s} xmm14 into rdx', [('fromxmm', s, 2, 14), ('ret',)],
                          [{('v', 14): vec(a, b)} for a, b in [(0, 0), (M64, M64), (0x123456789ABCDEF0, 77)]]))
    reg128 = [{('v', 1): vec(random.getrandbits(64), random.getrandbits(64)),
               ('v', 2): vec(random.getrandbits(64), random.getrandbits(64))} for _ in range(4)]
    cases.append(Case('movaps', [('movaps', 0, 1), ('ret',)], reg128))
    cases.append(Case('movaps xmm8 to xmm15', [('movaps', 15, 8), ('ret',)],
                      [{('v', 8): vec(random.getrandbits(64), random.getrandbits(64))} for _ in range(3)]))
    for name in ('xorps', 'andps', 'andnps', 'orps'):
        cases.append(Case(name, [('vbits', name, 0, 1, V(2)), ('ret',)], reg128))
        cases.append(Case(f'{name} in place', [('vbits', name, 1, 1, V(2)), ('ret',)], reg128))
        cases.append(Case(f'{name} with itself', [('vbits', name, 1, 1, V(1)), ('ret',)], reg128))
        cases.append(Case(f'{name} high', [('vbits', name, 9, 10, V(11)), ('ret',)],
                          [{('v', 10): vec(random.getrandbits(64), random.getrandbits(64)),
                            ('v', 11): vec(random.getrandbits(64), random.getrandbits(64))} for _ in range(3)]))
        cases.append(Case(f'{name} with memory', [('vbits', name, 0, 1, B(PTR, 16)), ('ret',)],
                          [upd(d, {PTR: MID + 0x2000}) for d in reg128]))
    # Negate a float: xor with the sign bit.
    for kind, sign in (('f64', 1 << 63), ('f32', 1 << 31)):
        neg = [('const', 0, sign), ('toxmm', 's64', 2, 0), ('vbits', 'xorps', 3, 1, V(2)), ('ret',)]
        cases.append(Case(f'negate {kind}', neg, [{('v', 1): vec(a)} for a in values(kind, 6)]))
    return cases


def sync():
    cases = []
    forms = [('plain', B(7, 0)), ('offset', B(7, 24)), ('negative', B(7, -16)), ('large', B(7, 70000)),
             ('indexed', X(7, IDX, 8, 0)), ('indexed with disp', X(7, IDX, 4, 12)), ('scaled', S(IDX, 8, 8))]
    for w, bytes_ in (('w64', 8), ('w32', 4), ('w16', 2), ('w8', 1)):
        for name, m in forms:
            if m[0] == 's':
                base = {IDX: (MID + 0x10000) // 8}
            else:
                base = {7: MID + 0x10000, IDX: 6}
            inits = [upd(base, {0: v, 2: u, 1: rnd()}) for v, u in
                     [(0, 0), (1, 2), (M64, M64 >> 1), (0x123456789ABCDEF0, 0xFEDCBA9876543210)]]
            # rax is a zero-extended operand on x86-64 and so it is here: the step before it cleared the rest.
            clean = [upd(d, {0: d[0] & mask(8 * bytes_), 2: d[2] & mask(8 * bytes_)}) for d in inits]
            cases.append(Case(f'load {w} {name}', [('sync', 'load', w, m, 0), ('ret',)], clean))
            cases.append(Case(f'swap {w} {name}', [('sync', 'swap', w, m, 0), ('ret',)], clean))
            cases.append(Case(f'add {w} {name}', [('sync', 'add', w, m, 0), ('ret',)], clean))
            # The compare and swap: it matches in some, because the first word of the memory is made `rax`.
            cas = [('sync', 'cas', w, m, 2), ('ret',)]
            cases.append(Case(f'cas {w} {name} fails', cas, clean))
        # It matches: rax is loaded from the same place first.
        m = B(7, 8)
        match = [('sync', 'load', w, m, 0), ('sync', 'cas', w, m, 2), ('ret',)]
        cases.append(Case(f'cas {w} matches', match, [{7: MID + 0x10000, 2: v & mask(8 * bytes_)}
                                                       for v in (0, 5, M64)]))
        # The register of the value is the register of the address, or of the expected word.
        for op in ('swap', 'add', 'load'):
            cases.append(Case(f'{op} {w} through its own register', [('sync', op, w, B(2, 0), 2), ('ret',)],
                              [{2: MID + 0x10000}]))
        cases.append(Case(f'cas {w} through rax', [('sync', 'cas', w, B(0, 0), 2), ('ret',)],
                          [{0: MID + 0x10000, 2: 5}]))
        # Into rax, rdx and a high register.
        for r in (2, 1, 13):
            cases.append(Case(f'swap {w} register {r}', [('sync', 'swap', w, B(7, 0), r), ('ret',)],
                              [{7: MID + 0x10000, r: v & mask(8 * bytes_)} for v in (0, 1, M64)]))
    return cases


def flow():
    cases = []
    # Flags that cross a label whose only way in is a jump.
    one_way = [('alu', 'cmp', 'w64', 0, R(1)), ('jcc', 'b', 1), ('const', OUT, 5), ('ret',), ('here', 1),
               ('jcc', 'e', 2), ('const', OUT, 6), ('ret',), ('here', 2), ('const', OUT, 7), ('ret',)]
    inits = [{0: a, 1: b} for a, b in [(1, 2), (2, 2), (3, 2), (0, M64), (M64, 0), (5, 5), (1 << 63, 1)]]
    cases.append(Case('flags across a label with one way in', one_way, inits, must='accept'))
    # A label that falls through and is jumped to, with the same flags.
    two_ways = [('alu', 'cmp', 'w64', 0, R(1)), ('jcc', 'a', 1), ('const', OUT, 5), ('here', 1), ('jcc', 'l', 2),
                ('const', 10, 6), ('ret',), ('here', 2), ('const', 10, 7), ('ret',)]
    cases.append(Case('flags across a label with two ways in that agree', two_ways, inits, must='accept'))
    # Two ways that disagree: a test after the label has no flags.
    differ = [('alu', 'cmp', 'w64', 0, R(1)), ('jcc', 'a', 1), ('alu', 'add', 'w64', 0, R(1)), ('here', 1),
              ('jcc', 'l', 2), ('ret',), ('here', 2), ('ret',)]
    cases.append(Case('flags across a label with two ways in that differ', differ, inits, must='refuse'))
    # A loop: a counter counts down, with the test at the bottom.
    loop = [('const', 2, 0), ('const', 10, 1), ('here', 1), ('alu', 'add', 'w64', 2, R(0)),
            ('alu', 'sub', 'w64', 0, R(10)), ('jcc', 'ne', 1), ('mov', 's64', OUT, R(2)), ('ret',)]
    cases.append(Case('a loop', loop, [{0: n} for n in (1, 2, 3, 10, 100)], must='accept'))
    # A loop whose flags come from before the label and are used after it.
    carried = [('alu', 'cmp', 'w64', 0, R(1)), ('here', 1), ('jcc', 'e', 2), ('jmp', 1), ('here', 2), ('ret',)]
    cases.append(Case('a loop that tests flags from before it', carried, [{0: 5, 1: 5}], must='accept'))
    # A jump forward and back, over code.
    jumps = [('jmp', 2), ('here', 1), ('const', OUT, 1), ('ret',), ('here', 2), ('const', OUT, 2), ('jmp', 1)]
    cases.append(Case('jumps forward and back', jumps, [{}], must='accept'))
    # A jump to a label through its address.
    table = [('addrof', 8, 1), ('jmpto', 8), ('const', OUT, 1), ('ret',), ('here', 1), ('const', OUT, 2), ('ret',)]
    cases.append(Case('a jump through the address of a label', table, [{}], must='accept', ignore=(8,)))
    # A jump through a table, as layout writes it: the address of the table, the entry, the sum, and the jump.
    for n in (1, 2, 5):
        arms = []
        for k in range(n):
            arms += [('here', 10 + k), ('const', 11, 100 + k), ('ret',)]
        entries = [('entry', 9, 10 + k) for k in range(n)]
        dispatch = [('addrof', 8, 9), ('movsxd', 12, X(8, 3, 4, 0)), ('alu', 'add', 'w64', 12, R(8)), ('jmpto', 12),
                    ] + arms + [('here', 9)] + entries
        cases.append(Case(f'a jump through a table of {n}', dispatch, [{3: k} for k in range(n)], must='accept',
                          ignore=(8, 12)))
    # A jump that is far: 400000 words between it and its label, so that it is two words.
    far = [('alu', 'cmp', 'w64', 0, R(1)), ('jcc', 'e', 1)] + [('pause',)] * 300000 + \
          [('const', OUT, 1), ('ret',), ('here', 1), ('const', OUT, 2), ('ret',)]
    cases.append(Case('a conditional jump that is far', far, [{0: 1, 1: 1}, {0: 1, 1: 2}], must='accept'))
    # A float comparison in a loop.
    return cases


def conds():
    """Every test of x86-64 after each instruction that sets flags, as a jump to a label, near and far."""
    cases = []
    edge = [0, 1, 2, 5, 0x7F, 0x80, 0xFF, 0x7FFFFFFF, 0x80000000, 0xFFFFFFFF, 1 << 63, (1 << 63) - 1, M64, M64 - 1]
    pairs_ = [(a, b) for a in edge for b in edge][::3] + [(rnd(), rnd()) for _ in range(30)]
    inits = [{0: a, 1: b} for a, b in pairs_]
    names = ['o', 'no', 'b', 'ae', 'e', 'ne', 'be', 'a', 's', 'ns', 'l', 'ge', 'le', 'g']
    for producer in ('cmp', 'sub', 'add', 'and', 'xor', 'or'):
        for c in names:
            prog = [('alu', producer, 'w64', 0, R(1)), ('jcc', c, 1), ('const', OUT, 0), ('ret',), ('here', 1),
                    ('const', OUT, 1), ('ret',)]
            cases.append(Case(f'jcc {c} after {producer}', prog, inits))
            # The same, with the jump far: the label is 300000 words away.
            far = [('alu', producer, 'w64', 0, R(1)), ('jcc', c, 1), ('const', OUT, 0), ('ret',)] + \
                  [('pause',)] * 300000 + [('here', 1), ('const', OUT, 1), ('ret',)]
            if producer in ('add', 'cmp') and c in ('be', 'a', 'e', 'l'):
                cases.append(Case(f'far jcc {c} after {producer}', far, inits[:8]))
    return cases


def frames():
    """The frame that layout makes and unmakes, and the stack check's `lea` from `rsp`."""
    cases = []
    for size in (16, 48, 4096, 4112, 70000, (1 << 24) + 16):
        for link in (0, 1):
            # The word at `size - 8` is where `x30` is kept, which the reference doesn't model, so a frame
            # with a link keeps 40 bytes off it, as far as the windows of what it compares reach.
            if link and size < 64:
                continue
            last = size - 48 if link else size - 8
            body = [('enter', size, link), ('store', 'w64', B(4, 0), 0), ('mov', 's64', 9, B(4, 0)),
                    ('store', 'w64', B(4, last), 1), ('mov', 's64', 10, B(4, last)),
                    ('leave', size, link), ('ret',)]
            cases.append(Case(f'a frame of {size}, link {link}', body, [{0: v} for v in (0, 7, M64)]))
    # The stack check: `lea rax, [rsp - size]`, `cmp rax, r15`, `jl`.
    for size in (48, 3072, 4095, 4096, 4097, 70000, (1 << 24) + 16, (1 << 31) - 64):
        check = [('lea', 's64', 0, B(4, -size)), ('alu', 'cmp', 'w64', 0, R(15)), ('jcc', 'l', 1), ('const', OUT, 0),
                 ('ret',), ('here', 1), ('const', OUT, 1), ('ret',)]
        cases.append(Case(f'stack check of {size}', check, [{15: v} for v in (SP0 - size - 1, SP0 - size,
                                                                              SP0 - size + 1, 0, M64 >> 1)]))
    return cases


def lanes_of(kind, xs):
    """The 128 bits whose lanes are `xs`, the first lowest."""
    w = 32 if kind == 'f32' else 64
    whole = sum(x << (w * i) for i, x in enumerate(xs))
    return vec(whole & M64, whole >> 64)


def fused():
    """The vector multiply-add: first * src + dst in each lane, rounded once."""
    cases = []
    for kind, count in (('f32', 4), ('f64', 2)):
        step = 2.0 ** -12 if kind == 'f32' else 2.0 ** -27
        one = bits_of(1.0, kind)
        # A separate multiply and add gives another result for each of these.
        once = [(1.0 + step, 1.0 + step, -(1.0 + 2 * step)), (1.0 + step, 1.0 - step, -1.0),
                (-(1.0 + step), 1.0 + step, 1.0 + 2 * step)]
        # Infinities and signed zeros.
        edges = [(math.inf, 1.0, -math.inf), (math.inf, 0.0, 1.0), (math.inf, -1.0, 1.0), (1.0, 1.0, math.inf),
                 (0.0, 1.0, -0.0), (-0.0, 1.0, -0.0), (-0.0, -0.0, -0.0), (1.0, -1.0, 1.0), (0.0, -1.0, 0.0),
                 (3e38, 3e38, -math.inf)]
        triples = [tuple(bits_of(x, kind) for x in t) for t in once + edges]
        nan, other = bits_of(math.nan, kind), bits_of(math.nan, kind) | 5
        signalling = bits_of(math.inf, kind) | 3
        inf, zero = bits_of(math.inf, kind), 0
        triples += [(nan, one, one), (one, other, one), (one, one, nan | 1 << (31 if kind == 'f32' else 63)),
                    (nan, other, nan | 9), (signalling, nan, other), (nan, signalling, one), (inf, zero, nan)]
        vs = values(kind, 30)
        triples += [tuple(random.choice(vs) for _ in range(3)) for _ in range(120)]
        random.shuffle(triples)
        groups = [triples[i:i + count] for i in range(0, len(triples) - count + 1, count)]
        # (dst, first, src): apart, a high register, and each two the same.
        for d, first, src in ((0, 1, 2), (9, 10, 11), (1, 1, 2), (2, 1, 2), (0, 1, 1), (1, 1, 1)):
            inits = [{('v', r): lanes_of(kind, [t[at] for t in g]) for at, r in ((2, d), (0, first), (1, src))}
                     for g in groups]
            cases.append(Case(f'vfma {kind} {d} {first} {src}', [('vfma', kind, d, first, src), ('ret',)], inits))
    return cases


SECTIONS = {'fused': fused, 'compares': compares, 'arith': arith, 'convert': convert, 'moves': moves, 'sync': sync, 'flow': flow, 'conds': conds, 'frames': frames}


def main():
    names = sys.argv[1:] or list(SECTIONS)
    ok = True
    for name in names:
        cases = SECTIONS[name]()
        tally = run_all(cases, name)
        ok = report(name, tally, cases) and ok
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
