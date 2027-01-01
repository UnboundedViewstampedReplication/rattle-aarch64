# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""b2.py: checks the A64 model against the hardware vectors. `check.sh` runs it.

    b2.py --vectors DIR [--work DIR] [--classes integer,...] [--forms Alu,...] [--limit N] [--chunk N]
          [--model DIR] [--antt PATH] [--no-diagnose]

What it does:

 1. `gen_lemmas.py` writes one lemma for each vector, `run ... ≡ [the recording]`, proved by `refl`.
 2. `antt check` runs on them. A lemma that fails only because the model's definition is `unfoldable`, and
    not `abbrev`, gets the `unfolding` line that antt asks for, and the check runs again, until none asks.
 3. The vectors that still fail are run again in `values` mode: `antt nf` gives the model's numbers, and
    the difference from the recording is written position by position (the layout of `Harness.summary`).
 4. The report: for each class and group, how many vectors passed, failed, were skipped and why, and the
    first failures of each form with what differed. The group is that of the form.

Files in WORK (default a new directory): `vectors/` (the snapshot), `lemmas/` (the project),
`unfold.json`, `check.N.log`, `failures.tsv`, `report.txt`, `diag/`.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SEPARATOR = 1 << 200

# The group of each constructor
OWNERS = {
    'proof-int': ['MovZero', 'MovKeep', 'MovNot', 'Mov', 'Alu', 'AluImm', 'Alu32', 'AluImm32', 'AluShifted', 'Shift',
                  'ShiftImm', 'Shift32', 'ShiftImm32', 'Mul', 'MulAdd', 'MulSub', 'Mul32', 'MulAdd32', 'MulSub32',
                  'Bits', 'BitsOn32', 'ZeroExtend', 'SignExtend', 'Set', 'Select', 'BitfieldInsert',
                  'BitfieldExtract'],
    'proof-mem': ['Load', 'LoadSigned', 'LoadIndexed', 'Store', 'StoreIndexed', 'StoreRelease', 'LoadAcquire',
                  'LoadPair', 'StorePair', 'LoadFp', 'StoreFp', 'LoadFpIndexed', 'StoreFpIndexed', 'LoadVector', 'StoreVector'],
    'proof-atomic': ['Atomic', 'Barrier', 'CountBytes', 'AddBytes', 'MoveVector', 'VectorBits'],
    'proof-branch': ['Relative', 'CallIndirect', 'JumpIndirect', 'Ret', 'Syscall', 'SyscallNamed', 'Undefined', 'Breakpoint', 'Pause',
                     'Nop', 'ReadThreadPointer', 'WriteThreadPointer'],
    'proof-float': ['ToFp', 'FromFp', 'Float', 'FloatMulAdd', 'FloatCompare', 'IntToFloat', 'FloatToInt',
                    'FloatToFloat', 'FloatMove', 'IntToFloat32', 'FloatToInt32'],
}
OWNER = {c: o for o, cs in OWNERS.items() for c in cs}


def owner_of(form):
    return OWNER.get(form.split()[0], '?')


def position_name(i):
    if i == 0:
        return 'outcome'
    if i == 1:
        return 'pc'
    if i <= 32:
        return 'x%d' % (i - 2)
    if i == 33:
        return 'sp'
    if i == 34:
        return 'nzcv'
    if i <= 66:
        return 'v%d' % (i - 35)
    if i == 67:
        return 'tpidr'
    if i == 68:
        return 'fpcr'
    if i == 69:
        return 'fpsr'
    return 'mem+%d' % (i - 70)


def outcome_name(n):
    return {0: 'ran', 1: 'syscall', 2: 'breakpoint', 3: 'undefined', 4: 'misaligned stack', 5: 'misaligned access',
            6: 'unmodelled'}.get(n, str(n))


def read_tsv(path):
    rows = []
    with open(path) as f:
        for line in f:
            line = line.rstrip('\n')
            if line:
                rows.append(line.split('\t'))
    return rows


def run(cmd, cwd, env=None, log=None):
    e = dict(os.environ)
    e.update(env or {})
    p = subprocess.run(cmd, cwd=cwd, env=e, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if log:
        with open(log, 'w') as f:
            f.write(p.stdout)
    return p.returncode, p.stdout


def generate(args, out, mode, extra=()):
    cmd = [sys.executable, os.path.join(HERE, 'gen_lemmas.py'), os.path.join(args.work, 'vectors'), out,
           '--classes', args.classes, '--chunk', str(args.chunk if mode == 'lemmas' else 100), '--mode', mode,
           '--model', args.model] + list(extra)
    if args.limit:
        cmd += ['--limit', str(args.limit)]
    if args.forms:
        cmd += ['--forms', args.forms]
    code, text = run(cmd, HERE)
    if code != 0:
        print(text)
        sys.exit('gen_lemmas.py failed')
    return text.strip()


HINT = re.compile(r"^(src/\S+?\.antt):(\d+):(\d+): (\w+): in `(\w+)`: write the line `unfolding ([^`]+)` under the signature")
ERROR = re.compile(r"^(src/\S+?\.antt):(\d+):(\d+): (\w+): in `(v_\w+)`: (.*)")
MODULE_ERROR = re.compile(r"^(src/\S+?\.antt):(\d+):(\d+): (Scope|Parse|Elab\w*|\w+): (?!in `v_)(.*)")


def check_once(args, project, number):
    antt_env = {'ANTT_CACHE_DIR': os.path.join(args.work, 'cache')}
    os.makedirs(antt_env['ANTT_CACHE_DIR'], exist_ok=True)
    code, text = run([args.antt, 'check', 'src'], project, antt_env, os.path.join(args.work, 'check.%d.log' % number))
    hints, errors, other = {}, {}, []
    for line in text.split('\n'):
        m = HINT.match(line)
        if m:
            hints.setdefault(m.group(5), []).append(m.group(6))
            continue
        m = ERROR.match(line)
        if m:
            errors.setdefault(m.group(5), m.group(6)[:300])
            continue
        m = MODULE_ERROR.match(line)
        if m and 'warning' not in line:
            other.append(line[:400])
    if code != 0 and not errors and not hints:
        # antt refused something that is no lemma, the project or the model: nothing was checked.
        print('\n'.join(text.strip().split('\n')[:6]))
        print('The check did not run.')
        sys.exit(2)
    return text, hints, errors, other


def unfoldable_names(model):
    """What the model marks `unfoldable`: every lemma may say `unfolding` for these, and most need some."""
    names = []
    src = os.path.join(model, 'src')
    for root, _, files in os.walk(src):
        for f in sorted(files):
            if not f.endswith('.antt') or root.endswith('Tests'):
                continue
            path = os.path.join(root, f)
            module = 'A64.' + os.path.relpath(path, src)[:-5].replace(os.sep, '.')
            for line in open(path):
                m = re.match(r'^unfoldable pub (\S+) :', line)
                if m:
                    names.append(module + '.' + m.group(1))
    return sorted(names)


def parse_nf(text):
    body = '\n'.join(l for l in text.split('\n') if not re.match(r'^src/\S+\.antt: note:', l))
    numbers = [int(n) for n in re.findall(r'\d+', body)]
    answers, current = [], []
    for n in numbers:
        if n == SEPARATOR:
            answers.append(current)
            current = []
        else:
            current.append(n)
    return answers


def describe(expected, actual):
    """The first positions where the model's numbers differ from the recording."""
    if len(actual) == 1 and actual[0] == 6:
        return 'unmodelled'
    if actual[:1] != expected[:1]:
        return 'ended as %s, recording %s' % (outcome_name(actual[0]) if actual else '?', outcome_name(expected[0]))
    parts = []
    for i in range(max(len(expected), len(actual))):
        a = actual[i] if i < len(actual) else None
        e = expected[i] if i < len(expected) else None
        if a != e:
            parts.append('%s: recording %s, model %s' % (position_name(i), hx(e), hx(a)))
        if len(parts) == 4:
            parts.append('...')
            break
    return '; '.join(parts)


def hx(n):
    return '-' if n is None else (hex(n) if n > 9 else str(n))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--vectors', required=True)
    ap.add_argument('--work')
    ap.add_argument('--classes', default='integer,memory,atomic,control,float,vector')
    ap.add_argument('--forms', default='')
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--chunk', type=int, default=200)
    ap.add_argument('--model', default=os.path.normpath(os.path.join(HERE, '../../a64')))
    ap.add_argument('--antt', default=os.environ.get('ANTT', 'antt'))
    ap.add_argument('--rounds', type=int, default=6)
    ap.add_argument('--no-diagnose', action='store_true')
    ap.add_argument('--scope', default=os.path.normpath(os.path.join(HERE, '../../OUT_OF_SCOPE.txt')),
                    help='the constructors that are left out on purpose: a name at the start of a line')
    args = ap.parse_args()
    args.work = os.path.abspath(args.work or tempfile.mkdtemp())

    started = time.time()
    os.makedirs(args.work, exist_ok=True)
    snap = os.path.join(args.work, 'vectors')
    if os.path.exists(snap):
        shutil.rmtree(snap)
    shutil.copytree(args.vectors, snap)

    project = os.path.join(args.work, 'lemmas')
    unfold_file = os.path.join(args.work, 'unfold.json')
    unfold = {'*': unfoldable_names(args.model)}
    with open(unfold_file, 'w') as f:
        json.dump(unfold, f, indent=1)
    summary = generate(args, project, 'lemmas', ['--unfold', unfold_file])
    print(summary)

    text, hints, errors, other = '', {}, {}, []
    for number in range(1, args.rounds + 1):
        text, hints, errors, other = check_once(args, project, number)
        new = False
        for name, wanted in hints.items():
            have = set(unfold.get(name, []))
            seeded = set(unfold['*'])
            for w in wanted:
                for part in w.split():
                    if part not in have and part not in seeded:
                        have.add(part)
                        new = True
            unfold[name] = sorted(have)
        if other and any('library `A64`' in l or 'A64.' in l for l in other):
            break
        if not new:
            break
        with open(unfold_file, 'w') as f:
            json.dump(unfold, f, indent=1)
        generate(args, project, 'lemmas', ['--unfold', unfold_file])
        print('round %d: %d lemma(s) get an `unfolding` line, checking again' % (number, len(hints)))

    manifest = {r[0]: r for r in read_tsv(os.path.join(project, 'manifest.tsv'))}
    by_name = {r[4]: r for r in manifest.values()}
    print((text.strip().split('\n')[-1] if text.strip() else '')[:300])
    for name, wanted in hints.items():
        errors.setdefault(name, 'needs `unfolding %s`' % ' '.join(wanted))
    if other and not errors and any('library `A64`' in l or 'A64.' in l for l in other):
        print('The model does not check, so no vector ran. First errors:')
        for l in other[:6]:
            print('  ' + l)
        sys.exit(2)

    lemmas = [r for r in manifest.values() if r[5] == 'lemma']
    failing = sorted(n for n in errors if n in by_name)
    checked = [r for r in manifest.values() if r[5] in ('either', 'maybe', 'access')]

    # --- what `antt nf` has to say: the vectors that fail, and the ones that only nf can judge
    result = {}   # id -> (status, text)
    if not args.no_diagnose:
        diag = os.path.join(args.work, 'diag')
        ids = os.path.join(args.work, 'failing.ids')
        with open(ids, 'w') as f:
            f.write('\n'.join(by_name[n][0] for n in failing) + '\n')
        generate(args, diag, 'values', ['--only', '@' + ids])
        expect = {r[0]: r for r in read_tsv(os.path.join(diag, 'expect.tsv'))}
        modules = sorted(f[:-5] for f in os.listdir(os.path.join(diag, 'src')) if re.match(r'^[A-Z][a-z]+_\d\d\.antt$', f))
        order, ids_of = {}, {}
        for r in read_tsv(os.path.join(diag, 'manifest.tsv')):
            if r[3]:
                order.setdefault(r[3], []).append(r[4])
                ids_of[r[4]] = r[0]
        env = {'ANTT_CACHE_DIR': os.path.join(args.work, 'cache')}
        run([args.antt, 'check', 'src'], diag, env, os.path.join(args.work, 'diag.check.log'))
        for module in modules:
            code, out = run([args.antt, 'nf', '--whole', 'src/%s.antt' % module, 'all'], diag, env)
            answers = parse_nf(out)
            names = order.get(module, [])
            if len(answers) != len(names):
                print('%s: nf gave %d answers for %d vectors' % (module, len(answers), len(names)))
                continue
            for n, actual in zip(names, answers):
                row = expect[n]
                result[ids_of[n]] = judge(row[1], [int(x) for x in row[2].split()], actual)

    # --- the report
    left_out = set()
    if os.path.exists(args.scope):
        for line in open(args.scope):
            if line.strip() and not line.startswith('#'):
                left_out.add(line.split()[0])
    lines = []
    out = lines.append

    good = {'pass', 'agree', 'ran', 'stricter', 'covers'}

    def status(r):
        """One word for each vector: pass, differ, unmodelled, fail (lemma failed, not diagnosed), other,
        and for the vectors that nf judges: agree, ran, stricter, covers, then skipped:REASON."""
        if r[5] == 'skipped':
            return 'skipped'
        if r[5] == 'lemma':
            if r[4] not in errors:
                return 'pass'
            st = result[r[0]][0] if r[0] in result else 'fail'
        else:
            st = result[r[0]][0] if r[0] in result else 'unchecked'
        # A constructor that the model leaves out (OUT_OF_SCOPE.txt) is counted apart, if it did not agree.
        if st not in good and r[2].split()[0] in left_out:
            return 'out of scope'
        return st

    out('report: %d vectors in %.0f s. %d lemmas, %d judged with antt nf, %d skipped' % (
        len(manifest), time.time() - started, len(lemmas), len(checked), sum(1 for r in manifest.values() if r[5] == 'skipped')))
    why = {}
    for r in manifest.values():
        if r[5] == 'skipped':
            key = r[6].split()[0] if r[6] else '?'
            why[key] = why.get(key, 0) + 1
    if why:
        out('skipped: ' + ', '.join('%s %d' % (k, v) for k, v in sorted(why.items())))
    if unfold:
        out('every lemma unfolds: %s' % ', '.join(unfold['*']))
        extra = {k: v for k, v in unfold.items() if k != '*'}
        if extra:
            out('%d lemma(s) unfold more: %s' % (len(extra), ', '.join(sorted({d for v in extra.values() for d in v}))))
    writes = {k: v for k, v in result.items() if k.endswith('-w')}
    out('')

    def table(title, key):
        rows = {}
        for r in manifest.values():
            st = status(r)
            k = key(r)
            rows.setdefault(k, {}).setdefault(st, 0)
            rows[k][st] += 1
        out(title)
        for k in sorted(rows):
            c = rows[k]
            total = sum(c.values())
            agree = sum(v for st, v in c.items() if st in good)
            names = ['pass', 'agree', 'ran', 'stricter', 'covers', 'differ', 'unmodelled', 'fail', 'other', 'unchecked', 'out of scope', 'skipped']
            parts = ['%d %s' % (c[n], n) for n in names if c.get(n)]
            out('  %-13s %5d: %s' % (k, total, ', '.join(parts)))
        out('')

    table('by class (`pass` is a lemma proved by refl; `agree`, `ran` and `stricter` are the model faulting where the CPU ran '
          'an unaligned access; `covers` is a data fault whose address `access_of` names)', lambda r: r[1])
    table('by group (the owner of the constructor)', lambda r: owner_of(r[2]))

    if writes:
        covered = sum(1 for st, _ in writes.values() if st == 'covers')
        out('access_of for the %d vectors that changed memory: %d name a write that covers every changed byte, %d do not' % (
            len(writes), covered, len(writes) - covered))
        out('')
    forms = {}
    for r in manifest.values():
        forms.setdefault((owner_of(r[2]), r[2]), []).append(r)
    for (g, form) in sorted(forms):
        rs = forms[(g, form)]
        bad = [r for r in rs if status(r) not in good and status(r) not in ('skipped', 'out of scope')]
        if not bad:
            continue
        kinds = {}
        for r in bad:
            kinds[status(r)] = kinds.get(status(r), 0) + 1
        out('%s  %-34s %3d of %3d: %s' % (g, form, len(bad), len(rs), ', '.join('%d %s' % (v, k) for k, v in sorted(kinds.items()))))
        shown = 0
        for r in bad:
            if shown == 3:
                break
            st = status(r)
            if st == 'unmodelled':
                continue
            text = result[r[0]][1] if r[0] in result and st == 'differ' else (errors.get(r[4], '')[:240] or st)
            out('      %s  %s: %s' % (r[0], asm_of(args, r[0]), text))
            shown += 1
    differ = [r for r in manifest.values() if status(r) in ('differ', 'fail', 'other')]
    differ_writes = sorted(k for k, (st, _) in writes.items() if st != 'covers')
    if differ_writes:
        out('')
        for k in differ_writes[:10]:
            out('      %s  access_of: %s' % (k[:-2], writes[k][1]))
    counts = {}
    for r in manifest.values():
        counts[status(r)] = counts.get(status(r), 0) + 1
    unexplained = len(differ) + len(differ_writes) + counts.get('unchecked', 0) + counts.get('unmodelled', 0)
    out('')
    out('summary: %d vectors, %d unexplained. Explained and counted: %d model faults where the CPU ran an unaligned '
        'access (`misaligned-ok`), %d `tagged` skipped; %d lemmas pass by refl, %d more agree by `antt nf`. '
        'Out of scope: %d constructors, %d vectors' % (
            len(manifest), unexplained, counts.get('stricter', 0), counts.get('skipped', 0), counts.get('pass', 0),
            sum(counts.get(k, 0) for k in ('agree', 'ran', 'stricter', 'covers')),
            len(left_out), counts.get('out of scope', 0)))
    report = '\n'.join(lines) + '\n'
    with open(os.path.join(args.work, 'report.txt'), 'w') as f:
        f.write(report)
    with open(os.path.join(args.work, 'failures.tsv'), 'w') as f:
        for r in differ:
            f.write('\t'.join([r[0], r[1], r[2], owner_of(r[2]), status(r), result[r[0]][1] if r[0] in result else errors.get(r[4], '')[:200]]) + '\n')
        for k in differ_writes:
            f.write('\t'.join([k[:-2], '', '', '', 'access_of', writes[k][1]]) + '\n')
    print(report)
    sys.exit(1 if unexplained else 0)


def judge(kind, want, actual):
    """(status, text) of one vector that nf computed."""
    if actual == [6]:
        return 'unmodelled', 'unmodelled'
    if kind == 'exact':
        return ('other', 'numbers agree, the lemma failed') if actual == want else ('differ', describe(want, actual))
    if kind == 'fault':
        return ('agree', '') if actual in ([4], [5]) else ('differ', 'the model did not fault: ' + describe([5], actual))
    if kind == 'maybe':
        if actual == want:
            return 'ran', ''
        if actual in ([4], [5]):
            return 'stricter', ''
        return 'differ', describe(want, actual)
    if kind == 'writes':
        if len(actual) == 3 and actual[0] in (2, 3):
            lo, hi = actual[1], actual[1] + actual[2]
            missed = [a for a in want if not lo <= a < hi]
            if not missed:
                return 'covers', ''
            return 'differ', 'access_of %s misses the changed byte %s' % (actual, hex(missed[0]))
        return 'differ', 'access_of names no write, and memory changed (%s)' % (actual or 'none')
    if kind == 'access':
        si = want[0]
        if len(actual) == 3 and actual[1] <= si < actual[1] + actual[2]:
            return 'covers', ''
        return 'differ', ('access_of names no access' if not actual else 'access_of %s does not cover %s' % (actual, hex(si)))
    raise ValueError(kind)


_asm = {}


def asm_of(args, vid):
    if not _asm:
        for cls in os.listdir(os.path.join(args.work, 'vectors')):
            if cls.endswith('.tsv'):
                for r in read_tsv(os.path.join(args.work, 'vectors', cls)):
                    if not r[0].startswith('#'):
                        _asm[r[0]] = r[3]
    return _asm.get(vid, '')


if __name__ == '__main__':
    main()
