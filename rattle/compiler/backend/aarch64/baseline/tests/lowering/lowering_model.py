# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""A line by line model of `virtual/src/lower.rt` that writes GNU assembler text, to test on a real CPU.
Keep it in step with that file: each function here has the one of the same name there."""

M = (1 << 64) - 1

# role -> AArch64 register
REAL = {
    'rax': 'x9', 'rcx': 'x3', 'rdx': 'x2', 'rbx': 'x19', 'rsp': 'sp', 'rbp': 'x29', 'rsi': 'x1',
    'rdi': 'x0', 'r8': 'x4', 'r9': 'x5', 'r10': 'x6', 'r11': 'x7', 'r12': 'x20', 'r13': 'x21',
    'r14': 'x28', 'r15': 'x27',
}
SCRATCH = 'x16'
ADDRESS = 'x17'

COND = {
    'feq': 'eq', 'fne': 'ne', 'lt_nan': 'lt', 'le_nan': 'le',
    'below': 'lo', 'aboveorequal': 'hs', 'equal': 'eq', 'notequal': 'ne', 'beloworequal': 'ls',
    'above': 'hi', 'parity': 'vs', 'noparity': 'vc', 'less': 'lt', 'greaterorequal': 'ge',
    'lessorequal': 'le', 'greater': 'gt', 'floatless': 'mi', 'floatlessorequal': 'ls',
    'floatgreater': 'gt', 'floatgreaterorequal': 'ge',
}


def is_sp(r):
    return r == 'sp'


def xr(r, width=64):
    """Name of register for width (x or w)."""
    if r == 'sp':
        return 'sp' if width == 64 else 'wsp'
    if width == 64:
        return r
    return 'w' + r[1:]


class Asm:
    def __init__(self):
        self.lines = []

    def e(self, text):
        self.lines.append(text)


def chunk(word, index):
    return (word >> (16 * index)) & 0xFFFF


def load_word(a, to, word):
    word &= M
    zeros = sum(1 for i in range(4) if chunk(word, i) == 0)
    ones = sum(1 for i in range(4) if chunk(word, i) == 0xFFFF)
    usual = 0xFFFF if ones > zeros else 0
    first = 0
    for index in (3, 2, 1, 0):
        if chunk(word, index) != usual:
            first = index
    if usual == 0:
        a.e(f'movz {to}, #{chunk(word, first)}, lsl #{16 * first}')
    else:
        a.e(f'movn {to}, #{0xFFFF - chunk(word, first)}, lsl #{16 * first}')
    for index in range(4):
        if index != first and chunk(word, index) != usual:
            a.e(f'movk {to}, #{chunk(word, index)}, lsl #{16 * index}')


def add_or_nop(a, to, base, delta):
    """`add_offset` for an instruction of its own, which takes a step even if nothing changes."""
    if delta == 0 and to == base:
        a.e('nop')
    else:
        add_offset(a, to, base, delta)


def add_offset(a, to, base, delta):
    if delta == 0:
        if to != base:
            a.e(f'mov {to}, {base}')
        return
    adding = delta > 0
    magnitude = delta if adding else -delta
    op = 'add' if adding else 'sub'
    if magnitude < 4096:
        a.e(f'{op} {to}, {base}, #{magnitude}')
        return
    via = SCRATCH if is_sp(to) else to
    if magnitude < (1 << 24):
        high = magnitude >> 12
        low = magnitude & 0xFFF
        if low == 0:
            a.e(f'{op} {to}, {base}, #{high}, lsl #12')
            return
        a.e(f'{op} {via}, {base}, #{high}, lsl #12')
        a.e(f'{op} {via}, {via}, #{low}')
    else:
        load_word(a, SCRATCH, magnitude)
        frm = base
        if is_sp(base):
            a.e(f'mov {ADDRESS}, sp')
            frm = ADDRESS
        a.e(f'{op} {via}, {frm}, {SCRATCH}')
    if is_sp(to):
        a.e(f'mov sp, {SCRATCH}')


def fits_access(width, offset):
    size = 1 << width
    if offset >= 0 and offset % size == 0 and offset // size < 4096:
        return True
    return -256 <= offset < 256


def reach(a, width, base, offset):
    if fits_access(width, offset):
        return base, offset
    if offset < -4095:
        pages = (-offset + 4095) // 4096 * 4096
        if fits_access(width, pages + offset):
            add_offset(a, ADDRESS, base, -pages)
            return ADDRESS, pages + offset
    add_offset(a, ADDRESS, base, offset)
    return ADDRESS, 0


def reach_vector(a, base, offset):
    """The register and offset for a load or store of 16 bytes: these, or x17 with the sum."""
    scaled = offset >= 0 and offset % 16 == 0 and offset // 16 < 4096
    if scaled or -256 <= offset < 256:
        return base, offset
    add_offset(a, ADDRESS, base, offset)
    return ADDRESS, 0


def base_only(a, base, offset):
    if offset == 0:
        return base
    add_offset(a, ADDRESS, base, offset)
    return ADDRESS


SUFFIX = {0: 'b', 1: 'h', 2: '', 3: ''}


def mem(base, offset):
    return f'[{base}, #{offset}]' if offset else f'[{base}]'


def load_instr(a, width, reg, base, offset):
    """Zero-extending load; offset may be negative or unaligned (then `ldur`)."""
    size = 1 << width
    scaled = offset >= 0 and offset % size == 0 and offset // size < 4096
    mn = ('ldr' if scaled else 'ldur') + SUFFIX[width]
    r = xr(reg, 64 if width == 3 else 32)
    a.e(f'{mn} {r}, {mem(base, offset)}')


def load_signed(a, width, reg, base, offset):
    if width == 3:
        return load_instr(a, 3, reg, base, offset)
    size = 1 << width
    scaled = offset >= 0 and offset % size == 0 and offset // size < 4096
    mn = ('ldrs' if scaled else 'ldurs') + {0: 'b', 1: 'h', 2: 'w'}[width]
    a.e(f'{mn} {reg}, {mem(base, offset)}')


def store_instr(a, width, reg, base, offset):
    size = 1 << width
    scaled = offset >= 0 and offset % size == 0 and offset // size < 4096
    mn = ('str' if scaled else 'stur') + SUFFIX[width]
    r = xr(reg, 64 if width == 3 else 32)
    a.e(f'{mn} {r}, {mem(base, offset)}')


def operand(a, src):
    kind = src[0]
    if kind == 'reg':
        frm = REAL[src[1]]
        if is_sp(frm):
            a.e(f'mov {SCRATCH}, sp')
            return SCRATCH
        return frm
    if kind == 'mem':
        base, offset = reach(a, 3, REAL[src[1]], src[2])
        load_instr(a, 3, SCRATCH, base, offset)
        return SCRATCH
    if kind == 'imm':
        load_word(a, SCRATCH, src[1] & M)
        return SCRATCH
    if kind == 'ix':
        load_indexed(a, 3, SCRATCH, src[1:])
        return SCRATCH
    raise ValueError


def w(r):
    """The 32-bit name of a register."""
    return 'wsp' if r == 'sp' else 'w' + r[1:]


def operand32(a, src):
    kind = src[0]
    if kind == 'reg':
        frm = REAL[src[1]]
        if is_sp(frm):
            a.e(f'mov {SCRATCH}, sp')
            return SCRATCH
        return frm
    if kind == 'mem':
        base, offset = reach(a, 2, REAL[src[1]], src[2])
        load_instr(a, 2, SCRATCH, base, offset)
        return SCRATCH
    if kind == 'imm':
        load_word(a, SCRATCH, src[1] & 0xFFFFFFFF)
        return SCRATCH
    if kind == 'ix':
        load_indexed(a, 2, SCRATCH, src[1:])
        return SCRATCH
    raise ValueError


def sum_of(a, ix):
    base_role, index_role, scale, offset = ix
    base = REAL[base_role]
    if is_sp(base):
        a.e(f'mov {ADDRESS}, sp')
        base = ADDRESS
    a.e(f'add {ADDRESS}, {base}, {REAL[index_role]}, lsl #{scale}')
    if offset != 0:
        add_offset(a, ADDRESS, ADDRESS, offset)
    return ADDRESS


def indexed_form(width, ix):
    base, index, scale, offset = ix
    if offset != 0 or (scale != 0 and scale != width):
        return None
    tail = f', lsl #{scale}' if scale else ''
    return f'[{REAL[base]}, {REAL[index]}{tail}]'


def load_indexed(a, width, to, ix):
    form = indexed_form(width, ix)
    if form:
        a.e(f'ldr{SUFFIX[width]} {xr(to, 64 if width == 3 else 32)}, {form}')
    else:
        load_instr(a, width, to, sum_of(a, ix), 0)


def store_indexed(a, width, ix, frm):
    form = indexed_form(width, ix)
    if form:
        a.e(f'str{SUFFIX[width]} {xr(frm, 64 if width == 3 else 32)}, {form}')
    else:
        store_instr(a, width, frm, sum_of(a, ix), 0)


FV = {n: (f'{n}' if n < 8 else f'{n + 12}') for n in range(16)}


def fp_load(a, p, x, base, offset):
    size = 3 if p == 'double' else 2
    scaled = offset >= 0 and offset % (1 << size) == 0 and offset // (1 << size) < 4096
    reg = ('d' if p == 'double' else 's') + FV[x]
    a.e(f"{'ldr' if scaled else 'ldur'} {reg}, {mem(base, offset)}")


def fp_store(a, p, x, base, offset):
    size = 3 if p == 'double' else 2
    scaled = offset >= 0 and offset % (1 << size) == 0 and offset // (1 << size) < 4096
    reg = ('d' if p == 'double' else 's') + FV[x]
    a.e(f"{'str' if scaled else 'stur'} {reg}, {mem(base, offset)}")


def immediate(a, op, d, number, wide=True):
    if op in ('add',):
        adds = True
    elif op in ('sub', 'cmp'):
        adds = False
    else:
        return False
    negative = number < 0
    magnitude = -number if negative else number
    if magnitude < 4096:
        field, shifted = magnitude, False
    elif magnitude % 4096 == 0 and magnitude // 4096 < 4096:
        field, shifted = magnitude // 4096, True
    else:
        return False
    adding = adds != negative
    compares = op == 'cmp'
    sets_flags = compares or not is_sp(d)
    mn = ('adds' if adding else 'subs') if sets_flags else ('add' if adding else 'sub')
    to = 'xzr' if compares else d
    if not wide:
        to, d = ('wzr' if compares else w(d)), w(d)
    a.e(f'{mn} {to}, {d}, #{field}' + (', lsl #12' if shifted else ''))
    return True


def alu(a, op, left, src):
    d = REAL[left]
    if src[0] == 'imm':
        if immediate(a, op, d, src[1]):
            return
    right = operand(a, src)
    n = d
    if is_sp(d):
        a.e(f'mov {ADDRESS}, sp')
        n = ADDRESS
    if op == 'cmp':
        a.e(f'subs xzr, {n}, {right}')
        return
    mn = {'add': 'adds', 'or': 'orr', 'adc': 'adcs', 'sbb': 'sbcs', 'and': 'ands', 'sub': 'subs',
          'xor': 'eor'}[op]
    a.e(f'{mn} {n}, {n}, {right}')
    if op in ('or', 'xor'):
        a.e(f'tst {n}, {n}')
    if is_sp(d):
        a.e(f'mov sp, {n}')


def alu32(a, op, left, src):
    d = REAL[left]
    if src[0] == 'imm' and immediate(a, op, d, src[1], False):
        return
    right = operand32(a, src)
    if op == 'cmp':
        a.e(f'subs wzr, {w(d)}, {w(right)}')
        return
    mn = {'add': 'adds', 'or': 'orr', 'adc': 'adcs', 'sbb': 'sbcs', 'and': 'ands', 'sub': 'subs',
          'xor': 'eor'}[op]
    a.e(f'{mn} {w(d)}, {w(d)}, {w(right)}')
    if op in ('or', 'xor'):
        a.e(f'tst {w(d)}, {w(d)}')


def lower(a, ins):
    k = ins[0]
    if k == 'mov':
        to, src = REAL[ins[1]], ins[2]
        if src[0] == 'reg':
            if to != REAL[src[1]]:
                a.e(f'mov {to}, {REAL[src[1]]}')
            else:
                a.e('nop')
        elif src[0] == 'mem':
            base, offset = reach(a, 3, REAL[src[1]], src[2])
            if is_sp(to):
                load_instr(a, 3, SCRATCH, base, offset)
                a.e(f'mov {to}, {SCRATCH}')
            else:
                load_instr(a, 3, to, base, offset)
        else:
            load_const(a, to, src[1] & M)
    elif k == 'movabs':
        load_const(a, REAL[ins[1]], ins[2] & M)
    elif k == 'lea':
        add_or_nop(a, REAL[ins[1]], REAL[ins[2]], ins[3])
    elif k == 'leawide':
        d = REAL[ins[1]]
        n = ins[2]
        if n >= 1 << 31:
            n -= 1 << 32
        add_or_nop(a, d, d, n)
    elif k == 'load':
        _, to, width, base, offset = ins
        b, o = reach(a, width, REAL[base], offset)
        d = REAL[to]
        if is_sp(d):
            load_instr(a, width, SCRATCH, b, o)
            a.e(f'mov {d}, {SCRATCH}')
        else:
            load_instr(a, width, d, b, o)
    elif k == 'store':
        _, width, base, offset, frm = ins
        b, o = reach(a, width, REAL[base], offset)
        s = REAL[frm]
        if is_sp(s):
            a.e(f'mov {SCRATCH}, {s}')
            store_instr(a, width, SCRATCH, b, o)
        else:
            store_instr(a, width, s, b, o)
    elif k == 'zext':
        d = REAL[ins[1]]
        zero_extend(a, d, d, ins[2])
    elif k == 'sext':
        d = REAL[ins[1]]
        sign_extend(a, d, d, ins[2])
    elif k == 'alu':
        alu(a, ins[1], ins[2], ins[3])
    elif k == 'imul':
        right = operand(a, ins[2])
        d = REAL[ins[1]]
        a.e(f'mul {d}, {d}, {right}')
    elif k == 'cqo':
        a.e(f'asr {REAL["rdx"]}, {REAL["rax"]}, #63')
    elif k == 'mul':
        rax, rdx = REAL['rax'], REAL['rdx']
        factor = REAL[ins[1]]
        if factor == rdx:
            a.e(f'mov {SCRATCH}, {factor}')
            factor = SCRATCH
        a.e(f'umulh {rdx}, {rax}, {factor}')
        a.e(f'mul {rax}, {rax}, {factor}')
    elif k in ('div', 'idiv'):
        rax, rdx = REAL['rax'], REAL['rdx']
        divisor = REAL[ins[1]]
        a.e(f'cbnz {divisor}, 1f')
        a.e('brk #0')
        a.e('1:')
        if k == 'idiv':
            a.e(f'cmn {divisor}, #1')
            a.e('b.ne 2f')
            a.e('movz x16, #0x8000, lsl #48')
            a.e(f'cmp {rax}, x16')
            a.e('b.ne 2f')
            a.e('brk #0')
            a.e('2:')
        a.e(f'{"udiv" if k == "div" else "sdiv"} {SCRATCH}, {rax}, {divisor}')
        a.e(f'msub {rdx}, {SCRATCH}, {divisor}, {rax}')
        a.e(f'mov {rax}, {SCRATCH}')
    elif k == 'shift':
        d = REAL[ins[2]]
        mn = {'shl': 'lsl', 'shr': 'lsr', 'sar': 'asr'}[ins[1]]
        a.e(f'{mn} {d}, {d}, {REAL["rcx"]}')
    elif k == 'shiftimm':
        d = REAL[ins[2]]
        mn = {'shl': 'lsl', 'shr': 'lsr', 'sar': 'asr'}[ins[1]]
        a.e(f'{mn} {d}, {d}, #{ins[3]}')
    elif k == 'rorx':
        d = REAL[ins[1]]
        a.e(f'ror {d}, {d}, #{ins[2]}')
    elif k == 'set':
        a.e(f'cset {SCRATCH}, {COND[ins[1]]}')
        a.e(f'bfi {REAL[ins[2]]}, {SCRATCH}, #0, #8')
    elif k == 'cmov':
        d = REAL[ins[2]]
        s = REAL[ins[3]]
        # `csel` reads register 31 as zero, so the stack pointer goes through x16.
        if is_sp(d):
            a.e(f'mov {SCRATCH}, {d}')
            value = SCRATCH if is_sp(s) else s
            a.e(f'csel {SCRATCH}, {value}, {SCRATCH}, {COND[ins[1]]}')
            a.e(f'mov {d}, {SCRATCH}')
        elif is_sp(s):
            a.e(f'mov {SCRATCH}, {s}')
            a.e(f'csel {d}, {SCRATCH}, {d}, {COND[ins[1]]}')
        else:
            a.e(f'csel {d}, {s}, {d}, {COND[ins[1]]}')
    elif k == 'bits':
        op, d, n = ins[1], REAL[ins[2]], REAL[ins[3]]
        if op == 'lzcnt':
            a.e(f'clz {d}, {n}')
        elif op == 'tzcnt':
            a.e(f'rbit {SCRATCH}, {n}')
            a.e(f'clz {d}, {SCRATCH}')
        else:
            a.e(f'fmov d16, {n}')
            a.e('cnt v16.8b, v16.8b')
            a.e('addv b16, v16.8b')
            a.e(f'fmov {d}, d16')
    elif k == 'f2i':
        p = 's' if ins[1] == 'single' else 'd'
        d = REAL[ins[2]]
        a.e(f'fcvtzs {d}, {p}{ins[3]}')
        a.e('movz x16, #0x8000, lsl #48')
        a.e(f'fcmp {p}{ins[3]}, {p}{ins[3]}')
        a.e(f'csel {d}, x16, {d}, vs')
        a.e('sub x17, x16, #1')
        a.e(f'subs xzr, {d}, x17')
        a.e(f'csel {d}, x16, {d}, eq')
    elif k == 'loadacq':
        _, width, to, base, offset = ins
        b = base_only(a, REAL[base], offset)
        a.e(f'ldar{SUFFIX[width]} {xr(REAL[to], 64 if width == 3 else 32)}, [{b}]')
    elif k == 'fence':
        a.e('dmb ish')
    elif k == 'mov32':
        d, src = REAL[ins[1]], ins[2]
        if src[0] == 'reg':
            n = REAL[src[1]]
            if is_sp(n):
                a.e(f'mov {SCRATCH}, {n}')
                n = SCRATCH
            a.e(f'mov {w(d)}, {w(n)}')
        elif src[0] == 'mem':
            base, offset = reach(a, 2, REAL[src[1]], src[2])
            load_instr(a, 2, d, base, offset)
        elif src[0] == 'imm':
            load_word(a, d, src[1] & 0xFFFFFFFF)
        else:
            load_indexed(a, 2, d, src[1:])
    elif k == 'alu32':
        alu32(a, ins[1], ins[2], ins[3])
    elif k == 'imul32':
        right = operand32(a, ins[2])
        d = REAL[ins[1]]
        a.e(f'mul {w(d)}, {w(d)}, {w(right)}')
    elif k == 'shift32':
        d = REAL[ins[2]]
        mn = {'shl': 'lsl', 'shr': 'lsr', 'sar': 'asr'}[ins[1]]
        a.e(f'{mn} {w(d)}, {w(d)}, {w(REAL["rcx"])}')
    elif k == 'shiftimm32':
        d = REAL[ins[2]]
        mn = {'shl': 'lsl', 'shr': 'lsr', 'sar': 'asr'}[ins[1]]
        a.e(f'{mn} {w(d)}, {w(d)}, #{ins[3]}')
    elif k == 'rorx32':
        d = REAL[ins[1]]
        a.e(f'ror {w(d)}, {w(d)}, #{ins[2]}')
    elif k == 'bits32':
        op, d, n = ins[1], REAL[ins[2]], REAL[ins[3]]
        if op == 'lzcnt':
            a.e(f'clz {w(d)}, {w(n)}')
        elif op == 'tzcnt':
            a.e(f'rbit {w(SCRATCH)}, {w(n)}')
            a.e(f'clz {w(d)}, {w(SCRATCH)}')
        else:
            a.e(f'fmov s16, {w(n)}')
            a.e('cnt v16.8b, v16.8b')
            a.e('addv b16, v16.8b')
            a.e(f'fmov {w(d)}, s16')
    elif k == 'extend':
        _, to, width, src, signed = ins
        d = REAL[to]
        if src[0] == 'reg':
            n = REAL[src[1]]
            (sign_extend if signed else zero_extend)(a, d, n, width)
        elif src[0] == 'mem':
            base, offset = reach(a, width, REAL[src[1]], src[2])
            if signed:
                load_signed(a, width, d, base, offset)
            else:
                load_instr(a, width, d, base, offset)
        else:
            if signed:
                load_signed(a, width, d, sum_of(a, src[1:]), 0)
            else:
                load_indexed(a, width, d, src[1:])
    elif k == 'loadix':
        load_indexed(a, ins[2], REAL[ins[1]], ins[3:])
    elif k == 'storeix':
        store_indexed(a, ins[1], ins[2:6], REAL[ins[6]])
    elif k == 'leaix':
        d = REAL[ins[1]]
        base_role, index_role, scale, offset = ins[2:6]
        base = REAL[base_role]
        if is_sp(base):
            a.e(f'mov {ADDRESS}, sp')
            base = ADDRESS
        a.e(f'add {d}, {base}, {REAL[index_role]}, lsl #{scale}')
        if offset != 0:
            add_offset(a, d, d, offset)
    elif k == 'insertbits':
        a.e(f'bfi {REAL[ins[1]]}, {REAL[ins[2]]}, #{ins[3]}, #{ins[4]}')
    elif k == 'extractbits':
        a.e(f"{'sbfx' if ins[5] else 'ubfx'} {REAL[ins[1]]}, {REAL[ins[2]]}, #{ins[3]}, #{ins[4]}")
    elif k == 'storerel':
        _, width, base, offset, frm = ins
        b = base_only(a, REAL[base], offset)
        a.e(f'stlr{SUFFIX[width]} {xr(REAL[frm], 64 if width == 3 else 32)}, [{b}]')
    elif k == 'loadfloat':
        _, p, x, base, offset = ins
        size = 3 if p == 'double' else 2
        b, o = reach(a, size, REAL[base], offset)
        fp_load(a, p, x, b, o)
    elif k == 'storefloat':
        _, p, base, offset, x = ins
        size = 3 if p == 'double' else 2
        b, o = reach(a, size, REAL[base], offset)
        fp_store(a, p, x, b, o)
    elif k == 'loadfloatix':
        _, p, x, ix = ins[0], ins[1], ins[2], ins[3:]
        size = 3 if p == 'double' else 2
        reg = ('d' if p == 'double' else 's') + FV[x]
        form = indexed_form(size, ix)
        if form:
            a.e(f'ldr {reg}, {form}')
        else:
            fp_load(a, p, x, sum_of(a, ix), 0)
    elif k == 'storefloatix':
        p, x, ix = ins[1], ins[6], ins[2:6]
        size = 3 if p == 'double' else 2
        reg = ('d' if p == 'double' else 's') + FV[x]
        form = indexed_form(size, ix)
        if form:
            a.e(f'str {reg}, {form}')
        else:
            fp_store(a, p, x, sum_of(a, ix), 0)
    elif k == 'loadvector':
        _, x, base, offset = ins
        b, o = reach_vector(a, REAL[base], offset)
        scaled = o >= 0 and o % 16 == 0 and o // 16 < 4096
        a.e(f"{'ldr' if scaled else 'ldur'} q{FV[x]}, {mem(b, o)}")
    elif k == 'storevector':
        _, base, offset, x = ins
        b, o = reach_vector(a, REAL[base], offset)
        scaled = o >= 0 and o % 16 == 0 and o // 16 < 4096
        a.e(f"{'str' if scaled else 'stur'} q{FV[x]}, {mem(b, o)}")
    elif k == 'movevector':
        a.e(f'mov v{FV[ins[1]]}.16b, v{FV[ins[2]]}.16b')
    elif k == 'movefloat':
        a.e(f'fmov d{FV[ins[1]]}, d{FV[ins[2]]}')
    elif k == 'clearfloat':
        a.e(f'fmov d{FV[ins[1]]}, xzr')
    elif k == 'i2f32':
        p = 's' if ins[1] == 'single' else 'd'
        a.e(f'scvtf {p}{FV[ins[2]]}, {w(REAL[ins[3]])}')
    elif k == 'f2i32':
        p = 's' if ins[1] == 'single' else 'd'
        d = REAL[ins[2]]
        v = FV[ins[3]]
        a.e(f'fcvtzs {w(d)}, {p}{v}')
        a.e('movz x16, #0x8000, lsl #16')
        a.e(f'fcmp {p}{v}, {p}{v}')
        a.e(f'csel {d}, x16, {d}, vs')
        if p == 's':
            a.e('movz x17, #0x4f00, lsl #16')
            a.e('fmov s16, w17')
        else:
            a.e('movz x17, #0x41e0, lsl #48')
            a.e('fmov d16, x17')
        a.e(f'fcmp {p}{v}, {p}16')
        a.e(f'csel {d}, x16, {d}, ge')
    elif k == 'fromxmm':
        d = REAL[ins[2]]
        if ins[1] == 'single':
            a.e(f'fmov {w(d)}, s{FV[ins[3]]}')
        else:
            a.e(f'fmov {d}, d{FV[ins[3]]}')
    elif k == 'toxmm':
        a.e(f'fmov d{FV[ins[1]]}, {REAL[ins[2]]}')
    elif k == 'ucomis':
        p = 's' if ins[1] == 'single' else 'd'
        a.e(f'fcmp {p}{FV[ins[2]]}, {p}{FV[ins[3]]}')
    elif k == 'locked':
        _, op, width, base, offset, reg = ins
        b = base_only(a, REAL[base], offset)
        value = REAL[reg]
        sfx = {0: 'b', 1: 'h', 2: '', 3: ''}[width]
        reg_of = lambda r: xr(r, 64 if width == 3 else 32)
        if op == 'swap':
            a.e(f'swpal{sfx} {reg_of(value)}, {reg_of(value)}, [{b}]')
        elif op == 'add':
            a.e(f'ldaddal{sfx} {reg_of(value)}, {reg_of(value)}, [{b}]')
        else:
            expected = REAL['rax']
            zero_extend(a, SCRATCH, expected, width)
            a.e(f'casal{sfx} {reg_of(SCRATCH)}, {reg_of(value)}, [{b}]')
            zero_extend(a, ADDRESS, expected, width)
            a.e(f'subs xzr, {SCRATCH}, {ADDRESS}')
            a.e(f'mov {expected}, {SCRATCH}')
    else:
        raise ValueError(k)


def load_const(a, d, word):
    if is_sp(d):
        load_word(a, SCRATCH, word)
        a.e(f'mov {d}, {SCRATCH}')
    else:
        load_word(a, d, word)


def zero_extend(a, d, n, w):
    if w == 0:
        a.e(f'uxtb {xr(d, 32)}, {xr(n, 32)}')
    elif w == 1:
        a.e(f'uxth {xr(d, 32)}, {xr(n, 32)}')
    elif w == 2:
        a.e(f'mov {xr(d, 32)}, {xr(n, 32)}')
    else:
        a.e(f'mov {d}, {n}')


def sign_extend(a, d, n, w):
    if w == 0:
        a.e(f'sxtb {d}, {xr(n, 32)}')
    elif w == 1:
        a.e(f'sxth {d}, {xr(n, 32)}')
    elif w == 2:
        a.e(f'sxtw {d}, {xr(n, 32)}')
    else:
        a.e(f'mov {d}, {n}')
