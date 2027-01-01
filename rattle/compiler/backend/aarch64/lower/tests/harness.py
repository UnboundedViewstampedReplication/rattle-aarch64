# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""Runs cases of x86-64 instructions through the Rust lowering and checks them against `reference.py`.

A case is a name, a sequence of instructions (see `reference.py`), and some initial registers. The
sequences go to `lowering_words` (the Rust, built by Bazel), which gives the words that `Lower` writes
for each, or the cause that it refuses. The words that came are put in a C program that sets the
registers and the memory, runs them on this machine, and compares every register and each byte that the
reference wrote, or might have. That needs AArch64 Linux.
The work goes in $WORK, by default a new directory."""
import os
import random
import subprocess
import sys
import tempfile

from reference import *
from vector_reference import is_nan_bits

# the vector register that each of x86-64's xmm0 to xmm15 has
VMAP = [0, 1, 2, 3, 4, 5, 6, 7, 20, 21, 22, 23, 24, 25, 26, 27]

REAL = {0: 'x9', 1: 'x3', 2: 'x2', 3: 'x19', 4: 'sp', 5: 'x29', 6: 'x1', 7: 'x0', 8: 'x4', 9: 'x5', 10: 'x6',
        11: 'x7', 12: 'x20', 13: 'x21', 14: 'x28', 15: 'x27'}

WORK = os.environ.get('WORK') or tempfile.mkdtemp()
BINARY = os.environ.get('LOWERING_WORDS')  # the program that `run.sh` builds

SHAPES = {
    'mov': 'S R O', 'const': 'R V', 'store': 'W M R', 'storeimm': 'M I', 'movzx': 'N R O', 'movsx': 'N S R O',
    'movsxd': 'R O', 'lea': 'S R M', 'prefetch': 'M', 'alu': 'A W R O', 'aluto': 'A W O R', 'aluimm': 'A O I',
    'test': 'W O R', 'testimm': 'O I', 'unary': 'U W O', 'shift': 'H S O V', 'shiftcl': 'H S O',
    'imul': 'S R O', 'imulimm': 'S R O V', 'wide': 'X S O', 'cdq': 'S', 'set': 'C O', 'cmov': 'C S R O',
    'bits': 'B S R O', 'three': 'T S R O R', 'rorx': 'S R O V', 'mulx': 'S R R O', 'bit': 'Y S R R', 'jcc': 'C',
    'toxmm': 'S Q R', 'ucomis': 'F Q Q', 'auto': '',
    'fork': 'C', 'else': '', 'join': '',
    'fload': 'S Q M', 'fstore': 'S M Q', 'movaps': 'Q Q', 'vload': 'Q M', 'vstore': 'M Q', 'fromxmm': 'S R Q',
    'farith': 'A S Q Q Z', 'fma': 'S Q Q Z', 'i2f': 'S S Q Q O', 'f2i': 'S S R Z', 'f2f': 'S Q Q Z',
    'shiftlanes': 'H W Q Q V', 'pshufd': 'Q Q V', 'signs': 'W R Q',
}


def fmt_o(o):
    if o[0] == 'r':
        return f'r{o[1]}'
    return o[0] + ','.join(str(x) for x in o[1:])


def fmt_imm(i):
    v = sext(i[2], i[1]) if i[1] != 64 else i[2]
    return f'i{i[1]},{v}'


def fmt_xm(o):
    return f'v{o[1]}' if o[0] == 'v' else fmt_o(o)


def fmt(ins):
    kind = ins[0]
    if kind == 'vec':
        return ' '.join(['vec'] + [str(a) for a in ins[1]] + [f'v{ins[2]}', f'v{ins[3]}', fmt_xm(ins[4])])
    if kind == 'mixlanes':
        return f'mixlanes {ins[1]} v{ins[2]} v{ins[3]} {fmt_xm(ins[4])}'
    shape = SHAPES[kind.lstrip('~')]
    out = [kind]
    for letter, field in zip(shape.split(), ins[1:]):
        if letter == 'R':
            out.append(f'r{field}')
        elif letter in ('O', 'M'):
            out.append(fmt_o(field))
        elif letter == 'I':
            out.append(fmt_imm(field))
        elif letter == 'Z':
            out.append(fmt_xm(field))
        elif letter == 'Q':
            out.append(f'v{field}')
        elif letter == 'V':
            v = field & M64
            out.append(str(v - (1 << 64) if v >> 63 else v))
        else:
            out.append(str(field))
    return ' '.join(out)


def line_of(i, ops):
    return f'{i} ' + ' '.join(fmt(o) + ' ;' for o in ops)


def rnd():
    return random.getrandbits(64)


class Case:
    """`inits` are dicts of registers to set, and the rest are made up: random but for the stack
    pointer, which starts at `SP0`."""

    def __init__(self, name, ops, inits, must=None):
        # `must` is 'accept' or 'refuse' where the lowering has to, and None where either will do.
        self.name, self.ops, self.must = name, ops, must
        self.inits = [self.fill(d) for d in inits]

    @staticmethod
    def fill(d):
        """16 general registers, then 16 vector registers of 128 bits (key 100 + n)."""
        regs = [rnd() for _ in range(16)] + [random.getrandbits(128) for _ in range(16)]
        regs[RSP] = SP0
        for n, v in d.items():
            if n >= 100:
                regs[16 + n - 100] = v & ((1 << 128) - 1)
            else:
                regs[n] = v & M64
        return regs


def reference(case, regs):
    x = X86(regs[:16], regs[16:])
    active, other = True, False
    for ins in case.ops:
        if ins[0] == 'fork':  # the second way where the condition holds, the first elsewhere
            other = x.cond(ins[1])
            active = not other
        elif ins[0] == 'else':
            active = other
        elif ins[0] == 'join':
            active = True
        elif active:
            x.run((ins[0].lstrip('~'),) + tuple(ins[1:]))
    return x


def windows(cases_written):
    """Intervals of memory, by address, around the bytes that were written."""
    spans = sorted((a - 16, a + 17) for a in cases_written)
    out = []
    for lo, hi in spans:
        if out and lo <= out[-1][1]:
            out[-1][1] = max(out[-1][1], hi)
        else:
            out.append([lo, hi])
    return [(lo, hi - lo) for lo, hi in out]


# ---- the machine

def on_machine(tag):
    """Builds and runs one program of WORK."""
    build = f'{os.environ.get("CC", "cc")} -O1 -march=armv8.1-a -o {tag} {tag}.c {tag}.S && ./{tag}'
    return subprocess.run(['sh', '-c', build], cwd=WORK, capture_output=True, text=True)


def words_for(cases):
    """The Rust's answer for each case: ('ok', [words]) or ('refused', cause, index)."""
    text = '\n'.join(line_of(i, c.ops) for i, c in enumerate(cases)) + '\n'
    r = subprocess.run([BINARY], input=text, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError('lowering_words failed: ' + r.stderr[-2000:] + r.stdout[-500:])
    out = {}
    for line in r.stdout.strip().split('\n'):
        t = line.split()
        if len(t) < 2:
            continue
        if t[1] == 'ok':
            out[int(t[0])] = ('ok', [int(w, 16) for w in t[2:]])
        elif t[1] == 'refused':
            out[int(t[0])] = ('refused', t[2], int(t[3]))
        else:
            out[int(t[0])] = (t[1],) + tuple(t[2:])
    return out


def asm_for(i, words):
    body = '\n'.join(f'    .inst {w:#010x}' for w in words)
    saves = '''
    sub sp, sp, #112
    stp x19, x20, [sp, #0]
    stp x21, x22, [sp, #16]
    stp x23, x24, [sp, #32]
    stp x25, x26, [sp, #48]
    stp x27, x28, [sp, #64]
    stp x29, x30, [sp, #80]
    mov x10, sp
    mov x11, x0
'''
    loads = ''.join(f'    ldr {REAL[n]}, [x11, #{8 * n}]\n' for n in range(16) if n != RSP)
    loads += ''.join(f'    ldr q{VMAP[n]}, [x11, #{128 + 16 * n}]\n' for n in range(16))
    loads += f'    ldr x12, [x11, #{8 * RSP}]\n    mov sp, x12\n'
    stores = ''.join(f'    str {REAL[n]}, [x11, #{8 * n}]\n' for n in range(16) if n != RSP)
    stores += ''.join(f'    str q{VMAP[n]}, [x11, #{128 + 16 * n}]\n' for n in range(16))
    stores += f'    mov x12, sp\n    str x12, [x11, #{8 * RSP}]\n    mov sp, x10\n'
    rest = '''
    ldp x19, x20, [sp, #0]
    ldp x21, x22, [sp, #16]
    ldp x23, x24, [sp, #32]
    ldp x25, x26, [sp, #48]
    ldp x27, x28, [sp, #64]
    ldp x29, x30, [sp, #80]
    add sp, sp, #112
    ret
'''
    return f'.global t{i}\nt{i}:{saves}{loads}{body}\n{stores}{rest}\n'


def c_for(runs):
    """`runs` is a list of (index, inits, windows)."""
    out = ['#define _GNU_SOURCE', '#include <stdint.h>', '#include <stdio.h>', '#include <string.h>', '#include <stdlib.h>',
           '#include <sys/mman.h>']
    if sys.platform == 'darwin':
        out += ['#include <mach/mach.h>', '#include <mach/mach_vm.h>']
    for i, _, _ in runs:
        out.append(f'extern void t{i}(uint64_t*) __asm__("t{i}");')
    out.append(f'static uint8_t *mid = (uint8_t*){MID}UL;')
    out.append('static uint8_t mb(long off){ return (uint8_t)((((unsigned long)off) * 0x9E3779B1UL) >> 5); }')
    out.append('int main(void){')
    out.append('  long span = 80L << 20;')
    if sys.platform == 'darwin':  # fails on a mapping in the way, which mmap's MAP_FIXED doesn't
        out.append('  mach_vm_address_t at = (mach_vm_address_t)(mid - span);')
        out.append('  if (mach_vm_allocate(mach_task_self(), &at, 2*span, VM_FLAGS_FIXED)) '
                   '{ fputs("no room at MID\\n", stderr); return 1; }')
    else:
        out.append('  uint8_t *m = mmap(mid - span, 2*span, PROT_READ|PROT_WRITE, '
                   'MAP_PRIVATE|MAP_ANONYMOUS|MAP_NORESERVE|MAP_FIXED_NOREPLACE, -1, 0);')
        out.append('  if (m == MAP_FAILED || m != mid - span) { perror("mmap"); return 1; }')
    out.append('  for (long o = -(1L<<24)-8192; o < (1L<<24)+8192; o++) mid[o] = mb(o);')
    for i, inits, wins in runs:
        n = len(inits)
        def words(regs):
            return list(regs[:16]) + [w for v in regs[16:] for w in (v & M64, v >> 64)]
        rows = ','.join('{' + ','.join(f'{v}ULL' for v in words(regs)) + '}' for regs in inits)
        out.append(f'  {{ static uint64_t in{i}[][48] = {{{rows}}};')
        out.append(f'    for (int k = 0; k < {n}; k++) {{')
        out.append('      uint64_t regs[48];')
        out.append(f'      memcpy(regs, in{i}[k], sizeof regs);')
        out.append(f'      t{i}(regs);')
        out.append(f'      printf("{i} %d", k);')
        for ri in range(48):
            out.append(f'      printf(" %llx", (unsigned long long)regs[{ri}]);')
        for lo, length in wins:
            out.append(f'      for (long b = 0; b < {length}; b++) printf(" %02x", mid[{lo - MID} + b]);')
            out.append(f'      for (long b = 0; b < {length}; b++) mid[{lo - MID} + b] = mb({lo - MID} + b);')
        out.append('      printf("\\n");')
        out.append('    }')
        out.append('  }')
    out.append('  return 0; }')
    return '\n'.join(out)


class Tally:
    def __init__(self):
        self.ok = 0
        self.vectors = 0
        self.failed = []
        self.refused = {}
        self.undefined = []
        self.errors = []


def run_all(cases, tag, alter=lambda words: words):
    """Runs the cases, and returns the tally. A case's `must` says whether it has to be accepted or refused."""
    expect_refused = lambda c: {'accept': False, 'refuse': True}.get(c.must)
    os.makedirs(WORK, exist_ok=True)
    got = words_for(cases)
    tally = Tally()
    runs = []
    asm = ['.text', '.align 4']
    expect = {}
    for i, c in enumerate(cases):
        a = got.get(i)
        if a is None or a[0] not in ('ok', 'refused'):
            tally.errors.append((c.name, a))
            continue
        if a[0] == 'refused':
            tally.refused.setdefault(a[1], []).append(c.name)
            if expect_refused is not None and expect_refused(c) is False:
                tally.errors.append((c.name, f'refused {a[1]} at {a[2]}, and shouldn\'t'))
            continue
        if expect_refused is not None and expect_refused(c) is True:
            tally.errors.append((c.name, 'accepted, and should be refused'))
            continue
        # the reference, for each vector
        refs, written = [], set()
        usable = True
        for regs in c.inits:
            try:
                x = reference(c, regs)
            except Undefined as e:
                tally.undefined.append((c.name, str(e)))
                usable = False
                break
            refs.append(x)
            written |= x.written
        if not usable:
            continue
        wins = windows(written)
        expect[i] = (c, refs, wins)
        runs.append((i, c.inits, wins))
        asm.append(asm_for(i, alter(a[1])))
    if not runs:
        return tally
    with open(f'{WORK}/{tag}.S', 'w') as f:
        f.write('\n'.join(asm))
    with open(f'{WORK}/{tag}.c', 'w') as f:
        f.write(c_for(runs))
    r = on_machine(tag)
    if r.returncode != 0:
        tally.errors.append((tag, 'build or run failed: ' + r.stderr[:1500] + r.stdout[-300:]))
        return tally
    lines = [l.split() for l in r.stdout.strip().split('\n') if l]
    seen = {}
    for l in lines:
        seen[(int(l[0]), int(l[1]))] = l[2:]
    for i, (c, refs, wins) in expect.items():
        ok_case = True
        for k, x in enumerate(refs):
            tally.vectors += 1
            g = seen.get((i, k))
            if g is None:
                ok_case = False
                tally.failed.append((c.name, k, 'no result (the case crashed?)'))
                continue
            why = ''
            for n in range(16):
                if int(g[n], 16) != x.r[n] & M64:
                    why += f' r{n}: got {int(g[n], 16):#x} want {x.r[n] & M64:#x};'
            for n in range(16):
                real = int(g[16 + 2 * n], 16) | (int(g[17 + 2 * n], 16) << 64)
                want = x.x.get(n, c.inits[k][16 + n])
                skip = x.nan.get(n, 0)
                free = x.free.get(n, 0)  # above a scalar result, which no scalar step reads
                if (real ^ want) & ~(skip | free) & ((1 << 128) - 1):
                    why += f' xmm{n}: got {real:#034x} want {want:#034x};'
                elif skip:
                    bits = x.nan_bits[n]
                    for lane in range(128 // bits):
                        if (skip >> (bits * lane)) & 1 and not is_nan_bits((real >> (bits * lane)) & ((1 << bits) - 1), bits):
                            why += f' xmm{n} lane {lane}: got {real:#034x}, not a NaN;'
            pos = 48
            for lo, length in wins:
                have = [int(b, 16) for b in g[pos:pos + length]]
                want = [x.over.get(lo + b, mem_byte(lo + b - MID)) for b in range(length)]
                if have != want:
                    bad = [b for b in range(length) if have[b] != want[b]]
                    why += f' mem[{lo - MID:#x}+{bad[0]}]: got {have[bad[0]]:#x} want {want[bad[0]]:#x};'
                pos += length
            if why:
                ok_case = False
                tally.failed.append((c.name, k, 'init ' + ' '.join(f'r{n}={v:#x}' for n, v in enumerate(c.inits[k][:16])) + ' ' + ' '.join(f'x{n}={v:#x}' for n, v in enumerate(c.inits[k][16:])) + ' :' + why))
        if ok_case:
            tally.ok += 1
    return tally


def report(tag, tally, cases):
    refused = sum(len(v) for v in tally.refused.values())
    print(f'{tag}: {len(cases)} cases, {tally.ok} ran clean ({tally.vectors} vectors), {refused} refused, '
          f'{len(tally.undefined)} read an undefined flag, {len(tally.failed)} vectors failed, '
          f'{len(tally.errors)} errors')
    for why, names in sorted(tally.refused.items()):
        print(f'   refused for {why}: {len(names)}   e.g. {names[0]}')
    for name, why in tally.undefined[:5]:
        print('   UNDEFINED', name, why)
    shown = 0
    for name, k, why in tally.failed:
        if shown < 8:
            print('   FAIL', name, 'vector', k, why[:400])
        shown += 1
    for name, why in tally.errors[:8]:
        print('   ERROR', name, why)
    return not tally.failed and not tally.errors and not tally.undefined
