# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""shapes.py: the litmus shapes, and the assembly and the C table that `litmus.c` runs.

    shapes.py OUTDIR

writes OUTDIR/threads.S (one function for each thread of each variant) and OUTDIR/shapes.h (the table).

A thread is a list of instructions of the emit layer (the notation of `baseline/tests/lowering/lowering_model.py`, which
is a line by line copy of `virtual/src/lower.rt`), and each is lowered by that model, so the sequences are the ones that the
baseline writes: a store of `AtomicStore` is `swpal`, a load is `ldar` with a `dmb ish` before it if it is `SeqCst`, a
`Fence` is `dmb ish`, a fetch add is `ldaddal`, a compare exchange is `casal` with its `subs`, and a `StoreRelease` (the
quick generator's) is `stlr`. The plain ones, `str` and `ldr`, are what `Store` and `Load` give.

The registers are roles. `Rdi` holds the address of `x`, `Rsi` the address of `y`, and the thread's two results are `Rcx`
and `R9`. The result pointer is `x4`, and nothing here writes it.

Each variant has a kind:

  mir      MIR's semantics (`logic/semantics/README.md`: every atomic acquires or releases, the only fence is `SeqCst`,
           `SeqCst` accesses share one global view) forbid the outcome. If it appears, the lowering is wrong.
  arm      MIR does not forbid the outcome (acquire and release alone allow it), but the architecture does: if it
           appears, the processor is weaker than the architecture.
  control  Some barrier is missing, so the architecture allows the outcome. A control that shows it proves that the
           harness can see this reordering. One that does not shows nothing about the barrier.
"""

import os
import sys

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.environ.get('LOWERING', os.path.join(here, '..', '..', '..', 'baseline', 'tests', 'lowering')))
import lowering_model as L  # noqa: E402


def lowered(seq):
    a = L.Asm()
    for ins in seq:
        L.lower(a, ins)
    return a.lines


def mov(r, n):
    return ('mov', r, ('imm', n))


# How a store of 1 to the address in register A is written.
STORES = {
    'swpal': lambda A: [mov('rax', 1), ('locked', 'swap', 3, A, 0, 'rax')],
    'ldaddal': lambda A: [mov('rax', 1), ('locked', 'add', 3, A, 0, 'rax')],
    'casal': lambda A: [mov('rax', 0), mov('rdx', 1), ('locked', 'cas', 3, A, 0, 'rdx')],
    'stlr': lambda A: [mov('rax', 1), ('storerel', 3, A, 0, 'rax')],
    'str': lambda A: [mov('rax', 1), ('store', 3, A, 0, 'rax')],
}
# How a load from the address in register A into register R is written.
LOADS = {
    'ldar': lambda R, A: [('loadacq', 3, R, A, 0)],
    'dmb+ldar': lambda R, A: [('fence',), ('loadacq', 3, R, A, 0)],
    'ldr': lambda R, A: [('load', R, 3, A, 0)],
}
FENCE = [('fence',)]


class Variant:
    def __init__(self, shape, name, kind, threads, used, forbid, text, note=''):
        self.shape, self.name, self.kind, self.threads = shape, name, kind, threads
        self.used, self.forbid, self.text, self.note = used, forbid, text, note


def store_seq(w, A):
    """The writer `w`: a name of STORES, or `str+dmb` for a plain store before a fence (the store is then the data)."""
    return STORES[w](A)


def mp(writer, reader, kind, note=''):
    """Message passing: T0 writes the data x and then the flag y, T1 reads the flag and then the data. Forbidden: the flag
    is seen and the data is not."""
    t0 = STORES['str']('rdi')
    if writer == 'str+dmb':
        t0 += FENCE + STORES['str']('rsi')
    else:
        t0 += STORES[writer]('rsi')
    if reader == 'ldr+dmb':
        t1 = LOADS['ldr']('rcx', 'rsi') + FENCE + LOADS['ldr']('r9', 'rdi')
    else:
        t1 = LOADS[reader]('rcx', 'rsi') + LOADS['ldr']('r9', 'rdi')
    return Variant('MP', 'mp.%s+%s' % (writer, reader), kind, [t0, t1], [(1, 0), (1, 1)], [(1, 0)], 'flag data', note)


def sb(store, load, kind, note=''):
    """Store buffering: each thread stores to its variable and then loads the other's. Forbidden: both read 0."""
    def thread(mine, other, R):
        if store == 'str+dmb':
            return STORES['str'](mine) + FENCE + LOADS[load](R, other)
        return STORES[store](mine) + LOADS[load](R, other)
    return Variant('SB', 'sb.%s+%s' % (store, load), kind, [thread('rdi', 'rsi', 'rcx'), thread('rsi', 'rdi', 'rcx')],
                   [(0, 0), (1, 0)], [(0, 0)], 'r0 r1', note)


def lb(load, store, kind, note=''):
    """Load buffering: each thread loads one variable and then stores the other. Forbidden: both loaded 1."""
    def thread(src, dst):
        if load == 'ldr+dmb':
            return LOADS['ldr']('rcx', src) + FENCE + STORES[store](dst)
        return LOADS[load]('rcx', src) + STORES[store](dst)
    return Variant('LB', 'lb.%s+%s' % (load, store), kind, [thread('rdi', 'rsi'), thread('rsi', 'rdi')],
                   [(0, 0), (1, 0)], [(1, 1)], 'r0 r1', note)


def iriw(store, load, kind, note=''):
    """Independent reads of independent writes: two writers, and two readers that read in opposite orders. Forbidden: the
    readers see the writes in opposite orders (T2 reads 1 then 0, T3 reads 1 then 0)."""
    w0 = STORES[store]('rdi')
    w1 = STORES[store]('rsi')
    r2 = LOADS[load]('rcx', 'rdi') + LOADS[load]('r9', 'rsi')
    r3 = LOADS[load]('rcx', 'rsi') + LOADS[load]('r9', 'rdi')
    return Variant('IRIW', 'iriw.%s+%s' % (store, load), kind, [w0, w1, r2, r3], [(2, 0), (2, 1), (3, 0), (3, 1)],
                   [(1, 0, 1, 0)], 'T2:x,y T3:y,x', note)


def variants():
    v = []
    RM = ('swpal', 'ldaddal', 'casal', 'stlr', 'str+dmb')
    # ---- MP
    for w in RM:
        v.append(mp(w, 'ldar', 'mir', 'release or fenced writer, acquire reader'))
    v.append(mp('swpal', 'dmb+ldar', 'mir', 'a SeqCst load as emitted'))
    v.append(mp('swpal', 'ldr+dmb', 'mir', 'a fence between the reads'))
    v.append(mp('str+dmb', 'ldr+dmb', 'mir', 'a fence on each side'))
    v.append(mp('str', 'ldr', 'control', 'no barrier'))
    v.append(mp('str', 'ldar', 'control', 'the writer has no barrier'))
    v.append(mp('stlr', 'ldr', 'control', 'the reader has no barrier'))
    v.append(mp('swpal', 'ldr', 'control', 'the reader has no barrier'))
    # ---- SB
    for s in ('swpal', 'ldaddal', 'casal', 'stlr'):
        v.append(sb(s, 'dmb+ldar', 'mir', 'a SeqCst load as emitted: the fence is before the acquiring load'))
    v.append(sb('str+dmb', 'ldr', 'mir', 'the Fence intrinsic between a store and a load'))
    v.append(sb('str+dmb', 'ldar', 'mir', 'the Fence intrinsic between a store and an acquiring load'))
    for s in ('swpal', 'ldaddal', 'casal', 'stlr'):
        v.append(sb(s, 'ldar', 'arm', 'acquire only: MIR allows it, since there is no SeqCst fence'))
    v.append(sb('str', 'ldr', 'control', 'no barrier'))
    v.append(sb('str', 'ldar', 'control', 'the store has no barrier'))
    v.append(sb('swpal', 'ldr', 'control', 'the load has no barrier'))
    v.append(sb('stlr', 'ldr', 'control', 'the load has no barrier'))
    # ---- LB
    for s in ('swpal', 'ldaddal', 'casal', 'stlr', 'str'):
        v.append(lb('ldar', s, 'mir', 'an acquiring load orders the store after it'))
    v.append(lb('ldr+dmb', 'str', 'mir', 'a fence between the load and the store'))
    v.append(lb('ldr', 'swpal', 'arm', 'a release store orders the load before it'))
    v.append(lb('ldr', 'stlr', 'arm', 'a release store orders the load before it'))
    v.append(lb('ldr', 'str', 'control', 'no barrier'))
    # ---- IRIW
    for s in ('swpal', 'ldaddal', 'casal'):
        v.append(iriw(s, 'dmb+ldar', 'mir', 'SeqCst loads as emitted: one global order'))
    v.append(iriw('str', 'dmb+ldar', 'mir', 'plain stores, SeqCst loads as emitted'))
    for s in ('swpal', 'ldaddal', 'casal'):
        v.append(iriw(s, 'ldar', 'arm', 'acquire loads only: MIR allows it, ARM is multi-copy atomic and forbids it'))
    v.append(iriw('str', 'ldr', 'control', 'no barrier'))
    v.append(iriw('swpal', 'ldr', 'control', 'the readers have no barrier'))
    return v


def ident(name):
    return name.replace('+', '_').replace('.', '_')


def emit(out):
    vs = variants()
    s = ['\t.text', '\t.balign 16']
    for v in vs:
        for k, seq in enumerate(v.threads):
            f = 'lt_%s_t%d' % (ident(v.name), k)
            s += ['\t.global %s' % f, '%s:' % f, '\tmov x4, x2']
            s += ['\t' + l for l in lowered(seq)]
            s += ['\tstr x3, [x4]', '\tstr x5, [x4, #8]', '\tret', '']
    # The atomic operations alone, for the tests of atomicity, as the lowering gives them (`Rax` is `x9`).
    def block(name, body):
        s.extend(['\t.global %s' % name, '%s:' % name] + ['\t' + l for l in body] + [''])
    # lt_add(ptr, n): n times `Mov Rax 1; Locked Add [Rdi] Rax`
    block('lt_add', ['mov x5, x1', '1:'] + lowered([mov('rax', 1), ('locked', 'add', 3, 'rdi', 0, 'rax')]) +
          ['subs x5, x5, #1', 'b.ne 1b', 'ret'])
    # lt_cas(ptr, n): n times a compare-exchange loop that adds 1
    block('lt_cas', ['mov x5, x1', '2:', '3:'] + lowered([('loadacq', 3, 'rax', 'rdi', 0), ('mov', 'rdx', ('reg', 'rax')),
          ('alu', 'add', 'rdx', ('imm', 1)), ('locked', 'cas', 3, 'rdi', 0, 'rdx')]) +
          ['b.ne 3b', 'subs x5, x5, #1', 'b.ne 2b', 'ret'])
    # lt_swap(ptr, v): returns the old value of a `Locked Swap [Rdi] Rax` of v
    block('lt_swap', lowered([('mov', 'rax', ('reg', 'rsi')), ('locked', 'swap', 3, 'rdi', 0, 'rax'), ('mov', 'rdi', ('reg', 'rax'))]) + ['mov x0, x9', 'ret'])
    with open(os.path.join(out, 'threads.S'), 'w') as f:
        f.write('\n'.join(s) + '\n')
    h = ['// Generated by shapes.py.', '#include <stdint.h>',
         'typedef void (*body_t)(uint64_t *x, uint64_t *y, uint64_t *out);']
    for v in vs:
        for k in range(len(v.threads)):
            h.append('void lt_%s_t%d(uint64_t *, uint64_t *, uint64_t *);' % (ident(v.name), k))
    h.append('struct variant { const char *shape, *name, *kind, *note, *text; int threads, used; int who[8], which[8]; int forbid[4][8]; int nforbid; body_t body[4]; };')
    h.append('static const struct variant variants[] = {')
    for v in vs:
        who = ', '.join(str(t) for t, _ in v.used)
        which = ', '.join(str(k) for _, k in v.used)
        forbid = ', '.join('{%s}' % ', '.join(str(x) for x in f) for f in v.forbid)
        bodies = ', '.join('lt_%s_t%d' % (ident(v.name), k) for k in range(len(v.threads)))
        h.append('  { "%s", "%s", "%s", "%s", "%s", %d, %d, {%s}, {%s}, {%s}, %d, {%s} },' % (
            v.shape, v.name, v.kind, v.note, v.text, len(v.threads), len(v.used), who, which, forbid, len(v.forbid), bodies))
    h.append('};')
    with open(os.path.join(out, 'shapes.h'), 'w') as f:
        f.write('\n'.join(h) + '\n')
    return vs


if __name__ == '__main__':
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    vs = emit(out)
    print('%d variants' % len(vs))
