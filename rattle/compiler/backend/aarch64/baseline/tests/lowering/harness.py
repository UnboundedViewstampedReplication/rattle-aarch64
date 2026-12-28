# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""The x86-64 reference, and what runs a case: it writes the model's code for each case, builds it
with a C program that gives it registers and memory, runs that on AArch64, and compares with the
reference. The work goes in $WORK, by default a new directory."""
import os
import random
import subprocess
import tempfile
from lowering_model import *

ROLES = ['rax', 'rcx', 'rdx', 'rbx', 'rsp', 'rbp', 'rsi', 'rdi', 'r8', 'r9', 'r10', 'r11', 'r12', 'r13', 'r14', 'r15']
random.seed(int(os.environ.get('SEED', '7')))
M32 = (1 << 32) - 1

EDGE = [0, 1, 2, 3, 0xFF, 0x100, 0x7FFF, 0x8000, 0xFFFF, 0x10000, 0x7FFFFFFF, 0x80000000, 0xFFFFFFFF,
        0x100000000, M, M - 1, 1 << 63, (1 << 63) - 1, (1 << 63) + 1, 0xFFFFFFFF80000000,
        0x00FF00FF00FF00FF, 0x8000000000000001, 0x123456789ABCDEF0]


def vals(n):
    out = list(EDGE)
    for _ in range(n):
        out.append(random.getrandbits(64))
    return out


def signed(x):
    return x - (1 << 64) if x >> 63 else x


def sext32(n):
    n &= 0xFFFFFFFF
    return n - (1 << 32) if n >> 31 else n


# ---- x86-64 reference

def mem_byte(off):
    return ((off * 0x9E3779B1) >> 5) & 0xFF


class X86:
    def __init__(self, regs, mid):
        self.r = dict(regs)
        self.mid = mid  # the address that offset 0 of the memory function stands for
        self.cf = self.zf = self.sf = self.of = 0
        self.over = {}

    def rd(self, off, width):  # width in bytes
        v = 0
        for i in range(width):
            v |= self.over.get(off + i, mem_byte(off + i)) << (8 * i)
        return v

    def wr(self, off, width, v):
        for i in range(width):
            self.over[off + i] = (v >> (8 * i)) & 0xFF

    def off_of(self, base, offset):
        # `base` holds `mid + something`: the something is stored in the register as a relative address
        return signed((self.r[base] - self.mid) & M) + offset

    def ea(self, ix):
        """The address, relative to the memory's middle, of base + (index << scale) + offset."""
        base, index, scale, offset = ix
        return signed((self.r[base] - self.mid + (self.r[index] << scale) + offset) & M)

    def src(self, s):
        if s[0] == 'reg':
            return self.r[s[1]]
        if s[0] == 'mem':
            return self.rd(self.off_of(s[1], s[2]), 8)
        if s[0] == 'ix':
            return self.rd(self.ea(s[1:]), 8)
        return s[1] & M

    def src32(self, s):
        if s[0] == 'reg':
            return self.r[s[1]] & M32
        if s[0] == 'mem':
            return self.rd(self.off_of(s[1], s[2]), 4)
        if s[0] == 'ix':
            return self.rd(self.ea(s[1:]), 4)
        return s[1] & M32

    def setf32(self, res, cf, of):
        self.zf = int(res == 0)
        self.sf = res >> 31
        self.cf = cf
        self.of = of

    def setf(self, res, cf, of):
        self.zf = int(res == 0)
        self.sf = res >> 63
        self.cf = cf
        self.of = of

    def cond(self, c):
        if c in ('floatless', 'floatlessorequal', 'floatgreater', 'floatgreaterorequal', 'parity', 'feq', 'fne', 'lt_nan', 'le_nan'):
            a, b = self.fa, self.fb
            nan = a != a or b != b
            return int({'floatless': a < b, 'floatlessorequal': a <= b, 'floatgreater': a > b,
                        'floatgreaterorequal': a >= b, 'parity': nan, 'feq': a == b and not nan,
                        'fne': a != b or nan, 'lt_nan': nan or a < b, 'le_nan': nan or a <= b}[c])
        return {
            'carry': self.cf, 'below': self.cf, 'aboveorequal': 1 - self.cf, 'equal': self.zf, 'notequal': 1 - self.zf,
            'beloworequal': self.cf | self.zf, 'above': (1 - self.cf) & (1 - self.zf),
            'less': int(self.sf != self.of), 'greaterorequal': int(self.sf == self.of),
            'lessorequal': self.zf | int(self.sf != self.of),
            'greater': (1 - self.zf) & int(self.sf == self.of),
        }[c]

    def floats(self, ins):
        import struct
        self.x = getattr(self, 'x', {})
        x = self.x
        k = ins[0]
        if k == 'loadfloat':
            x[ins[2]] = self.rd(self.off_of(ins[3], ins[4]), 8 if ins[1] == 'double' else 4)
        elif k == 'loadfloatix':
            x[ins[2]] = self.rd(self.ea(ins[3:]), 8 if ins[1] == 'double' else 4)
        elif k == 'storefloat':
            self.wr(self.off_of(ins[2], ins[3]), 8 if ins[1] == 'double' else 4, x.get(ins[4], 0))
        elif k == 'storefloatix':
            self.wr(self.ea(ins[2:6]), 8 if ins[1] == 'double' else 4, x.get(ins[6], 0))
        elif k == 'movefloat':
            x[ins[1]] = x.get(ins[2], 0)
        elif k == 'clearfloat':
            x[ins[1]] = 0
        elif k == 'fromxmm':
            v = x.get(ins[3], 0)
            self.r[ins[2]] = v & M32 if ins[1] == 'single' else v & M
        elif k == 'i2f32':
            v = self.r[ins[3]] & M32
            sv = v - (1 << 32) if v >> 31 else v
            if ins[1] == 'single':
                x[ins[2]] = struct.unpack('<I', struct.pack('<f', float(sv)))[0]
            else:
                x[ins[2]] = struct.unpack('<Q', struct.pack('<d', float(sv)))[0]
        elif k == 'f2i32':
            bits = x.get(ins[3], 0)
            if ins[1] == 'single':
                f = struct.unpack('<f', struct.pack('<I', bits & M32))[0]
            else:
                f = struct.unpack('<d', struct.pack('<Q', bits))[0]
            if f != f or f >= 2.0 ** 31 or f < -(2.0 ** 31):
                self.r[ins[2]] = 0x80000000
            else:
                self.r[ins[2]] = int(f) & M32

    def run(self, ins):
        k = ins[0]
        r = self.r
        if k == 'mov':
            r[ins[1]] = self.src(ins[2])
        elif k == 'movabs':
            r[ins[1]] = ins[2] & M
        elif k == 'lea':
            r[ins[1]] = (r[ins[2]] + ins[3]) & M
        elif k == 'leawide':
            n = ins[2]
            if n >= 1 << 31:
                n -= 1 << 32
            r[ins[1]] = (r[ins[1]] + n) & M
        elif k == 'load':
            _, to, width, base, offset = ins
            r[to] = self.rd(self.off_of(base, offset), 1 << width)
        elif k == 'loadacq':
            _, width, to, base, offset = ins
            r[to] = self.rd(self.off_of(base, offset), 1 << width)
        elif k == 'fence':
            pass
        elif k == 'store':
            _, width, base, offset, frm = ins
            self.wr(self.off_of(base, offset), 1 << width, r[frm])
        elif k == 'zext':
            r[ins[1]] &= (1 << (8 << ins[2])) - 1
        elif k == 'sext':
            bits = 8 << ins[2]
            v = r[ins[1]] & ((1 << bits) - 1)
            if v >> (bits - 1):
                v -= 1 << bits
            r[ins[1]] = v & M
        elif k == 'alu':
            op, left, s = ins[1], ins[2], ins[3]
            a, b = r[left], self.src(s)
            cin = self.cf
            if op in ('add', 'adc'):
                c = cin if op == 'adc' else 0
                t = a + b + c
                res = t & M
                self.setf(res, int(t > M), ((a ^ res) & (b ^ res)) >> 63 & 1)
            elif op in ('sub', 'sbb', 'cmp'):
                c = cin if op == 'sbb' else 0
                res = (a - b - c) & M
                self.setf(res, int(a < b + c), ((a ^ b) & (a ^ res)) >> 63 & 1)
            else:
                res = {'and': a & b, 'or': a | b, 'xor': a ^ b}[op]
                self.setf(res, 0, 0)
            if op != 'cmp':
                r[left] = res
        elif k == 'toxmm':
            self.x = getattr(self, 'x', {})
            self.x[ins[1]] = r[ins[2]]
        elif k == 'ucomis':
            import struct
            def val(bits):
                if ins[1] == 'single':
                    return struct.unpack('<f', struct.pack('<I', bits & 0xFFFFFFFF))[0]
                return struct.unpack('<d', struct.pack('<Q', bits))[0]
            self.fa, self.fb = val(self.x[ins[2]]), val(self.x[ins[3]])
        elif k == 'f2i':
            import struct, math
            bits = self.x[ins[3]]
            if ins[1] == 'single':
                f = struct.unpack('<f', struct.pack('<I', bits & 0xFFFFFFFF))[0]
            else:
                f = struct.unpack('<d', struct.pack('<Q', bits))[0]
            if f != f or f >= 2.0**63 or f < -2.0**63:
                r[ins[2]] = 1 << 63
            else:
                r[ins[2]] = int(f) & M
        elif k == 'mov32':
            r[ins[1]] = self.src32(ins[2])
        elif k == 'alu32':
            op, left, s = ins[1], ins[2], ins[3]
            a, b = r[left] & M32, self.src32(s)
            cin = self.cf
            if op in ('add', 'adc'):
                c = cin if op == 'adc' else 0
                t = a + b + c
                res = t & M32
                self.setf32(res, int(t > M32), ((a ^ res) & (b ^ res)) >> 31 & 1)
            elif op in ('sub', 'sbb', 'cmp'):
                c = cin if op == 'sbb' else 0
                res = (a - b - c) & M32
                self.setf32(res, int(a < b + c), ((a ^ b) & (a ^ res)) >> 31 & 1)
            else:
                res = {'and': a & b, 'or': a | b, 'xor': a ^ b}[op]
                self.setf32(res, 0, 0)
            if op != 'cmp':
                r[left] = res
        elif k == 'imul32':
            r[ins[1]] = ((r[ins[1]] & M32) * self.src32(ins[2])) & M32
        elif k in ('shift32', 'shiftimm32'):
            if k == 'shift32':
                c, reg = r['rcx'] & 31, ins[2]
            else:
                c, reg = ins[3], ins[2]
            v = r[reg] & M32
            sv = v - (1 << 32) if v >> 31 else v
            r[reg] = {'shl': (v << c) & M32, 'shr': v >> c, 'sar': (sv >> c) & M32}[ins[1]]
        elif k == 'rorx32':
            c, v = ins[2], r[ins[1]] & M32
            r[ins[1]] = ((v >> c) | (v << (32 - c))) & M32 if c else v
        elif k == 'bits32':
            v = r[ins[3]] & M32
            if ins[1] == 'popcnt':
                r[ins[2]] = bin(v).count('1')
            elif ins[1] == 'lzcnt':
                r[ins[2]] = 32 - v.bit_length()
            else:
                r[ins[2]] = 32 if v == 0 else (v & -v).bit_length() - 1
        elif k == 'extend':
            _, to, width, s, is_signed = ins
            n = 1 << width
            if s[0] == 'reg':
                v = r[s[1]] & ((1 << (8 * n)) - 1)
            elif s[0] == 'mem':
                v = self.rd(self.off_of(s[1], s[2]), n)
            else:
                v = self.rd(self.ea(s[1:]), n)
            if is_signed and v >> (8 * n - 1):
                v -= 1 << (8 * n)
            r[to] = v & M
        elif k == 'loadix':
            r[ins[1]] = self.rd(self.ea(ins[3:]), 1 << ins[2])
        elif k == 'storeix':
            self.wr(self.ea(ins[2:6]), 1 << ins[1], r[ins[6]])
        elif k == 'leaix':
            base, index, scale, offset = ins[2:6]
            r[ins[1]] = (r[base] + (r[index] << scale) + offset) & M
        elif k == 'insertbits':
            _, d, n, lsb, width = ins
            mask = ((1 << width) - 1) << lsb
            r[d] = (r[d] & ~mask & M) | ((r[n] << lsb) & mask)
        elif k == 'extractbits':
            _, d, n, lsb, width, is_signed = ins
            v = (r[n] >> lsb) & ((1 << width) - 1)
            if is_signed and v >> (width - 1):
                v -= 1 << width
            r[d] = v & M
        elif k == 'storerel':
            _, width, base, offset, frm = ins
            self.wr(self.off_of(base, offset), 1 << width, r[frm])
        elif k == 'loadvector':
            self.v = getattr(self, 'v', {})
            off = self.off_of(ins[2], ins[3])
            self.v[ins[1]] = [self.rd(off + i, 1) for i in range(16)]
        elif k == 'storevector':
            off = self.off_of(ins[1], ins[2])
            for i, b in enumerate(self.v.get(ins[3], [0] * 16)):
                self.wr(off + i, 1, b)
        elif k == 'movevector':
            self.v = getattr(self, 'v', {})
            self.v[ins[1]] = list(self.v.get(ins[2], [0] * 16))
        elif k in ('loadfloat', 'loadfloatix', 'storefloat', 'storefloatix', 'movefloat', 'clearfloat',
                   'i2f32', 'f2i32', 'fromxmm'):
            self.floats(ins)
        elif k == 'imul':
            r[ins[1]] = (r[ins[1]] * self.src(ins[2])) & M
        elif k == 'cqo':
            r['rdx'] = M if r['rax'] >> 63 else 0
        elif k == 'mul':
            t = r['rax'] * r[ins[1]]
            r['rdx'], r['rax'] = t >> 64, t & M
        elif k == 'div':
            d = r[ins[1]]
            n = (r['rdx'] << 64) | r['rax']
            q = n // d if d else 0
            r['rax'], r['rdx'] = q & M, (n - q * d) & M if d else r['rax']
        elif k == 'idiv':
            d = signed(r[ins[1]])
            n = signed(r['rax'])
            if d == 0:
                q, rem = 0, n
            else:
                q = abs(n) // abs(d)
                if (n < 0) != (d < 0):
                    q = -q
                rem = n - q * d
            r['rax'], r['rdx'] = q & M, rem & M
        elif k == 'shift':
            c = r['rcx'] & 63
            v = r[ins[2]]
            r[ins[2]] = {'shl': (v << c) & M, 'shr': v >> c, 'sar': (signed(v) >> c) & M}[ins[1]]
        elif k == 'shiftimm':
            c = ins[3]
            v = r[ins[2]]
            r[ins[2]] = {'shl': (v << c) & M, 'shr': v >> c, 'sar': (signed(v) >> c) & M}[ins[1]]
        elif k == 'rorx':
            c = ins[2]
            v = r[ins[1]]
            r[ins[1]] = ((v >> c) | (v << (64 - c))) & M if c else v
        elif k == 'set':
            r[ins[2]] = (r[ins[2]] & ~0xFF & M) | self.cond(ins[1])
        elif k == 'cmov':
            if self.cond(ins[1]):
                r[ins[2]] = r[ins[3]]
        elif k == 'bits':
            v = r[ins[3]]
            if ins[1] == 'popcnt':
                r[ins[2]] = bin(v).count('1')
            elif ins[1] == 'lzcnt':
                r[ins[2]] = 64 - v.bit_length()
            else:
                r[ins[2]] = 64 if v == 0 else (v & -v).bit_length() - 1
        elif k == 'locked':
            _, op, width, base, offset, reg = ins
            n = 1 << width
            off = self.off_of(base, offset)
            old = self.rd(off, n)
            mask = (1 << (8 * n)) - 1
            v = r[reg] & mask
            if op == 'swap':
                self.wr(off, n, v)
                r[reg] = old
            elif op == 'add':
                self.wr(off, n, (old + v) & mask)
                r[reg] = old
            else:
                expected = r['rax'] & mask
                if old == expected:
                    self.wr(off, n, v)
                    self.zf = 1
                else:
                    self.zf = 0
                r['rax'] = old
                self.cf = 0  # undefined here
                self.sf = self.of = 0
        else:
            raise ValueError(k)


# ---- the harness

class Case:
    def __init__(self, name, seq, inits, watch=(), check_sp=False, regs_ignored=(), mem=False):
        self.name, self.seq, self.inits, self.watch = name, seq, inits, watch
        self.mem = mem
        self.check_sp = check_sp
        self.ignored = set(regs_ignored)


def asm_for(i, case):
    a = Asm()
    for ins in case.seq:
        lower(a, ins)
    body = '\n    '.join(a.lines)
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
    loads = ''.join(f'    ldr {REAL[r]}, [x11, #{8 * n}]\n' for n, r in enumerate(ROLES) if r != 'rsp')
    stores = ''.join(f'    str {REAL[r]}, [x11, #{8 * n}]\n' for n, r in enumerate(ROLES) if r != 'rsp')
    stores += f'    mov x12, sp\n    sub x12, x12, x10\n    str x12, [x11, #{8 * ROLES.index("rsp")}]\n    mov sp, x10\n'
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
    return f'.global t{i}\nt{i}:{saves}{loads}    {body}\n{stores}{rest}\n'


def c_for(cases, MIDV):
    out = ['#include <stdint.h>', '#include <stdio.h>', '#include <string.h>', '#include <stdlib.h>',
           '#include <sys/mman.h>']
    for i, _ in enumerate(cases):
        out.append(f'extern void t{i}(uint64_t*) __asm__("t{i}");')
    out.append('static uint8_t *mid; static uint8_t saved[1024];')
    out.append('static uint8_t mb(long off){ return (uint8_t)((((unsigned long)off) * 0x9E3779B1UL) >> 5); }')
    out.append('int main(void){')
    out.append('  long span = 80L << 20;')
    out.append('  uint8_t *m = mmap(0, 2*span, PROT_READ|PROT_WRITE, MAP_PRIVATE|MAP_ANONYMOUS|MAP_NORESERVE, -1, 0);')
    out.append('  if (m == MAP_FAILED) { perror("mmap"); return 1; }')
    out.append('  mid = m + span;')
    out.append('  for (long o = -(1L<<24)-8192; o < (1L<<24)+8192; o++) mid[o] = mb(o);')
    for i, c in enumerate(cases):
        n = len(c.inits)
        rows = ','.join('{' + ','.join(f'{v[r] if r in v else 0}ULL' for r in ROLES) + '}' for v in c.inits)
        out.append(f'  {{ static uint64_t in{i}[][16] = {{{rows}}};')
        out.append(f'    for (int k = 0; k < {n}; k++) {{')
        out.append('      uint64_t regs[16];')
        out.append(f'      memcpy(regs, in{i}[k], sizeof regs);')
        if c.mem:
            for ri, r in enumerate(ROLES):
                if r in ('rsi', 'rdi', 'rbp'):
                    out.append(f'      regs[{ri}] += (uint64_t)mid;')
            for w in c.watch:
                out.append(f'      for (int b = 0; b < 32; b++) mid[{w} - 8 + b] = mb({w} - 8 + b);')
        out.append(f'      t{i}(regs);')
        for w in c.watch:
            if c.mem:
                out.append(f'      for (int b = 0; b < 32; b++) saved[b + 32 * {c.watch.index(w)}] = mid[{w} - 8 + b];')
        out.append(f'      printf("{i} %d", k);')
        for ri, r in enumerate(ROLES):
            if c.mem and r in ('rsi', 'rdi', 'rbp'):
                out.append(f'      regs[{ri}] -= (uint64_t)mid;')
            out.append(f'      printf(" %llx", (unsigned long long)regs[{ri}]);')
        for w in c.watch:
            out.append(f'      for (int b = 0; b < 32; b++) printf(" %02x", mid[{w} - 8 + b]);')
        for w in c.watch:
            if c.mem:
                out.append(f'      for (int b = 0; b < 32; b++) mid[{w} - 8 + b] = mb({w} - 8 + b);')
        out.append('      printf("\\n");')
        out.append('    }')
        out.append('  }')
    out.append('  return 0; }')
    return '\n'.join(out)


WORK = os.environ.get('WORK') or tempfile.mkdtemp()
FAILED = []  # (section, case, vector) of each result that differs


def on_machine(tag):
    """Builds and runs one program of WORK."""
    build = f'{os.environ.get("CC", "cc")} -O1 -march=armv8.1-a -o {tag} {tag}.c {tag}.S && ./{tag}'
    return subprocess.run(['sh', '-c', build], cwd=WORK, capture_output=True, text=True)


def run_all(cases, tag):
    os.makedirs(WORK, exist_ok=True)
    s = '.text\n.align 4\n' + ''.join(asm_for(i, c) for i, c in enumerate(cases))
    with open(f'{WORK}/{tag}.S', 'w') as f:
        f.write(s)
    with open(f'{WORK}/{tag}.c', 'w') as f:
        f.write(c_for(cases, 0))
    r = on_machine(tag)
    if r.returncode != 0:
        print('BUILD/RUN FAILED', tag, r.stderr[:2000], r.stdout[-500:])
        return False
    lines = [l.split() for l in r.stdout.strip().split('\n') if l]
    got = {}
    for l in lines:
        got[(int(l[0]), int(l[1]))] = l[2:]
    bad = 0
    for i, c in enumerate(cases):
        for k, init in enumerate(c.inits):
            regs = {r: 0 for r in ROLES}
            regs.update(init)
            ref = X86(regs, 0)
            ref.r['rsp'] = 0
            for ins in c.seq:
                ref.run(ins)
            g = got[(i, k)]
            vals_ = [int(x, 16) for x in g[:16]]
            ok = True
            why = ''
            for ri, r in enumerate(ROLES):
                if r == 'rsp' and not c.check_sp:
                    continue
                if r in c.ignored:
                    continue
                exp = ref.r[r] & M
                if vals_[ri] != exp:
                    ok = False
                    why += f' {r}: got {vals_[ri]:#x} want {exp:#x};'
            for wi, w in enumerate(c.watch):
                mem = [int(x, 16) for x in g[16 + 32 * wi:16 + 32 * (wi + 1)]]
                exp = [ref.over.get(w - 8 + b, mem_byte(w - 8 + b)) for b in range(32)]
                if mem != exp:
                    ok = False
                    why += f' mem@{w}: got {mem[:20]} want {exp[:20]};'
            if not ok:
                bad += 1
                FAILED.append((tag, c.name, k))
                if bad <= 6:
                    print('FAIL', tag, c.name, 'init', {r: hex(v) for r, v in init.items()}, why)
    print(f'{tag}: {sum(len(c.inits) for c in cases)} vectors, {bad} failed')
    return bad == 0
