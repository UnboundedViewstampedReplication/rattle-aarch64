#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check that the two recordings have the same inputs and retain the discrepancies."""
from collections import Counter
import hashlib
from pathlib import Path
import sys


def load(path):
    table = {}
    for group in ('integer', 'memory', 'atomic', 'control', 'float'):
        for tail in ('', '-faults'):
            for line in (path / f'{group}{tail}.tsv').read_text().splitlines():
                if not line or line.startswith('#'):
                    continue
                row = line.split('\t')
                if len(row) != 11 or row[0] in table:
                    raise ValueError(f'bad entry {row[0]}')
                table[row[0]] = row
    if not table:
        raise ValueError('no observations')
    return table


def digest(rows, fields):
    data = ''.join('\t'.join(rows[k][:fields]) + '\n' for k in sorted(rows))
    return hashlib.sha256(data.encode()).hexdigest()


def describe(native, emulated):
    if native.keys() != emulated.keys():
        raise ValueError('different case identifiers')
    differences = Counter()
    synthetic = 0
    for name in sorted(native):
        left, right = native[name], emulated[name]
        if left[:7] != right[:7]:
            raise ValueError(f'{name} has different inputs')
        if left[9] == 'SVC':
            synthetic += 1
        if left[7:10] != right[7:10]:
            differences[(left[1], left[9].split(':')[0], right[9].split(':')[0])] += 1
    print(f'common={len(native)} synthesized_svc={synthetic} raw_differences={sum(differences.values())}')
    print('inputs_sha256=' + digest(native, 7))
    print('native_sha256=' + digest(native, 10))
    print('qemu_sha256=' + digest(emulated, 10))
    for (group, before, after), count in sorted(differences.items()):
        print(f'{group} native={before} qemu={after} count={count}')


if __name__ == '__main__':
    describe(load(Path(sys.argv[1])), load(Path(sys.argv[2])))
