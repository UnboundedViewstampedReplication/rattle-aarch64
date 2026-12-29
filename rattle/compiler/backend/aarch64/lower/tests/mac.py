# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""mac.py --kit KIT [--seed N] [--out FILE]: the lowering cases of both libraries, on Apple silicon.

The two libraries that turn x86-64's instructions into AArch64's are `x64_lower` (here) and the emit
layer of `../../baseline`. Each has its cases and its x86-64 reference for registers, flags and memory.
This builds `lowering_words` with the Mac compiler of KIT, runs both sets on this processor, and lists
for each instruction form how many cases and vectors ran, were refused or differed, and each form of
the two enums that has no case. The same seed makes the same cases. Everything it writes is temporary."""
import argparse
import collections
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(ROOT.parent / 'macos'))
import unproved  # noqa: E402

HERE = Path(__file__).resolve().parent
A64 = HERE.parents[1]
ROOT = A64.parents[2]  # rattle/
EMIT = A64 / 'baseline/tests/lowering'
# The name that a form has in the cases, where it isn't the variant's name in small letters.
KINDS = {
    'x64_lower': {'Mov': 'mov', 'Const': 'const', 'StoreImm': 'storeimm', 'AluTo': 'aluto', 'AluImm': 'aluimm',
                  'TestImm': 'testimm', 'ShiftCl': 'shiftcl', 'ImulImm': 'imulimm', 'FloatLoad': 'fload',
                  'FloatStore': 'fstore', 'VecLoad': 'vload', 'VecStore': 'vstore', 'FloatArith': 'farith',
                  'IntToFloat': 'i2f', 'FloatToInt': 'f2i', 'FloatToFloat': 'f2f', 'Vector': 'vec'},
    'emit': {'ZeroExtend': 'zext', 'SignExtend': 'sext', 'StoreRelease': 'storerel', 'LoadIndexed': 'loadix',
             'StoreIndexed': 'storeix', 'LeaIndexed': 'leaix', 'LoadFloatIndexed': 'loadfloatix',
             'StoreFloatIndexed': 'storefloatix', 'IntToFloat': 'i2f', 'FloatToInt': 'f2i',
             'IntToFloat32': 'i2f32', 'FloatToInt32': 'f2i32', 'LoadAcquire': 'loadacq'},
}
# The first word after the kind that is part of a form's name.
NAMED = {'alu', 'aluto', 'aluimm', 'unary', 'shift', 'shiftcl', 'shiftimm', 'wide', 'bits', 'three', 'bit', 'farith',
         'alu32', 'shift32', 'shiftimm32', 'bits32', 'locked', 'vec', 'shiftlanes'}


def variants(path, name):
    """The variants of an enum of the source."""
    body = re.search(r'pub enum %s \{\n(.*?)^\}' % name, path.read_text(), re.M | re.S)[1]
    return re.findall(r'^    ([A-Z]\w*)', body, re.M)


def form(ins):
    kind = ins[0].lstrip('~')
    if kind == 'vec':
        return f'vec {ins[1][0]} {ins[1][1]}'
    if kind in NAMED and isinstance(ins[1], str):
        return f'{kind} {ins[1]}'
    return kind


def layer(which):
    """In a process of its own, since the two libraries' modules have the same names. Prints JSON."""
    sys.path.insert(0, str(HERE if which == 'x64_lower' else EMIT))
    import cases
    import harness
    rows = collections.defaultdict(lambda: [0, 0, 0, 0])  # form: cases, vectors, refused cases, differing
    total = [0, 0, 0, 0]  # the same, each case once
    wrong, run = [], cases.run_all

    def count(cs, tag):
        out = run(cs, tag)
        if which == 'x64_lower':
            refused = {n for names in out.refused.values() for n in names}
            differing = collections.Counter(n for n, _, _ in out.failed)
            wrong.extend(f'{tag}: {n}, vector {k}: {why[:200]}' for n, k, why in out.failed)
            wrong.extend(f'{tag}: {n}: {why}' for n, why in out.errors + out.undefined)
            ops = lambda c: c.ops
        else:
            refused = set()
            differing = collections.Counter(n for t, n, _ in harness.FAILED if t == tag)
            if not out:
                wrong.extend(f'{t}: {n}, vector {k}' for t, n, k in harness.FAILED if t == tag)
                if not differing:
                    wrong.append(f'{tag}: did not build or run')
            ops = lambda c: c.seq
        for c in cs:
            total[0] += 1
            if c.name in refused:
                total[2] += 1
            else:
                total[1] += len(c.inits)
                total[3] += differing[c.name]
            for f in {form(i) for i in ops(c) if i[0] not in ('fork', 'else', 'join', 'auto')}:
                row = rows[f]
                row[0] += 1
                if c.name in refused:
                    row[2] += 1
                else:
                    row[1] += len(c.inits)
                    row[3] += differing[c.name]
        return out

    cases.run_all = count
    real, sys.stdout = sys.stdout, sys.stderr
    sys.argv = [which]
    try:
        cases.main()
    except SystemExit as end:
        if end.code and not wrong:
            wrong.append('its own run failed; for the reason, run its cases.py')
    print(json.dumps({'rows': rows, 'total': total, 'wrong': wrong}), file=real)


def build(kit, work):
    """`lowering_words`, from the crates that its Bazel rules name."""
    order, seen = [], set()

    def walk(label):
        pkg, _, name = label[2:].partition(':')
        name = name or pkg.rsplit('/', 1)[-1]
        if (pkg, name) in seen or pkg == 'library/std':
            return
        seen.add((pkg, name))
        for block in re.findall(r'^rattle_(?:library|binary)\(\n(.*?)^\)', (ROOT / pkg / 'BUILD.bazel').read_text(),
                                re.M | re.S):
            if f'name = "{name}"' in block:
                break
        else:
            raise SystemExit('no rule ' + label)
        listed = re.search(r'deps = \[(.*?)\]', block, re.S)
        names = []
        for d in re.findall(r'"([^"]+)"', listed[1]) if listed else []:
            d = f'//{pkg}{d}' if d.startswith(':') else d
            walk(d)
            names.append(d.rsplit(':', 1)[-1].rsplit('/', 1)[-1])
        source = Path(pkg) / 'src/lib.rt'
        if not (ROOT / source).exists():
            source = Path(pkg) / 'src/main.rt'
        order.append(' '.join([name, str(source)] + names))

    walk('//compiler/backend/aarch64/lower/tests:lowering_words')
    out = Path(work) / 'lowering_words'
    with tempfile.NamedTemporaryFile('w', dir=ROOT, suffix='.crates') as manifest:
        manifest.write('\n'.join(order) + '\n')
        manifest.flush()
        done = subprocess.run([kit / 'bin/rattle-mac', manifest.name, '-o', out, *unproved.words(kit)], capture_output=True, text=True)
    if done.returncode != 0:
        raise SystemExit('lowering_words did not build:\n' + (done.stdout + done.stderr)[-3000:])
    return out


def main():
    if len(sys.argv) == 3 and sys.argv[1] == '--layer':
        return layer(sys.argv[2])
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--kit', required=True, type=Path)
    parser.add_argument('--seed', type=int, help='11 for x64_lower and 7 for the emit layer where not given')
    parser.add_argument('--out', type=Path, help='the table of forms, as TSV')
    args = parser.parse_args()
    if platform.system() != 'Darwin' or platform.machine() != 'arm64':
        raise SystemExit('this needs Apple silicon')
    host = (f"macOS {platform.mac_ver()[0]}, "
            + subprocess.run(['sysctl', '-n', 'machdep.cpu.brand_string'], capture_output=True, text=True).stdout.strip())
    seeds = {'x64_lower': args.seed if args.seed is not None else 11, 'emit': args.seed if args.seed is not None else 7}
    print(f"{host}; seeds: x64_lower {seeds['x64_lower']}, emit layer {seeds['emit']}")
    results = {}
    with tempfile.TemporaryDirectory(prefix='rattle-lowering-') as work:
        words = build(args.kit.resolve(), work)
        for which in seeds:
            os.makedirs(f'{work}/{which}')
            env = dict(os.environ, SEED=str(seeds[which]), WORK=f'{work}/{which}', LOWERING_WORDS=str(words),
                       PYTHONDONTWRITEBYTECODE='1')
            done = subprocess.run([sys.executable, '-B', __file__, '--layer', which], env=env, capture_output=True,
                                  text=True)
            if done.returncode != 0:
                raise SystemExit(f'{which} stopped:\n{done.stderr[-3000:]}')
            results[which] = json.loads(done.stdout.strip().split('\n')[-1])

    sources = {'x64_lower': [(ROOT / 'compiler/backend/x86/inst/src/lib.rt', 'Op'),
                             (ROOT / 'compiler/backend/x86/inst/src/lib.rt', 'Inst')],
               'emit': [(A64 / 'virtual/src/instruction.rt', 'Instruction')]}
    table, faults = ['layer\tform\tcases\tvectors\trefused\tdiffering'], []
    for which, got in results.items():
        rows = got['rows']
        kinds = {f.split()[0] for f in rows}
        missing = [v for path, enum in sources[which] for v in variants(path, enum)
                   if not (enum == 'Inst' and v == 'Op') and KINDS[which].get(v, v.lower()) not in kinds]
        for f, (n, vectors, refused, differing) in sorted(rows.items()):
            table.append(f'{which}\t{f}\t{n}\t{vectors}\t{refused}\t{differing}')
        table += [f'{which}\t{v}\t0\t0\t0\t0' for v in missing]
        n, vectors, refused, differing = got['total']
        print(f'{which}: {len(rows)} forms, {n} cases, {vectors} vectors, {refused} cases refused, '
              f'{differing} differing; no case for {len(missing)}: {", ".join(missing)}')
        table.append(f'{which}\ttotal\t{n}\t{vectors}\t{refused}\t{differing}')
        faults += [f'{which}: {w}' for w in got['wrong']]
    for f in faults[:20]:
        print('  DIFFERS', f)
    if args.out:
        args.out.write_text(f'# {host}; seeds: x64_lower {seeds["x64_lower"]}, emit layer {seeds["emit"]}\n'
                            + '\n'.join(table) + '\n')
    print('FAIL' if faults else 'PASS', 'lowering')
    sys.exit(1 if faults else 0)


if __name__ == '__main__':
    main()
