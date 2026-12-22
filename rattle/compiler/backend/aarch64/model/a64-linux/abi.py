#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
"""abi.py ABI_DIR: compares the numbers of the generated `X86User.Abi` (ABI_DIR, under a generated
model's user/src) with the AArch64 headers of the machine it runs on, with the C programs of
../tests/abi. It compares each constant written as a literal whose name is in
`tests/abi/names.tsv`, the offsets of `tests/abi/layouts.tsv`, and the number of each system call."""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TESTS = os.path.join(HERE, '..', 'tests', 'abi')
sys.path.insert(0, TESTS)
import gen  # noqa: E402

LITERAL = re.compile(r'^(?:abbrev|unfoldable) pub (\S+) : [^\n]+\n\1 = (0x[0-9A-Fa-f]+|\d+)(?: # \d+)?$', re.M)


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def run(work, name):
    subprocess.run(['gcc', '-w', '-D_GNU_SOURCE', '-DPAGE_SIZE=4096', '-DPAGE_SHIFT=12',
                    '-o', os.path.join(work, name), os.path.join(work, name + '.c')], check=True)
    out = subprocess.run([os.path.join(work, name)], check=True, capture_output=True, text=True).stdout
    return dict(line.split(' ', 1) for line in out.splitlines())


def main():
    abi = sys.argv[1]
    work = tempfile.mkdtemp()
    def lines(name):
        return [l for l in read(os.path.join(TESTS, name)).split('\n') if l.strip() and not l.startswith('#')]

    modules = {f[:-5]: read(os.path.join(abi, f)) for f in os.listdir(abi) if f.endswith('.antt')}
    numbered = [name for _, name in re.findall(r'^  \((\d+), (\w+)\),$', modules['Sysno'], re.M)]
    for file, rows in [('names.txt', lines('names.tsv')), ('layouts.txt', lines('layouts.tsv')),
                       ('calls.txt', [name.rstrip('_') for name in numbered])]:
        with open(os.path.join(work, file), 'w') as f:
            f.write('\n'.join(rows) + '\n')
    gen.c_sources(work, '/usr/include:/usr/include/aarch64-linux-gnu', TESTS)
    header = {}
    for group in gen.GROUPS:
        if os.path.exists(os.path.join(work, 'consts_%s.c' % group)):
            for name, value in run(work, 'consts_' + group).items():
                header.setdefault(name, int(value))
    ours = {(m, x.group(1)): int(x.group(2), 0) for m, t in modules.items() for x in LITERAL.finditer(t)}
    bad, checked = [], 0
    for (module, name), value in ours.items():
        if module != 'Sigframe' and name in header:
            checked += 1
            if header[name] != value:
                bad.append('%s.%s: model %d, headers %d' % (module, name, value, header[name]))
    print('constants: %d compared' % checked)
    layouts = run(work, 'layouts')
    compared = 0
    for key, value in layouts.items():
        module, name = key.split('.')
        if (module, name) in ours:
            compared += 1
            if ours[module, name] != int(value):
                bad.append('%s: model %d, headers %s' % (key, ours[module, name], value))
    print('layouts: %d compared' % compared)
    calls = run(work, 'sysno')
    every = {k[4:]: int(v) for k, v in calls.items() if k.startswith('all_')}
    numbers = dict((name.rstrip('_'), int(n)) for n, name in
                   re.findall(r'^  \((\d+), (\w+)\),$', modules['Sysno'], re.M))
    # The calls that the headers lack, as `tests/abi` lists them.
    for name, number in gen.table(os.path.join(TESTS, 'newer.txt')).items():
        every.setdefault(name, int(number))
    compared = 0
    for name, number in numbers.items():
        if number < 2 ** 32:
            compared += 1
            if every.get(name) != number:
                bad.append('call %s: model %d, headers %s' % (name, number, every.get(name)))
        elif name in every:
            bad.append('call %s: the model lacks it, headers %d' % (name, every[name]))
    print('calls: %d compared, %d in the headers but not the model: %s' %
          (compared, len(set(every) - set(numbers)), ' '.join(sorted(set(every) - set(numbers)))))
    for line in bad:
        print('error: ' + line)
    print('differences: %d' % len(bad))
    sys.exit(1 if bad else 0)


main()
