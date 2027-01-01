#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
#
# mirbytes.py MIR [--check]: writes proof/src/CatBytes.antt, the bytes of the file MIR as a term, 64 to a
# definition. With --check it writes nothing and fails if the committed module holds anything else.
import os, sys

module = os.path.join(os.path.dirname(os.path.realpath(__file__)), '../proof/src/CatBytes.antt')
data = open(sys.argv[1], 'rb').read()
parts = [data[i:i + 64] for i in range(0, len(data), 64)]

def join(low, high):
    if high - low == 1: return f'part_{low}'
    mid = (low + high) // 2
    return f'({join(low, mid)} ++ {join(mid, high)})'

text = '-- Copyright 2026 Anthropic PBC\n-- SPDX-License-Identifier: Apache-2.0\n\n'
text += 'from Prim.Native.Nat use ℕ\nfrom std.List use List, [], ◌∷◌, ◌++◌\n\n'
for n, p in enumerate(parts):
    text += f'unfoldable pub part_{n} : List ℕ\npart_{n} = [ {", ".join(map(str, p))} ]\n\n'
text += f'unfoldable pub value : List ℕ\nvalue = {join(0, len(parts))}\n'

if sys.argv[2:] == ['--check']:
    same = open(module).read().split() == text.split()
    print('CatBytes.antt is' if same else 'CatBytes.antt is NOT', 'the', len(data), 'bytes of', sys.argv[1])
    sys.exit(0 if same else 1)
open(module, 'w').write(text)
