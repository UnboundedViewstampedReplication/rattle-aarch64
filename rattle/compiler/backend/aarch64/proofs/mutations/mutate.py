#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Put one false version into each generator, run its proof, and sort the refusal by its message.

usage: mutate.py [--bazel COMMAND] [--only GENERATOR-FAMILY ...]

Run it in a checkout. Each mutation replaces a text that has to occur exactly once, runs one proof
target in rattle/ with `COMMAND test` (default: bazel) and puts the file back. It fails if a text is
missing, if an unchanged target does not pass or if a changed one does. recorded.tsv holds refusals
that earlier runs recorded: they are counted, not run again.
"""
import argparse
import collections
import csv
from pathlib import Path
import re
import shlex
import subprocess
import sys

HERE = Path(__file__).resolve().parent
RATTLE = HERE.parents[4]
ROOT = RATTLE.parent
FAMILIES = ('operation', 'operand', 'ordering', 'assumption', 'not recorded')
GENERATORS = ('baseline', 'Quick', 'O3', 'Darwin', 'ARM64 files')
CLASSES = ('claim', 'premise', 'unrelated', 'unclassified')

B = 'rattle/compiler/backend/aarch64/'
ENC, ASM = B + 'assembler/src/encode.rt', B + 'assembler/src/assembler.rt'
W = B + 'quick/encode/src/words.rt'
REL = B + 'o3/relocate/src/relocate.rt'
TARGETS = {'baseline': '//compiler/backend/aarch64/assembler:a64_assembler_test',
           'Quick': '//compiler/backend/aarch64/quick/encode:a64_encode_test',
           'O3': '//compiler/backend/aarch64/o3/relocate:o3_relocate_test'}
LA = '''                self.word(0x9000_0000 + reg_field(r));
                self.relocate(Field::Page21, symbol);
                self.word(0x9100_0000 + reg_field(r) * 33);
                self.relocate(Field::Low12, symbol);'''
LB = '''                self.word(0x9100_0000 + reg_field(r) * 33);
                self.relocate(Field::Low12, symbol);
                self.word(0x9000_0000 + reg_field(r));
                self.relocate(Field::Page21, symbol);'''
P = 'out.push(Relocation::new(end as u32 - %d, Field::%s, symbol));'
MUTATIONS = [
 ('baseline', 'operation', ENC, 'AluOp::Add => 0x8B00_0000,', 'AluOp::Add => 0xCB00_0000,'),
 ('baseline', 'operand', ASM, 'reg_field(r) * 33', 'reg_field(r) * 32'),
 ('baseline', 'ordering', ASM, LA, LB),
 ('baseline', 'assumption', ENC, '    requires { code < 16 }\n', ''),
 ('Quick', 'operation', W, 'V::Mov(reg(to), from) } else { V::Mov32(reg(to), from)', 'V::Mov32(reg(to), from) } else { V::Mov(reg(to), from)'),
 ('Quick', 'operand', W, 'out.put(V::MovAbs(reg(to), word));', 'out.put(V::MovAbs(reg(to ^ 1), word));'),
 ('Quick', 'ordering', W, 'out.put(V::Cdq);\n            out.put(V::Idiv32(by));', 'out.put(V::Idiv32(by));\n            out.put(V::Cdq);'),
 ('Quick', 'assumption', W, '    if !is_word(width) {\n        return out.decline();\n    }\n    move_to(', '    move_to('),
 ('O3', 'operation', REL, 'Field::Branch26, symbol', 'Field::Page21, symbol'),
 ('O3', 'operand', REL, P % (4, 'Branch26'), P % (8, 'Branch26')),
 ('O3', 'ordering', REL, P % (8, 'Page21') + '\n    ' + P % (4, 'Low12'), P % (4, 'Low12') + '\n    ' + P % (8, 'Page21')),
 ('O3', 'assumption', REL, '    requires header { 4 ≤ end → is_empty ≡ false → 16 ≤ pool_start }\n', ''),
]


def classify(message):
    """The class of one refusal, from the text of the checker alone.

    claim: a postcondition of the function ("goal returns...") is not proved.
    premise: only other goals of it are not proved, or a proof uses a premise that is gone.
    unrelated: the refusal is not the checker's: a file that does not compile, or a missing label.
    unclassified: anything else, such as a tactic that failed without naming a goal.
    """
    goals = re.findall(r'^\s+goal ([\w-]+), line', message, re.M)
    if any(goal.startswith('returns') for goal in goals):
        return 'claim'
    if goals or re.search(r'has no field `requires`', message):
        return 'premise'
    if re.search(r'error\[E\d+\]|no such (target|package)|syntax error', message):
        return 'unrelated'
    return 'unclassified'


def said(out):
    """The first error and its goal lines, on one line."""
    lines = out.splitlines()
    first = next((n for n, line in enumerate(lines) if line.startswith('error')), None)
    if first is None:
        return ''
    goals = [line.strip() for line in lines if line.strip().startswith('goal ')]
    return ' | '.join([lines[first], *goals])[:240].replace('\t', ' ')


def proves(bazel, target):
    run = subprocess.run([*bazel, 'test', '--define=a64_logic=on', target], cwd=RATTLE,
                         capture_output=True, text=True, timeout=3600)
    return run.returncode, run.stdout + run.stderr


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bazel', default='bazel')
    parser.add_argument('--only', nargs='*', help='run these, as GENERATOR-FAMILY')
    args = parser.parse_args()
    bazel = shlex.split(args.bazel)
    rows = [m for m in MUTATIONS if args.only is None or f'{m[0]}-{m[1]}' in args.only]

    for generator in dict.fromkeys(row[0] for row in rows):
        status, out = proves(bazel, TARGETS[generator])
        if status:
            sys.exit(f'{generator}: the unchanged {TARGETS[generator]} does not pass\n{out[-3000:]}')
        print(f'control  {generator}: unchanged, passes', flush=True)

    counted, wrong = [], []
    for generator, family, path, old, new in rows:
        file = ROOT / path
        text = file.read_text(encoding='utf-8')
        if text.count(old) != 1:
            wrong.append(f'{generator} {family}: the text is {text.count(old)} times in {path}')
            continue
        line = text[:text.index(old)].count('\n') + 1
        try:
            file.write_text(text.replace(old, new), encoding='utf-8')
            status, out = proves(bazel, TARGETS[generator])
        finally:
            file.write_text(text, encoding='utf-8')
        if not status:
            wrong.append(f'{generator} {family}: the changed proof passes')
            continue
        counted.append((generator, family, classify(out)))
        print(f'{counted[-1][2]:12} {generator} {family} {path}:{line}: {said(out)}', flush=True)

    with (HERE / 'recorded.tsv').open(encoding='utf-8', newline='') as stream:
        recorded = [(r['generator'], r['family'], r['class'])
                    for r in csv.DictReader(stream, delimiter='\t')]
    for title, found in (('run now', counted), ('recorded', recorded)):
        totals = collections.Counter(found)
        print(f'\n{title}: {len(found)}')
        print(f'{"":24}' + ''.join(f'{c:>14}' for c in CLASSES))
        for generator in GENERATORS:
            for family in FAMILIES:
                line = [totals[generator, family, c] for c in CLASSES]
                if sum(line):
                    print(f'{generator + " " + family:24}' + ''.join(f'{n:>14}' for n in line))
    if wrong:
        sys.exit('\n' + '\n'.join(wrong))


if __name__ == '__main__':
    main()
