# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

import struct
import sys

import lowering_model
from harness import *

lowering_model.COND['carry'] = 'hs'

ALL10 = ['below', 'aboveorequal', 'equal', 'notequal', 'beloworequal', 'above', 'less', 'greaterorequal',
         'lessorequal', 'greater']
CONDS_REGS = ['rbx', 'r8', 'r9', 'r10', 'r11', 'r12', 'r13', 'r14', 'r15', 'rdx']
OFFSETS = [0, 8, 16, 4088, 4096, 32760, 32768, 3, 5, -8, -256, -257, 1 << 20, -(1 << 20), 1 << 24,
           -(1 << 24), (1 << 24) - 8, 4097, 65536 + 8]
# Offsets on both sides of where a `sub`, a page and a second `sub` begin, some not multiples of the width.
FAR = [-4095, -4096, -4097, -4099, -22440, -22443, -32768, -32776, 4095, 4097, (1 << 24) - 1, -(1 << 24) + 1,
       -(1 << 24) - 1, -(1 << 24) - 3]
OFFSETS = OFFSETS + [o for o in FAR if o not in OFFSETS]
IMMS = [0, 1, 4095, 4096, 4097, 8192, 0xFFF000, 0x1000000, 0x1000001, -1, -4095, -4096, -4097, 0x7FFFFFFF,
        -0x80000000, 0x12345678, -0xFFF000, 0xFFFFFF, 0x7FF000, 0xFFF, 0x1000]


def pairs(n=12, regs=('rax', 'rcx')):
    out = []
    es = [0, 1, M, 1 << 63, (1 << 63) - 1, 0xFFFFFFFF, 0x100000000, 5, 4095, 4096, M - 4094]
    for a in es[:7]:
        for b in es[:7]:
            out.append({regs[0]: a, regs[1]: b})
    for _ in range(n):
        out.append({regs[0]: random.getrandbits(64), regs[1]: random.getrandbits(64)})
    return out


def with_regs(base_inits, **extra):
    out = []
    for i in base_inits:
        d = dict(i)
        d.update(extra)
        out.append(d)
    return out


def main():
    ok = True
    # 1. constants
    consts = list(EDGE) + [random.getrandbits(64) for _ in range(40)]
    consts += [(0xFFFF << (16 * i)) | (random.getrandbits(64) & ~(0xFFFF << (16 * i)) & M) for i in range(4)]
    consts += [M ^ (0xFFFF << (16 * i)) for i in range(4)] + [M ^ (0xABCD << (16 * i)) for i in range(4)]
    cs = []
    for w in consts:
        cs.append(Case(f'movabs {w:#x}', [('movabs', 'rax', w), ('mov', 'rcx', ('imm', signed(w) if -(1 << 31) <= signed(w) < (1 << 31) else 0))], [{}]))
    ok &= run_all(cs, 'consts')

    # 1b. Set changes only the low byte
    cs = []
    for c in ALL10:
        cs.append(Case(f'set {c}', [('alu', 'cmp', 'rax', ('reg', 'rcx')), ('set', c, 'rbx'), ('set', c, 'r12')],
                       [dict(d, rbx=random.getrandbits(64), r12=M) for d in pairs(4)]))
    ok &= run_all(cs, 'setbyte')

    # 2. ALU
    cs = []
    for op in ['add', 'sub', 'and', 'or', 'xor', 'cmp']:
        srcs = [('reg', 'rcx')] + [('mem', 'rsi', o) for o in OFFSETS] + [('imm', n) for n in IMMS]
        if op in ('add',):
            conds = ['equal', 'notequal', 'less', 'greaterorequal', 'lessorequal', 'greater', 'carry']
        elif op in ('and', 'or', 'xor'):
            conds = ['equal', 'notequal', 'less', 'greaterorequal']
        else:
            conds = ALL10
        for s in srcs:
            seq = [('alu', op, 'rax', s)] + [('set', c, CONDS_REGS[i]) for i, c in enumerate(conds)]
            inits = pairs(6)
            for d in inits:
                d['rsi'] = random.choice([0, 4096, 16])
            cs.append(Case(f'{op} {s}', seq, inits, mem=(s[0] == 'mem')))
    ok &= run_all(cs, 'alu')

    # 2b. chains
    cs = []
    for first, second, conds in [('add', 'adc', ['equal', 'notequal', 'less', 'greaterorequal', 'lessorequal', 'greater', 'carry']),
                                 ('sub', 'sbb', ALL10), ('cmp', 'sbb', ALL10)]:
        for s in [('reg', 'rcx'), ('imm', 0), ('imm', 1), ('imm', -1), ('imm', 0x12345678), ('mem', 'rsi', 8), ('mem', 'rsi', 40000)]:
            seq = [('alu', first, 'r8', ('reg', 'r9')), ('alu', second, 'rax', s)]
            seq += [('set', c, CONDS_REGS[i]) for i, c in enumerate(conds) if CONDS_REGS[i] not in ('r8', 'r9')]
            inits = []
            for _ in range(40):
                inits.append({'r8': random.choice([0, 1, M, 1 << 63, random.getrandbits(64)]),
                              'r9': random.choice([0, 1, M, 1 << 63, random.getrandbits(64)]),
                              'rax': random.choice([0, 1, M, 1 << 63, random.getrandbits(64)]),
                              'rcx': random.choice([0, 1, M, 1 << 63, random.getrandbits(64)]), 'rsi': 0})
            cs.append(Case(f'{first},{second} {s}', seq, inits, mem=(s[0] == 'mem')))
    # the registers that the conditions overwrite are r8 and r9 here, so the chain's own values are ignored
    ok &= run_all(cs, 'chains')

    # 3. lea
    cs = []
    offs = [0, 1, -1, 4095, 4096, 4097, -4095, -4096, -4097, 0xFFF000, 0xFFF001, 0x1000000, 0x1000001, -0x1000000,
            0x7FFFFFFF, -0x80000000, 0x12345678, -0x12345678, 0xFFFFFF, 0x7FFFFFF0]
    for o in offs:
        cs.append(Case(f'lea {o}', [('lea', 'rax', 'rsi', o), ('lea', 'rsi', 'rsi', o), ('leawide', 'rdi', o & 0xFFFFFFFF)],
                       [{'rsi': v, 'rdi': w} for v in (0, 5, M, 1 << 40) for w in (0, 7, M)]))
    ok &= run_all(cs, 'lea')

    # 4. load and store
    cs = []
    for width in range(4):
        for o in OFFSETS + [-3, 1, 2, 6, 7]:
            cs.append(Case(f'load w{width} {o}', [('load', 'rax', width, 'rsi', o)], [{'rsi': 0}, {'rsi': 4096}], mem=True))
            cs.append(Case(f'store w{width} {o}', [('store', width, 'rsi', o, 'rcx')],
                           [{'rsi': 0, 'rcx': v} for v in (0, M, 0x1122334455667788)], watch=[o], mem=True))
    ok &= run_all(cs, 'memory')

    # 4b. acquiring loads and the fence
    cs = []
    for width in range(4):
        for o in [0, 8, 64, 4096, 5000, -8, -256, -264, 1 << 20, 100000]:
            if o % (1 << width):
                continue
            cs.append(Case(f'loadacq w{width} {o}', [('fence',), ('loadacq', width, 'rax', 'rsi', o)], [{'rsi': 0}, {'rsi': 4096}], mem=True))
    ok &= run_all(cs, 'acquire')

    # 5. other arithmetic
    cs = []
    two = pairs(20)
    for s in [('reg', 'rcx'), ('imm', 3), ('imm', -7), ('imm', 0x12345678), ('mem', 'rsi', 16), ('mem', 'rsi', 100000)]:
        cs.append(Case(f'imul {s}', [('imul', 'rax', s)], [dict(d, rsi=0) for d in two], mem=(s[0] == 'mem')))
    for r in ['rcx', 'r8', 'rax', 'rdx']:
        cs.append(Case(f'mul {r}', [('mul', r)], [dict(d, r8=random.getrandbits(64), rdx=random.getrandbits(64)) for d in two]))
    divs = []
    for d in two:
        if d['rcx']:
            divs.append(dict(d, rdx=0, r8=d['rcx']))
    cs.append(Case('div rcx', [('div', 'rcx')], divs))
    cs.append(Case('div r8', [('div', 'r8')], divs))
    sd = []
    for d in two:
        if d['rcx'] and not (d['rax'] == 1 << 63 and d['rcx'] == M):
            sd.append(d)
    cs.append(Case('cqo idiv rcx', [('cqo',), ('idiv', 'rcx')], sd))
    for op in ['shl', 'shr', 'sar']:
        cs.append(Case(f'shift {op}', [('shift', op, 'rax')], [{'rax': v, 'rcx': c} for v in (1, M, 1 << 63, 0x123456789ABCDEF0) for c in (0, 1, 7, 31, 32, 63, 64, 65, 127, 1000)]))
        for c in (0, 1, 7, 31, 32, 33, 62, 63):
            cs.append(Case(f'shiftimm {op} {c}', [('shiftimm', op, 'rax', c)], [{'rax': v} for v in (1, M, 1 << 63, 0x123456789ABCDEF0)]))
    for c in (0, 1, 8, 32, 63):
        cs.append(Case(f'rorx {c}', [('rorx', 'rax', c)], [{'rax': v} for v in (1, M, 1 << 63, 0x123456789ABCDEF0)]))
    for op in ['popcnt', 'lzcnt', 'tzcnt']:
        cs.append(Case(f'bits {op}', [('bits', op, 'rdx', 'rax')], [{'rax': v, 'rdx': 77} for v in vals(20)]))
        cs.append(Case(f'bits {op} same', [('bits', op, 'rax', 'rax')], [{'rax': v} for v in vals(20)]))
    for c in ALL10:
        cs.append(Case(f'cmov {c}', [('alu', 'cmp', 'rax', ('reg', 'rcx')), ('cmov', c, 'rdx', 'r8'), ('set', c, 'rbx')],
                       [dict(d, rdx=11, r8=22) for d in pairs(4)]))
    for w in range(3):
        cs.append(Case(f'zext {w}', [('zext', 'rax', w)], [{'rax': v} for v in vals(8)]))
        cs.append(Case(f'sext {w}', [('sext', 'rax', w)], [{'rax': v} for v in vals(8)]))
    cs.append(Case('zext 3', [('zext', 'rax', 3)], [{'rax': v} for v in vals(8)]))
    ok &= run_all(cs, 'arith')

    # 6. atomics
    cs = []
    for width in range(4):
        for o in [0, 8, 64, 5000, -8, 100000]:
            n = 1 << width
            if o % n:
                continue
            cs.append(Case(f'swap w{width} {o}', [('locked', 'swap', width, 'rsi', o, 'rcx')], [{'rsi': 0, 'rcx': v} for v in (0, M, 0x1122334455667788)], watch=[o], mem=True))
            cs.append(Case(f'xadd w{width} {o}', [('locked', 'add', width, 'rsi', o, 'rcx')], [{'rsi': 0, 'rcx': v} for v in (0, 1, M, 0x1122334455667788)], watch=[o], mem=True))
            old = [mem_byte(o + i) for i in range(n)]
            oldv = sum(b << (8 * i) for i, b in enumerate(old))
            inits = []
            for expected in (oldv, oldv ^ 1, 0, M):
                inits.append({'rsi': 0, 'rax': expected, 'rdx': 0xA5A5A5A5A5A5A5A5})
            cs.append(Case(f'cas w{width} {o}', [('locked', 'cas', width, 'rsi', o, 'rdx'), ('set', 'equal', 'rbx'), ('set', 'notequal', 'r8')],
                           inits, watch=[o], mem=True))
    ok &= run_all(cs, 'atomics')

    # 7. the stack pointer
    cs = []
    for n in [16, 32, 4080, 4096, 65536, 0x100000, 0x1000000, 0x1000010, 0x7FFFFFF0, 0xFFF000]:
        cs.append(Case(f'rsp lea -{n}', [('lea', 'rsp', 'rsp', -n)], [{}], check_sp=True))
        cs.append(Case(f'rsp lea +{n}', [('lea', 'rsp', 'rsp', n)], [{}], check_sp=True))
        if n < 0x7FFFFFFF:
            cs.append(Case(f'rsp sub {n}', [('alu', 'sub', 'rsp', ('imm', n))], [{}], check_sp=True))
            cs.append(Case(f'rsp add {n}', [('alu', 'add', 'rsp', ('imm', n))], [{}], check_sp=True))
    cs.append(Case('rsp sub rcx', [('alu', 'sub', 'rsp', ('reg', 'rcx'))], [{'rcx': 4096}, {'rcx': 1 << 30}], check_sp=True))
    cs.append(Case('rsp add rcx', [('alu', 'add', 'rsp', ('reg', 'rcx'))], [{'rcx': 4096}, {'rcx': 1 << 30}], check_sp=True))
    cs.append(Case('store rsp', [('lea', 'rsp', 'rsp', -64), ('mov', 'rax', ('reg', 'rsp')), ('lea', 'rsp', 'rsp', 64)], [{}], check_sp=True, regs_ignored=['rax']))
    # a conditional move into or from rsp (csel reads register 31 as zero); rax is 3 or 4 against 3
    for c in ('equal', 'notequal', 'below', 'above'):
        cs.append(Case(f'cmov rsp from rcx {c}', [('lea', 'rcx', 'rsp', 32), ('alu', 'cmp', 'rax', ('imm', 3)), ('cmov', c, 'rsp', 'rcx')],
                       [{'rax': 3}, {'rax': 4}, {'rax': 2}], check_sp=True, regs_ignored=['rcx']))
        cs.append(Case(f'cmov rdx from rsp {c}', [('lea', 'rdx', 'rsp', 5), ('alu', 'cmp', 'rax', ('imm', 3)), ('cmov', c, 'rdx', 'rsp'), ('alu', 'sub', 'rdx', ('reg', 'rsp'))],
                       [{'rax': 3}, {'rax': 4}, {'rax': 2}], check_sp=True))
    cs.append(Case('mov32 from rsp', [('mov32', 'rax', ('reg', 'rsp')), ('alu32', 'sub', 'rax', ('reg', 'rsp'))], [{'rax': 7}], check_sp=True))
    cs.append(Case('cmov rsp from rsp', [('alu', 'cmp', 'rax', ('imm', 3)), ('cmov', 'equal', 'rsp', 'rsp')], [{'rax': 3}, {'rax': 4}], check_sp=True))
    ok &= run_all(cs, 'stack')

    # 8. float comparisons and conversions
    D = [0.0, -0.0, 1.0, -1.0, 1.5, float('inf'), float('-inf'), float('nan'), 1e30, -1e-30, 2.0]
    def dbits(x): return struct.unpack('<Q', struct.pack('<d', x))[0]
    def sbits(x): return struct.unpack('<I', struct.pack('<f', x))[0]
    conds = ['floatless', 'floatlessorequal', 'floatgreater', 'floatgreaterorequal', 'parity', 'feq', 'fne', 'lt_nan', 'le_nan']
    regs = ['rbx', 'r8', 'r9', 'r10', 'r11', 'r12', 'r13', 'r14', 'r15']
    cs = []
    for prec, bits in (('double', dbits), ('single', sbits)):
        seq = [('toxmm', 0, 'rax'), ('toxmm', 1, 'rcx'), ('ucomis', prec, 0, 1)] + [('set', c, regs[i]) for i, c in enumerate(conds)]
        cs.append(Case(f'ucomis {prec}', seq, [{'rax': bits(a), 'rcx': bits(b)} for a in D for b in D]))
    ok &= run_all(cs, 'floats')

    cs = []
    F = [0.0, -0.0, 1.5, -1.5, 1e30, -1e30, 9.3e18, -9.3e18, 9.223372036854775e18, 9223372036854774784.0, -9223372036854777856.0, 2.0**63, -2.0**63, float('inf'), float('-inf'), float('nan'), 0.9999, -0.9999, 123456.789]
    for prec, bits in (('double', dbits), ('single', sbits)):
        cs.append(Case(f'f2i {prec}', [('toxmm', 0, 'rax'), ('f2i', prec, 'rcx', 0)], [{'rax': bits(a)} for a in F if prec == 'double' or abs(a) < 1e38]))
    ok &= run_all(cs, 'f2i')
    ok &= quick_cases()
    return ok


def quick_cases():
    """The instructions that the quick generator needs: 32-bit forms, indexed operands, bit fields."""
    ok = True
    ix = lambda base, index, scale, offset: ('ix', base, index, scale, offset)
    # 32-bit ALU
    cs = []
    for op in ['add', 'sub', 'and', 'or', 'xor', 'cmp']:
        srcs = [('reg', 'rcx')] + [('mem', 'rsi', o) for o in OFFSETS] + [('imm', n) for n in IMMS]
        srcs += [ix('rsi', 'rdx', 2, 12), ix('rsi', 'rdx', 0, 0)]
        if op == 'add':
            conds = ['equal', 'notequal', 'less', 'greaterorequal', 'lessorequal', 'greater', 'carry']
        elif op in ('and', 'or', 'xor'):
            conds = ['equal', 'notequal', 'less', 'greaterorequal']
        else:
            conds = ALL10
        for s_ in srcs:
            seq = [('alu32', op, 'rax', s_)] + [('set', c, CONDS_REGS[i]) for i, c in enumerate(conds)]
            inits = pairs(6)
            for d in inits:
                d['rsi'] = random.choice([0, 4096, 16])
                d['rdx'] = random.choice([0, 1, 3, -2 & M])
            cs.append(Case(f'alu32 {op} {s_}', seq, inits, mem=(s_[0] in ('mem', 'ix'))))
    ok &= run_all(cs, 'alu32')
    cs = []
    for first, second, conds in [('add', 'adc', ['equal', 'notequal', 'less', 'greaterorequal', 'lessorequal', 'greater', 'carry']),
                                 ('sub', 'sbb', ALL10), ('cmp', 'sbb', ALL10)]:
        for s_ in [('reg', 'rcx'), ('imm', 0), ('imm', 1), ('imm', -1), ('imm', 0x12345678), ('mem', 'rsi', 8)]:
            seq = [('alu32', first, 'r8', ('reg', 'r9')), ('alu32', second, 'rax', s_)]
            seq += [('set', c, CONDS_REGS[i]) for i, c in enumerate(conds) if CONDS_REGS[i] not in ('r8', 'r9')]
            inits = [{'r8': random.choice([0, 1, M32, 1 << 31, random.getrandbits(64)]),
                      'r9': random.choice([0, 1, M32, 1 << 31, random.getrandbits(64)]),
                      'rax': random.choice([0, 1, M32, 1 << 31, random.getrandbits(64)]),
                      'rcx': random.choice([0, 1, M32, 1 << 31, random.getrandbits(64)]), 'rsi': 0} for _ in range(40)]
            cs.append(Case(f'{first},{second} 32 {s_}', seq, inits, mem=(s_[0] == 'mem')))
    ok &= run_all(cs, 'chains32')
    # moves, products, shifts, bit counts
    cs = []
    for s_ in [('reg', 'rcx'), ('imm', 5), ('imm', -5), ('mem', 'rsi', 3), ('mem', 'rsi', 40000), ix('rsi', 'rdx', 1, -6)]:
        inits = [{'rcx': v, 'rsi': 0, 'rdx': 7, 'rax': 0xFFFFFFFFFFFFFFFF} for v in vals(6)]
        cs.append(Case(f'mov32 {s_}', [('mov32', 'rax', s_)], inits, mem=(s_[0] in ('mem', 'ix'))))
        cs.append(Case(f'imul32 {s_}', [('imul32', 'rax', s_)], [dict(i, rax=random.getrandbits(64)) for i in inits], mem=(s_[0] in ('mem', 'ix'))))
    for op in ['shl', 'shr', 'sar']:
        cs.append(Case(f'shift32 {op}', [('shift32', op, 'rax')], [{'rax': v, 'rcx': c} for v in (1, M, 1 << 31, 0x89ABCDEF, 0x7FFFFFFF) for c in (0, 1, 7, 31, 32, 33, 63, 64, 1000)]))
        for c in (0, 1, 7, 15, 16, 30, 31):
            cs.append(Case(f'shiftimm32 {op} {c}', [('shiftimm32', op, 'rax', c)], [{'rax': v} for v in (1, M, 1 << 31, 0x89ABCDEF, 0x7FFFFFFF)]))
    for c in (0, 1, 8, 31):
        cs.append(Case(f'rorx32 {c}', [('rorx32', 'rax', c)], [{'rax': v} for v in (1, M, 1 << 31, 0x89ABCDEF)]))
    for op in ['popcnt', 'lzcnt', 'tzcnt']:
        cs.append(Case(f'bits32 {op}', [('bits32', op, 'rdx', 'rax')], [{'rax': v, 'rdx': 77} for v in vals(20)]))
        cs.append(Case(f'bits32 {op} same', [('bits32', op, 'rax', 'rax')], [{'rax': v} for v in vals(20)]))
    ok &= run_all(cs, 'words32')
    # extends
    cs = []
    for width in range(4):
        for signed in (False, True):
            cs.append(Case(f'extend reg {width} {signed}', [('extend', 'rdx', width, ('reg', 'rax'), signed)], [{'rax': v} for v in vals(10)]))
            for o in [0, 1, 2, 3, 8, -1, -257, 4097, 100000] + FAR:
                cs.append(Case(f'extend mem {width} {signed} {o}', [('extend', 'rax', width, ('mem', 'rsi', o), signed)], [{'rsi': 0}, {'rsi': 8}], mem=True))
            for scale in range(4):
                for o in (0, 24, -9):
                    cs.append(Case(f'extend ix {width} {signed} {scale} {o}', [('extend', 'rax', width, ix('rsi', 'rdx', scale, o), signed)],
                                   [{'rsi': 0, 'rdx': v} for v in (0, 1, 5, -3 & M, 1000)], mem=True))
    ok &= run_all(cs, 'extend')
    # indexed loads, stores and lea
    cs = []
    for width in range(4):
        for scale in range(4):
            for o in (0, 8, -8, 17, 4096, -4096, 1 << 20):
                cs.append(Case(f'loadix {width} {scale} {o}', [('loadix', 'rax', width, 'rsi', 'rdx', scale, o)],
                               [{'rsi': b, 'rdx': v} for b in (0, 4096) for v in (0, 1, 3, -5 & M, 100, 4000)], mem=True))
                for v in (0, 3, -5 & M):
                    addr = ((v - (1 << 64) if v >> 63 else v) << scale) + o
                    cs.append(Case(f'storeix {width} {scale} {o} {v}', [('storeix', width, 'rsi', 'rdx', scale, o, 'rcx')],
                                   [{'rsi': 0, 'rdx': v, 'rcx': x} for x in (0, M, 0x1122334455667788)], watch=[addr], mem=True))
    for scale in range(4):
        for o in (0, 1, -1, 4095, 4096, 0x1000000, 0x7FFFFFF, -0x1000000):
            cs.append(Case(f'leaix {scale} {o}', [('leaix', 'rax', 'rsi', 'rdx', scale, o)],
                           [{'rsi': b, 'rdx': v} for b in (0, 5, M, 1 << 40) for v in (0, 1, -1 & M, 12345)]))
    ok &= run_all(cs, 'indexed')
    # bit fields
    cs = []
    for lsb, width in [(0, 1), (8, 4), (0, 32), (32, 32), (56, 8), (63, 1), (0, 64), (13, 27), (1, 62)]:
        cs.append(Case(f'insertbits {lsb} {width}', [('insertbits', 'rax', 'rcx', lsb, width)], [{'rax': a, 'rcx': b} for a in vals(4) for b in vals(4)]))
        for signed in (False, True):
            cs.append(Case(f'extractbits {lsb} {width} {signed}', [('extractbits', 'rax', 'rcx', lsb, width, signed)], [{'rax': a, 'rcx': b} for a in vals(4) for b in vals(4)]))
    ok &= run_all(cs, 'fields')
    # release stores
    cs = []
    for width in range(4):
        for o in (0, 8, 64, 4096, 5000, -8, 100000):
            if o % (1 << width):
                continue
            cs.append(Case(f'storerel {width} {o}', [('storerel', width, 'rsi', o, 'rcx')], [{'rsi': 0, 'rcx': v} for v in (0, M, 0x1122334455667788)], watch=[o], mem=True))
    ok &= run_all(cs, 'release')
    # floats in memory, moves, 32-bit conversions
    import struct
    cs = []
    for p in ('single', 'double'):
        n = 4 if p == 'single' else 8
        for x in (0, 3, 8, 15):
            for o in [0, 8, 4, -8, -3, 4096, 100000, 1 << 20] + FAR:
                if p == 'double' and o % 8 and False:
                    continue
                cs.append(Case(f'loadfloat {p} {x} {o}', [('loadfloat', p, x, 'rsi', o), ('fromxmm', p, 'rax', x)], [{'rsi': 0}, {'rsi': 4096}], mem=True))
                cs.append(Case(f'storefloat {p} {x} {o}', [('toxmm', x, 'rcx'), ('storefloat', p, 'rsi', o, x)],
                               [{'rsi': 0, 'rcx': v} for v in (0, M, 0x1122334455667788)], watch=[o], mem=True))
            for scale in range(4):
                for o in (0, 24, -9):
                    cs.append(Case(f'loadfloatix {p} {x} {scale} {o}', [('loadfloatix', p, x, 'rsi', 'rdx', scale, o), ('fromxmm', p, 'rax', x)],
                                   [{'rsi': 0, 'rdx': v} for v in (0, 1, 5, -3 & M)], mem=True))
                    addr = (5 << scale) + o
                    cs.append(Case(f'storefloatix {p} {x} {scale} {o}', [('toxmm', x, 'rcx'), ('storefloatix', p, 'rsi', 'rdx', scale, o, x)],
                                   [{'rsi': 0, 'rdx': 5, 'rcx': v} for v in (0, M, 0x1122334455667788)], watch=[addr], mem=True))
        cs.append(Case(f'movefloat {p}', [('toxmm', 1, 'rcx'), ('movefloat', 9, 1), ('fromxmm', p, 'rax', 9), ('clearfloat', 1), ('fromxmm', 'double', 'rdx', 1)],
                       [{'rcx': v, 'rdx': 99} for v in (0, M, 0x1122334455667788)]))
    D = [0.0, -0.0, 1.0, -1.0, 1.5, -2.5, 2147483647.0, 2147483647.5, 2147483647.999999, 2147483647.9999998, 2147483520.0, -2147483648.0, -2147483648.5, -2147483648.9999998, -2147483904.0, 2147483648.0, -2147483649.0, 3e9, -3e9, 1e30, float('inf'), float('-inf'), float('nan'), 0.9999, 123456.789]
    for p, bits in (('double', lambda f: struct.unpack('<Q', struct.pack('<d', f))[0]), ('single', lambda f: struct.unpack('<I', struct.pack('<f', f))[0])):
        fs = [f for f in D if p == 'double' or abs(f) < 1e38 or f != f or f in (float('inf'), float('-inf'))]
        cs.append(Case(f'f2i32 {p}', [('toxmm', 0, 'rax'), ('f2i32', p, 'rcx', 0)], [{'rax': bits(f), 'rcx': 5} for f in fs]))
        cs.append(Case(f'i2f32 {p}', [('i2f32', p, 8, 'rax'), ('fromxmm', p, 'rcx', 8)], [{'rax': v} for v in vals(12)]))
    ok &= run_all(cs, 'floats32')
    # all 16 bytes of a vector register
    cs = []
    for o in (0, 16, 4096, 65520, -16, 3, -256, 255, 100000, 1 << 20):
        for x in (0, 7, 8, 15):
            cs.append(Case(f'vector {x} {o}', [('loadvector', x, 'rsi', o), ('movevector', 15 - x, x), ('storevector', 'rsi', 1 << 21, 15 - x)],
                           [{'rsi': 0}], watch=[1 << 21], mem=True))
            cs.append(Case(f'vector store {x} {o}', [('loadvector', x, 'rsi', 64), ('storevector', 'rsi', o + 4096 if o < 64 else o, x)],
                           [{'rsi': 0}], watch=[o + 4096 if o < 64 else o], mem=True))
    ok &= run_all(cs, 'vectors')
    return ok


if __name__ == '__main__':
    ok = main()
    print('ALL OK' if ok else 'SOME FAILED')
    sys.exit(0 if ok else 1)
