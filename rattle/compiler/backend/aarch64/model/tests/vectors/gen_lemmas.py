# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""gen_lemmas.py: turns the vectors that `record` wrote into AnTT, for `b2.py`.

    gen_lemmas.py VECTORS_DIR OUTDIR [--classes integer,memory,...] [--chunk N] [--mode lemmas|values]
                  [--limit N] [--only ID,...]

VECTORS_DIR has one `CLASS.tsv` for each class, and perhaps a `CLASS-faults.tsv` beside it: the ten fields
`id class inst asm word in memin out memout end` (the layout of `record.c`; a later `note` field is not read). OUTDIR gets an AnTT project of the model's tests:

    antt-project.json  mounts the model `A64` and what it needs
    src/Lib.antt       the modules below
    src/Common.antt    `run` and `window`
    src/CLASS_NN.antt  one module for each chunk of N vectors of a class
    manifest.tsv       id, class, form, module, name, verdict, reason: what became of each vector

In `lemmas` mode a vector is a lemma, proved by `refl`:

    summary window (run_word WORD (state_of ...)) ≡ [ the recording, in the layout of PLAN Appendix A ]

In `values` mode it is a definition of the model's answer, for `antt nf`, and `check.sh` compares it
with the recording in `expect.tsv`. The second is faster and shows the numbers that differ. A vector
that has a lemma is also an `expect.tsv` line, so that the two modes check the same thing.

What a recording means for the model (PROOF-PLAN Appendix C), and what becomes of the vector:

  end `ok`               `stepped`, every number as recorded.                        lemma
  end `SVC`              `trapped syscall`, or `trapped (named n)` for `SyscallNamed n`, at
                         pc + 4; `out` is the input with pc + 4.                     lemma
  SIGTRAP, SIGILL        at `pc = SLOT`: `trapped breakpoint`, `trapped undefined`.   lemma
  SIGSEGV, SIGBUS        at a fetch (`pc` is not SLOT and is `si_addr`): the branch ran, `stepped` with the
                         bad target as pc. The fault is the next fetch's.             lemma
  SIGBUS at data         `faulted misaligned_stack` or `misaligned_access`: either.   either (`antt nf`)
  SIGSEGV at data        no outcome to compare: `access_of` has to name an access that covers `si_addr`
                         (the layer above refuses it for lack of rights).             access (`antt nf`)
  note `misaligned-ok`   the CPU ran an unaligned atomic, `ldar` or `stlr`; the model may fault
                         `misaligned_access` instead, and either counts.              maybe (`antt nf`)
  memory changed        `access_of` names a write or update that covers each changed byte.    writes (`antt nf`)
  note `tagged`          the top byte of a branch target or address is not 0, which the CPU ignores and
                         the model does not. Counted, not compared.                   skipped
  TIMEOUT                skipped.

Memory: when `memin` is not `-`, the 256 bytes of the window are compared, and `memout` says what they
became. A `stray` mark (some byte outside the window changed) is counted, and not compared.
"""

import argparse
import copy
import json
import os
import shutil
import sys

CODE_BASE = 0x200000000000
SLOT = CODE_BASE + 0x800
ARENA = 0x300000000000
WIN = ARENA + 0x1000
WIN_LEN = 256
DEFAULT_SP = ARENA + 0x1080
M64 = (1 << 64) - 1

CLASSES = ['integer', 'memory', 'atomic', 'control', 'float', 'vector']


def read_rows(path):
    rows = []
    with open(path) as f:
        for line in f:
            line = line.rstrip('\n')
            if line and not line.startswith('#'):
                rows.append(line.split('\t'))
    return rows


class Machine:
    """What the harness shows of a thread: the numbers of `Harness.numbers`."""

    def __init__(self):
        self.x = [0] * 31
        self.sp = DEFAULT_SP
        self.pc = SLOT
        self.nzcv = 0
        self.v = [0] * 32
        self.tpidr = 0
        self.fpcr = 0
        self.fpsr = 0

    def named(self, text):
        for tok in text.split():
            k, v = tok.split('=')
            n = int(v, 16)
            if k == 'sp':
                self.sp = n
            elif k == 'pc':
                self.pc = n
            elif k == 'nzcv':
                self.nzcv = n
            elif k == 'fpsr':
                self.fpsr = n
            elif k == 'fpcr':
                self.fpcr = n
            elif k == 'tpidr':
                self.tpidr = n
            elif k[0] == 'x':
                self.x[int(k[1:])] = n
            elif k[0] == 'v':
                self.v[int(k[1:])] = n
            else:
                raise ValueError('state word ' + tok)
        return self

    def copy(self):
        m = Machine()
        m.x, m.v = list(self.x), list(self.v)
        m.sp, m.pc, m.nzcv, m.tpidr, m.fpcr, m.fpsr = self.sp, self.pc, self.nzcv, self.tpidr, self.fpcr, self.fpsr
        return m

    def numbers(self, memory):
        return [self.pc] + self.x + [self.sp, self.nzcv] + self.v + [self.tpidr, self.fpcr, self.fpsr] + memory


def hexnum(n):
    return '0x%x' % n


def trimmed(values):
    """The list without its trailing zeros: `state_of` makes the rest zero."""
    values = list(values)
    while values and values[-1] == 0:
        values.pop()
    return values


def lst(values):
    if not values:
        return '[]'
    return '[ ' + ', '.join(hexnum(v) if v > 9 else str(v) for v in values) + ' ]'


def lst_wrapped(values, indent, width=100):
    """A list on several lines: the first starts after the bracket, the rest are indented."""
    if not values:
        return '[]'
    items = [(hexnum(v) if v > 9 else str(v)) for v in values]
    lines, line = [], '[ '
    for i, item in enumerate(items):
        piece = item + (', ' if i + 1 < len(items) else ' ]')
        if len(line) + len(piece) > width and line.strip() not in ('[', ''):
            lines.append(line.rstrip())
            line = ''
        line += piece
    lines.append(line.rstrip())
    pad = ' ' * (indent + 2)
    return lines[0] + ''.join('\n' + pad + l for l in lines[1:])


def form_of(inst):
    words = inst.replace('(', '').replace(')', '').split()
    head = words[0]
    if len(words) > 1 and head in ('Alu', 'Alu32', 'AluImm', 'AluImm32', 'AluShifted', 'Shift', 'Shift32', 'ShiftImm', 'ShiftImm32',
                                   'Mul', 'Mul32', 'Bits', 'BitsOn32', 'Float', 'Atomic', 'Set', 'Select', 'StorePair',
                                   'LoadPair', 'Relative', 'Load', 'Store', 'LoadSigned', 'LoadIndexed', 'StoreIndexed',
                                   'LoadAcquire', 'StoreRelease', 'IntToFloat', 'FloatToInt', 'FloatToFloat', 'FloatMove',
                                   'FloatMulAdd', 'FloatCompare', 'ToFp', 'FromFp', 'LoadFp', 'StoreFp'):
        if head == 'Float' and words[1] == 'FRound' and len(words) > 3:
            return 'Float FRound ' + words[2] + ' ' + words[3]
        return head + ' ' + words[1] if head not in ('Float',) else 'Float ' + words[1] + ' ' + words[2]
    return head


class Vector:
    pass


def classify(row):
    """Reads one vector. Returns a Vector. `verdict` is `lemma` (the model has to give exactly the recording),
    `either`, `maybe` or `access` (checked with `antt nf`, see the top of this file), or `skipped`."""
    vid, cls, inst, asm, word, inn, memin, out, memout, end = row[:10]
    notes = row[10].split(',') if len(row) > 10 else []
    v = Vector()
    v.id, v.cls, v.inst, v.asm = vid, cls, inst, asm
    v.form = form_of(inst)
    v.word = int(word, 16)
    v.verdict, v.reason, v.notes, v.code, v.expect, v.si_addr = 'lemma', '', notes, 0, [], 0
    mi = Machine().named(inn)
    mo = Machine().named(out)
    v.input = mi
    # memory
    v.window = memin != '-'
    if v.window:
        addr, hexbytes = memin.split(':')
        if int(addr, 16) != WIN or len(hexbytes) != 2 * WIN_LEN:
            raise ValueError('%s: the window is not the harness one: %s' % (vid, memin[:30]))
        v.mem_in = [int(hexbytes[2 * i:2 * i + 2], 16) for i in range(WIN_LEN)]
        mem_text = memout.split(' ')[0]
        v.stray = memout.endswith(' stray')
        v.mem_out = [int(mem_text[2 * i:2 * i + 2], 16) for i in range(WIN_LEN)]
    else:
        v.mem_in, v.mem_out, v.stray = [], [], memout.endswith('stray')
    v.changed = [WIN + i for i in range(len(v.mem_in)) if v.mem_in[i] != v.mem_out[i]]
    signal = end.split(':')
    sig = signal[0]
    addr = int(signal[2], 16) if len(signal) > 2 else None
    v.signal = end
    mem = v.mem_out
    if 'tagged' in notes:
        v.verdict, v.reason = 'skipped', 'tagged'
    elif sig == 'SVC':
        v.code, v.expect = 1, mo.numbers(mem)
    elif sig == 'ok':
        v.code, v.expect = 0, mo.numbers(mem)
        if 'misaligned-ok' in notes:
            v.verdict = 'maybe'
    elif sig == 'TIMEOUT':
        v.verdict, v.reason = 'skipped', 'timeout'
    elif sig in ('SIGTRAP', 'SIGILL') and mo.pc == SLOT:
        v.code = 2 if sig == 'SIGTRAP' else 3
        v.expect = mo.numbers(mem)
    elif sig in ('SIGSEGV', 'SIGBUS') and mo.pc != SLOT and addr == mo.pc:
        v.code, v.expect = 0, mo.numbers(mem)
    elif sig == 'SIGBUS' and mo.pc == SLOT:
        v.verdict = 'either'
    elif sig == 'SIGSEGV' and mo.pc == SLOT:
        v.verdict, v.si_addr = 'access', addr
    else:
        v.verdict, v.reason = 'skipped', 'unclassified ' + end
    return v


COMMON = '''-- Copyright 2026 Anthropic PBC
-- SPDX-License-Identifier: Apache-2.0

-- Generated by `gen_lemmas.py`. What each vector runs on, and the numbers it is compared with.

from A64.Harness use state_of, summary, tabulate
from A64.State use Access, fence, reads, updates, writes
from A64.Step use access_of, decode, run_word
from Prim.Native.Nat use ℕ, ◌+◌
from std.List use List, [], ◌∷◌
from std.Option use none, some

-- The 256 bytes of the window that the memory vectors keep their accesses in.
abbrev pub window : List ℕ
window = tabulate (λ i. %s + i) %d

-- The numbers of what the word does to a state. The state has `pc` at the harness's slot, `fpcr` 0.
abbrev pub run : (addresses : List ℕ) (word : ℕ) (xs : List ℕ) (sp nzcv : ℕ) (vs : List ℕ) (tpidr fpsr : ℕ)
    (memory : List ℕ) → List ℕ
run addresses word xs sp nzcv vs tpidr fpsr memory =
    summary addresses (run_word word (state_of xs sp %s nzcv vs tpidr 0 fpsr memory))

-- An access as numbers: 1 reads, 2 writes, 3 updates, each with its address and size, and 4 for a fence.
abbrev pub access_numbers : Access → List ℕ
access_numbers (reads _ address size) = [ 1, address, size ]
access_numbers (writes _ address size) = [ 2, address, size ]
access_numbers (updates _ address size) = [ 3, address, size ]
access_numbers fence = [ 4 ]

-- What the word does to memory in this state, as `access_numbers`, and [] for no access.
abbrev pub access : (word : ℕ) (xs : List ℕ) (sp nzcv : ℕ) (vs : List ℕ) (tpidr fpsr : ℕ) (memory : List ℕ)
    → List ℕ
access word xs sp nzcv vs tpidr fpsr memory =
    elim (decode word) [
      | some i ↦ elim (access_of i (state_of xs sp %s nzcv vs tpidr 0 fpsr memory)) [
        | some a ↦ access_numbers a
        | none ↦ []
      ]
      | none ↦ []
    ]
''' % (hexnum(WIN), WIN_LEN, hexnum(SLOT), hexnum(SLOT))


def name_of(vid):
    return 'v_' + vid.replace('-', '_')


def input_args(v):
    m = v.input
    xs = lst(trimmed(m.x))
    vs = lst_wrapped(trimmed(m.v), 8, 90) if any(m.v) else '[]'
    pairs = []
    if v.window:
        for i, b in enumerate(v.mem_in):
            if b:
                pairs += [WIN + i, b]
    mem = lst_wrapped(pairs, 8, 90) if pairs else '[]'
    addresses = 'window' if v.window else '[]'
    return addresses, xs, hexnum(m.sp), hexnum(m.nzcv), vs, hexnum(m.tpidr), hexnum(m.fpsr), mem


def lemma_text(v):
    addresses, xs, sp, nzcv, vs, tpidr, fpsr, mem = input_args(v)
    call = 'run %s %s %s %s %s %s %s %s %s' % (addresses, hexnum(v.word), xs, sp, nzcv, vs, tpidr, fpsr, mem)
    want = lst_wrapped([v.code] + v.expect, 4, 96)
    n = name_of(v.id)
    unfolds = sorted(set(UNFOLD.get('*', [])) | set(UNFOLD.get(n, [])))
    line = 'unfolding %s\n' % ' '.join(unfolds) if unfolds else ''
    return '-- %s: %s\npub %s :\n    %s\n    ≡ %s\n%s%s = refl\n' % (v.id, v.asm, n, call, want, line, n)


def value_text(v):
    addresses, xs, sp, nzcv, vs, tpidr, fpsr, mem = input_args(v)
    if v.verdict in ('access', 'writes'):
        call = 'access %s %s %s %s %s %s %s' % (hexnum(v.word), xs, sp, nzcv, vs, tpidr, fpsr) + ' ' + mem
    else:
        call = 'run %s %s %s %s %s %s %s %s %s' % (addresses, hexnum(v.word), xs, sp, nzcv, vs, tpidr, fpsr, mem)
    n = name_of(v.id)
    return '-- %s: %s\npub %s : List ℕ\n%s =\n    %s\n' % (v.id, v.asm, n, n, call)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('vectors')
    ap.add_argument('out')
    ap.add_argument('--classes', default=','.join(CLASSES))
    ap.add_argument('--chunk', type=int, default=200)
    ap.add_argument('--mode', choices=['lemmas', 'values'], default='lemmas')
    ap.add_argument('--limit', type=int, default=0, help='the first N vectors of each class')
    ap.add_argument('--only', default='', help='comma separated ids')
    ap.add_argument('--forms', default='', help='comma separated: only vectors whose form starts with one of these')
    ap.add_argument('--unfold', default='', help='a JSON file: lemma name to the definitions that its `unfolding` line names')
    ap.add_argument('--model', default=os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../a64')))
    args = ap.parse_args()

    only = set(filter(None, (open(args.only[1:]).read().split() if args.only.startswith('@') else args.only.split(','))))
    filtering = bool(args.only)
    if args.unfold and os.path.exists(args.unfold):
        with open(args.unfold) as f:
            UNFOLD.update(json.load(f))
    forms = [f for f in args.forms.split(',') if f]
    os.makedirs(os.path.join(args.out, 'src'), exist_ok=True)
    for old_file in os.listdir(os.path.join(args.out, 'src')):
        if old_file.endswith('.antt'):
            os.remove(os.path.join(args.out, 'src', old_file))
    manifest, expect, modules = [], [], []
    for cls in args.classes.split(','):
        path = os.path.join(args.vectors, cls + '.tsv')
        if not os.path.exists(path):
            continue
        rows = read_rows(path)
        faults = os.path.join(args.vectors, cls + '-faults.tsv')
        if os.path.exists(faults):
            rows += read_rows(faults)
        if args.limit:
            rows = rows[:args.limit]
        vectors, every = [], []
        for row in rows:
            if forms and not any(classify_form(row).startswith(f) for f in forms):
                continue
            v = classify(row)
            every.append(v)
            # `--only` picks vectors that have lemmas: the others are always checked, by `antt nf`
            if filtering and (args.mode == 'lemmas' or v.verdict == 'lemma') and row[0] not in only:
                continue
            vectors.append(v)
        if args.mode == 'lemmas':
            live = [v for v in vectors if v.verdict == 'lemma']
        else:
            live = [v for v in vectors if v.verdict in ('lemma', 'either', 'maybe', 'access')]
            # Every vector that wrote memory also asks `access_of` to cover the bytes that changed.
            for v in every:
                if v.verdict in ('lemma', 'maybe') and v.changed:
                    w = copy.copy(v)
                    w.id, w.verdict = v.id + '-w', 'writes'
                    live.append(w)
        for start in range(0, len(live), args.chunk):
            part = live[start:start + args.chunk]
            module = '%s_%02d' % (cls.capitalize(), start // args.chunk)
            modules.append(module)
            body = ['-- Copyright 2026 Anthropic PBC\n-- SPDX-License-Identifier: Apache-2.0\n\n'
                    '-- Generated by `gen_lemmas.py` from the recordings of `%s`.\n\n' % cls,
                    'from %s.Common use %s\n' % (PROJECT, ', '.join(
                        (['access'] if any(v.verdict in ('access', 'writes') for v in part) else [])
                        + (['run'] if any(v.verdict not in ('access', 'writes') for v in part) else [])
                        + (['window'] if any(v.window and v.verdict not in ('access', 'writes') for v in part) else [])))]
            body.append('from std.List use [], ◌∷◌\n')
            if args.mode == 'lemmas':
                body.append('from std.Path use refl, ◌≡◌\n')
            else:
                body.append('from Prim.Native.Nat use ℕ\nfrom std.List use List, ◌++◌\n')
            body.append('\n')
            for v in part:
                body.append((lemma_text(v) if args.mode == 'lemmas' else value_text(v)) + '\n')
            if args.mode == 'values':
                body.append('-- Every answer of this module, one after another, each followed by %s.\n' % SEPARATOR_TEXT)
                body.append('pub all : List ℕ\nall =\n    ' + '\n    ++ '.join(
                    '%s ++ [ %s ]' % (name_of(v.id), SEPARATOR_TEXT) for v in part) + '\n')
            with open(os.path.join(args.out, 'src', module + '.antt'), 'w') as f:
                f.write(''.join(body))
            for v in part:
                kind = {'lemma': 'exact', 'either': 'fault', 'maybe': 'maybe', 'access': 'access', 'writes': 'writes'}[v.verdict]
                numbers = {'access': [v.si_addr], 'writes': v.changed, 'either': []}.get(v.verdict, [v.code] + v.expect)
                expect.append((name_of(v.id), kind, numbers))
                manifest_row(manifest, v, module)
        listed = {v.id for v in live}
        for v in vectors:
            if v.id not in listed:
                manifest_row(manifest, v, '')
    with open(os.path.join(args.out, 'src', 'Common.antt'), 'w') as f:
        f.write(COMMON)
    with open(os.path.join(args.out, 'src', 'Lib.antt'), 'w') as f:
        f.write('-- Generated by `gen_lemmas.py`.\n\npub mod Common\n' + ''.join('pub mod %s\n' % m for m in modules))
    # A copy of the model (so a run checks one version of it), with a project file of this folder, so that what its groups need (the float group
    # wants RattleIeee) is mounted here even before the model's own project file says so.
    mounts = model_mounts(args.model)
    wrapper = os.path.join(os.path.abspath(args.out), 'a64')
    os.makedirs(wrapper, exist_ok=True)
    model_copy = os.path.join(wrapper, 'src')
    if os.path.exists(model_copy):
        shutil.rmtree(model_copy)
    shutil.copytree(os.path.join(args.model, 'src'), model_copy)
    with open(os.path.join(wrapper, 'antt-project.json'), 'w') as f:
        json.dump({'name': 'A64', 'mounts': mounts, 'native-extensions': ['nat', 'char', 'string']}, f, indent=2)
        f.write('\n')
    mounts = {'A64': wrapper, **mounts}
    with open(os.path.join(args.out, 'antt-project.json'), 'w') as f:
        json.dump({'name': PROJECT, 'mounts': mounts, 'native-extensions': ['nat', 'char', 'string']}, f, indent=2)
        f.write('\n')
    with open(os.path.join(args.out, 'manifest.tsv'), 'w') as f:
        for row in manifest:
            f.write('\t'.join(row) + '\n')
    with open(os.path.join(args.out, 'expect.tsv'), 'w') as f:
        for name, kind, numbers in expect:
            f.write('%s\t%s\t%s\n' % (name, kind, ' '.join(map(str, numbers))))
    kinds = {}
    for r in manifest:
        kinds[r[5]] = kinds.get(r[5], 0) + 1
    print('%d vectors: %s, in %d modules' % (len(manifest), ', '.join('%d %s' % (n, k) for k, n in sorted(kinds.items())), len(modules)))


def model_mounts(model):
    """The mounts that the model's own project file asks for, as absolute paths, and RattleIeee if it has not
    got it yet (the float group needs it)."""
    with open(os.path.join(model, 'antt-project.json')) as f:
        project = json.load(f)
    out = {name: os.path.normpath(os.path.join(model, path)) for name, path in project['mounts'].items()}
    out.setdefault('RattleIeee', os.path.normpath(os.path.join(model, '../../../../../logic/semantics/ieee')))
    return out


def manifest_row(manifest, v, module):
    extra = [n for n in v.notes if n not in ('-', '')]
    if getattr(v, 'stray', False):
        extra.append('stray')
    manifest.append([v.id, v.cls, v.form, module, name_of(v.id), v.verdict, ' '.join(filter(None, [v.reason] + extra))])


def classify_form(row):
    return form_of(row[2])


PROJECT = 'B2Vectors'
UNFOLD = {}
SEPARATOR = 1 << 200
SEPARATOR_TEXT = hexnum(SEPARATOR)

if __name__ == '__main__':
    main()
