#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare the Rattle word and both state records across a fixed case matrix."""
from pathlib import Path
import sys
from hardware import CASES

FIELDS = 'pc x0 x1 x2 x3 x4 x5 x30 nzcv mem0 mem1 mem2 mem3'.split()


def read(path):
    rows = []
    for line in path.read_text().splitlines():
        name, code, *numbers = line.split()
        if len(numbers) != len(FIELDS):
            raise ValueError(f'{path} {name} field count')
        rows.append((name, int(code), list(map(int, numbers))))
    if len(rows) != len(CASES):
        raise ValueError(f'{path} case count')
    return rows


def compare(directory):
    enc = [line.split() for line in (directory / 'encoded.txt').read_text().splitlines()]
    words = {name: int(code, 16) for name, code in enc}
    if len(words) != 26 or len(enc) != 26:
        raise ValueError('expected 26 different encodings')
    before, after, lean = (read(directory / (name + '.txt')) for name in ['before', 'after', 'lean'])
    for n, (op, a, b, flags) in enumerate(CASES):
        for name, word, state in (before[n], after[n], lean[n]):
            if name != op or word != words[op]:
                raise ValueError(f'case {n} instruction {name} {word:08x}, expected {op} {words[op]:08x}')
        initial = before[n][2]
        if (initial[2], initial[3], initial[8]) != (a, b, flags):
            raise ValueError(f'case {n} wrong operands')
        for field, hardware, expected in zip(FIELDS, after[n][2], lean[n][2]):
            if hardware != expected:
                raise ValueError(f'case {n} {op} {field} hardware {hardware:#x} Lean {expected:#x}')
    return f'PASS Rattle words {len(words)}, Lean vs Apple {len(CASES)} steps, {len(CASES)*len(FIELDS)} fields'


if __name__ == '__main__':
    print(compare(Path(sys.argv[1])))
