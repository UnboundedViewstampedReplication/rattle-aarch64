# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""virt.py: the hardware check of the lowering.

    virt.py WORK OUT [--count N] [--seed S] [--groups move,alu,...] [--chunk N]

For each case of `forms.py` (a state of the virtual machine, and a few virtual instructions to run from it), it

  1. lowers the instructions with `lower_spec` of `aarch64/virtual/specs/Lowering.antt`, by `antt nf`;
  2. runs the lowered code on this processor, with `record` (`../vectors/record.c`), from the AArch64 state that
     has the virtual registers in the registers that `real` says;
  3. runs the same instructions on `Machine.antt` (`execute`), by `antt nf`, from the same virtual state;
  4. checks that the registers, the floats, the memory and what the flags test as are the same.

Where the instruction has a result that `Machine.antt` leaves free (`MayGive`: the count of a `Bits`, a float, the
old value of a `Locked`), the processor's answer is the result, and `antt check` proves that `MayGive` allows it.

The flags are checked through conditions. After the instruction under test, the case sets registers with
`Set c r` for some conditions c. For each, `Machine.antt` gives whether the condition `is_known` from the flags'
provenance, and what `test` says, and the processor gives what the lowered `Set` made. A condition that is known
and that the assembler allows has to agree. The others are counted apart: a condition that the assembler allows and
`Machine.antt` does not know is a gap of the spec, and one that `Machine.antt` knows and the assembler refuses is
a case that the spec is too generous about. Each is reported only if it disagrees or is not known.

OUT gets `results.tsv` (one line for each case: the verdict and what differs), `cases.tsv` (the cases, with the
virtual steps, the words and the processor's answer), `report.txt` (the counts), and the `antt` files.
"""

import argparse
import json
import os
import re
import subprocess
import sys

import forms
from forms import M64, NUMBER, REAL, REGS, WIN, WIN_LEN, ALLOWED, CONDITIONS
import classes
from classes import SLOT

HERE = os.path.dirname(os.path.abspath(__file__))
RATTLE = os.environ.get('RATTLE', os.path.normpath(os.path.join(HERE, *['..'] * 6)))
ANTT = os.environ.get('ANTT', 'antt')
RECORD = os.environ.get('RECORD', './record')

INSTRUCTION_NAMES = """Above, AboveOrEqual, Adc, Add, Address, Alu, AluOp, And, Below, BelowOrEqual, Bits, Bits16, Bits32, Bits64,
    Bits8, BitsOp, Call, CallIndirect, ClearHighHalves, Cmov, Cmp, Condition, Cqo, Div, Double, Equal, EqualWide,
    Float, FloatOp, FloatToFloat, FloatToInt, FromXmm, Greater, GreaterOrEqual, Idiv, Imm, Imul, Instruction,
    IntToFloat, Jump, JumpIf, JumpIndirect, Lea, LeaWide, Less, LessOrEqual, Load, LoadAddress, LoadWide, Locked,
    LockedOp, Lzcnt, Mem, Mov, MovAbs, Mul, MulAdd, NoParity, NotEqual, Or, Parity, Pause, Popcnt, Precision, R10,
    R11, R12, R13, R14, R15, R8, R9, Rax, Rbp, Rbx, Rcx, Rdi, Rdx, Reg, Register, Relative, RelativeOp, Ret, Rorx,
    Rounding, Rsi, Rsp, Sar, Sbb, Set, Shift, ShiftImm, ShiftOp, Shl, Shr, SignExtend, SignsWide, Single, Source,
    SpreadWide, Store, StoreWide, Sub, Syscall, TiesEven, ToXmm, TowardNegative, TowardPositive, TowardZero, Tzcnt,
    Ucomis, Ud2, Width, Xmm, Xmm0, Xmm1, Xmm2, Xmm3, Xmm4, Xmm5, Xmm6, Xmm7, Xor, ZeroExtend"""

PROJECT_JSON = """{
  "name": "a64_virtual_check",
  "mounts": {
    "Rattle.assembler": "overlay",
    "Rattle.a64_assembler": "%(R)s/build/mounts/a64_assembler",
    "Rattle.base": "%(R)s/build/mounts/base",
    "Rattle.object": "%(R)s/build/mounts/object",
    "RattleDenotation": "%(R)s/logic/semantics/denotation",
    "RattleFunction": "%(R)s/compiler/backend/aarch64/proofs/refinement/function",
    "RattleIeee": "%(R)s/logic/semantics/ieee",
    "RattleInstances": "%(R)s/compiler/backend/refinement/instances",
    "RattleIntegers": "%(R)s/logic/semantics/integers",
    "RattleLanguage": "%(R)s/logic/semantics/language",
    "RattleLemmas": "%(R)s/compiler/lemmas",
    "RattleLists": "%(R)s/compiler/base/lists",
    "RattleMachine": "%(R)s/logic/semantics/machine",
    "RattleMemory": "%(R)s/logic/semantics/memory",
    "RattleTrees": "%(R)s/logic/semantics/trees",
    "native": "%(R)s/antt/lib/native",
    "std": "%(R)s/antt/lib"
  },
  "native-extensions": ["nat", "char", "string"]
}
"""

SUPPORT = """from Prim.Native.Nat use suc, zero, ℕ, ◌*◌, ◌+◌, ◌-◌
from Rattle.assembler.specs.Machine use Core, Flags, unknown_flags, execute, is_known, test
from Rattle.assembler.specs.Encoding use number as register_number, xmm_number
from Rattle.assembler.specs.Instructions use Rax, Rcx, Rdx, Rbx, Rsp, Rbp, Rsi, Rdi, R8, R9, R10, R11, R12, R13, R14, R15, Xmm0, Xmm1, Xmm2, Xmm3, Xmm4, Xmm5, Xmm6, Xmm7, Condition
from native.Bool use leb, ltb
from native.List use get_or, length
from std.Bool use cond, ◌&&◌
from std.List use List, [], ◌++◌, ◌∷◌

abbrev pub WIN : ℕ
WIN = %(win)d

pub core_of : (regs xmms window : List ℕ) → Core
core_of regs xmms window = record {
  register = λ r. get_or regs (register_number r) 0;
  xmm = λ x. get_or xmms (xmm_number x) 0;
  wide = 0;
  flags = unknown_flags;
  link = 0;
  bytes = λ a. cond (leb WIN a && ltb a (WIN + 256)) (get_or window (a - WIN) 0) 0;
}

pub window_from : (bytes : ℕ → ℕ) → (index count : ℕ) → List ℕ
window_from bytes index zero = []
window_from bytes index (suc n) = bytes (WIN + index) ∷ window_from bytes (index + 1) n

pub summary : Core → List ℕ
summary s = [ s.register Rax, s.register Rcx, s.register Rdx, s.register Rbx, s.register Rsp, s.register Rbp, s.register Rsi, s.register Rdi, s.register R8, s.register R9, s.register R10, s.register R11, s.register R12, s.register R13, s.register R14, s.register R15, s.xmm Xmm0, s.xmm Xmm1, s.xmm Xmm2, s.xmm Xmm3, s.xmm Xmm4, s.xmm Xmm5, s.xmm Xmm6, s.xmm Xmm7 ] ++ window_from s.bytes 0 256

pub probe : Condition → Core → List ℕ
probe c s = [ cond (is_known c s.flags) 1 0, cond (test c s.flags) 1 0 ]

pub framed : List ℕ → List ℕ
framed xs = length xs ∷ xs
"""


def run(cmd, cwd=None, check=True, **kw):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, **kw)
    if check and p.returncode != 0:
        sys.stderr.write(p.stdout[-4000:] + p.stderr[-4000:])
        sys.exit('virt.py: %s failed' % cmd[0])
    return p


def build_project(work, vspecs):
    """The project that the probes are evaluated in, over the virtual crate as `virtual/check.sh` mounts it (as
    `Rattle.assembler`, with its types generated), and with the specs of `vspecs` in place of the crate's."""
    proj = os.path.join(work, 'proj')
    import shutil
    check = os.path.abspath(os.path.join(work, 'check'))
    env = dict(os.environ, AGENT='hardware-check', CHECK_DIR=check, ANTT=shutil.which(ANTT) or ANTT)
    p = run([os.path.join(RATTLE, 'compiler/backend/aarch64/virtual/check.sh'), 'prepare'], env=env, check=False)
    if p.returncode != 0:
        sys.exit('virt.py: the virtual crate could not be mounted:\n' + (p.stdout + p.stderr)[-1500:])
    specs = os.path.join(check, 'mounts/assembler/src/specs')
    for name in ('Encoding', 'Instructions', 'Loaded', 'Machine', 'Lowering'):
        dst = os.path.join(specs, name + '.antt')
        os.remove(dst)
        shutil.copyfile(os.path.join(vspecs, name + '.antt'), dst)
    shutil.rmtree(os.path.join(proj, 'src'), ignore_errors=True)
    os.makedirs(os.path.join(proj, 'src'), exist_ok=True)
    project = json.loads(PROJECT_JSON % {'R': RATTLE})
    for name, path in project['mounts'].items():
        for copy in (os.path.join(check, 'ext', name), os.path.join(check, 'mounts', os.path.basename(path))):
            if name == 'Rattle.assembler':
                copy = os.path.join(check, 'mounts/assembler')
            if os.path.isdir(copy) and (copy.startswith(os.path.join(check, 'ext')) or name.startswith('Rattle.')):
                project['mounts'][name] = copy
                break
    with open(os.path.join(proj, 'antt-project.json'), 'w') as f:
        json.dump(project, f, indent=2)
    with open(os.path.join(proj, 'src', 'Support.antt'), 'w') as f:
        f.write(SUPPORT % {'win': WIN})
    return proj


def antt_nf_files(proj, jobs, workers=4):
    """The numbers of each (file, name), in the order of the jobs."""
    from concurrent.futures import ThreadPoolExecutor

    def one(job):
        file, name = job
        p = run([ANTT, 'nf', '--whole', file, name], cwd=proj)
        text = '\n'.join(l for l in p.stdout.splitlines() if not l.startswith('src/'))
        return [int(x) for x in re.findall(r'\d+', text)]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(one, jobs))


def antt_nf(proj, jobs, workers=4):
    """`antt nf` of each (file, name): the numbers of the list that it is. Some at a time."""
    from concurrent.futures import ThreadPoolExecutor

    def one(job):
        file, name = job
        p = run([ANTT, 'nf', '--whole', file, name], cwd=proj)
        text = '\n'.join(l for l in p.stdout.splitlines() if not l.startswith('src/'))
        return [int(x) for x in re.findall(r'\d+', text)]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(one, jobs))
    return {job[1]: r for job, r in zip(jobs, results)}


def antt_check(proj, quiet=False):
    return run([ANTT, 'check', 'src'], cwd=proj, check=False)


def header(module):
    return """from Prim.Native.Nat use ℕ
from Rattle.a64_assembler.specs.Encoding use encode
from Rattle.a64_assembler.specs.Instructions use Instruction as A64
from Rattle.assembler.specs.Instructions use %s
from Rattle.assembler.specs.Lowering use lower_spec
from Rattle.assembler.specs.Machine use Core, MayGive, destination, execute, is_known, test
from RattleIntegers.Integer use negsuc, pos
from a64_virtual_check.Support use core_of, framed, probe, summary, window_from
from std.List use List, [], ◌++◌, ◌∷◌
from std.Path use ◌≡◌

all : List A64 → List ℕ
all [] = []
all (i ∷ rest) = encode i ++ all rest

""" % INSTRUCTION_NAMES


def list_text(xs):
    return '[ ' + ', '.join(str(x) for x in xs) + ' ]' if xs else '[]'


def lower_cases(proj, cases, chunk):
    """The words that each step of each case lowers to: words[id] is a list with one list for each step."""
    jobs, words, mods = [], {}, []
    for j in range(0, len(cases), chunk):
        part = cases[j:j + chunk]
        name = 'Lower%d' % (j // chunk)
        mods.append(name)
        defs = []
        with open(os.path.join(proj, 'src', name + '.antt'), 'w') as f:
            f.write(header(name))
            for c in part:
                cid = c.id.replace('-', '_')
                for k, s in enumerate(c.steps):
                    f.write('l_%s_%d : List ℕ\nl_%s_%d = framed (all (lower_spec (%s)))\n\n' % (cid, k, cid, k, s.text))
                    defs.append('l_%s_%d' % (cid, k))
            f.write('chunk : List ℕ\nchunk = %s\n\n' % ' ++ '.join(defs))
        jobs.append(('src/%s.antt' % name, 'chunk'))
    with open(os.path.join(proj, 'src', 'Lib.antt'), 'w') as f:
        f.write('pub mod Support\n' + ''.join('pub mod %s\n' % m for m in mods))
    p = antt_check(proj)
    if re.search(r'[1-9]\d* rejected', p.stdout):
        sys.stderr.write('\n'.join(l for l in p.stdout.splitlines() if 'Lower' in l and 'rejected' in l)[:3000])
    # one name for each job: `antt_nf` keys by the name, so give the jobs distinct ones
    res = antt_nf_files(proj, jobs)
    for j, flat in enumerate(res):
        i = 0
        for c in cases[j * chunk:(j + 1) * chunk]:
            steps = []
            for _ in c.steps:
                n = flat[i]
                data = flat[i + 1:i + 1 + n]
                i += 1 + n
                steps.append([data[k] | data[k + 1] << 8 | data[k + 2] << 16 | data[k + 3] << 24 for k in range(0, n, 4)])
            words[c.id] = steps
    return words


# ---- the processor

GARBAGE_X = [8, 10, 11, 12, 13, 14, 15, 18, 22, 23, 24, 25, 26, 30]


def hw_state(case, r):
    """The `in` of a case for `record`: the virtual registers where `real` puts them."""
    x = {}
    parts = []
    for name in REGS:
        v = case.regs[name] & M64
        if name == 'Rsp':
            parts.append('sp=%016x' % v)
        else:
            parts.append('%s=%016x' % (REAL[name], v))
    for n in [16, 17] + GARBAGE_X:
        parts.append('x%d=%016x' % (n, r.next()))
    for i in range(8):
        parts.append('v%d=%032x' % (i, (r.next() << 64) | (case.xmm[i] & M64)))
    for i in list(range(8, 32)):
        parts.append('v%d=%032x' % (i, r.bits128()))
    parts.append('nzcv=%x' % r.below(16))
    parts.append('pc=%016x' % SLOT)
    text = ' '.join(sorted(parts, key=state_key))
    case.hw_in = parse_state(text)
    return text


def state_key(tok):
    name = tok.split('=')[0]
    if name[0] == 'x':
        return (0, int(name[1:]))
    if name == 'sp':
        return (1, 0)
    if name[0] == 'v':
        return (2, int(name[1:]))
    return (3, 0)


def parse_state(text):
    d = {}
    for tok in text.split():
        k, v = tok.split('=')
        d[k] = int(v, 16)
    return d


def record(work, cases, words, seed):
    path = os.path.join(work, 'hw.cases')
    r = classes.Rng(seed ^ 0xB5)
    with open(path, 'w') as f:
        for c in cases:
            f.write('\t'.join([c.id, 'virtual', c.form, ' ; '.join(s.text for s in c.steps),
                               ','.join('%08x' % w for step in words[c.id] for w in step), hw_state(c, r), '%x:%s' % (WIN, c.mem.hex())]) + '\n')
    out = run([RECORD, path], cwd=work).stdout.splitlines()
    result = {}
    for line in out:
        f = line.split('\t')
        result[f[0]] = {'out': parse_state(f[7]), 'mem': bytes.fromhex(f[8].split()[0]), 'end': f[9], 'stray': f[8].endswith('stray')}
    return result


# ---- the reference

def hw_register(hw, name):
    return hw['out']['sp' if name == 'Rsp' else REAL[name]]


def witness(step, hw):
    kind, which = step.free
    if kind == 'reg':
        return hw_register(hw, which)
    return hw['out']['v%d' % which] & M64


def core_text(case):
    regs = [case.regs[n] & M64 for n in REGS]
    xmms = [case.xmm[i] & M64 for i in range(8)]
    return '(core_of %s %s %s)' % (list_text(regs), list_text(xmms), list_text(list(case.mem)))


def next_addresses(case, steps):
    """The address after each step, as the processor has them: the code is where `record` puts it."""
    out, at = [], SLOT
    for w in steps:
        at += 4 * len(w)
        out.append(at)
    return out


def reference_cases(proj, cases, hws, words, chunk):
    """What `Machine.antt` says about each case, by `antt nf`: the summary, and for each probe, whether it is known and
    what it tests as. Also the `MayGive` lemmas, as files for `antt check`."""
    jobs, lemmas, mods, lemma_mods = [], [], [], []
    for j in range(0, len(cases), chunk):
        part = cases[j:j + chunk]
        name = 'Ref%d' % (j // chunk)
        mods.append(name)
        mine = []
        with open(os.path.join(proj, 'src', name + '.antt'), 'w') as f:
            f.write(header(name))
            for c in part:
                hw = hws[c.id]
                cid = c.id.replace('-', '_')
                f.write('s_%s_0 : Core\ns_%s_0 = %s\n\n' % (cid, cid, core_text(c)))
                k = 0
                tail = []
                nexts = next_addresses(c, words[c.id])
                for n, s in enumerate(c.steps):
                    if s.cond is not None:
                        continue
                    before = 's_%s_%d' % (cid, k)
                    if s.guard:
                        tail.append('probe %s %s' % (s.guard, before))
                    if s.jump:
                        tail.append('( destination (%s) %d %s ∷ [] )' % (s.text, nexts[n], before))
                    result = witness(s, hw) if s.free else 0
                    if s.free:
                        mine.append((c.id, k, s.text, before, result, nexts[n]))
                    k += 1
                    f.write('s_%s_%d : Core\ns_%s_%d = execute (%s) %d %d %s\n\n' % (cid, k, cid, k, s.text, nexts[n], result, before))
                tested = 's_%s_%d' % (cid, k)
                final = tested
                m = 0
                for s in c.steps:
                    if s.cond is not None:
                        m += 1
                        f.write('p_%s_%d : Core\np_%s_%d = execute (%s) %d 0 %s\n\n' % (cid, m, cid, m, s.text, nexts[c.steps.index(s)], final))
                        final = 'p_%s_%d' % (cid, m)
                tail += ['probe %s %s' % (s.cond, tested) for s in c.steps if s.cond is not None]
                f.write('r_%s : List ℕ\nr_%s = framed (summary %s%s)\n\n' % (cid, cid, final, ' ++ ' + ' ++ '.join(tail) if tail else ''))
            f.write('chunk : List ℕ\nchunk = %s\n\n' % ' ++ '.join('r_%s' % c.id.replace('-', '_') for c in part))
        jobs.append(('src/%s.antt' % name, 'chunk'))
        if mine:
            lname = 'Lemmas%d' % (j // chunk)
            lemma_mods.append(lname)
            with open(os.path.join(proj, 'src', lname + '.antt'), 'w') as f:
                f.write(header(lname))
                f.write('use a64_virtual_check.%s as R\n\n' % name)
                for cid, k, text, before, result, next_ in mine:
                    c = cid.replace('-', '_')
                    f.write('mg_%s_%d : MayGive (%s) R.%s %d\nmg_%s_%d = refl\n\n' % (c, k, text, before, result, c, k))
            lemmas += mine
    with open(os.path.join(proj, 'src', 'Lib.antt'), 'w') as f:
        f.write('pub mod Support\n' + ''.join('pub mod %s\n' % m for m in mods + lemma_mods))
    res = antt_nf_files(proj, jobs)
    refs = {}
    for j, flat in enumerate(res):
        i = 0
        for c in cases[j * chunk:(j + 1) * chunk]:
            n = flat[i]
            refs[c.id] = flat[i + 1:i + 1 + n]
            i += 1 + n
    return refs, lemmas


def failing_lemmas(proj):
    p = antt_check(proj)
    text = p.stdout + p.stderr
    bad = set(re.findall(r'Lemmas\d*\.antt:\d+:\d+: \w+: in `(mg_[A-Za-z0-9_]+)`', text))
    return bad, text


# ---- the comparison

def compare(case, hw, ref):
    """What differs between the processor and `Machine.antt`: a list of messages, the probe results, and the guards
    that `Machine.antt` does not know (a gap of the spec)."""
    diffs = []
    probes = []
    if hw['end'] != 'ok':
        if case.expect in ('trap', 'SIGTRAP', 'SIGILL') and hw['end'].startswith('SIGILL' if case.expect == 'SIGILL' else 'SIGTRAP'):
            return [], [], []
        if case.expect == 'SVC' and hw['end'] == 'SVC':
            return [], [], []
        return ['the processor stopped: %s' % hw['end']], [], []
    if case.expect in ('trap', 'SIGTRAP', 'SIGILL'):
        return ['was to trap, and ran'], [], []
    rest = 24 + WIN_LEN
    skip, gaps = set(), []
    destination = None
    for s in case.steps:
        if s.cond is None and s.guard:
            known = ref[rest]
            rest += 2
            if not known:
                skip |= s.writes
                gaps.append('%s of %s is not known from the flags' % (s.guard, s.text))
                guard_failed = True
        if s.cond is None and s.jump:
            destination = ref[rest]
            rest += 1
    if destination is not None and not gaps and hw['out']['pc'] != destination:
        diffs.append('the next pc: Machine %x, processor %x' % (destination, hw['out']['pc']))
    probe_regs = {s.reg for s in case.steps if s.cond is not None}
    for i, name in enumerate(REGS):
        if name in skip:
            continue
        want, got = ref[i], hw_register(hw, name)
        if name in probe_regs:
            # `Set` changes the low byte, which the probes check, and keeps the rest
            want, got = want >> 8, got >> 8
        if want != got:
            diffs.append('%s: Machine %x, processor %x' % (name, ref[i], hw_register(hw, name)))
    for i in range(8):
        want, got = ref[16 + i], hw['out']['v%d' % i] & M64
        if want != got:
            diffs.append('Xmm%d: Machine %x, processor %x' % (i, want, got))
    window = bytes(ref[24:24 + WIN_LEN])
    if window != hw['mem']:
        at = [k for k in range(WIN_LEN) if window[k] != hw['mem'][k]]
        diffs.append('memory: %d bytes differ, the first at +%d (Machine %02x, processor %02x)' % (len(at), at[0], window[at[0]], hw['mem'][at[0]]))
    if hw['stray']:
        diffs.append('the lowered code wrote outside the window')
    # Nothing but what the instructions name, `x16`, `x17` and `v16` to `v19` may change.
    untouched = ['x%d' % n for n in GARBAGE_X] + ['v%d' % n for n in list(range(8, 16)) + list(range(20, 32))]
    for k in untouched:
        if hw['out'][k] != case.hw_in[k]:
            diffs.append('%s changed: %x to %x' % (k, case.hw_in[k], hw['out'][k]))
    for s in case.steps:
        if s.cond is None:
            continue
        known, tested = ref[rest], ref[rest + 1]
        rest += 2
        probes.append((s.cond, known, tested, hw_register(hw, s.reg) & 0xFF))
    return diffs, probes, gaps


def classify(case, probes):
    """For each probe: (condition, verdict). The verdicts: agree, BUG (known and allowed, and different), gap (allowed, not
    known), generous-differs (known, not allowed, and different), generous-agrees, ignored."""
    setters = [s for s in case.steps if s.cond is None and s.flags]
    kind = setters[-1].flags if setters else 'open'
    case.setter = ' '.join(setters[-1].text.split()[:2]).replace('LockedOp.', '') if setters else 'none'
    out = []
    for cond, known, tested, got in probes:
        allowed = cond in ALLOWED.get(kind, [])
        if known and allowed:
            out.append((cond, 'agree' if tested == got else 'BUG'))
        elif allowed:
            out.append((cond, 'gap'))
        elif known:
            out.append((cond, 'generous-agrees' if tested == got else 'generous-differs'))
        else:
            out.append((cond, 'ignored'))
    return kind, out


def disassemble(work, words):
    path = os.path.join(work, 'show.bin')
    with open(path, 'wb') as f:
        for w in words:
            f.write(w.to_bytes(4, 'little'))
    p = run(['objdump', '-D', '-b', 'binary', '-m', 'aarch64', path], check=False)
    return [l.split('\t', 2)[-1] for l in p.stdout.splitlines() if re.match(r'\s+[0-9a-f]+:\t', l)]


def show(a, cases, words, hws, refs):
    for c in cases:
        if c.id not in a.show.split(','):
            continue
        hw, ref = hws[c.id], refs[c.id]
        print('==', c.id, c.form)
        for s in c.steps:
            print('   ', s.text)
        print('  regs', {k: '%x' % v for k, v in c.regs.items()})
        print('  lowered:')
        for l in disassemble(a.work, [w for step in words[c.id] for w in step]):
            print('     ', l)
        print('  end', hw['end'])
        print('  processor', {n: '%x' % hw_register(hw, n) for n in REGS})
        print('  Machine  ', {n: '%x' % ref[i] for i, n in enumerate(REGS)})
        print('  probes', [(s.cond, s.reg) for s in c.steps if s.cond])


class Tee:
    def __init__(self, *files):
        self.files = files

    def write(self, text):
        for f in self.files:
            f.write(text)

    def flush(self):
        for f in self.files:
            f.flush()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('work')
    ap.add_argument('out')
    ap.add_argument('--count', type=int, default=300)
    ap.add_argument('--seed', type=int, default=20261221)
    ap.add_argument('--groups', default=','.join(forms.groups().keys()))
    ap.add_argument('--chunk', type=int, default=40)
    ap.add_argument('--show', default='', help='ids of cases to print in full')
    ap.add_argument('--resume', action='store_true', help='report again from what the last run in WORK kept')
    ap.add_argument('--forms', default='', help='a regular expression: only the forms whose names match')
    ap.add_argument('--per-form', type=int, default=0, help='cases for each unit of weight of a form, instead of --count for a group')
    ap.add_argument('--vspecs', default=os.environ.get('VSPECS', os.path.join(HERE, '..', '..', '..', 'virtual', 'specs')))
    a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True)
    os.makedirs(a.out, exist_ok=True)
    sys.stdout = Tee(sys.stdout, open(os.path.join(a.out, 'report.txt'), 'w'))
    proj = None
    if not a.resume:
        proj = build_project(a.work, a.vspecs)
        with open(os.path.join(proj, 'src', 'Lib.antt'), 'w') as f:
            f.write('pub mod Support\n')
        p = run([ANTT, 'check', 'src'], cwd=proj, check=False)
        if p.returncode != 0 or 'not admitted in full' in p.stdout + p.stderr:
            sys.exit('virt.py: the specs of the virtual crate do not check:\n' + (p.stdout + p.stderr)[-1500:])
    state_path = os.path.join(a.work, 'state.pkl')
    import pickle
    import time
    t0 = time.time()
    if a.resume:
        with open(state_path, 'rb') as f:
            cases, words, hws, refs, lemmas, lemma_failures = pickle.load(f)
        print('%d cases, from %s' % (len(cases), state_path))
    else:
        allforms = forms.groups()
        cases = []
        for g in a.groups.split(','):
            chosen = [f for f in allforms[g] if re.search(a.forms, f[0])] if a.forms else allforms[g]
            if not chosen:
                continue
            count = a.per_form * sum(w for _, _, w in chosen) if a.per_form else a.count
            cases += forms.generate(g, chosen, count, a.seed)
        print('%d cases' % len(cases))
        words = lower_cases(proj, cases, a.chunk)
        print('lowered', int(time.time() - t0), 's')
        hws = record(a.work, cases, words, a.seed)
        print('recorded', int(time.time() - t0), 's')
        refs, lemmas = reference_cases(proj, cases, hws, words, a.chunk)
        print('referenced', int(time.time() - t0), 's')
        bad, text = failing_lemmas(proj)
        lemma_failures = {}
        for name in bad:
            m = re.match(r'mg_(.*)_(\d+)$', name)
            lemma_failures.setdefault(m.group(1).replace('_', '-'), []).append(m.group(2))
        with open(state_path, 'wb') as f:
            pickle.dump((cases, words, hws, refs, lemmas, lemma_failures), f)
    print('%d MayGive lemmas, %d not proved' % (len(lemmas), sum(len(x) for x in lemma_failures.values())))
    sys.stdout.flush()
    if a.show:
        show(a, cases, words, hws, refs)
    counts, lines = {}, []
    gaps, generous = {}, {}
    matrix, by_setter = {}, {}
    for c in cases:
        diffs, probes, guards = compare(c, hws[c.id], refs[c.id])
        kind, probe_kinds = classify(c, probes)
        for k in lemma_failures.get(c.id, []):
            diffs.append('step %s: the processor gave a result that MayGive does not allow' % k)
        for g in guards:
            counts['gap'] = counts.get('gap', 0) + 1
            gaps.setdefault((c.form, 'guard'), []).append(c.id)
        for cond, verdict in probe_kinds:
            counts[verdict] = counts.get(verdict, 0) + 1
            cell = matrix.setdefault((kind, cond), {})
            cell[verdict] = cell.get(verdict, 0) + 1
            cell = by_setter.setdefault((c.setter, cond), {})
            cell[verdict] = cell.get(verdict, 0) + 1
            if verdict == 'BUG':
                diffs.append('%s after %s: the flags test differently' % (cond, kind))
            elif verdict == 'gap':
                gaps.setdefault((kind, cond), []).append(c.id)
            elif verdict == 'generous-differs':
                generous.setdefault((kind, cond), []).append(c.id)
        lines.append((c, diffs))
    with open(os.path.join(a.out, 'cases.tsv'), 'w') as f:
        for c, diffs in lines:
            f.write('\t'.join([c.id, c.form, ' ; '.join(s.text for s in c.steps),
                               ','.join('%08x' % w for step in words[c.id] for w in step), hws[c.id]['end']]) + '\n')
    with open(os.path.join(a.out, 'results.tsv'), 'w') as f:
        for c, diffs in lines:
            f.write('\t'.join([c.id, c.form, ' ; '.join(s.text for s in c.steps), 'ok' if not diffs else 'DIFF', ' | '.join(diffs)]) + '\n')
    print('cases, by group and form:')
    groups_seen = {}
    for c in cases:
        groups_seen.setdefault(c.id.split('-')[0], {}).setdefault(c.form, 0)
        groups_seen[c.id.split('-')[0]][c.form] += 1
    for g, fs in groups_seen.items():
        print('  %-7s %5d cases, %3d forms' % (g, sum(fs.values()), len(fs)))
    print('  total   %5d cases, %3d forms' % (len(cases), sum(len(fs) for fs in groups_seen.values())))
    print('probes:', counts)
    wrong = [(c, d) for c, d in lines if d]
    print('%d of %d cases differ' % (len(wrong), len(cases)))
    byform = {}
    for c, d in wrong:
        byform.setdefault(c.form, []).append((c, d))
    for form, items in sorted(byform.items()):
        print('  %-28s %3d  e.g. %s: %s' % (form, len(items), items[0][0].id, items[0][1][0]))
    print('every probe, by the kind of flag setter before it and the condition tested:')
    print('  %-8s %-15s %7s %5s %5s %9s %11s %9s' % ('setter', 'condition', 'agree', 'BUG', 'gap', 'generous=', 'generous!=', 'ignored'))
    for (kind, cond), cell in sorted(matrix.items()):
        print('  %-8s %-15s %7d %5d %5d %9d %11d %9d' % (kind, cond, cell.get('agree', 0), cell.get('BUG', 0), cell.get('gap', 0),
              cell.get('generous-agrees', 0), cell.get('generous-differs', 0), cell.get('ignored', 0)))
    print('the same, by the instruction that set the flags (only the conditions that are known or allowed):')
    print('  %-22s %-15s %7s %5s %5s %9s %11s' % ('setter', 'condition', 'agree', 'BUG', 'gap', 'generous=', 'generous!='))
    for (setter, cond), cell in sorted(by_setter.items()):
        if any(cell.get(k, 0) for k in ('agree', 'BUG', 'gap', 'generous-agrees', 'generous-differs')):
            print('  %-22s %-15s %7d %5d %5d %9d %11d' % (setter, cond, cell.get('agree', 0), cell.get('BUG', 0), cell.get('gap', 0),
                  cell.get('generous-agrees', 0), cell.get('generous-differs', 0)))
    print('gaps (allowed by the assembler, not known to Machine.antt), by flag setter and condition:')
    for (kind, cond), ids in sorted(gaps.items()):
        print('  %-8s %-16s %4d  e.g. %s' % (kind, cond, len(ids), ids[0]))
    print('known to Machine.antt, refused by the assembler, and different on the processor:')
    for (kind, cond), ids in sorted(generous.items()):
        print('  %-8s %-16s %4d  e.g. %s' % (kind, cond, len(ids), ids[0]))
    sys.stdout.flush()
    if wrong:
        sys.exit(1)


if __name__ == '__main__':
    main()
