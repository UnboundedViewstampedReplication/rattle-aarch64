# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""forms.py: the cases of the hardware check of the lowering: a virtual state, and the virtual
instructions to run from it.

A case is a list of steps, in the notation of `aarch64/virtual/specs/Instructions.antt` (the instructions of
x86-64's shape that the generator writes):

  - maybe one that sets the flags (`Alu Cmp`, ...), so that the flags have a provenance;
  - the instruction under test;
  - for each of some conditions, a `Set` of that condition into a register, which says what the flags test as.

`virt.py` lowers the steps, runs the lowered code on the processor, and runs the steps on `Machine.antt`. This
file only says where to start and what to run. Every number comes from a fixed seed.
"""

import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'vectors'))
import classes  # noqa: E402
from classes import M32, M64, Rng, v64, w32, fvalue  # noqa: E402

WIN = classes.WIN
WIN_LEN = classes.WIN_LEN

REGS = ['Rax', 'Rcx', 'Rdx', 'Rbx', 'Rsp', 'Rbp', 'Rsi', 'Rdi', 'R8', 'R9', 'R10', 'R11', 'R12', 'R13', 'R14', 'R15']
NUMBER = {r: i for i, r in enumerate(REGS)}
# The AArch64 register that has each role (`real` in `lower.rt`).
REAL = {'Rax': 'x9', 'Rcx': 'x3', 'Rdx': 'x2', 'Rbx': 'x19', 'Rsp': 'sp', 'Rbp': 'x29', 'Rsi': 'x1', 'Rdi': 'x0',
        'R8': 'x4', 'R9': 'x5', 'R10': 'x6', 'R11': 'x7', 'R12': 'x20', 'R13': 'x21', 'R14': 'x28', 'R15': 'x27'}
XMMS = ['Xmm%d' % i for i in range(8)]

CONDITIONS = ['Below', 'AboveOrEqual', 'Equal', 'NotEqual', 'BelowOrEqual', 'Above', 'Parity', 'NoParity', 'Less',
              'GreaterOrEqual', 'LessOrEqual', 'Greater']

# What the assembler of `virtual/src/assembler.rt` allows after each kind of flag setter (`accepts`), by the conditions
# that the virtual machine has. `Carry`, `NoCarry` and the `Float` ones are the twin's own, and are not here.
SIGNED = ['Equal', 'NotEqual', 'Less', 'GreaterOrEqual', 'LessOrEqual', 'Greater']
ALLOWED = {
    'sub': ['Below', 'AboveOrEqual', 'Equal', 'NotEqual', 'BelowOrEqual', 'Above', 'Less', 'GreaterOrEqual',
            'LessOrEqual', 'Greater'],
    'add': SIGNED,
    'logic': SIGNED,
    'float': ['Parity', 'NoParity'],
    'open': CONDITIONS,
    'spoiled': [],
}


def zint(n):
    return 'pos %d' % n if n >= 0 else 'negsuc %d' % (-n - 1)


def addr(base, offset):
    return '(record { base = %s; offset = %s })' % (base, zint(offset))


def s_reg(r):
    return '(Reg %s)' % r


def s_mem(base, offset):
    return '(Mem %s)' % addr(base, offset)


def s_imm(n):
    return '(Imm (%s))' % zint(n)


class Step:
    def __init__(self, text, writes=(), free=None, cond=None, reg=None, flags=None, guard=None, jump=False):
        self.text = text
        self.writes = set(writes)
        self.free = free        # ('reg', 'Rax') or ('xmm', 3): where the processor's answer is the result
        self.cond = cond        # a probe: the condition that it sets a register to
        self.reg = reg          # a probe: the register
        self.flags = flags      # the kind of flag setter this is: sub, add, logic, float, spoiled, or None
        self.jump = jump        # the step goes somewhere, and `destination` says where
        self.guard = guard      # a condition that has to be known from the flags for `Machine.antt` to say anything


class Case:
    def __init__(self, form, steps, regs, xmm, mem, expect='ok', note=''):
        self.form, self.steps, self.regs, self.xmm, self.mem = form, steps, regs, xmm, mem
        self.expect, self.note = expect, note
        self.id = None


# ---- state

EDGE_IMM = [0, 1, 2, 4095, 4096, 4097, 8192, 0xFFF000, 0x1000000, 0x1000001, -1, -2, -4095, -4096, -4097,
            0x7FFFFFFF, -0x80000000, 0x12345678, -0xFFF000, 0xFFFFFF, 0x7FF000, 0xFFF, 0x1000, -0x1000000, 255, 256,
            65535, 65536, -32768, 32767]
EDGE_OFF = [0, 8, 16, 24, 4088, 4096, 32760, 32768, 3, 5, -8, -16, -256, -257, 1 << 20, -(1 << 20), 1 << 24,
            -(1 << 24), (1 << 24) - 8, 4097, 65536 + 8, 255, 256, 0x7FFFFFFF, -0x80000000, -4096, -4104, 4095, 32761,
            -1, 1, 2]


def initial(r):
    """A state that does not matter yet: random registers, floats and memory."""
    regs = {name: v64(r) for name in REGS}
    regs['Rsp'] = WIN + 0x80  # aligned, inside the window
    xmm = {i: (fvalue(r, True) if r.chance(1, 2) else v64(r)) for i in range(8)}
    return regs, xmm, r.data(WIN_LEN)


def pick_reg(r, avoid=(), allow_sp=False):
    while True:
        n = REGS[r.below(16)]
        if n not in avoid and (allow_sp or n != 'Rsp'):
            return n


def edge_off(r):
    return r.pick(EDGE_OFF) if r.chance(3, 4) else r.below(1 << 16) * 8 - (1 << 18)


def place(r, regs, base, size, align=1, offset=None):
    """Sets the register `base` so that base + offset names `size` bytes of the window. Returns the offset."""
    if offset is None:
        offset = edge_off(r)
    eff = WIN + r.below(WIN_LEN - size + 1)
    if align > 1:
        eff -= (eff - WIN) % align
    if base == 'Rsp':
        # sp is a multiple of 16: choose the address with the offset's remainder
        eff = WIN + 16 * r.below(8) + (offset % 16)
        if eff + size > WIN + WIN_LEN:
            eff -= 16
    regs[base] = (eff - offset) & M64
    return offset


# ---- the flags

USES = re.compile(r'\b(' + '|'.join(REGS) + r')\b')


def regs_in(text):
    return set(USES.findall(text))


def flag_prefix(r, regs, avoid=()):
    """A step that sets the flags, and the kind that it is, on two registers of the state that the test does not use."""
    kind = r.pick(['sub', 'sub', 'sub', 'add', 'logic'])
    x = pick_reg(r, avoid=avoid)
    y = pick_reg(r, avoid=tuple(avoid) + (x,))
    regs[x], regs[y] = classes.pair(r, M64)
    if kind == 'sub':
        return Step('Alu Cmp %s (Reg %s)' % (x, y), flags='sub'), 'sub'
    if kind == 'add':
        return Step('Alu Add %s (Reg %s)' % (x, y), writes=[x], flags='add'), 'add'
    return Step('Alu And %s (Reg %s)' % (x, y), writes=[x], flags='logic'), 'logic'


def probes(r, writes, kind, count=8):
    """`Set` steps, one for each of some conditions, into registers that nothing wrote."""
    free = [n for n in REGS if n != 'Rsp' and n not in writes]
    conds = list(CONDITIONS)
    chosen = []
    # The ones that the assembler allows first, since they are the ones that the proof needs.
    allowed = [c for c in ALLOWED.get(kind, []) if c in conds]
    others = [c for c in conds if c not in allowed]
    for pool in (allowed, others):
        pool = list(pool)
        while pool and len(chosen) < min(count, len(free)):
            chosen.append(pool.pop(r.below(len(pool))))
    steps = []
    for c, reg in zip(chosen, free):
        steps.append(Step('Set %s %s' % (c, reg), writes=[reg], cond=c, reg=reg))
    return steps


def with_flags(r, regs, test, own=None):
    """[a flag setter] + the instruction + probes. `own` is the kind of flags that the instruction sets itself, and
    None if it leaves them alone, which a flag setter before it then provides."""
    steps = []
    kind = own
    if own is None:
        prefix, kind = flag_prefix(r, regs, avoid=regs_in(test.text) | {'Rsp'})
        steps.append(prefix)
    steps.append(test)
    writes = set()
    for s in steps:
        writes |= s.writes
    if kind != 'spoiled':
        steps += probes(r, writes, kind)
    return steps, kind


# ---- the forms

def simple(form, make, own=None):
    """A form whose cases are made by `make(r, k, regs, xmm, mem)`, which returns the instruction's step."""
    def gen(r, k):
        regs, xmm, mem = initial(r)
        test = make(r, k, regs, xmm, mem)
        steps, _ = with_flags(r, regs, test, own)
        return Case(form, steps, regs, xmm, mem)
    return gen


WIDTHS = [('Bits8', 1), ('Bits16', 2), ('Bits32', 4), ('Bits64', 8)]


def mov_reg(r, k, regs, xmm, mem):
    d, s = pick_reg(r, allow_sp=True), pick_reg(r, allow_sp=True)
    if r.chance(1, 8):
        s = d
    if 'Rsp' in (d, s):
        regs['Rsp'] = v64(r)
    return Step('Mov %s %s' % (d, s_reg(s)), writes=[d])


def mov_mem(r, k, regs, xmm, mem):
    d = pick_reg(r, allow_sp=True)
    b = pick_reg(r, allow_sp=True)
    o = place(r, regs, b, 8, offset=r.pick(EDGE_OFF) if k < 24 else None)
    return Step('Mov %s %s' % (d, s_mem(b, o)), writes=[d])


def mov_imm(r, k, regs, xmm, mem):
    d = pick_reg(r, allow_sp=True)
    n = EDGE_IMM[k] if k < len(EDGE_IMM) else (r.pick(EDGE_IMM) if r.chance(1, 2) else (v64(r) & M32) - (1 << 31) if r.chance(1, 2) else r.below(1 << 32) - (1 << 31))
    return Step('Mov %s %s' % (d, s_imm(n)), writes=[d])


def movabs(r, k, regs, xmm, mem):
    d = pick_reg(r, allow_sp=True)
    n = v64(r)
    if k < 12:
        # every pattern of 16-bit chunks that are zero or ones
        n = 0
        for i in range(4):
            c = [0, 0xFFFF, r.below(65536), 0x8000][((k >> (i % 3)) + i) % 4]
            n |= c << (16 * i)
    return Step('MovAbs %s %d' % (d, n), writes=[d])


def lea(r, k, regs, xmm, mem):
    d, b = pick_reg(r, allow_sp=True), pick_reg(r, allow_sp=True)
    o = r.pick(EDGE_OFF) if r.chance(3, 4) else r.below(1 << 32) - (1 << 31)
    if b == 'Rsp':
        regs['Rsp'] = v64(r) & ~0xF
    return Step('Lea %s %s' % (d, addr(b, o)), writes=[d])


def lea_wide(r, k, regs, xmm, mem):
    d = pick_reg(r, allow_sp=True)
    n = (r.pick(EDGE_IMM) if r.chance(1, 2) else r.below(1 << 32)) & M32
    return Step('LeaWide %s %d' % (d, n), writes=[d])


def load_form(width, size):
    def make(r, k, regs, xmm, mem):
        d, b = pick_reg(r, allow_sp=True), pick_reg(r, allow_sp=True)
        o = place(r, regs, b, size, offset=r.pick(EDGE_OFF) if k < 20 else None)
        return Step('Load %s %s %s' % (d, width, addr(b, o)), writes=[d])
    return make


def store_form(width, size):
    def make(r, k, regs, xmm, mem):
        s, b = pick_reg(r, allow_sp=True), pick_reg(r, allow_sp=True)
        o = place(r, regs, b, size, offset=r.pick(EDGE_OFF) if k < 20 else None)
        if s != b and s != 'Rsp':
            regs[s] = v64(r)
        return Step('Store %s %s %s' % (width, addr(b, o), s))
    return make


def extend_form(signed, width):
    def make(r, k, regs, xmm, mem):
        d = pick_reg(r)
        regs[d] = v64(r) if k > 3 else [0x80, 0x8000, 0x80000000, 0x7F][k] | (r.next() << 32 & M64)
        return Step('%s %s %s' % ('SignExtend' if signed else 'ZeroExtend', d, width), writes=[d])
    return make


ALU_OPS = ['Add', 'Or', 'Adc', 'Sbb', 'And', 'Sub', 'Xor', 'Cmp']
ALU_KIND = {'Add': 'add', 'Adc': 'add', 'Sub': 'sub', 'Sbb': 'sub', 'Cmp': 'sub', 'And': 'logic', 'Or': 'logic',
            'Xor': 'logic'}


def alu_form(op, srckind):
    def gen(r, k):
        regs, xmm, mem = initial(r)
        d = pick_reg(r, allow_sp=True)
        a, b = classes.pair(r, M64)
        regs[d] = a
        if srckind == 'reg':
            s = d if r.chance(1, 6) else pick_reg(r, allow_sp=True)
            if s != d:
                regs[s] = b
            src = s_reg(s)
        elif srckind == 'mem':
            base = pick_reg(r, allow_sp=True)
            src = s_mem(base, place(r, regs, base, 8))
        else:
            n = EDGE_IMM[k] if k < len(EDGE_IMM) else (r.pick(EDGE_IMM) if r.chance(1, 3) else r.below(1 << 32) - (1 << 31))
            src = s_imm(n)
        # An `Alu` on `rsp` leaves no flag that holds but `Cmp`'s.
        kind = 'spoiled' if (d == 'Rsp' and op != 'Cmp') else ALU_KIND[op]
        test = Step('Alu %s %s %s' % (op, d, src), writes=[] if op == 'Cmp' else [d], flags=kind)
        steps = []
        if op in ('Adc', 'Sbb'):
            # The carry has to come from a flag setter of the right sort, as the assembler asks: an add or an
            # adc for `Adc`, a compare, a subtract or an sbb for `Sbb`. Sometimes a chain of two.
            used = regs_in(test.text) | {'Rsp'}
            p = pick_reg(r, avoid=used)
            q = pick_reg(r, avoid=used | {p})
            u = pick_reg(r, avoid=used | {p, q})
            v = pick_reg(r, avoid=used | {p, q, u})
            regs[p], regs[q] = classes.pair(r, M64)
            first, second = (('Alu Add %s (Reg %s)' % (p, q), 'Alu Adc %s (Reg %s)' % (u, v)) if op == 'Adc' else
                             (r.pick(['Alu Cmp %s (Reg %s)' % (p, q), 'Alu Sub %s (Reg %s)' % (p, q)]), 'Alu Sbb %s (Reg %s)' % (u, v)))
            steps.append(Step(first, writes=[] if 'Cmp' in first else [p]))
            if r.chance(1, 3):
                steps.append(Step(second, writes=[u]))
        elif kind == 'spoiled' and d != 'Rsp':
            pass
        elif test.flags in (None,):
            pass
        steps.append(test)
        writes = set()
        for st in steps:
            writes |= st.writes
        if kind != 'spoiled':
            steps += probes(r, writes, kind)
        return Case('Alu %s %s' % (op, srckind), steps, regs, xmm, mem)
    return gen


def imul_form(srckind):
    def gen(r, k):
        regs, xmm, mem = initial(r)
        d = pick_reg(r)
        if srckind == 'reg':
            s = pick_reg(r) if not r.chance(1, 6) else d
            src = s_reg(s)
        elif srckind == 'mem':
            b = pick_reg(r, allow_sp=True)
            src = s_mem(b, place(r, regs, b, 8))
        else:
            src = s_imm(r.pick(EDGE_IMM) if r.chance(1, 2) else r.below(1 << 32) - (1 << 31))
        test = Step('Imul %s %s' % (d, src), writes=[d], flags='spoiled')
        return Case('Imul ' + srckind, [test], regs, xmm, mem)
    return gen


def cqo(r, k):
    regs, xmm, mem = initial(r)
    return Case('Cqo', [Step('Cqo', writes=['Rdx'])], regs, xmm, mem)


def mul_form(r, k):
    regs, xmm, mem = initial(r)
    s = pick_reg(r)
    if k < 3:
        regs['Rax'], regs[s if s != 'Rax' else 'Rax'] = [(M64, M64), (I64, 2), (3, 5)][k]
    return Case('Mul', [Step('Mul %s' % s, writes=['Rax', 'Rdx'], flags='spoiled')], regs, xmm, mem)


I64 = 1 << 63


def div_form(r, k):
    regs, xmm, mem = initial(r)
    s = pick_reg(r, avoid=('Rdx',))
    d = r.pick([0, 1, 2, M64, 3, 7, I64, I64 - 1, 1 << 32, 0xFFFFFFFF, v64(r), v64(r), v64(r)])
    if d == 0:
        d = 1
    if k < 4:
        regs['Rax'] = [M64, I64, 12345, 0][k]
        d = [3, 7, 1, 5][k]
    regs[s] = d if s != 'Rax' else regs['Rax']
    if s == 'Rax' and regs['Rax'] == 0:
        regs['Rax'] = 1
    # rdx is zero right before, as the assembler needs
    steps = [Step('Mov Rdx %s' % s_imm(0), writes=['Rdx']), Step('Div %s' % s, writes=['Rax', 'Rdx'], flags='spoiled')]
    return Case('Div', steps, regs, xmm, mem)


def idiv_form(r, k):
    regs, xmm, mem = initial(r)
    s = pick_reg(r, avoid=('Rdx',))
    d = r.pick([2, M64 - 1, 3, 7, (-7) & M64, I64 - 1, 1 << 32, 0xFFFFFFFF, v64(r), v64(r), v64(r), (-3) & M64])
    if d in (0, M64):
        d = 2
    ax = v64(r)
    if k < 6:
        ax = [(-7) & M64, 7, I64, I64 + 1, 0, M64][k]
        d = [2, (-2) & M64, 3, 3, 5, 7][k]
    regs['Rax'] = ax
    regs[s] = d if s != 'Rax' else regs['Rax']
    if s == 'Rax' and regs['Rax'] in (0, M64):
        regs['Rax'] = 3
    steps = [Step('Cqo', writes=['Rdx']), Step('Idiv %s' % s, writes=['Rax', 'Rdx'], flags='spoiled')]
    return Case('Idiv', steps, regs, xmm, mem)


def div_traps(signed):
    def gen(r, k):
        regs, xmm, mem = initial(r)
        s = pick_reg(r, avoid=('Rdx', 'Rax'))
        if signed and k % 2 == 1:
            regs['Rax'], regs[s] = I64, M64  # the most negative number divided by -1
        else:
            regs[s] = 0
        pre = Step('Cqo', writes=['Rdx']) if signed else Step('Mov Rdx %s' % s_imm(0), writes=['Rdx'])
        steps = [pre, Step('%s %s' % ('Idiv' if signed else 'Div', s), writes=['Rax', 'Rdx'])]
        return Case('Idiv trap' if signed else 'Div trap', steps, regs, xmm, mem, expect='trap')
    return gen


def shift_form(op):
    def gen(r, k):
        regs, xmm, mem = initial(r)
        d = pick_reg(r)
        regs[d] = v64(r)
        regs['Rcx'] = r.pick([0, 1, 2, 31, 32, 33, 63, 64, 65, 127, 128, M64, r.below(70), r.below(70), v64(r)])
        if k < 3 and d != 'Rcx':
            regs[d], regs['Rcx'] = [(I64 | 1, 1), (I64, 63), (M64, 64)][k]
        return Case('Shift ' + op, [Step('Shift %s %s' % (op, d), writes=[d], flags='spoiled')], regs, xmm, mem)
    return gen


def shift_imm_form(op):
    def gen(r, k):
        regs, xmm, mem = initial(r)
        d = pick_reg(r)
        n = r.pick([0, 1, 63, 32, 31, r.below(64), r.below(64), r.below(64)])
        return Case('ShiftImm ' + op, [Step('ShiftImm %s %s %d' % (op, d, n), writes=[d], flags='spoiled')], regs, xmm, mem)
    return gen


def rorx_form(r, k):
    regs, xmm, mem = initial(r)
    d = pick_reg(r)
    n = r.pick([0, 1, 63, 32, r.below(64), r.below(64)])
    return Case('Rorx', with_flags_steps(r, regs, Step('Rorx %s %d' % (d, n), writes=[d])), regs, xmm, mem)


def with_flags_steps(r, regs, test):
    steps, _ = with_flags(r, regs, test, None)
    return steps


def set_form(r, k):
    regs, xmm, mem = initial(r)
    d = pick_reg(r)
    prefix, kind = flag_prefix(r, regs, avoid={d, 'Rsp'})
    c = r.pick(ALLOWED[kind] if r.chance(3, 4) else CONDITIONS)
    steps = [prefix, Step('Set %s %s' % (c, d), writes=[d], cond=c, reg=d)]
    steps += probes(r, {d} | prefix.writes, kind, 4)
    return Case('Set', steps, regs, xmm, mem)


def cmov_form(r, k):
    regs, xmm, mem = initial(r)
    d, s = pick_reg(r), pick_reg(r)
    prefix, kind = flag_prefix(r, regs, avoid={d, s, 'Rsp'})
    c = r.pick(ALLOWED[kind])  # a refused condition is the probes' business: the generator never writes it
    steps = [prefix, Step('Cmov %s %s %s' % (c, d, s), writes=[d], guard=c)]
    steps += probes(r, {d} | prefix.writes, kind, 4)
    return Case('Cmov', steps, regs, xmm, mem)


def bits_form(op):
    def gen(r, k):
        regs, xmm, mem = initial(r)
        d, s = pick_reg(r), pick_reg(r)
        regs[s] = [0, 1, M64, I64, 0x00FF00FF00FF00FF][k] if k < 5 else v64(r)
        if r.chance(1, 8):
            d = s
        test = Step('Bits %s %s %s' % (op, d, s), writes=[d], free=('reg', d), flags='spoiled')
        return Case('Bits ' + op, [test], regs, xmm, mem)
    return gen


def locked_form(op, width, size):
    mask = (1 << (8 * size)) - 1

    def gen(r, k):
        regs, xmm, mem = initial(r)
        s = pick_reg(r, avoid=('Rax',))
        b = pick_reg(r, avoid=(s,), allow_sp=True)
        if b == 'Rax':
            b = pick_reg(r, avoid=(s, 'Rax'), allow_sp=True)
        o = place(r, regs, b, size, align=size, offset=r.pick([0, 8, 16, 4096, -8, 32768, 1 << 20, 3 * size]) if r.chance(1, 2) else 0)
        eff = (regs[b] + o) & M64
        old = int.from_bytes(mem[eff - WIN: eff - WIN + size], 'little')
        regs[s] = v64(r)
        if op == 'CompareSwap':
            t = r.below(6)
            if t < 3:
                regs['Rax'] = old | ((r.next() << (8 * size)) & M64 if size < 8 and r.chance(1, 3) else 0)
            elif t < 4:
                regs['Rax'] = old ^ (1 << r.below(8 * size))
            else:
                regs['Rax'] = v64(r)
            test = Step('Locked LockedOp.CompareSwap %s %s %s' % (width, addr(b, o), s), writes=['Rax'], free=('reg', 'Rax'), flags='sub')
            kind = 'sub'
            steps = [test]
            steps += probes(r, {'Rax'}, kind)
        else:
            test = Step('Locked LockedOp.%s %s %s %s' % (op, width, addr(b, o), s), writes=[s], free=('reg', s), flags='spoiled' if op == 'Add' else None)
            if op == 'Swap':
                steps, _ = with_flags(r, regs, test, None)
            else:
                steps = [test]
        return Case('Locked %s %s' % (op, width), steps, regs, xmm, mem)
    return gen


# ---- floats

def x_pick(r, avoid=()):
    while True:
        x = r.below(8)
        if x not in avoid:
            return x


def to_xmm(r, k):
    regs, xmm, mem = initial(r)
    x, s = x_pick(r), pick_reg(r)
    regs[s] = fvalue(r, True) if r.chance(1, 2) else v64(r)
    return Case('ToXmm', with_flags_steps(r, regs, Step('ToXmm Xmm%d %s' % (x, s))), regs, xmm, mem)


def from_xmm(prec):
    def gen(r, k):
        regs, xmm, mem = initial(r)
        x, d = x_pick(r), pick_reg(r)
        xmm[x] = fvalue(r, prec == 'Double') | ((r.next() << 32) & M64 if prec == 'Single' and r.chance(1, 2) else 0)
        return Case('FromXmm ' + prec, with_flags_steps(r, regs, Step('FromXmm %s %s Xmm%d' % (prec, d, x), writes=[d])), regs, xmm, mem)
    return gen


FLOAT_OPS = ['FloatOp.Add', 'FloatOp.Sub', 'FloatOp.Mul', 'FloatOp.Div', 'FloatOp.Sqrt', 'FloatOp.Round TiesEven',
             'FloatOp.Round TowardNegative', 'FloatOp.Round TowardPositive', 'FloatOp.Round TowardZero']


def float_form(op, prec):
    def gen(r, k):
        regs, xmm, mem = initial(r)
        d, s = x_pick(r), x_pick(r)
        if r.chance(1, 6):
            s = d
        for x in (d, s):
            xmm[x] = fvalue(r, prec == 'Double') | ((r.next() << 32) & M64 if prec == 'Single' and r.chance(1, 2) else 0)
        text = 'Float %s %s Xmm%d Xmm%d' % ('(%s)' % op if 'Round' in op else op, prec, d, s)
        steps = with_flags_steps(r, regs, Step(text, free=('xmm', d)))
        return Case('Float %s %s' % (op, prec), steps, regs, xmm, mem)
    return gen


def muladd_form(prec):
    def gen(r, k):
        regs, xmm, mem = initial(r)
        a, b, c = x_pick(r), x_pick(r), x_pick(r)
        for x in (a, b, c):
            xmm[x] = fvalue(r, prec == 'Double')
        steps = with_flags_steps(r, regs, Step('MulAdd %s Xmm%d Xmm%d Xmm%d' % (prec, a, b, c), free=('xmm', a)))
        return Case('MulAdd ' + prec, steps, regs, xmm, mem)
    return gen


def ucomis_form(prec):
    def gen(r, k):
        regs, xmm, mem = initial(r)
        a, b = x_pick(r), x_pick(r)
        xmm[a] = fvalue(r, prec == 'Double')
        xmm[b] = xmm[a] if r.chance(1, 8) else fvalue(r, prec == 'Double')
        test = Step('Ucomis %s Xmm%d Xmm%d' % (prec, a, b), flags='float')
        return Case('Ucomis ' + prec, [test] + probes(r, set(), 'float'), regs, xmm, mem)
    return gen


def int_to_float(prec):
    def gen(r, k):
        regs, xmm, mem = initial(r)
        x, s = x_pick(r), pick_reg(r)
        regs[s] = classes.int_for_float(r)
        steps = with_flags_steps(r, regs, Step('IntToFloat %s Xmm%d %s' % (prec, x, s), free=('xmm', x)))
        return Case('IntToFloat ' + prec, steps, regs, xmm, mem)
    return gen


def float_to_int(prec):
    anchors = [0x7FF8000000000000, 0x7FF0000000000001, 0x7FF0000000000000, 0xFFF0000000000000, 0x43E0000000000000, 0xC3E0000000000000] if prec == 'Double' else \
              [0x7FC00000, 0x7F800001, 0x7F800000, 0xFF800000, 0x5F000000, 0xDF000000]

    def gen(r, k):
        regs, xmm, mem = initial(r)
        x, d = x_pick(r), pick_reg(r)
        xmm[x] = anchors[k] if k < len(anchors) else fvalue(r, prec == 'Double')
        return Case('FloatToInt ' + prec, [Step('FloatToInt %s %s Xmm%d' % (prec, d, x), writes=[d], flags='spoiled')], regs, xmm, mem)
    return gen


def float_to_float(prec):
    def gen(r, k):
        regs, xmm, mem = initial(r)
        a, b = x_pick(r), x_pick(r)
        xmm[b] = fvalue(r, prec == 'Single')
        steps = with_flags_steps(r, regs, Step('FloatToFloat %s Xmm%d Xmm%d' % (prec, a, b), free=('xmm', a)))
        return Case('FloatToFloat ' + prec, steps, regs, xmm, mem)
    return gen


# ---- jumps

def forward(r):
    """A distance, in bytes, to a word of the code page that no instruction of the case is."""
    return 4 * (r.below(380) + 1) if r.chance(1, 2) else -(4 * 8 + 4 * r.below(380))


def jump_form(r, k):
    regs, xmm, mem = initial(r)
    return Case('Jump', [Step('Relative Jump %d' % (forward(r) & M32), flags=None, jump=True)], regs, xmm, mem)


def jump_if_form(r, k):
    regs, xmm, mem = initial(r)
    prefix, kind = flag_prefix(r, regs, avoid={'Rsp'})
    c = r.pick(ALLOWED[kind])
    return Case('JumpIf', [prefix, Step('Relative (JumpIf %s) %d' % (c, forward(r) & M32), guard=c, jump=True)], regs, xmm, mem)


def load_address_form(r, k):
    regs, xmm, mem = initial(r)
    d = pick_reg(r)
    off = r.pick([0, 1, 3, 4, -4, -1, 100, -100, (1 << 20) - 8, -(1 << 20) + 8, 4096, -4096, r.below(1 << 19), -r.below(1 << 19)])
    return Case('LoadAddress', [Step('Relative (LoadAddress %s) %d' % (d, off & M32), writes=[d])], regs, xmm, mem)


def jump_indirect_form(r, k):
    regs, xmm, mem = initial(r)
    s = pick_reg(r)
    regs[s] = classes.SLOT + 4 * (12 + r.below(380)) if r.chance(1, 2) else classes.SLOT - 4 * (1 + r.below(400))
    return Case('JumpIndirect', [Step('JumpIndirect %s' % s, jump=True)], regs, xmm, mem)


def misc_form(text, expect):
    def gen(r, k):
        regs, xmm, mem = initial(r)
        return Case(text.split()[0], [Step(text)], regs, xmm, mem, expect=expect)
    return gen


# ---- the groups

def groups():
    """group -> list of (form name, generator, weight)."""
    g = {}
    g['move'] = [('Mov reg', simple('Mov reg', mov_reg), 3), ('Mov mem', simple('Mov mem', mov_mem), 6),
                 ('Mov imm', simple('Mov imm', mov_imm), 5), ('MovAbs', simple('MovAbs', movabs), 5),
                 ('Lea', simple('Lea', lea), 5), ('LeaWide', simple('LeaWide', lea_wide), 4)]
    for w, size in WIDTHS:
        g['move'].append(('Load ' + w, simple('Load ' + w, load_form(w, size)), 4))
        g['move'].append(('Store ' + w, simple('Store ' + w, store_form(w, size)), 4))
        g['move'].append(('ZeroExtend ' + w, simple('ZeroExtend ' + w, extend_form(False, w)), 1))
        g['move'].append(('SignExtend ' + w, simple('SignExtend ' + w, extend_form(True, w)), 1))
    g['alu'] = []
    for op in ALU_OPS:
        for sk in ('reg', 'mem', 'imm'):
            g['alu'].append(('Alu %s %s' % (op, sk), alu_form(op, sk), 2 if sk == 'imm' else 1))
    g['arith'] = [('Imul reg', imul_form('reg'), 2), ('Imul mem', imul_form('mem'), 2), ('Imul imm', imul_form('imm'), 2),
                  ('Cqo', cqo, 1), ('Mul', mul_form, 3), ('Div', div_form, 4), ('Idiv', idiv_form, 4),
                  ('Div trap', div_traps(False), 1), ('Idiv trap', div_traps(True), 1)]
    for op in ('Shl', 'Shr', 'Sar'):
        g['arith'].append(('Shift ' + op, shift_form(op), 2))
        g['arith'].append(('ShiftImm ' + op, shift_imm_form(op), 2))
    g['arith'].append(('Rorx', rorx_form, 2))
    g['test'] = [('Set', set_form, 8), ('Cmov', cmov_form, 8)]
    for op in ('Popcnt', 'Lzcnt', 'Tzcnt'):
        g['test'].append(('Bits ' + op, bits_form(op), 3))
    g['jump'] = [('Jump', jump_form, 2), ('JumpIf', jump_if_form, 6), ('LoadAddress', load_address_form, 3),
                 ('JumpIndirect', jump_indirect_form, 2), ('Pause', misc_form('Pause', 'ok'), 1),
                 ('Ud2', misc_form('Ud2', 'SIGILL'), 1), ('Syscall', misc_form('Syscall', 'SVC'), 1)]
    g['locked'] = []
    for op in ('Swap', 'Add', 'CompareSwap'):
        for w, size in WIDTHS:
            g['locked'].append(('Locked %s %s' % (op, w), locked_form(op, w, size), 2))
    g['float'] = [('ToXmm', to_xmm, 2)]
    for prec in ('Single', 'Double'):
        g['float'].append(('FromXmm ' + prec, from_xmm(prec), 1))
        for op in FLOAT_OPS:
            g['float'].append(('Float %s %s' % (op, prec), float_form(op, prec), 2))
        g['float'] += [('MulAdd ' + prec, muladd_form(prec), 2), ('Ucomis ' + prec, ucomis_form(prec), 4),
                       ('IntToFloat ' + prec, int_to_float(prec), 2), ('FloatToInt ' + prec, float_to_int(prec), 3),
                       ('FloatToFloat ' + prec, float_to_float(prec), 2)]
    return g


def generate(group, forms, count, seed):
    """The cases of a group: `count` of them, shared among the forms by weight."""
    total = sum(w for _, _, w in forms)
    quota = [count * w // total for _, _, w in forms]
    for i in range(count - sum(quota)):
        quota[i % len(quota)] += 1
    out = []
    import zlib
    for i, ((name, fn, weight), q) in enumerate(zip(forms, quota)):
        r = Rng(seed ^ (zlib.crc32(group.encode()) << 20) ^ (i * 0x10001))
        for k in range(q):
            case = fn(r, k)
            case.id = '%s-%05d' % (group, len(out))
            out.append(case)
    return out
