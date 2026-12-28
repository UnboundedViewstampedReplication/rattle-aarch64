# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""verify.py: checks and describes what `record` wrote.

    verify.py finish   CASES_DIR RUN_DIR VECTORS_DIR  writes CLASS.tsv and CLASS-faults.tsv from what `record` wrote
    verify.py check    CASES_DIR VECTORS_DIR          every case has its vector, and none did a surprise
    verify.py counts   VECTORS_DIR                    how many vectors for each class, form and outcome
    verify.py coverage VECTORS_DIR instruction.rt     the constructors of `Instruction` that no vector runs
    verify.py hand     RECORD WORK_DIR                cases whose answers were worked out by hand, run on the processor
    verify.py reference VECTORS_DIR                   the conditions and the byte counts, against the architecture's own tables
    verify.py sample   VECTORS_DIR SAMPLE_DIR         the first vector of each form, which is what goes in git

Each one exits with 1 if what it checks is false.
"""

import os
import re
import subprocess
import sys

import classes
from classes import M64, SLOT, WIN, ARENA


def read_rows(path):
    rows = []
    with open(path) as f:
        for line in f:
            line = line.rstrip('\n')
            if line and not line.startswith('#'):
                rows.append(line.split('\t'))
    return rows


HEADER = '# id\tclass\tinst\tasm\tword\tin\tmemin\tout\tmemout\tend\tnote'


def load_class(vec_dir, cls):
    """All the vectors of a class: the ones of `CLASS.tsv` and then those of `CLASS-faults.tsv`."""
    rows = []
    for name in (cls + '.tsv', cls + '-faults.tsv'):
        path = os.path.join(vec_dir, name)
        if os.path.exists(path):
            rows += read_rows(path)
    return sorted(rows, key=lambda r: r[0])


def is_signal(end):
    return end.startswith('SIG') or end == 'TIMEOUT'


WIDTH_BYTES = {'Bits8': 1, 'Bits16': 2, 'Bits32': 4, 'Bits64': 8}


def signed_offset(text):
    m = re.search(r'offset = (pos|negsuc) (\d+)', text)
    if not m:
        return 0
    n = int(m.group(2))
    return n if m.group(1) == 'pos' else -n - 1


def register_value(name, state):
    return state.get('sp', classes.DEFAULT_SP) if name == 'Sp' else state.get(name.lower(), 0)


def address_of(row):
    """The address that the instruction jumps or accesses through, or None: a branch through a register goes
    to its value, and an access of a base and an offset (or an index) to their sum."""
    inst = row[2]
    words = inst.replace('(', ' ').replace(')', ' ').split()
    state = parse_state(row[5])
    if words[0] in ('CallIndirect', 'JumpIndirect'):
        return register_value(words[1], state)
    if words[0] == 'Ret':
        return state.get('x30', 0)
    base = re.search(r'base = (\w+)', inst)
    if not base:
        return None
    value = register_value(base.group(1), state)
    index = re.search(r'index = (\w+); scaled = (\w+)', inst)
    if index:
        step = register_value(index.group(1), state)
        if index.group(2) == 'true':
            step <<= {'Bits8': 0, 'Bits16': 1, 'Bits32': 2, 'Bits64': 3}.get(words[1], 3 if words[1] == 'Double' else 2)
        return (value + step) & M64
    if words[0] in ('LoadPair', 'StorePair') and words[1] == 'PostIndex':
        return value
    return (value + signed_offset(inst)) & M64


def note_of(row):
    """What the checker may want to count or skip, as words separated by commas, or `-`:

    `misaligned-ok`  an atomic, acquire or release access that is not aligned to its size and ran all the same
                     (the processor takes it inside one 16-byte granule), where the model deliberately faults.
    `tagged`         the address of a branch or an access has a top byte that is not 0, which the hardware ignores
                     (the model keeps the tag in the number).
    """
    inst, end = row[2], row[9]
    words = inst.replace('(', ' ').replace(')', ' ').split()
    notes = []
    if end == 'ok' and words[0] in ('Atomic', 'LoadAcquire', 'StoreRelease'):
        size = WIDTH_BYTES[words[2] if words[0] == 'Atomic' else words[1]]
        if address_of(row) % size:
            notes.append('misaligned-ok')
    address = address_of(row)
    if address is not None and address >> 56:
        notes.append('tagged')
    return ','.join(notes) or '-'


def cmd_finish(cases_dir, run_dir, vec_dir):
    """From the recording of each class, the files that go to the checker: what stopped at a signal is
    in `CLASS-faults.tsv`, and the rest in `CLASS.tsv`. Each vector gets a last field, the note."""
    os.makedirs(vec_dir, exist_ok=True)
    cpu = ''
    path = os.path.join(vec_dir, 'cpu.txt')
    if os.path.exists(path):
        cpu = '# recorded on: ' + ' '.join(l.strip() for l in open(path) if l.startswith('midr_el1')).replace('midr_el1: ', 'MIDR_EL1 ')
    for cls in classes.CLASSES:
        recorded = os.path.join(run_dir, cls + '.tsv')
        if not os.path.exists(recorded):
            continue
        main, faults = [], []
        for r in read_rows(recorded):
            r = r[:10] + [note_of(r)]
            (faults if is_signal(r[9]) else main).append('\t'.join(r) + '\n')
        for name, lines in ((cls + '.tsv', main), (cls + '-faults.tsv', faults)):
            with open(os.path.join(vec_dir, name), 'w') as f:
                f.write(HEADER + '\n')
                if cpu:
                    f.write(cpu + '\n')
                f.writelines(lines)


def form_of(inst):
    """The constructor and, for the ones that have an operation or a width first, that: `Alu AddFlags`."""
    words = inst.replace('(', '').replace(')', '').split()
    head = words[0]
    if head in ('VectorLanes', 'VectorShift', 'VectorPermute'):
        return ' '.join(words[:3])
    if head in ('Alu', 'Alu32', 'AluImm', 'AluImm32', 'AluShifted', 'Shift', 'Shift32', 'ShiftImm', 'ShiftImm32', 'Mul', 'Mul32', 'Bits',
                'BitsOn32', 'Float', 'Atomic', 'Set', 'Select', 'StorePair', 'LoadPair') and len(words) > 1:
        if head == 'Float' and words[1] == 'FRound':
            return 'Float FRound ' + words[2] + ' ' + words[3]
        if head == 'Float':
            return 'Float ' + words[1] + ' ' + words[2]
        if head in ('Alu', 'Alu32', 'AluImm', 'AluImm32', 'AluShifted', 'Shift', 'Shift32', 'ShiftImm', 'ShiftImm32', 'Mul', 'Mul32', 'Bits', 'BitsOn32'):
            return head + ' ' + words[1]
        if head == 'Atomic':
            return 'Atomic ' + words[1] + ' ' + words[2]
        if head in ('StorePair', 'LoadPair'):
            return head + ' ' + words[1]
        return head
    if head in ('Load', 'Store', 'LoadSigned', 'LoadIndexed', 'StoreIndexed', 'LoadAcquire', 'StoreRelease', 'ZeroExtend', 'SignExtend',
                'LoadFp', 'StoreFp', 'LoadFpIndexed', 'StoreFpIndexed', 'IntToFloat', 'IntToFloat32', 'FloatToInt', 'FloatToInt32',
                'FloatToFloat', 'FloatMove', 'FloatMulAdd', 'FloatCompare', 'ToFp', 'FromFp'):
        w = words[1] if head not in ('ZeroExtend', 'SignExtend') else words[-1]
        return head + ' ' + w
    if head == 'Relative':
        return 'Relative ' + words[1]
    return head


def parse_state(text):
    d = {}
    for tok in text.split():
        k, v = tok.split('=')
        d[k] = int(v, 16)
    return d


def cmd_check(cases_dir, vec_dir):
    bad = 0
    for cls in classes.CLASSES:
        cpath = os.path.join(cases_dir, cls + '.cases')
        if not os.path.exists(cpath):
            continue
        cases = read_rows(cpath)
        vecs = {r[0]: r for r in load_class(vec_dir, cls)}
        problems = []
        if len(cases) != len(vecs):
            problems.append('%d cases but %d vectors' % (len(cases), len(vecs)))
        for name, signal in ((cls + '.tsv', False), (cls + '-faults.tsv', True)):
            for r in read_rows(os.path.join(vec_dir, name)):
                if is_signal(r[9]) != signal:
                    problems.append('%s is in %s' % (r[0], name))
                if len(r) != 11:
                    problems.append('%s: %d fields' % (r[0], len(r)))
        outcomes = {}
        for c in cases:
            v = vecs.get(c[0])
            if v is None:
                problems.append('%s: no vector' % c[0])
                continue
            if c[:7] != v[:7]:
                problems.append('%s: the vector does not start with its case' % c[0])
                continue
            expect, end = c[7], v[9]
            kind = end if end in ('ok', 'SVC') else end.split(':')[0]
            outcomes[kind] = outcomes.get(kind, 0) + 1
            if kind == 'TIMEOUT':
                problems.append('%s: %s timed out' % (c[0], c[3]))
            elif expect == 'ok' and kind not in ('ok', 'SVC'):
                problems.append('%s: %s was to run, and got %s' % (c[0], c[3], end))
            elif expect == 'fault' and kind in ('ok', 'SVC'):
                problems.append('%s: %s was to fault, and ran' % (c[0], c[3]))
            if v[8].endswith('stray'):
                problems.append('%s: %s wrote outside the window' % (c[0], c[3]))
            if v[8] != '-' and len(v[8].split()[0]) != len(v[6].split(':')[1]):
                problems.append('%s: memout and memin differ in size' % c[0])
            if (kind == 'SVC') != (v[2].split()[0] in ('Syscall', 'SyscallNamed')):
                problems.append('%s: %s ended as %s' % (c[0], c[3], end))
        print('%-8s %5d vectors   %s' % (cls, len(vecs), '   '.join('%s %d' % kv for kv in sorted(outcomes.items()))))
        for p in problems[:10]:
            print('    ' + p)
        if len(problems) > 10:
            print('    ... and %d more' % (len(problems) - 10))
        bad += len(problems)
    if bad:
        print('%d problems' % bad)
        sys.exit(1)
    print('no case did a surprise')


def cmd_counts(vec_dir):
    total = 0
    for cls in classes.CLASSES:
        rows = load_class(vec_dir, cls)
        if not rows:
            continue
        forms, outcomes, distinct = {}, {}, set()
        for r in rows:
            forms[form_of(r[2])] = forms.get(form_of(r[2]), 0) + 1
            kind = r[9] if r[9] in ('ok', 'SVC') else r[9].split(':')[0]
            outcomes[kind] = outcomes.get(kind, 0) + 1
            distinct.add(r[2])
        total += len(rows)
        notes = {}
        for r in rows:
            for word in r[10].split(','):
                if word != '-':
                    notes[word] = notes.get(word, 0) + 1
        print('%s: %d vectors, %d forms, %d distinct instructions; %s%s' % (
            cls, len(rows), len(forms), len(distinct), ', '.join('%s %d' % kv for kv in sorted(outcomes.items())),
            '; marked ' + ', '.join('%s %d' % kv for kv in sorted(notes.items())) if notes else ''))
        for f in sorted(forms):
            print('    %-34s %5d' % (f, forms[f]))
    print('total: %d vectors' % total)


def constructors(rt_path):
    names, inside = [], False
    for line in open(rt_path):
        if line.startswith('pub enum Instruction'):
            inside = True
            continue
        if inside:
            if line.startswith('}'):
                break
            m = re.match(r'\s{4}([A-Z]\w*)\b', line)
            if m:
                names.append(m.group(1))
    return names


def cmd_coverage(vec_dir, rt_path):
    seen = set()
    for cls in classes.CLASSES:
        for r in load_class(vec_dir, cls):
            seen.add(r[2].split()[0])
    want = constructors(rt_path)
    missing = [n for n in want if n not in seen]
    print('%d of the %d constructors of Instruction have vectors' % (len(want) - len(missing), len(want)))
    if missing:
        print('no vector for: ' + ', '.join(missing))
        sys.exit(1)


def cmd_sample(vec_dir, sample_dir):
    os.makedirs(sample_dir, exist_ok=True)
    n = 0
    for cls in classes.CLASSES:
        for name in (cls + '.tsv', cls + '-faults.tsv'):
            path = os.path.join(vec_dir, name)
            if not os.path.exists(path):
                continue
            seen, out = set(), []
            with open(path) as f:
                head = [l for l in f if l.startswith('#')]
            for r in read_rows(path):
                f = form_of(r[2])
                if f not in seen:
                    seen.add(f)
                    out.append('\t'.join(r) + '\n')
            with open(os.path.join(sample_dir, name), 'w') as f:
                f.writelines(head + out)
            n += len(out)
    print('%d vectors in the sample' % n)


# ---- hand-worked cases

HAND = []


def hand(title, asm, inst, ins, outs, mem=None, memout=None, end='ok', pc=4):
    """A case with an answer worked out by hand. `ins` and `outs` map register names to numbers. A register
    that `outs` leaves out has to come back as it went in. `mem` is bytes at WIN, and `memout` what they are after."""
    HAND.append((title, asm, inst, ins, outs, mem, memout, end, pc))


def mem_bytes(*words):
    """Little-endian 64-bit words, from WIN on, padded to 64 bytes."""
    b = b''.join(w.to_bytes(8, 'little') for w in words)
    return b + bytes(64 - len(b))


NEG1 = M64
INT_MIN = 1 << 63
NAN_D = 0x7FF8000000000000
SNAN_D = 0x7FF0000000000001
INF_D = 0x7FF0000000000000
DEF = 'default NaN'

# Flags: N=8 Z=4 C=2 V=1.
hand('adds: -1 + 1 carries out, and the sum is 0', 'adds x2, x0, x1', 'Alu AddFlags X2 X0 X1',
     {'x0': NEG1, 'x1': 1, 'x2': 7}, {'x2': 0, 'nzcv': 0b0110})
hand('adds: INT_MAX + 1 overflows, and the sum is negative', 'adds x2, x0, x1', 'Alu AddFlags X2 X0 X1',
     {'x0': INT_MIN - 1, 'x1': 1, 'x2': 7}, {'x2': INT_MIN, 'nzcv': 0b1001})
hand('adds: INT_MIN + INT_MIN carries and overflows, and the sum is 0', 'adds x2, x0, x1', 'Alu AddFlags X2 X0 X1',
     {'x0': INT_MIN, 'x1': INT_MIN, 'x2': 7}, {'x2': 0, 'nzcv': 0b0111})
hand('subs: 0 - 1 borrows (C is clear), and the result is negative', 'subs x2, x0, x1', 'Alu SubFlags X2 X0 X1',
     {'x0': 0, 'x1': 1, 'x2': 7}, {'x2': NEG1, 'nzcv': 0b1000})
hand('subs: 5 - 5 is 0, and does not borrow (C is set)', 'subs x2, x0, x1', 'Alu SubFlags X2 X0 X1',
     {'x0': 5, 'x1': 5, 'x2': 7}, {'x2': 0, 'nzcv': 0b0110})
hand('subs: INT_MIN - 1 overflows', 'subs x2, x0, x1', 'Alu SubFlags X2 X0 X1',
     {'x0': INT_MIN, 'x1': 1, 'x2': 7}, {'x2': INT_MIN - 1, 'nzcv': 0b0011})
hand('adc: -1 + 0 + carry wraps to 0, and leaves the flags', 'adc x2, x0, x1', 'Alu AddCarry X2 X0 X1',
     {'x0': NEG1, 'x1': 0, 'x2': 7, 'nzcv': 0b0010}, {'x2': 0})
hand('adcs: -1 + 0 + carry is 0 with a carry out', 'adcs x2, x0, x1', 'Alu AddCarryFlags X2 X0 X1',
     {'x0': NEG1, 'x1': 0, 'x2': 7, 'nzcv': 0b0010}, {'x2': 0, 'nzcv': 0b0110})
hand('sbc: 5 - 3 - 1 with the carry clear is 1', 'sbc x2, x0, x1', 'Alu SubBorrow X2 X0 X1',
     {'x0': 5, 'x1': 3, 'x2': 7, 'nzcv': 0}, {'x2': 1})
hand('sdiv: INT_MIN / -1 gives INT_MIN, with no trap', 'sdiv x0, x1, x2', 'Mul DivideSigned X0 X1 X2',
     {'x0': 7, 'x1': INT_MIN, 'x2': NEG1}, {'x0': INT_MIN})
hand('sdiv: by zero gives 0', 'sdiv x0, x1, x2', 'Mul DivideSigned X0 X1 X2',
     {'x0': 7, 'x1': 1234, 'x2': 0}, {'x0': 0})
hand('udiv: by zero gives 0', 'udiv x0, x1, x2', 'Mul Divide X0 X1 X2',
     {'x0': 7, 'x1': 1234, 'x2': 0}, {'x0': 0})
hand('sdiv: -7 / 2 rounds toward zero, to -3', 'sdiv x0, x1, x2', 'Mul DivideSigned X0 X1 X2',
     {'x0': 7, 'x1': (-7) & M64, 'x2': 2}, {'x0': (-3) & M64})
hand('sdiv w: 0x80000000 / -1 gives 0x80000000 in the low half, and 0 above', 'sdiv w0, w1, w2', 'Mul32 DivideSigned X0 X1 X2',
     {'x0': NEG1, 'x1': 0xABCD00000000_0000 | 0x80000000, 'x2': 0x1234_00000000 | 0xFFFFFFFF}, {'x0': 0x80000000})
hand('udiv w: the high halves of the sources are ignored', 'udiv w0, w1, w2', 'Mul32 Divide X0 X1 X2',
     {'x0': NEG1, 'x1': 0xFFFF_FFFF_0000_0000 | 0xFFFFFFFE, 'x2': 0x1_0000_0002}, {'x0': 0x7FFFFFFF})
hand('umulh: (2^64-1)^2 has the high half 2^64-2', 'umulh x0, x1, x2', 'Mul MultiplyHigh X0 X1 X2',
     {'x0': 7, 'x1': NEG1, 'x2': NEG1}, {'x0': M64 - 1})
hand('smulh: (-1)*(-1) has the high half 0', 'smulh x0, x1, x2', 'Mul MultiplyHighSigned X0 X1 X2',
     {'x0': 7, 'x1': NEG1, 'x2': NEG1}, {'x0': 0})
hand('lsl: a shift by 65 is a shift by 1', 'lsl x0, x1, x2', 'Shift Left X0 X1 X2',
     {'x0': 7, 'x1': 0x8000000000000001, 'x2': 65}, {'x0': 2})
hand('ror: by 8 moves the low byte to the top', 'ror x0, x1, x2', 'Shift Rotate X0 X1 X2',
     {'x0': 7, 'x1': 0x00000000000000AB, 'x2': 8}, {'x0': 0xAB00000000000000})
hand('clz: of 0 is 64, and on a word it is 32', 'clz x0, x1', 'Bits LeadingZeros X0 X1',
     {'x0': 7, 'x1': 0}, {'x0': 64})
hand('clz w: of 0 is 32, whatever is above', 'clz w0, w1', 'BitsOn32 LeadingZeros X0 X1',
     {'x0': 7, 'x1': 0xFFFFFFFF00000000}, {'x0': 32})
hand('rev: reverses the bytes', 'rev x0, x1', 'Bits ReverseBytes X0 X1',
     {'x0': 7, 'x1': 0x0123456789ABCDEF}, {'x0': 0xEFCDAB8967452301})
hand('rbit: reverses the bits', 'rbit x0, x1', 'Bits ReverseBits X0 X1',
     {'x0': 7, 'x1': 1}, {'x0': INT_MIN})
hand('mov w: clears the upper half', 'mov w0, w1', 'ZeroExtend X0 X1 Bits32',
     {'x0': NEG1, 'x1': 0xFFFFFFFF_80000001}, {'x0': 0x80000001})
hand('sxtw: copies bit 31 upward', 'sxtw x0, w1', 'SignExtend X0 X1 Bits32',
     {'x0': 7, 'x1': 0x0000000080000001}, {'x0': 0xFFFFFFFF80000001})
hand('bfi: puts 4 bits at bit 8 and keeps the rest', 'bfi x0, x1, #8, #4', 'BitfieldInsert X0 X1 8 4',
     {'x0': NEG1, 'x1': 0}, {'x0': 0xFFFFFFFFFFFFF0FF})
hand('cset lo: with C clear is 1', 'cset x0, lo', 'Set Below X0', {'x0': 7, 'nzcv': 0b0000}, {'x0': 1})
hand('cset lo: with C set is 0', 'cset x0, lo', 'Set Below X0', {'x0': 7, 'nzcv': 0b0010}, {'x0': 0})
hand('csel gt: N=V and Z clear gives the first', 'csel x0, x1, x2, gt', 'Select Greater X0 X1 X2',
     {'x0': 7, 'x1': 11, 'x2': 22, 'nzcv': 0b1001}, {'x0': 11})
hand('csel gt: Z set gives the second', 'csel x0, x1, x2, gt', 'Select Greater X0 X1 X2',
     {'x0': 7, 'x1': 11, 'x2': 22, 'nzcv': 0b0100}, {'x0': 22})

# Floats. FPSR: IOC is 1, DZC is 2, OFC is 4, UFC is 8, IXC is 0x10.
hand('fcvtzs: NaN gives 0, and sets IOC', 'fcvtzs x0, d1', 'FloatToInt Double X0 V1',
     {'x0': 7, 'v1': NAN_D, 'fpsr': 0}, {'x0': 0, 'fpsr': 1})
hand('fcvtzs: a signalling NaN gives 0, and sets IOC', 'fcvtzs x0, d1', 'FloatToInt Double X0 V1',
     {'x0': 7, 'v1': SNAN_D, 'fpsr': 0}, {'x0': 0, 'fpsr': 1})
hand('fcvtzs: +inf saturates to INT_MAX', 'fcvtzs x0, d1', 'FloatToInt Double X0 V1',
     {'x0': 7, 'v1': INF_D, 'fpsr': 0}, {'x0': INT_MIN - 1, 'fpsr': 1})
hand('fcvtzs: -inf saturates to INT_MIN', 'fcvtzs x0, d1', 'FloatToInt Double X0 V1',
     {'x0': 7, 'v1': 0xFFF0000000000000, 'fpsr': 0}, {'x0': INT_MIN, 'fpsr': 1})
hand('fcvtzs: 2^63 saturates to INT_MAX', 'fcvtzs x0, d1', 'FloatToInt Double X0 V1',
     {'x0': 7, 'v1': 0x43E0000000000000, 'fpsr': 0}, {'x0': INT_MIN - 1, 'fpsr': 1})
hand('fcvtzs: -1.5 rounds toward zero to -1, and sets IXC', 'fcvtzs x0, d1', 'FloatToInt Double X0 V1',
     {'x0': 7, 'v1': 0xBFF8000000000000, 'fpsr': 0}, {'x0': NEG1, 'fpsr': 0x10})
hand('fcvtzs w: 2^31 saturates to 0x7fffffff, with 0 above', 'fcvtzs w0, d1', 'FloatToInt32 Double X0 V1',
     {'x0': NEG1, 'v1': 0x41E0000000000000, 'fpsr': 0}, {'x0': 0x7FFFFFFF, 'fpsr': 1})
hand('fcvtzs w: NaN gives 0', 'fcvtzs w0, s1', 'FloatToInt32 Single X0 V1',
     {'x0': NEG1, 'v1': 0x7FC00000, 'fpsr': 0}, {'x0': 0, 'fpsr': 1})
hand('fcmp: a quiet NaN is unordered, N=0 Z=0 C=1 V=1, and raises nothing', 'fcmp d1, d2', 'FloatCompare Double V1 V2',
     {'v1': NAN_D, 'v2': 0x3FF0000000000000, 'nzcv': 0, 'fpsr': 0}, {'nzcv': 0b0011})
hand('fcmp: 1.0 < 2.0 is N=1', 'fcmp d1, d2', 'FloatCompare Double V1 V2',
     {'v1': 0x3FF0000000000000, 'v2': 0x4000000000000000, 'nzcv': 0, 'fpsr': 0}, {'nzcv': 0b1000})
hand('fcmp: equal is Z=1 C=1', 'fcmp d1, d2', 'FloatCompare Double V1 V2',
     {'v1': 0x3FF0000000000000, 'v2': 0x3FF0000000000000, 'nzcv': 0, 'fpsr': 0}, {'nzcv': 0b0110})
hand('fcmp: 2.0 > 1.0 is C=1', 'fcmp d1, d2', 'FloatCompare Double V1 V2',
     {'v1': 0x4000000000000000, 'v2': 0x3FF0000000000000, 'nzcv': 0, 'fpsr': 0}, {'nzcv': 0b0010})
hand('fadd: 1.0 + 2.0 is 3.0, and the upper half is cleared', 'fadd d0, d1, d2', 'Float FAdd Double V0 V1 V2',
     {'v0': (0xDEADBEEF << 64) | 5, 'v1': 0x3FF0000000000000, 'v2': 0x4000000000000000, 'fpsr': 0}, {'v0': 0x4008000000000000})
hand('fadd: inf + -inf is the default NaN, and sets IOC', 'fadd d0, d1, d2', 'Float FAdd Double V0 V1 V2',
     {'v0': 5, 'v1': INF_D, 'v2': 0xFFF0000000000000, 'fpsr': 0}, {'v0': NAN_D, 'fpsr': 1})
hand('fdiv: 1.0 / 0.0 is +inf, and sets DZC', 'fdiv d0, d1, d2', 'Float FDiv Double V0 V1 V2',
     {'v0': 5, 'v1': 0x3FF0000000000000, 'v2': 0, 'fpsr': 0}, {'v0': INF_D, 'fpsr': 2})
hand('fmax: a quiet NaN wins over a number, and sets nothing', 'fmax d0, d1, d2', 'Float FMax Double V0 V1 V2',
     {'v0': 5, 'v1': NAN_D, 'v2': 0x3FF0000000000000, 'fpsr': 0}, {'v0': NAN_D})
hand('scvtf: 2^53+1 rounds to even, 2^53, and sets IXC', 'scvtf d0, x1', 'IntToFloat Double V0 X1',
     {'v0': 5, 'x1': (1 << 53) + 1, 'fpsr': 0}, {'v0': 0x4340000000000000, 'fpsr': 0x10})
hand('frinta: 0.5 rounds away from zero, to 1.0, and signals nothing', 'frinta d0, d1', 'Float (FRound TiesAway) Double V0 V1 V2',
     {'v0': 5, 'v1': 0x3FE0000000000000, 'fpsr': 0}, {'v0': 0x3FF0000000000000})
hand('frinta: -2.5 goes to -3.0', 'frinta d0, d1', 'Float (FRound TiesAway) Double V0 V1 V2',
     {'v0': 5, 'v1': 0xC004000000000000, 'fpsr': 0}, {'v0': 0xC008000000000000})
hand('frinta: 0.49999999999999994 is below the half, so it goes to 0.0', 'frinta d0, d1', 'Float (FRound TiesAway) Double V0 V1 V2',
     {'v0': 5, 'v1': 0x3FDFFFFFFFFFFFFF, 'fpsr': 0}, {'v0': 0})
hand('frintn: 2.5 goes to the even 2.0 (frinta gives 3.0)', 'frintn d0, d1', 'Float (FRound TiesEven) Double V0 V1 V2',
     {'v0': 5, 'v1': 0x4004000000000000, 'fpsr': 0}, {'v0': 0x4000000000000000})
hand('frinta s: 1.5 goes to 2.0, and the upper half is cleared', 'frinta s0, s1', 'Float (FRound TiesAway) Single V0 V1 V2',
     {'v0': (0xAB << 64) | 5, 'v1': 0x3FC00000, 'fpsr': 0}, {'v0': 0x40000000})
hand('fmov x, d: copies the bits', 'fmov x3, d4', 'FromFp Double X3 V4',
     {'x3': 7, 'v4': (0x1111 << 64) | 0x7FF8000000000123, 'fpsr': 0}, {'x3': 0x7FF8000000000123})
hand('cnt: counts the ones in each byte, and clears the upper half', 'cnt v0.8b, v1.8b', 'CountBytes V0 V1',
     {'v0': NEG1 | (M64 << 64), 'v1': (0x5555 << 64) | 0x0123456789ABCDEF, 'fpsr': 0}, {'v0': 0x0103030503050507})
hand('addv: adds the 8 bytes into the low byte', 'addv b2, v3.8b', 'AddBytes V2 V3',
     {'v2': NEG1, 'v3': 0x0123456789ABCDEF, 'fpsr': 0}, {'v2': 0xC0})
hand('cnt then addv: the popcount of 0x0123456789abcdef is 32', 'addv b2, v3.8b', 'AddBytes V2 V3',
     {'v2': NEG1, 'v3': 0x0103030503050507, 'fpsr': 0}, {'v2': 32})

# Memory, atomics and barriers. The window begins at WIN.
A0 = WIN + 8
hand('casal: the old value matches, so memory gets the new value, and Xs gets the old one', 'casal x1, x2, [x3]',
     'Atomic CompareSwap Bits64 X1 X2 (record { base = X3; offset = pos 0 })',
     {'x1': 0x1122334455667788, 'x2': 0xDEADBEEFCAFEBABE, 'x3': A0},
     {'x1': 0x1122334455667788}, mem=mem_bytes(0, 0x1122334455667788), memout=mem_bytes(0, 0xDEADBEEFCAFEBABE))
hand('casal: the old value differs, so memory stays, and Xs gets the old one', 'casal x1, x2, [x3]',
     'Atomic CompareSwap Bits64 X1 X2 (record { base = X3; offset = pos 0 })',
     {'x1': 0x1122334455667789, 'x2': 0xDEADBEEFCAFEBABE, 'x3': A0},
     {'x1': 0x1122334455667788}, mem=mem_bytes(0, 0x1122334455667788), memout=mem_bytes(0, 0x1122334455667788))
hand('casalb: compares the low byte only, and Ws gets it zero-extended', 'casalb w1, w2, [x3]',
     'Atomic CompareSwap Bits8 X1 X2 (record { base = X3; offset = pos 0 })',
     {'x1': 0xFFFFFFFFFFFFFF88, 'x2': 0x1111111111111199, 'x3': A0},
     {'x1': 0x88}, mem=mem_bytes(0, 0x1122334455667788), memout=mem_bytes(0, 0x1122334455667799))
hand('casalh: a half word that differs leaves memory alone', 'casalh w1, w2, [x3]',
     'Atomic CompareSwap Bits16 X1 X2 (record { base = X3; offset = pos 0 })',
     {'x1': 0x7788 ^ 1, 'x2': 0xAAAA, 'x3': A0 + 6},
     {'x1': 0x1122}, mem=mem_bytes(0, 0x1122334455667788), memout=mem_bytes(0, 0x1122334455667788))
hand('ldaddal: memory gets the sum, and Xt gets the old value', 'ldaddal x1, x2, [x3]',
     'Atomic FetchAdd Bits64 X1 X2 (record { base = X3; offset = pos 0 })',
     {'x1': 5, 'x2': 77, 'x3': A0}, {'x2': M64}, mem=mem_bytes(0, M64), memout=mem_bytes(0, 4))
hand('ldclral: memory gets mem AND NOT Xs', 'ldclral x1, x2, [x3]',
     'Atomic FetchClear Bits64 X1 X2 (record { base = X3; offset = pos 0 })',
     {'x1': 0xF0F0, 'x2': 77, 'x3': A0}, {'x2': 0xFFFF}, mem=mem_bytes(0, 0xFFFF), memout=mem_bytes(0, 0x0F0F))
hand('swpal w: stores the low word, and returns the old one zero-extended', 'swpal w1, w2, [x3]',
     'Atomic Swap Bits32 X1 X2 (record { base = X3; offset = pos 0 })',
     {'x1': 0xAAAAAAAA_12345678, 'x2': NEG1, 'x3': A0}, {'x2': 0x55667788}, mem=mem_bytes(0, 0x1122334455667788),
     memout=mem_bytes(0, 0x1122334412345678))
hand('dmb ish: changes nothing', 'dmb ish', 'Barrier', {'x0': 5}, {})
hand('ldp post-indexed: loads two words from sp, and adds 16 to sp', 'ldp x29, x30, [sp], #16',
     'LoadPair PostIndex X29 X30 (record { base = Sp; offset = pos 16 })',
     {'sp': WIN + 0x10, 'x29': 1, 'x30': 2}, {'x29': 0xAAAA, 'x30': 0xBBBB, 'sp': WIN + 0x20},
     mem=mem_bytes(0, 0, 0xAAAA, 0xBBBB), memout=mem_bytes(0, 0, 0xAAAA, 0xBBBB))
hand('stp pre-indexed: subtracts 16 from sp, and stores two words there', 'stp x29, x30, [sp, #-16]!',
     'StorePair PreIndex X29 X30 (record { base = Sp; offset = negsuc 15 })',
     {'sp': WIN + 0x20, 'x29': 0x1111, 'x30': 0x2222}, {'sp': WIN + 0x10}, mem=mem_bytes(), memout=mem_bytes(0, 0, 0x1111, 0x2222))
hand('ldrsb: sign-extends a byte', 'ldrsb x1, [x2, #1]', 'LoadSigned Bits8 X1 (record { base = X2; offset = pos 1 })',
     {'x1': 7, 'x2': WIN}, {'x1': 0xFFFFFFFFFFFFFF80}, mem=bytes([0x00, 0x80]) + bytes(62), memout=bytes([0x00, 0x80]) + bytes(62))
hand('str w: stores four bytes and no more', 'str w1, [x2]', 'Store Bits32 (record { base = X2; offset = pos 0 }) X1',
     {'x1': 0xFFFFFFFF_11223344, 'x2': WIN + 8}, {}, mem=bytes(64), memout=bytes(8) + bytes([0x44, 0x33, 0x22, 0x11]) + bytes(52))
hand('ldur: a misaligned sp base is a bus error (SCTLR_EL1.SA0)', 'ldur x0, [sp, #1]',
     'Load Bits64 X0 (record { base = Sp; offset = pos 1 })', {'sp': WIN + 0x1F, 'x0': 7}, {}, mem=bytes(64), memout=bytes(64),
     end='SIGBUS:1:*', pc=0)
hand('ldr: from an unmapped page is a segmentation fault', 'ldr x0, [x1]', 'Load Bits64 X0 (record { base = X1; offset = pos 0 })',
     {'x1': ARENA - 0x1000, 'x0': 7}, {}, mem=bytes(64), memout=bytes(64), end='SIGSEGV:1:%x' % (ARENA - 0x1000), pc=0)

# Control. The branch targets are in `brk` words around SLOT.
hand('b.eq: taken with Z set, to SLOT+8', 'b.eq .+8', 'Relative (BranchIf Equal) 8', {'nzcv': 0b0100}, {'nzcv': 0b0100}, pc=8)
hand('b.eq: not taken with Z clear, to SLOT+4', 'b.eq .+8', 'Relative (BranchIf Equal) 8', {'nzcv': 0b0000}, {}, pc=4)
hand('b.hi: C set and Z clear is taken', 'b.hi .-8', 'Relative (BranchIf Above) 4294967288', {'nzcv': 0b0010}, {}, pc=-8)
hand('b.hi: C set and Z set is not taken', 'b.hi .-8', 'Relative (BranchIf Above) 4294967288', {'nzcv': 0b0110}, {}, pc=4)
hand('bl: x30 gets SLOT+4, and the branch is taken', 'bl .+16', 'Relative BranchLink 16', {'x30': 5}, {'x30': SLOT + 4}, pc=16)
hand('blr: x30 gets SLOT+4, and the branch goes to the register', 'blr x1', 'CallIndirect X1', {'x1': SLOT + 12, 'x30': 5}, {'x30': SLOT + 4}, pc=12)
hand('ret: goes to x30', 'ret', 'Ret', {'x30': SLOT - 8}, {}, pc=-8)
hand('cbz: of 2^32 is not zero, so it is not taken', 'cbz x3, .+8', 'Relative (BranchIfZero X3) 8', {'x3': 1 << 32}, {}, pc=4)
hand('cbz: of 0 is taken', 'cbz x3, .+8', 'Relative (BranchIfZero X3) 8', {'x3': 0}, {}, pc=8)
hand('adr: gives the address of the instruction plus 3', 'adr x5, .+3', 'Relative (LoadAddress X5) 3', {'x5': 9}, {'x5': SLOT + 3})
hand('adrp: gives the page of the instruction plus one', 'adrp x0, .+4096', 'Relative (LoadPage X0) 1', {'x0': 9}, {'x0': (SLOT & ~0xFFF) + 0x1000})
hand('svc: is not run. The state is the one before it, at the next instruction', 'svc #0', 'Syscall',
     {'x0': 1, 'x1': 2, 'x8': 0x7FFF, 'nzcv': 0b1010}, {}, end='SVC')
hand('svc #n: a named system call is not run either', 'svc #4660', 'SyscallNamed 4660',
     {'x0': 1, 'x1': 2, 'x8': 0x7FFF, 'nzcv': 0b0101}, {}, end='SVC')
hand('udf: is an illegal instruction at SLOT', 'udf #0', 'Undefined', {'x0': 1}, {}, end='SIGILL:1:%x' % SLOT, pc=0)
hand('brk: is a trap at SLOT', 'brk #0', 'Breakpoint', {'x0': 1}, {}, end='SIGTRAP:1:%x' % SLOT, pc=0)
hand('msr/mrs: the thread pointer is a register of its own', 'mrs x0, tpidr_el0', 'ReadThreadPointer X0',
     {'x0': 1, 'tpidr': 0x1234567800}, {'x0': 0x1234567800})


def hex_state(d):
    parts = []
    for k, v in d.items():
        if k.startswith('v'):
            parts.append('%s=%032x' % (k, v))
        elif k == 'nzcv':
            parts.append('nzcv=%x' % v)
        elif k == 'fpsr':
            parts.append('fpsr=%08x' % v)
        else:
            parts.append('%s=%016x' % (k, v))
    return ' '.join(parts)


def cmd_hand(record, work):
    os.makedirs(work, exist_ok=True)
    words = classes.assemble([h[1] for h in HAND])
    path = os.path.join(work, 'hand.cases')
    with open(path, 'w') as f:
        for i, (title, asm, inst, ins, outs, mem, memout, end, pc) in enumerate(HAND):
            ins = dict(ins)
            ins['pc'] = SLOT
            mem_field = '-' if mem is None else '%x:%s' % (WIN, mem.hex())
            f.write('\t'.join(['hand-%03d' % i, 'hand', inst, asm, '%08x' % words[asm], hex_state(ins), mem_field]) + '\n')
    out = subprocess.run([record, path], capture_output=True, text=True, check=True).stdout.splitlines()
    wrong = 0
    for (title, asm, inst, ins, outs, mem, memout, end, pc), line in zip(HAND, out):
        errors = differences(ins, outs, memout, end, pc, line.split('\t'))
        print('%s  %s  [%s]' % ('ok   ' if not errors else 'WRONG', title, asm))
        for e in errors:
            print('        ' + e)
        wrong += bool(errors)
    # The check has to be able to fail: with an answer that is changed, the first cases have to be found wrong.
    missed = 0
    for (title, asm, inst, ins, outs, mem, memout, end, pc), line in list(zip(HAND, out))[:10]:
        broken = dict(outs)
        broken['nzcv'] = (ins.get('nzcv', 0) ^ 1) if 'nzcv' not in outs else outs['nzcv'] ^ 1
        if not differences(ins, broken, memout, end, pc, line.split('\t')):
            missed += 1
    print('%d by-hand cases, %d wrong; a changed answer is found in %d of 10 tries' % (len(HAND), wrong, 10 - missed))
    if wrong or missed:
        sys.exit(1)


def differences(ins, outs, memout, end, pc, f):
    """What differs between the answer that was worked out and the recording `f`."""
    got = parse_state(f[7])
    want = dict(ins)
    want.setdefault('nzcv', 0)
    want.update(outs)
    want['pc'] = (SLOT + pc) & M64
    errors = []
    for k in sorted(set(got) | set(want)):
        if got.get(k) != want.get(k):
            errors.append('%s: wanted %s, got %s' % (k, '%x' % want[k] if k in want else 'unchanged', '%x' % got[k] if k in got else 'unchanged'))
    if memout is not None and f[8].split()[0] != memout.hex():
        errors.append('memory: wanted %s, got %s' % (memout.hex(), f[8].split()[0]))
    got_end = f[9]
    if not (got_end == end or (end.endswith('*') and got_end.startswith(end[:-1]))):
        errors.append('end: wanted %s, got %s' % (end, got_end))
    return errors


# ---- the architecture's own tables, against the vectors

def condition_holds(cond, nzcv):
    n, z, c, v = nzcv >> 3 & 1, nzcv >> 2 & 1, nzcv >> 1 & 1, nzcv & 1
    return {
        'Equal': z == 1, 'NotEqual': z == 0, 'AboveOrEqual': c == 1, 'Below': c == 0, 'Negative': n == 1,
        'NotNegative': n == 0, 'Unordered': v == 1, 'Ordered': v == 0, 'Above': c == 1 and z == 0,
        'BelowOrEqual': not (c == 1 and z == 0), 'GreaterOrEqual': n == v, 'Less': n != v,
        'Greater': z == 0 and n == v, 'LessOrEqual': not (z == 0 and n == v),
    }[cond]


def reg_of(name, state):
    """The value of a register of an instruction's text, in a place where register 31 is the zero register."""
    return 0 if name == 'Zr' else state.get(name.lower(), 0)


def cmd_reference(vec_dir):
    wrong, checked = 0, {'Set': 0, 'Select': 0, 'BranchIf': 0}
    seen = {}  # (condition, flags) -> the forms that have it
    for r in load_class(vec_dir, 'control'):
        w = r[2].replace('(', '').replace(')', '').split()
        i, o = parse_state(r[5]), parse_state(r[7])
        kind = w[0] if w[0] != 'Relative' else w[1]
        if kind not in ('Set', 'Select', 'BranchIf'):
            continue
        cond = w[1] if w[0] != 'Relative' else w[2]
        holds = condition_holds(cond, i['nzcv'])
        seen.setdefault(kind, set()).add((cond, i['nzcv']))
        if kind == 'Set':
            want = 1 if holds else 0
            got = o.get(w[2].lower())
        elif kind == 'Select':
            want = reg_of(w[3], i) if holds else reg_of(w[4], i)
            got = o.get(w[2].lower())
        else:
            off = int(w[3])
            off = off - (1 << 32) if off >= 1 << 31 else off
            want = SLOT + (off if holds else 4)
            got = o['pc']
            # A taken branch out of the code page is a fault at its target.
            faults = holds and not -0x800 <= off < 0x800
        checked[kind] += 1
        if got != want or o['nzcv'] != i['nzcv'] or (r[9] != 'ok') != (kind == 'BranchIf' and faults):
            wrong += 1
            print('wrong: %s %s: wanted %x, got %s' % (r[0], r[3], want, None if got is None else '%x' % got))
    for kind, got in seen.items():
        if len(got) != 14 * 16:
            wrong += 1
            print('%s: %d of the 224 pairs of a condition and the flags' % (kind, len(got)))
    for r in load_class(vec_dir, 'vector'):
        w = r[2].split()
        i, o = parse_state(r[5]), parse_state(r[7])
        wide = lambda name: i[name.lower()]
        if w[0] in ('CountBytes', 'AddBytes'):
            src = i[w[2].lower()] & M64
            data = [(src >> (8 * b)) & 0xFF for b in range(8)]
            want = sum(bin(x).count('1') << (8 * b) for b, x in enumerate(data)) if w[0] == 'CountBytes' else sum(data) & 0xFF
        elif w[0] == 'MoveVector':
            want = wide(w[2])
        elif w[0] not in ('VectorPermute', 'VectorBits'):
            # The model is what checks these.
            continue
        elif w[0] == 'VectorPermute':
            bits = {'Bits8': 8, 'Bits16': 16, 'Bits32': 32, 'Bits64': 64}[w[2]]
            a, b = ([wide(x) >> i & ((1 << bits) - 1) for i in range(0, 128, bits)] for x in (w[4], w[5]))
            half, odd = len(a) // 2, w[1] in ('UnzipOdd', 'TransposeOdd')
            if w[1] in ('ZipLow', 'ZipHigh'):
                low = 0 if w[1] == 'ZipLow' else half
                lanes = [x for pair in zip(a[low:low + half], b[low:low + half]) for x in pair]
            elif w[1] in ('UnzipEven', 'UnzipOdd'):
                lanes = a[odd::2] + b[odd::2]
            else:
                lanes = [x for pair in zip(a[odd::2], b[odd::2]) for x in pair]
            want = sum(x << (bits * i) for i, x in enumerate(lanes))
        else:
            a, b = wide(w[3]), wide(w[4])
            want = {'VectorAnd': a & b, 'VectorAndNot': a & ~b & ((1 << 128) - 1), 'VectorOr': a | b, 'VectorXor': a ^ b}[w[1]]
        checked[w[0]] = checked.get(w[0], 0) + 1
        got = o[w[{'VectorBits': 2, 'VectorPermute': 3}.get(w[0], 1)].lower()]
        if got != want:
            wrong += 1
            print('wrong: %s %s: wanted %x, got %x' % (r[0], r[3], want, got))
    print('against the architecture\'s tables: ' + ', '.join('%d %s' % (n, k) for k, n in checked.items()) + ' vectors; %d wrong' % wrong)
    if wrong:
        sys.exit(1)


def main(argv):
    if len(argv) >= 2 and argv[1] == 'check' and len(argv) == 4:
        cmd_check(argv[2], argv[3])
    elif len(argv) >= 2 and argv[1] == 'finish' and len(argv) == 5:
        cmd_finish(argv[2], argv[3], argv[4])
    elif len(argv) >= 2 and argv[1] == 'counts' and len(argv) == 3:
        cmd_counts(argv[2])
    elif len(argv) >= 2 and argv[1] == 'coverage' and len(argv) == 4:
        cmd_coverage(argv[2], argv[3])
    elif len(argv) >= 2 and argv[1] == 'hand' and len(argv) == 4:
        cmd_hand(argv[2], argv[3])
    elif len(argv) >= 2 and argv[1] == 'reference' and len(argv) == 3:
        cmd_reference(argv[2])
    elif len(argv) >= 2 and argv[1] == 'sample' and len(argv) == 4:
        cmd_sample(argv[2], argv[3])
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main(sys.argv)
