# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""Runs cases of x86-64 items through `x64_assemble::assemble` and checks them against `refx.py`.

A case is a name, items (see `refx.py` and `cases.py`) and some initial registers. The items go to
`assemble_words` (the Rust, built by Bazel), which gives the words of the function that `assemble` writes for
each, or the number of the item that it could not write. The function is put in a C program that sets the
registers, the float registers and the memory, calls it on this machine, and compares every register, the
float that each float register holds and each byte that the reference wrote. That needs AArch64 Linux.
The work goes in $WORK, by default a new directory."""
import os
import random
import subprocess
import tempfile

from refx import *  # noqa: F403

ROLES = {0: 'x9', 1: 'x3', 2: 'x2', 3: 'x19', 4: 'sp', 5: 'x29', 6: 'x1', 7: 'x0', 8: 'x4', 9: 'x5', 10: 'x6',
         11: 'x7', 12: 'x20', 13: 'x21', 14: 'x28', 15: 'x27'}
# `xmm0` to `xmm7` are `v0` to `v7`, and `xmm8` to `xmm15` are `v20` to `v27`.
VREG = {n: (n if n < 8 else n + 12) for n in range(16)}

WORK = os.environ.get('WORK') or tempfile.mkdtemp()
BINARY = os.environ.get('ASSEMBLE_WORDS')  # the program that `run.sh` builds


def rnd():
    return random.getrandbits(64)


def fmt_o(o):
    if o[0] == 'r':
        return f'r{o[1]}'
    if o[0] == 'v':
        return f'v{o[1]}'
    return o[0] + ','.join(str(x) for x in o[1:])


SHAPES = {
    'here': 'L', 'jmp': 'L', 'jcc': 'c L', 'ret': '', 'addrof': 'R L', 'jmpto': 'R', 'entry': 'L L',
    'sync': 's s M R', 'const': 'R N', 'movsxd': 'R O', 'enter': 's s', 'leave': 's s', 'lea': 's R M', 'mov': 's R O', 'alu': 's s R O', 'set': 'c O', 'cmov': 'c s R O',
    'store': 's M R', 'fload': 's V M', 'fstore': 's M V', 'movaps': 'V V', 'vload': 'V M', 'vstore': 'M V',
    'toxmm': 's V R', 'fromxmm': 's R V', 'farith': 's s V V O', 'fma': 's V V O', 'vfma': 's V V V', 'ucomis': 's V O',
    'i2f': 's s V O', 'f2i': 's s R O', 'f2f': 's V O', 'xorps': 'V V O', 'andps': 'V V O', 'andnps': 'V V O',
    'orps': 'V V O', 'pause': '',
}


def fmt(ins):
    kind = ins[0]
    name = kind
    fields = ins[1:]
    if kind == 'vbits':
        name, fields = ins[1], ins[2:]
    out = [name]
    for letter, field in zip(SHAPES[name].split(), fields):
        if letter == 'R':
            out.append(f'r{field}')
        elif letter == 'V':
            out.append(f'v{field}')
        elif letter in ('O', 'M'):
            out.append(fmt_o(field))
        elif letter == 'N':
            v = field & M64
            out.append(str(v - (1 << 64) if v >> 63 else v))
        else:
            out.append(str(field))
    return ' '.join(out)


def line_of(i, items):
    return f'{i} ' + ' '.join(fmt(o) + ' ;' for o in items)


class Case:
    """`inits` are dicts of registers to set (`rN: value`, and `('v', N): (low, high)` for a float register).
    The rest are made up. `must` is 'accept' or 'refuse' where the function has to be, and None where
    either will do."""

    def __init__(self, name, items, inits, must=None, ignore=()):
        # `ignore` are registers that hold an address of the code, which the reference only makes up.
        self.name, self.items, self.must, self.ignore = name, items, must, set(ignore)
        self.inits = [self.fill(d) for d in inits]

    @staticmethod
    def fill(d):
        regs = [rnd() for _ in range(16)]
        regs[RSP] = SP0
        xmm = [(rnd() << 64) | rnd() for _ in range(16)]
        for n, v in d.items():
            if isinstance(n, tuple):
                lo, hi = v
                xmm[n[1]] = (hi << 64) | lo
            else:
                regs[n] = v & M64
        return regs, xmm


def reference(case, regs, xmm):
    return run_items(case.items, regs, xmm)


def windows(written):
    spans = sorted((a - 16, a + 17) for a in written)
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
    text = '\n'.join(line_of(i, c.items) for i, c in enumerate(cases)) + '\n'
    r = subprocess.run([BINARY], input=text, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError('assemble_words failed: ' + r.stderr[-2000:] + r.stdout[-500:])
    out = {}
    for line in r.stdout.strip().split('\n'):
        t = line.split()
        if len(t) < 2:
            continue
        if t[1] == 'ok':
            out[int(t[0])] = ('ok', [int(w, 16) for w in t[2:]])
        elif t[1] == 'refused':
            out[int(t[0])] = ('refused', int(t[2]))
        else:
            out[int(t[0])] = (t[1],) + tuple(t[2:])
    return out


def asm_for(i, words):
    """The function, and a caller that sets the registers from an array and stores them back into it. The array
    is the 16 registers, then each float register as two words."""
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
    loads = ''.join(f'    ldr {ROLES[n]}, [x11, #{8 * n}]\n' for n in range(16) if n != RSP)
    loads += ''.join(f'    ldr q{VREG[n]}, [x11, #{128 + 16 * n}]\n' for n in range(16))
    loads += f'    ldr x12, [x11, #{8 * RSP}]\n    mov sp, x12\n'
    stores = ''.join(f'    str {ROLES[n]}, [x11, #{8 * n}]\n' for n in range(16) if n != RSP)
    stores += ''.join(f'    str q{VREG[n]}, [x11, #{128 + 16 * n}]\n' for n in range(16))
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
    return (f'.global f{i}\n.p2align 4\nf{i}:\n{body}\n'
            f'.global t{i}\nt{i}:{saves}{loads}    bl f{i}\n{stores}{rest}\n')


def c_for(runs):
    """`runs` is a list of (index, inits, windows)."""
    out = ['#define _GNU_SOURCE', '#include <stdint.h>', '#include <stdio.h>', '#include <string.h>',
           '#include <stdlib.h>', '#include <sys/mman.h>']
    for i, _, _ in runs:
        out.append(f'extern void t{i}(uint64_t*);')
    out.append(f'static uint8_t *mid = (uint8_t*){MID}UL;')
    out.append('static uint8_t mb(long off){ return (uint8_t)((((unsigned long)off) * 0x9E3779B1UL) >> 5); }')
    out.append('int main(void){')
    out.append('  long span = 80L << 20;')
    out.append('  uint8_t *m = mmap(mid - span, 2*span, PROT_READ|PROT_WRITE, '
               'MAP_PRIVATE|MAP_ANONYMOUS|MAP_NORESERVE|MAP_FIXED_NOREPLACE, -1, 0);')
    out.append('  if (m == MAP_FAILED || m != mid - span) { perror("mmap"); return 1; }')
    out.append('  for (long o = -(1L<<24)-8192; o < (1L<<24)+8192; o++) mid[o] = mb(o);')
    for i, inits, wins in runs:
        n = len(inits)
        rows = []
        for regs, xmm in inits:
            vals = list(regs)
            for v in xmm:
                vals.append(v & M64)
                vals.append(v >> 64)
            rows.append('{' + ','.join(f'{v}ULL' for v in vals) + '}')
        out.append(f'  {{ static uint64_t in{i}[][48] = {{{",".join(rows)}}};')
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


def same_reg(x, n, got):
    want = x.r[n]
    if isinstance(want, tuple):
        return True
    if (got & M64) == (want & M64):
        return True
    kind = x.rfmt.get(n)
    return kind is not None and same_float(got, want, kind)


def same_xmm(x, n, got):
    want = x.x[n]
    kind = x.fmt.get(n, 'v')
    if kind == 'v':
        return got == want
    return same_float(got, want, kind)


def run_all(cases, tag):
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
            tally.refused.setdefault(f'item {a[1]}', []).append(c.name)
            if expect_refused(c) is False:
                tally.errors.append((c.name, f'refused at item {a[1]}, and shouldn\'t'))
            continue
        if expect_refused(c) is True:
            tally.errors.append((c.name, 'accepted, and should be refused'))
            continue
        refs, written = [], set()
        usable = True
        for regs, xmm in c.inits:
            try:
                x = reference(c, regs, xmm)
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
        asm.append(asm_for(i, a[1]))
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
    seen = {}
    for l in r.stdout.strip().split('\n'):
        t = l.split()
        if t:
            seen[(int(t[0]), int(t[1]))] = t[2:]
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
                have = int(g[n], 16)
                if n != RSP and n not in c.ignore and not same_reg(x, n, have):
                    why += f' r{n}: got {have:#x} want {x.r[n]:#x};'
            for n in range(16):
                have = int(g[16 + 2 * n], 16) | (int(g[17 + 2 * n], 16) << 64)
                if not same_xmm(x, n, have):
                    why += f' xmm{n}: got {have:#x} want {x.x[n]:#x} ({x.fmt.get(n, "v")});'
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
                regs, xmm = c.inits[k]
                tally.failed.append((c.name, k, 'init ' + ' '.join(f'r{n}={v:#x}' for n, v in enumerate(regs))
                                     + ' ' + ' '.join(f'x{n}={v:#x}' for n, v in enumerate(xmm)) + ' :' + why))
        if ok_case:
            tally.ok += 1
    return tally


def report(tag, tally, cases):
    refused = sum(len(v) for v in tally.refused.values())
    print(f'{tag}: {len(cases)} cases, {tally.ok} ran clean ({tally.vectors} vectors), {refused} refused, '
          f'{len(tally.undefined)} read an undefined flag, {len(tally.failed)} vectors failed, '
          f'{len(tally.errors)} errors')
    for why, names in sorted(tally.refused.items()):
        print(f'   refused at {why}: {len(names)}   e.g. {names[0]}')
    for name, why in tally.undefined[:5]:
        print('   UNDEFINED', name, why)
    shown = 0
    for name, k, why in tally.failed:
        if shown < 8:
            print('   FAIL', name, 'vector', k, why[:600])
        shown += 1
    for name, why in tally.errors[:8]:
        print('   ERROR', name, why)
    return not tally.failed and not tally.errors and not tally.undefined
