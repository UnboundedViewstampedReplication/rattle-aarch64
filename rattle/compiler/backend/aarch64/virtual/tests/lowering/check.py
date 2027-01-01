# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""Checks `lower_spec` (specs/Lowering.antt) against the emit layer's lowering.

`../../../baseline/tests/lowering/lowering_model.py` is a line by line copy of `lower.rt` that writes
GNU assembler text, and was tested on a real core. For each instruction below, this writes that text,
assembles it, and compares its bytes with `encode` of the same instruction, which `antt nf` computes
from `lower_spec` and the AArch64 encoding spec. Usage: check.py ANTT_PROJECT_DIR (see check.sh).
"""

import os
import random
import re
import subprocess
import sys

sys.dont_write_bytecode = True
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(here, '../../../baseline/tests/lowering'))
import lowering_model as model  # noqa: E402

for _name, _test in (('carry', 'hs'), ('nocarry', 'lo'), ('floatequal', 'eq'), ('floatnotequal', 'ne'),
                    ('overflow', 'vs'), ('nooverflow', 'vc'),
                    ('negative', 'mi'), ('notnegative', 'pl')):
    model.COND.setdefault(_name, _test)
M = (1 << 64) - 1
random.seed(7)

ROLES = ['rax', 'rcx', 'rdx', 'rbx', 'rsp', 'rbp', 'rsi', 'rdi', 'r8', 'r9', 'r10', 'r11', 'r12', 'r13', 'r14', 'r15']
CONDS = ['below', 'aboveorequal', 'equal', 'notequal', 'beloworequal', 'above', 'parity', 'noparity', 'less',
         'greaterorequal', 'lessorequal', 'greater']
OFFSETS = [0, 8, 16, 4088, 4096, 32760, 32768, 3, 5, -8, -256, -257, 1 << 20, -(1 << 20), 1 << 24, -(1 << 24),
           (1 << 24) - 8, 4097, 65536 + 8, 0x7FFFFFFF, -0x80000000, 0x12345678, 255, 256, 4095,
           -4096, -4097, -4099, -4352, -22440, -32768, -32776, -0x1234568,
           -4095, -22443, (1 << 24) - 1, -(1 << 24) + 1, -(1 << 24) - 1, -(1 << 24) - 3]
IMMS = [0, 1, 4095, 4096, 4097, 8192, 0xFFF000, 0x1000000, 0x1000001, -1, -4095, -4096, -4097, 0x7FFFFFFF,
        -0x80000000, 0x12345678, -0xFFF000, 0xFFFFFF, 0x7FF000, 0xFFF, 0x1000, 0x7FFFFFFE, -0x7FFFFFFF]
WORDS = [0, 1, M, 1 << 63, (1 << 63) - 1, 0xFFFFFFFF, 0x100000000, 0xFFFF, 0x10000, 0xFFFF0000, 0xFFFF00000000,
         0xFFFF000000000000, M ^ 0xFFFF, M ^ (0xFFFF << 16), M ^ (0xFFFF << 32), M ^ (0xFFFF << 48),
         0x123456789ABCDEF0, 0x00000000FFFF0001, 0x0001000100010001, M - 4094, 0xFFFFFFFFFFFF0000,
         0xFFFF0000FFFF0000, 0x00FF00FF00FF00FF, 0xABCD0000EF010000] + [random.getrandbits(64) for _ in range(30)]


def cases():
    out = []
    for r in ROLES:
        for s in ROLES[::3]:
            out.append(('mov', r, ('reg', s)))
        for o in OFFSETS[:12]:
            out.append(('mov', r, ('mem', 'rsi', o)))
            out.append(('mov', r, ('mem', 'rsp', o)))
        for n in IMMS:
            out.append(('mov', r, ('imm', n)))
        for w in WORDS[:12]:
            out.append(('movabs', r, w))
    for w in WORDS:
        out.append(('movabs', 'rax', w))
        out.append(('movabs', 'rsp', w))
    for o in OFFSETS + IMMS:
        for to, base in (('rax', 'rsi'), ('rsi', 'rsi'), ('rsp', 'rsp'), ('rax', 'rsp'), ('rsp', 'rax')):
            if -(1 << 31) <= o < (1 << 31):
                out.append(('lea', to, base, o))
        out.append(('leawide', 'rdi', o & 0xFFFFFFFF))
        out.append(('leawide', 'rsp', o & 0xFFFFFFFF))
    for width in range(4):
        for o in OFFSETS + [-3, 1, 2, 6, 7]:
            for to in ('rax', 'rsp', 'r12'):
                out.append(('load', to, width, 'rsi', o))
                out.append(('load', to, width, 'rsp', o))
            for frm in ('rcx', 'rsp'):
                out.append(('store', width, 'rsi', o, frm))
                out.append(('store', width, 'rsp', o, frm))
        for r in ('rax', 'rbx'):
            out.append(('zext', r, width))
            out.append(('sext', r, width))
    for op in ['add', 'adc', 'sbb', 'and', 'or', 'sub', 'xor', 'cmp']:
        for left in ('rax', 'rsp', 'r12'):
            srcs = [('reg', 'rcx'), ('reg', 'rsp'), ('reg', left)]
            srcs += [('mem', 'rsi', o) for o in OFFSETS] + [('mem', 'rsp', o) for o in OFFSETS[:10]]
            srcs += [('imm', n) for n in IMMS]
            for s in srcs:
                out.append(('alu', op, left, s))
    for s in [('reg', 'rcx'), ('reg', 'rsp'), ('imm', 3), ('imm', -7), ('imm', 0x12345678)] + \
            [('mem', 'rsi', o) for o in OFFSETS[:12]]:
        out.append(('imul', 'rax', s))
        out.append(('imul', 'r12', s))
    for w in (2, 3):
        for to, left in [('rax', 'rax'), ('r12', 'rcx'), ('rcx', 'rcx'), ('rdx', 'rcx')]:
            for s in [('reg', 'rcx'), ('reg', 'rsp'), ('imm', 3), ('imm', -7), ('imm', 0x12345678)]:
                out.append(('imulchecked', w, to, left, s))
    out.append(('cqo',))
    for r in ['rcx', 'r8', 'rax', 'rdx', 'rbx']:
        out += [('mul', r), ('div', r), ('idiv', r)]
    for op in ['shl', 'shr', 'sar']:
        out.append(('shift', op, 'rax'))
        for c in (0, 1, 7, 31, 32, 63):
            out.append(('shiftimm', op, 'rax', c))
    for c in (0, 1, 8, 32, 63):
        out.append(('rorx', 'rax', c))
    for c in CONDS:
        for r in ('rax', 'rbx', 'r12'):
            out.append(('set', c, r))
        out.append(('cmov', c, 'rdx', 'r8'))
        out.append(('cmov', c, 'rax', 'rcx'))
    for op in ['popcnt', 'lzcnt', 'tzcnt']:
        out.append(('bits', op, 'rdx', 'rax'))
        out.append(('bits', op, 'rax', 'rax'))
    for width in range(4):
        for o in [0, 8, 64, 5000, -8, 100000, 3, 1 << 24, -(1 << 24)]:
            for op in ('swap', 'add', 'cas'):
                out.append(('locked', op, width, 'rsi', o, 'rcx'))
                out.append(('locked', op, width, 'rsp', o, 'rdx'))
    for x in range(8):
        out.append(('toxmm', x, 'rax'))
        for p in ('single', 'double'):
            out.append(('fromxmm', p, 'rcx', x))
            out.append(('f2i', p, 'rcx', x))
            out.append(('ucomis', p, x, (x + 1) % 8))
    return out + quick_cases()


def quick_cases():
    """The instructions of the quick generator: 32-bit forms, indexed operands, bit fields, memory floats."""
    out = []
    ix = lambda base, index, scale, offset: ('ix', base, index, scale, offset)
    srcs = [('reg', 'rcx'), ('reg', 'rsp'), ('imm', 5), ('imm', -5), ('imm', 0x12345678), ('imm', -0x80000000),
            ('mem', 'rsi', 3), ('mem', 'rsi', 40000), ('mem', 'rsp', 8), ix('rsi', 'rdx', 1, -6), ix('rsi', 'rdx', 2, 0),
            ix('rsp', 'rdx', 0, 0), ix('rsi', 'rdx', 3, 1 << 20)]
    for op in ['add', 'or', 'adc', 'sbb', 'and', 'sub', 'xor', 'cmp']:
        for left in ('rax', 'r12'):
            for s_ in srcs + [('mem', 'rsi', o) for o in OFFSETS] + [('imm', n) for n in IMMS]:
                out.append(('alu32', op, left, s_))
    for s_ in srcs:
        out += [('mov32', 'rax', s_), ('mov32', 'r12', s_), ('imul32', 'rax', s_), ('imul32', 'r12', s_)]
    for s_ in [ix('rsi', 'rdx', 1, -6), ix('rsi', 'rdx', 3, 0), ix('rsp', 'rdx', 0, 0), ix('rsi', 'rdx', 3, 1 << 20)]:
        for op in ['add', 'or', 'sbb', 'cmp']:
            out.append(('alu', op, 'rax', s_))
            out.append(('alu', op, 'rsp', s_))
        out.append(('imul', 'rax', s_))
    for op in ['shl', 'shr', 'sar']:
        out.append(('shift32', op, 'rax'))
        for c in (0, 1, 7, 15, 16, 30, 31):
            out.append(('shiftimm32', op, 'rax', c))
    for c in (0, 1, 8, 31):
        out.append(('rorx32', 'rax', c))
    for op in ['popcnt', 'lzcnt', 'tzcnt']:
        out += [('bits32', op, 'rdx', 'rax'), ('bits32', op, 'rax', 'rax')]
    for width in range(4):
        for signed in (False, True):
            out.append(('extend', 'rdx', width, ('reg', 'rax'), signed))
            for o in [0, 1, 2, 3, 8, -1, -257, 4097, 100000]:
                out.append(('extend', 'rax', width, ('mem', 'rsi', o), signed))
            for scale in range(4):
                for o in (0, 24, -9):
                    out.append(('extend', 'rax', width, ix('rsi', 'rdx', scale, o), signed))
    for width in range(4):
        for scale in range(4):
            for o in (0, 8, -8, 17, 4096, -4096, 1 << 20):
                for base in ('rsi', 'rsp'):
                    out.append(('loadix', 'rax', width, base, 'rdx', scale, o))
                    out.append(('storeix', width, base, 'rdx', scale, o, 'rcx'))
    for scale in range(4):
        for o in (0, 1, -1, 4095, 4096, 0x1000000, 0x7FFFFFF, -0x1000000):
            for base in ('rsi', 'rsp'):
                out.append(('leaix', 'rax', base, 'rdx', scale, o))
    for lsb, width in [(0, 1), (8, 4), (0, 32), (32, 32), (56, 8), (63, 1), (0, 64), (13, 27), (1, 62)]:
        out.append(('insertbits', 'rax', 'rcx', lsb, width))
        out.append(('extractbits', 'rax', 'rcx', lsb, width, False))
        out.append(('extractbits', 'rax', 'rcx', lsb, width, True))
    for width in range(4):
        for o in (0, 8, 64, 4096, 5000, -8, 100000):
            out.append(('storerel', width, 'rsi', o, 'rcx'))
            out.append(('storerel', width, 'rsp', o, 'rcx'))
            out.append(('loadacq', width, 'rax', 'rsi', o))
            out.append(('loadacq', width, 'rax', 'rsp', o))
    for p in ('single', 'double'):
        for x in (0, 3, 8, 15):
            for o in (0, 8, 4, -8, -3, 4096, 100000, 1 << 20):
                out.append(('loadfloat', p, x, 'rsi', o))
                out.append(('storefloat', p, 'rsi', o, x))
            for scale in range(4):
                for o in (0, 24, -9):
                    out.append(('loadfloatix', p, x, 'rsi', 'rdx', scale, o))
                    out.append(('storefloatix', p, 'rsi', 'rdx', scale, o, x))
        out.append(('movefloat', 9, 1))
        out.append(('clearfloat', 1))
        out.append(('clearfloat', 12))
        for x in (0, 7, 8, 15):
            out.append(('f2i32', p, 'rcx', x))
            out.append(('i2f32', p, x, 'rax'))
    for o in (0, 16, 4096, 65520, -16, 3, -256, 255, 100000, 1 << 20):
        for x in (0, 7, 8, 15):
            out.append(('loadvector', x, 'rsi', o))
            out.append(('storevector', 'rsi', o, x))
    out += [('movevector', 15, 0), ('movevector', 3, 12), ('fence',)]
    for c in ('floatless', 'floatlessorequal', 'floatgreater', 'floatgreaterorequal', 'floatequal', 'floatnotequal',
              'carry', 'nocarry', 'overflow', 'nooverflow',
              'negative', 'notnegative'):
        out += [('set', c, 'rax'), ('cmov', c, 'rdx', 'r8')]
    for c in ('equal', 'below', 'floatless'):
        out += [('cmov', c, 'rsp', 'r8'), ('cmov', c, 'rax', 'rsp'), ('cmov', c, 'rsp', 'rsp')]
    return out


REG = {r: r.capitalize() for r in ROLES}
WIDTH = {0: 'Bits8', 1: 'Bits16', 2: 'Bits32', 3: 'Bits64'}
CND = {'floatless': 'FloatLess', 'floatlessorequal': 'FloatLessOrEqual', 'floatgreater': 'FloatGreater',
       'floatgreaterorequal': 'FloatGreaterOrEqual', 'floatequal': 'FloatEqual', 'floatnotequal': 'FloatNotEqual',
       'carry': 'Carry', 'nocarry': 'NoCarry', 'overflow': 'Overflow', 'nooverflow': 'NoOverflow', 'negative': 'Negative', 'notnegative': 'NotNegative', 'below': 'Below', 'aboveorequal': 'AboveOrEqual', 'equal': 'Equal', 'notequal': 'NotEqual',
       'beloworequal': 'BelowOrEqual', 'above': 'Above', 'parity': 'Parity', 'noparity': 'NoParity',
       'less': 'Less', 'greaterorequal': 'GreaterOrEqual', 'lessorequal': 'LessOrEqual', 'greater': 'Greater'}
ALU = {'add': 'Add', 'or': 'Or', 'adc': 'Adc', 'sbb': 'Sbb', 'and': 'And', 'sub': 'Sub', 'xor': 'Xor', 'cmp': 'Cmp'}
SHIFT = {'shl': 'Shl', 'shr': 'Shr', 'sar': 'Sar'}
BITS = {'popcnt': 'Popcnt', 'lzcnt': 'Lzcnt', 'tzcnt': 'Tzcnt'}
PREC = {'single': 'Single', 'double': 'Double'}


def z(n):
    return f'(pos {n})' if n >= 0 else f'(negsuc {-n - 1})'


def addr(base, off):
    return f'(record {{ base = {REG[base]}; offset = {z(off)} }})'


def indexed(base, index, scale, offset):
    return f'(record {{ base = {REG[base]}; index = {REG[index]}; scale = {scale}; offset = {z(offset)} }})'


def bool_(b):
    return 'true' if b else 'false'


def source(s):
    if s[0] == 'reg':
        return f'(Reg {REG[s[1]]})'
    if s[0] == 'mem':
        return f'(Mem {addr(s[1], s[2])})'
    if s[0] == 'ix':
        return f'(Indexed {indexed(*s[1:])})'
    return f'(Imm {z(s[1])})'


def antt(ins):
    k = ins[0]
    if k == 'mov':
        return f'Mov {REG[ins[1]]} {source(ins[2])}'
    if k == 'movabs':
        return f'MovAbs {REG[ins[1]]} {ins[2] & M}'
    if k == 'lea':
        return f'Lea {REG[ins[1]]} {addr(ins[2], ins[3])}'
    if k == 'leawide':
        return f'LeaWide {REG[ins[1]]} {ins[2]}'
    if k == 'load':
        return f'Load {REG[ins[1]]} {WIDTH[ins[2]]} {addr(ins[3], ins[4])}'
    if k == 'store':
        return f'Store {WIDTH[ins[1]]} {addr(ins[2], ins[3])} {REG[ins[4]]}'
    if k == 'zext':
        return f'ZeroExtend {REG[ins[1]]} {WIDTH[ins[2]]}'
    if k == 'sext':
        return f'SignExtend {REG[ins[1]]} {WIDTH[ins[2]]}'
    if k == 'alu':
        return f'Alu {ALU[ins[1]]} {REG[ins[2]]} {source(ins[3])}'
    if k == 'imul':
        return f'Imul {REG[ins[1]]} {source(ins[2])}'
    if k == 'imulchecked':
        return f'ImulChecked {WIDTH[ins[1]]} {REG[ins[2]]} {REG[ins[3]]} {source(ins[4])}'
    if k == 'cqo':
        return 'Cqo'
    if k in ('mul', 'div', 'idiv'):
        return f'{k.capitalize()} {REG[ins[1]]}'
    if k == 'shift':
        return f'Shift {SHIFT[ins[1]]} {REG[ins[2]]}'
    if k == 'shiftimm':
        return f'ShiftImm {SHIFT[ins[1]]} {REG[ins[2]]} {ins[3]}'
    if k == 'rorx':
        return f'Rorx {REG[ins[1]]} {ins[2]}'
    if k == 'set':
        return f'Set {CND[ins[1]]} {REG[ins[2]]}'
    if k == 'cmov':
        return f'Cmov {CND[ins[1]]} {REG[ins[2]]} {REG[ins[3]]}'
    if k == 'bits':
        return f'Bits {BITS[ins[1]]} {REG[ins[2]]} {REG[ins[3]]}'
    if k == 'locked':
        op = {'swap': 'LockedOp.Swap', 'add': 'LockedOp.Add', 'cas': 'LockedOp.CompareSwap'}[ins[1]]
        return f'Locked {op} {WIDTH[ins[2]]} {addr(ins[3], ins[4])} {REG[ins[5]]}'
    if k == 'toxmm':
        return f'ToXmm Xmm{ins[1]} {REG[ins[2]]}'
    if k == 'fromxmm':
        return f'FromXmm {PREC[ins[1]]} {REG[ins[2]]} Xmm{ins[3]}'
    if k == 'f2i':
        return f'FloatToInt {PREC[ins[1]]} {REG[ins[2]]} Xmm{ins[3]}'
    if k == 'ucomis':
        return f'Ucomis {PREC[ins[1]]} Xmm{ins[2]} Xmm{ins[3]}'
    if k == 'mov32':
        return f'Mov32 {REG[ins[1]]} {source(ins[2])}'
    if k == 'alu32':
        return f'Alu32 {ALU[ins[1]]} {REG[ins[2]]} {source(ins[3])}'
    if k == 'imul32':
        return f'Imul32 {REG[ins[1]]} {source(ins[2])}'
    if k == 'shift32':
        return f'Shift32 {SHIFT[ins[1]]} {REG[ins[2]]}'
    if k == 'shiftimm32':
        return f'ShiftImm32 {SHIFT[ins[1]]} {REG[ins[2]]} {ins[3]}'
    if k == 'rorx32':
        return f'Rorx32 {REG[ins[1]]} {ins[2]}'
    if k == 'bits32':
        return f'Instruction.Bits32 {BITS[ins[1]]} {REG[ins[2]]} {REG[ins[3]]}'
    if k == 'extend':
        return f'Extend {REG[ins[1]]} {WIDTH[ins[2]]} {source(ins[3])} {bool_(ins[4])}'
    if k == 'loadix':
        return f'LoadIndexed {REG[ins[1]]} {WIDTH[ins[2]]} {indexed(*ins[3:7])}'
    if k == 'storeix':
        return f'StoreIndexed {WIDTH[ins[1]]} {indexed(*ins[2:6])} {REG[ins[6]]}'
    if k == 'leaix':
        return f'LeaIndexed {REG[ins[1]]} {indexed(*ins[2:6])}'
    if k == 'insertbits':
        return f'InsertBits {REG[ins[1]]} {REG[ins[2]]} {ins[3]} {ins[4]}'
    if k == 'extractbits':
        return f'ExtractBits {REG[ins[1]]} {REG[ins[2]]} {ins[3]} {ins[4]} {bool_(ins[5])}'
    if k == 'storerel':
        return f'StoreRelease {WIDTH[ins[1]]} {addr(ins[2], ins[3])} {REG[ins[4]]}'
    if k == 'loadacq':
        return f'LoadAcquire {WIDTH[ins[1]]} {REG[ins[2]]} {addr(ins[3], ins[4])}'
    if k == 'loadfloat':
        return f'LoadFloat {PREC[ins[1]]} Xmm{ins[2]} {addr(ins[3], ins[4])}'
    if k == 'storefloat':
        return f'StoreFloat {PREC[ins[1]]} {addr(ins[2], ins[3])} Xmm{ins[4]}'
    if k == 'loadfloatix':
        return f'LoadFloatIndexed {PREC[ins[1]]} Xmm{ins[2]} {indexed(*ins[3:7])}'
    if k == 'storefloatix':
        return f'StoreFloatIndexed {PREC[ins[1]]} {indexed(*ins[2:6])} Xmm{ins[6]}'
    if k == 'loadvector':
        return f'LoadVector Xmm{ins[1]} {addr(ins[2], ins[3])}'
    if k == 'storevector':
        return f'StoreVector {addr(ins[1], ins[2])} Xmm{ins[3]}'
    if k == 'movevector':
        return f'MoveVector Xmm{ins[1]} Xmm{ins[2]}'
    if k == 'movefloat':
        return f'MoveFloat Xmm{ins[1]} Xmm{ins[2]}'
    if k == 'clearfloat':
        return f'ClearFloat Xmm{ins[1]}'
    if k == 'i2f32':
        return f'IntToFloat32 {PREC[ins[1]]} Xmm{ins[2]} {REG[ins[3]]}'
    if k == 'f2i32':
        return f'FloatToInt32 {PREC[ins[1]]} {REG[ins[2]]} Xmm{ins[3]}'
    if k == 'fence':
        return 'Fence'
    raise ValueError(k)


# What the model has no case for: written here as assembler text, from `lower.rt`.
EXTRA = [
    ('Float FloatOp.Add Single Xmm1 Xmm2', 'fadd s1, s1, s2'),
    ('Float FloatOp.Sub Double Xmm3 Xmm0', 'fsub d3, d3, d0'),
    ('Float FloatOp.Mul Double Xmm4 Xmm5', 'fmul d4, d4, d5'),
    ('Float FloatOp.Div Single Xmm6 Xmm7', 'fdiv s6, s6, s7'),
    ('Float FloatOp.Sqrt Double Xmm1 Xmm2', 'fsqrt d1, d2'),
    ('Float (FloatOp.Round TiesEven) Double Xmm1 Xmm2', 'frintn d1, d2'),
    ('Float (FloatOp.Round TowardNegative) Single Xmm1 Xmm2', 'frintm s1, s2'),
    ('Float (FloatOp.Round TowardPositive) Double Xmm1 Xmm2', 'frintp d1, d2'),
    ('Float (FloatOp.Round TowardZero) Single Xmm1 Xmm2', 'frintz s1, s2'),
    ('MulAdd Double Xmm1 Xmm2 Xmm3', 'fmadd d1, d2, d3, d1'),
    ('FloatThree FloatOp.Sub Double Xmm1 Xmm2 Xmm3', 'fsub d1, d2, d3'),
    ('IntToFloat Double Xmm1 Rax', 'scvtf d1, x9'),
    ('IntToFloat Single Xmm1 Rcx', 'scvtf s1, x3'),
    ('FloatToFloat Single Xmm1 Xmm2', 'fcvt s1, d2'),
    ('FloatToFloat Double Xmm1 Xmm2', 'fcvt d1, s2'),
    ('CallIndirect Rax', 'blr x9'),
    ('CallIndirect Rbx', 'blr x19'),
    ('JumpIndirect Rcx', 'br x3'),
    ('Ret', 'ret'),
    ('Ud2', 'udf #0'),
    ('Pause', 'yield'),
    ('Trap', 'brk #0'),
    ('EnterFrame', 'stp x29, x30, [sp, #-16]!\n    mov x29, sp'),
    ('LeaveFrame', 'mov sp, x29\n    ldp x29, x30, [sp], #16\n    ret'),
    ('Relative Jump 0', 'b .+4'),
    ('Relative Jump 4', 'b .+8'),
    ('Relative Call 100', 'bl .+104'),
    ('Relative (JumpIf Equal) 16', 'b.ne .+8\n    b .+20'),
    ('Relative (JumpIf Parity) 40', 'b.vc .+8\n    b .+44'),
    ('Relative (JumpIf Less) 0', 'b.ge .+8\n    b .+4'),
    ('Relative (LoadAddress Rax) 8', 'adr x9, .+12'),
    ('Relative (LoadAddress Rsi) 4092', 'adr x1, .+4096'),
    ('Unary UnaryOp.Neg Bits8 Rax', 'lsl w16, w9, #24\n    subs w16, wzr, w16\n    lsr w16, w16, #24\n    bfi x9, x16, #0, #8'),
    ('Unary UnaryOp.Not Bits8 Rax', 'movz x16, #255\n    eor x9, x9, x16'),
    ('Unary UnaryOp.Inc Bits8 Rax', 'lsl w16, w9, #24\n    movz x17, #256, lsl #16\n    adds w16, w16, w17\n    lsr w16, w16, #24\n    bfi x9, x16, #0, #8'),
    ('Unary UnaryOp.Dec Bits8 Rax', 'lsl w16, w9, #24\n    movz x17, #256, lsl #16\n    subs w16, w16, w17\n    lsr w16, w16, #24\n    bfi x9, x16, #0, #8'),
    ('Unary UnaryOp.Neg Bits16 Rax', 'lsl w16, w9, #16\n    subs w16, wzr, w16\n    lsr w16, w16, #16\n    bfi x9, x16, #0, #16'),
    ('Unary UnaryOp.Not Bits16 Rax', 'movz x16, #65535\n    eor x9, x9, x16'),
    ('Unary UnaryOp.Inc Bits16 Rax', 'lsl w16, w9, #16\n    movz x17, #1, lsl #16\n    adds w16, w16, w17\n    lsr w16, w16, #16\n    bfi x9, x16, #0, #16'),
    ('Unary UnaryOp.Dec Bits16 Rax', 'lsl w16, w9, #16\n    movz x17, #1, lsl #16\n    subs w16, w16, w17\n    lsr w16, w16, #16\n    bfi x9, x16, #0, #16'),
    ('Unary UnaryOp.Neg Bits32 Rax', 'subs w9, wzr, w9'),
    ('Unary UnaryOp.Not Bits32 Rax', 'movn x16, #0\n    eor w9, w9, w16'),
    ('Unary UnaryOp.Inc Bits32 Rax', 'adds w9, w9, #1'),
    ('Unary UnaryOp.Dec Bits32 Rax', 'subs w9, w9, #1'),
    ('Unary UnaryOp.Swap Bits32 Rax', 'rev w9, w9'),
    ('Unary UnaryOp.Neg Bits64 Rax', 'subs x9, xzr, x9'),
    ('Unary UnaryOp.Not Bits64 Rax', 'movn x16, #0\n    eor x9, x9, x16'),
    ('Unary UnaryOp.Inc Bits64 Rax', 'adds x9, x9, #1'),
    ('Unary UnaryOp.Dec Bits64 Rax', 'subs x9, x9, #1'),
    ('Unary UnaryOp.Swap Bits64 Rax', 'rev x9, x9'),
    ('Unary UnaryOp.Neg Bits8 Rcx', 'lsl w16, w3, #24\n    subs w16, wzr, w16\n    lsr w16, w16, #24\n    bfi x3, x16, #0, #8'),
    ('Unary UnaryOp.Not Bits8 Rcx', 'movz x16, #255\n    eor x3, x3, x16'),
    ('Unary UnaryOp.Inc Bits8 Rcx', 'lsl w16, w3, #24\n    movz x17, #256, lsl #16\n    adds w16, w16, w17\n    lsr w16, w16, #24\n    bfi x3, x16, #0, #8'),
    ('Unary UnaryOp.Dec Bits8 Rcx', 'lsl w16, w3, #24\n    movz x17, #256, lsl #16\n    subs w16, w16, w17\n    lsr w16, w16, #24\n    bfi x3, x16, #0, #8'),
    ('Unary UnaryOp.Neg Bits16 Rcx', 'lsl w16, w3, #16\n    subs w16, wzr, w16\n    lsr w16, w16, #16\n    bfi x3, x16, #0, #16'),
    ('Unary UnaryOp.Not Bits16 Rcx', 'movz x16, #65535\n    eor x3, x3, x16'),
    ('Unary UnaryOp.Inc Bits16 Rcx', 'lsl w16, w3, #16\n    movz x17, #1, lsl #16\n    adds w16, w16, w17\n    lsr w16, w16, #16\n    bfi x3, x16, #0, #16'),
    ('Unary UnaryOp.Dec Bits16 Rcx', 'lsl w16, w3, #16\n    movz x17, #1, lsl #16\n    subs w16, w16, w17\n    lsr w16, w16, #16\n    bfi x3, x16, #0, #16'),
    ('Unary UnaryOp.Neg Bits32 Rcx', 'subs w3, wzr, w3'),
    ('Unary UnaryOp.Not Bits32 Rcx', 'movn x16, #0\n    eor w3, w3, w16'),
    ('Unary UnaryOp.Inc Bits32 Rcx', 'adds w3, w3, #1'),
    ('Unary UnaryOp.Dec Bits32 Rcx', 'subs w3, w3, #1'),
    ('Unary UnaryOp.Swap Bits32 Rcx', 'rev w3, w3'),
    ('Unary UnaryOp.Neg Bits64 Rcx', 'subs x3, xzr, x3'),
    ('Unary UnaryOp.Not Bits64 Rcx', 'movn x16, #0\n    eor x3, x3, x16'),
    ('Unary UnaryOp.Inc Bits64 Rcx', 'adds x3, x3, #1'),
    ('Unary UnaryOp.Dec Bits64 Rcx', 'subs x3, x3, #1'),
    ('Unary UnaryOp.Swap Bits64 Rcx', 'rev x3, x3'),
    ('Unary UnaryOp.Neg Bits8 Rbx', 'lsl w16, w19, #24\n    subs w16, wzr, w16\n    lsr w16, w16, #24\n    bfi x19, x16, #0, #8'),
    ('Unary UnaryOp.Not Bits8 Rbx', 'movz x16, #255\n    eor x19, x19, x16'),
    ('Unary UnaryOp.Inc Bits8 Rbx', 'lsl w16, w19, #24\n    movz x17, #256, lsl #16\n    adds w16, w16, w17\n    lsr w16, w16, #24\n    bfi x19, x16, #0, #8'),
    ('Unary UnaryOp.Dec Bits8 Rbx', 'lsl w16, w19, #24\n    movz x17, #256, lsl #16\n    subs w16, w16, w17\n    lsr w16, w16, #24\n    bfi x19, x16, #0, #8'),
    ('Unary UnaryOp.Neg Bits16 Rbx', 'lsl w16, w19, #16\n    subs w16, wzr, w16\n    lsr w16, w16, #16\n    bfi x19, x16, #0, #16'),
    ('Unary UnaryOp.Not Bits16 Rbx', 'movz x16, #65535\n    eor x19, x19, x16'),
    ('Unary UnaryOp.Inc Bits16 Rbx', 'lsl w16, w19, #16\n    movz x17, #1, lsl #16\n    adds w16, w16, w17\n    lsr w16, w16, #16\n    bfi x19, x16, #0, #16'),
    ('Unary UnaryOp.Dec Bits16 Rbx', 'lsl w16, w19, #16\n    movz x17, #1, lsl #16\n    subs w16, w16, w17\n    lsr w16, w16, #16\n    bfi x19, x16, #0, #16'),
    ('Unary UnaryOp.Neg Bits32 Rbx', 'subs w19, wzr, w19'),
    ('Unary UnaryOp.Not Bits32 Rbx', 'movn x16, #0\n    eor w19, w19, w16'),
    ('Unary UnaryOp.Inc Bits32 Rbx', 'adds w19, w19, #1'),
    ('Unary UnaryOp.Dec Bits32 Rbx', 'subs w19, w19, #1'),
    ('Unary UnaryOp.Swap Bits32 Rbx', 'rev w19, w19'),
    ('Unary UnaryOp.Neg Bits64 Rbx', 'subs x19, xzr, x19'),
    ('Unary UnaryOp.Not Bits64 Rbx', 'movn x16, #0\n    eor x19, x19, x16'),
    ('Unary UnaryOp.Inc Bits64 Rbx', 'adds x19, x19, #1'),
    ('Unary UnaryOp.Dec Bits64 Rbx', 'subs x19, x19, #1'),
    ('Unary UnaryOp.Swap Bits64 Rbx', 'rev x19, x19'),
    ('StoreImm Bits64 (record { base = Rsi; offset = pos 8 }) (pos 5)', 'movz x16, #5\n    str x16, [x1, #8]'),
    ('StoreImm Bits32 (record { base = Rsi; offset = pos 0 }) (negsuc 0)', 'movn x16, #0\n    str w16, [x1]'),
    ('StoreImm Bits16 (record { base = Rsi; offset = negsuc 7 }) (pos 1)', 'movz x16, #1\n    sturh w16, [x1, #-8]'),
    ('StoreImm Bits8 (record { base = Rsp; offset = pos 3 }) (pos 0)', 'strb wzr, [sp, #3]'),
    ('StoreImm Bits64 (record { base = Rsi; offset = pos 100000 }) (pos 7)', 'add x17, x1, #0x18, lsl #12\n    add x17, x17, #0x6a0\n    movz x16, #7\n    str x16, [x17]'),
    ('AluNarrow Add Bits8 Rax (Reg Rcx)', 'lsl w16, w9, #24\n    lsl w17, w3, #24\n    adds w16, w16, w17\n    lsr w16, w16, #24\n    bfi x9, x16, #0, #8'),
    ('AluNarrow Sub Bits8 Rax (Reg Rcx)', 'lsl w16, w9, #24\n    lsl w17, w3, #24\n    subs w16, w16, w17\n    lsr w16, w16, #24\n    bfi x9, x16, #0, #8'),
    ('AluNarrow Cmp Bits8 Rax (Reg Rcx)', 'lsl w16, w9, #24\n    lsl w17, w3, #24\n    subs wzr, w16, w17'),
    ('AluNarrow And Bits8 Rax (Imm (negsuc 4))', 'movz x17, #65531\n    and w16, w9, w17\n    bfi x9, x16, #0, #8\n    lsl w16, w16, #24\n    tst w16, w16'),
    ('AluNarrow Or Bits8 Rax (Imm (negsuc 4))', 'movz x17, #65531\n    orr w16, w9, w17\n    bfi x9, x16, #0, #8\n    lsl w16, w16, #24\n    tst w16, w16'),
    ('AluNarrow Xor Bits8 Rax (Imm (negsuc 4))', 'movz x17, #65531\n    eor w16, w9, w17\n    bfi x9, x16, #0, #8\n    lsl w16, w16, #24\n    tst w16, w16'),
    ('AluNarrow Add Bits16 Rax (Reg Rcx)', 'lsl w16, w9, #16\n    lsl w17, w3, #16\n    adds w16, w16, w17\n    lsr w16, w16, #16\n    bfi x9, x16, #0, #16'),
    ('AluNarrow Sub Bits16 Rax (Reg Rcx)', 'lsl w16, w9, #16\n    lsl w17, w3, #16\n    subs w16, w16, w17\n    lsr w16, w16, #16\n    bfi x9, x16, #0, #16'),
    ('AluNarrow Cmp Bits16 Rax (Reg Rcx)', 'lsl w16, w9, #16\n    lsl w17, w3, #16\n    subs wzr, w16, w17'),
    ('AluNarrow And Bits16 Rax (Imm (negsuc 4))', 'movz x17, #65531\n    and w16, w9, w17\n    bfi x9, x16, #0, #16\n    lsl w16, w16, #16\n    tst w16, w16'),
    ('AluNarrow Or Bits16 Rax (Imm (negsuc 4))', 'movz x17, #65531\n    orr w16, w9, w17\n    bfi x9, x16, #0, #16\n    lsl w16, w16, #16\n    tst w16, w16'),
    ('AluNarrow Xor Bits16 Rax (Imm (negsuc 4))', 'movz x17, #65531\n    eor w16, w9, w17\n    bfi x9, x16, #0, #16\n    lsl w16, w16, #16\n    tst w16, w16'),
    ('Test Bits64 Rax (Reg Rcx)', 'tst x9, x3'),
    ('Combine And Bits64 Rax (Reg Rcx)', 'and x9, x9, x3'),
    ('Combine Or Bits32 Rax (Reg Rcx)', 'orr w9, w9, w3'),
    ('Combine Xor Bits32 Rax (Reg Rax)', 'eor w9, w9, w9'),
    ('Combine Or Bits64 Rbx (Imm (pos 5))', 'movz x16, #5\n    orr x19, x19, x16'),
    ('Test Bits32 Rax (Reg Rcx)', 'tst w9, w3'),
    ('Test Bits64 Rbx (Reg Rsp)', 'mov x16, sp\n    tst x19, x16'),
    ('Test Bits32 Rax (Imm (pos 5))', 'movz x16, #5\n    tst w9, w16'),
    ('Test Bits64 Rax (Imm (negsuc 0))', 'movn x16, #0\n    tst x9, x16'),
    ('Test Bits8 Rax (Reg Rcx)', 'and w16, w9, w3\n    lsl w16, w16, #24\n    tst w16, w16'),
    ('Test Bits16 Rcx (Imm (pos 1))', 'movz x16, #1\n    and w16, w3, w16\n    lsl w16, w16, #16\n    tst w16, w16'),
]


def compare_memory_cases():
    """`CompareMemory` at every width, with a register and with numbers, at addresses that take each form."""
    out = []
    for op, name in (('Cmp', 'subs'), ('And', 'ands')):
        for width in range(4):
            up = 32 - (8 << width)
            for offset in (0, -8, 3, -257, 1 << 20, -(1 << 20)):
                for number in (None, 0, 5, -5, 0x12345678):
                    a = model.Asm()
                    model.lower(a, ('load', 'rcx', width, 'rbx', offset))
                    t = 'x16' if width < 2 else 'x17'
                    lines = [l.replace('w3,', f'w{t[1:]},').replace('x3,', f'x{t[1:]},') for l in a.lines]
                    if width < 2:
                        if number is not None:
                            lines.append(f'movz x17, #{number % 65536}')
                        right = 'w3' if number is None else 'w17'
                        if op == 'Cmp':
                            lines += [f'lsl w16, w16, #{up}', f'lsl w17, {right}, #{up}', 'subs wzr, w16, w17']
                        else:
                            lines += [f'and w16, w16, {right}', f'lsl w16, w16, #{up}', 'tst w16, w16']
                    else:
                        b = model.Asm()
                        if number is not None:
                            model.load_word(b, 'x16', number)
                        r = 'w' if width == 2 else 'x'
                        right = f'{r}3' if number is None else f'{r}16'
                        lines += b.lines + [f"{'cmp' if op == 'Cmp' else 'tst'} {r}17, {right}"]
                    source_text = '(Reg Rcx)' if number is None else f'(Imm {z(number)})'
                    out.append((f'CompareMemory {op} {WIDTH[width]} {addr("rbx", offset)} {source_text}',
                                '\n    '.join(lines)))
    return out


EXTRA += compare_memory_cases()


EXTRA += [(f'SetWhole {c} Rcx', f'cset x3, {m}') for c, m in (('Equal', 'eq'), ('NotEqual', 'ne'), ('Below', 'lo'), ('Greater', 'gt'))]
def compare_imm_cases():
    """`CompareImm` of a register and of memory: each width, both signs, and the narrow `test`."""
    out = []
    for width in range(4):
        up = 32 - (8 << width)
        ops = ('Cmp',) if width >= 2 else ('Cmp', 'And')
        numbers = (0, 1, 5, -1, -5, 4095, -4095) if width >= 2 else (0, 5, -1, 0x7f, 0x80, 0x1234, -0x8000)
        for op in ops:
            for number in numbers:
                for offset in (None, 0, -257, 1 << 20, ('ix', 0, 0), ('ix', width, 0), ('ix', 0, -9)):
                    if offset is None:
                        lines, t, left = [], '3', '(Reg Rcx)'
                    else:
                        a = model.Asm()
                        t = '16' if width < 2 else '17'
                        if isinstance(offset, tuple):
                            _, scale, o = offset
                            model.lower(a, ('loadix', 'rcx', width, 'rbx', 'rdx', scale, o))
                            left = f'(Indexed {indexed("rbx", "rdx", scale, o)})'
                        else:
                            model.lower(a, ('load', 'rcx', width, 'rbx', offset))
                            left = f'(Mem {addr("rbx", offset)})'
                        lines = [l.replace('w3,', f'w{t},').replace('x3,', f'x{t},') for l in a.lines]
                    if width < 2:
                        word = (number % (1 << (8 << width))) << up
                        b = model.Asm()
                        model.load_word(b, 'x17', word)
                        lines = lines + [f'lsl w16, w{t}, #{up}'] + b.lines + [
                            f"{'subs' if op == 'Cmp' else 'ands'} wzr, w16, w17"]
                    else:
                        r = 'w' if width == 2 else 'x'
                        lines = lines + [f"{'subs' if number >= 0 else 'adds'} {r}zr, {r}{t}, #{abs(number)}"]
                    out.append((f'CompareImm {op} {WIDTH[width]} {left} {z(number)}', '\n    '.join(lines)))
    return out


EXTRA += compare_imm_cases()
EXTRA += [('MulChecked Rcx', 'umulh x16, x9, x3; mul x9, x9, x3; mov x2, x16; cmp x2, #0'),
          ('MulSignedChecked Rcx', 'smulh x16, x9, x3; mul x9, x9, x3; mov x2, x16; asr x15, x9, #63; cmp x2, x15')]
EXTRA += [('Mulx Bits64 Rcx Rbx Rsi', 'umulh x16, x2, x1; mul x19, x2, x1; mov x3, x16'),
          ('Mulx Bits32 Rcx Rbx Rsi', 'mov w16, w2; mov w15, w1; mul x16, x16, x15; mov w19, w16; lsr x3, x16, #32')]


def words(text):
    """The assembled bytes of this text, as numbers."""
    work = os.environ.get('WORK', '/tmp/virtual-lowering')
    os.makedirs(work, exist_ok=True)
    with open(f'{work}/want.s', 'w') as f:
        f.write('.arch armv8.1-a\n.text\n' + text + '\n')
    cc = lambda tool: os.environ.get(tool.upper(), tool)
    subprocess.run([cc('as'), f'{work}/want.s', '-o', f'{work}/want.o'], check=True)
    subprocess.run([cc('ld'), '-Ttext=0', '-e', '0', f'{work}/want.o', '-o', f'{work}/want.elf'], check=True)
    subprocess.run([cc('objcopy'), '-O', 'binary', '-j', '.text', f'{work}/want.elf', f'{work}/want.bin'], check=True)
    return list(open(f'{work}/want.bin', 'rb').read())


def imul_checked(a, width, to, left, source):
    """The virtual machine's own form, which the emit layer's model has no case for."""
    d, n = model.REAL[to], model.REAL[left]
    high, low = model.ADDRESS, model.SCRATCH
    if width == 3:
        right = model.operand(a, source)
        for line in (f'smulh {high}, {n}, {right}', f'mul {d}, {n}, {right}', f'asr {low}, {d}, #63',
                     f'cmp {high}, {low}'):
            a.e(line)
        return
    right = model.operand32(a, source)
    for line in (f'sxtw {high}, {model.w(n)}', f'sxtw {low}, {model.w(right)}', f'mul {high}, {high}, {low}',
                 f'sxtw {low}, {model.w(high)}', f'cmp {high}, {low}', f'mov {model.w(d)}, {model.w(high)}'):
        a.e(line)


def instruction_names():
    """What `Rattle.assembler.specs.Instructions` passes on, as one `from ... use` line."""
    text = open(os.path.join(here, '../../specs/Instructions.antt')).read()
    names = []
    for body in re.split(r'pub from \S+ use\n', re.sub(r'(?m)^--[^\n]*\n', '', text))[1:]:
        names += [n.strip().split(' as ')[-1] for n in body.replace('\n', ' ').split(',') if n.strip()]
    return 'from Rattle.assembler.specs.Instructions use\n    ' + ', '.join(names)


def main():
    project = sys.argv[1]
    cs = cases()
    model_text, counts = [], []
    for ins in cs:
        a = model.Asm()
        if ins[0] == 'imulchecked':
            imul_checked(a, *ins[1:])
        else:
            model.lower(a, ins)
        # The model picks the unscaled form of a vector access from the offset before it was added to
        # the base, and `lower.rt` from the offset that is left, which is 0: `ldr q, [x17]`.
        a.lines = [re.sub(r'^(ld|st)ur (q\d+), \[x17\]$', r'\1r \2, [x17]', l) for l in a.lines]
        model_text.append('\n'.join('    ' + l if not l.endswith(':') else l for l in a.lines))
        counts.append(sum(1 for l in a.lines if not re.match(r'^\d+:$', l)))
    terms = [antt(ins) for ins in cs] + [t for t, _ in EXTRA]
    extra_text = [t for _, t in EXTRA]
    extra_counts = [len([l for l in t.split('\n') if l.strip()]) for t in extra_text]
    want = words('\n'.join(model_text + extra_text))
    with open(f'{project}/src/Test.antt', 'w') as f:
        f.write(('''from Prim.Native.Nat use ℕ
from Rattle.assembler.specs.Encoding use encode
{INSTRUCTIONS}
from RattleIntegers.Integer use negsuc, pos
from std.Bool use false, true
from std.List use List, [], ◌++◌, ◌∷◌

cases : List Instruction
cases = [
''').replace('{INSTRUCTIONS}', instruction_names()) + ',\n'.join('  ' + t for t in terms) + '''
]

all : List Instruction → List ℕ
all [] = []
all (i ∷ rest) = encode i ++ all rest

bytes : List ℕ
bytes = all cases
''')
    out = subprocess.run([os.environ.get('ANTT', 'antt'), 'nf', '--whole', 'src/Test.antt', 'bytes'], cwd=project, capture_output=True, text=True)
    if out.returncode != 0:
        sys.exit(out.stdout + out.stderr)
    got = [int(x) for x in re.findall(r'\d+', '\n'.join(l for l in out.stdout.split('\n') if not l.startswith('src/')))]
    ok = got == want
    print(f'{len(terms)} instructions, {len(want) // 4} words from the assembler, {len(got) // 4} from the spec')
    if not ok:
        # The cases that differ, by words.
        sizes = counts + extra_counts
        at, wrong = 0, []
        for i, n in enumerate(sizes):
            if len(got) < 4 * (at + n) or got[4 * at:4 * (at + n)] != want[4 * at:4 * (at + n)]:
                wrong.append((i, at, n))
            at += n
        for i, at, n in wrong[:12]:
            print('differs:', terms[i], '(word', at, ')')
            print('  spec:     ', got[4 * at:4 * (at + n)])
            print('  assembler:', want[4 * at:4 * (at + n)])
        print(f'{len(wrong)} of {len(terms)} instructions differ')
        sys.exit(1)
    print('lower_spec and the emit layer\'s model agree on every instruction')


main()
