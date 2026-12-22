# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""Writes `Rattle.assembler.types` for the virtual crate from its `src/instruction.rt`.

    generate_types.py RATTLE_ROOT OUT_DIR [--install]

writes OUT_DIR/instruction.rt (that file, without `Unfaithful` and what it passes on from `a64_assembler`),
OUT_DIR/types.antt (the types as `bootstrap/mounts/types.awk` makes them), and
OUT_DIR/Instructions.virtual.antt and OUT_DIR/Instructions.refinement.antt (the names of both, as
`specs/Instructions.antt` and `baseline/refinement/specs/Instructions.antt` list them).

With `--install` the last two are copied over those two files. `check.sh` runs it without, and fails
if the files are not what it writes.
"""

import os
import re
import subprocess
import sys

root, out = sys.argv[1], sys.argv[2]
install = '--install' in sys.argv[3:]
os.makedirs(out, exist_ok=True)
source = open(f'{root}/compiler/backend/aarch64/virtual/src/instruction.rt').read()

# `Unfaithful` is a Rust type that no instruction holds, and the types that the crate passes on from
# `a64_assembler` are that crate's.
source, n = re.subn(r'(?:///[^\n]*\n)*#\[derive[^\n]*\]\npub struct Unfaithful \{[^}]*\}\n\n?', '', source)
assert n == 1
source, n = re.subn(r'^pub use a64_assembler::[^\n]*\n', '', source, flags=re.M)
assert n == 1
open(f'{out}/instruction.rt', 'w').write(source)

names = re.findall(r'^pub (?:enum|struct) (\w+)', source, re.M)
awk = subprocess.run(
    ['awk', '-f', f'{root}/bootstrap/mounts/types.awk'],
    input=f'#file instruction-. {"|".join(names)}\n{source}',
    capture_output=True, text=True, check=True).stdout

header = '''from Prim.Native.Nat use ℕ
from RattleIntegers.Integer use ℤ
from std.Bool use Bool
from std.List use List
from Rattle.a64_assembler.types use
    instruction-Precision as Precision, instruction-Rounding as Rounding, instruction-Width as Width
'''
open(f'{out}/types.antt', 'w').write(header + awk)

# The names: each type as `instruction-T as T`, and each constructor once, in order.
types = re.findall(r'^pub data (instruction-\w+) : Type 0 where', awk, re.M) + \
    re.findall(r'^pub record (instruction-\w+) : Type 0 where', awk, re.M)
constructors = []
for m in re.finditer(r'^pub data instruction-\w+ : Type 0 where\n((?:  \S.*\n)+)', awk, re.M):
    for line in m.group(1).split('\n'):
        if line.strip():
            name = line.split(':')[0].strip()
            if name not in constructors:
                constructors.append(name)
as_types = [f'{t} as {t[len("instruction-"):]}' for t in types]
# `Indexed` is both a record and a variant of `Source`: the variant keeps the name.
as_types = [t for t in as_types if t != 'instruction-Indexed as Indexed']
items = sorted(set(constructors), key=lambda s: (s.lower() if False else s)) + sorted(as_types, key=lambda s: s.split(' as ')[-1])
lines, cur = [], '   '
for i, it in enumerate(items):
    piece = it + (',' if i + 1 < len(items) else '')
    if len(cur) + len(piece) + 1 > 100:
        lines.append(cur)
        cur = '   '
    cur += ' ' + piece
lines.append(cur)
body = 'pub from Rattle.assembler.types use\n' + '\n'.join(lines) + '\n' + '''-- The assembler's own: the crate passes them on.
pub from Rattle.a64_assembler.types use
    Bits8, Bits16, Bits32, Bits64, Double, Single, TiesEven, TowardNegative, TowardPositive,
    TiesAway, TowardZero, instruction-Precision as Precision, instruction-Rounding as Rounding,
    instruction-Width as Width
'''
header = '''-- Copyright 2026 Anthropic PBC
-- SPDX-License-Identifier: Apache-2.0

-- The types of the assembler's instructions, gathered in one module.
--
-- `LockedOp` and `FloatOp` share names with `AluOp`, so their variants are written as `FloatOp.Add`.
-- `Width` has `Bits32` and so does `Instruction`, which is written `Instruction.Bits32`.
--
-- This is the A64 list: the types of `aarch64/virtual/src/instruction.rt`, as the crate has them.
-- `aarch64/virtual/gen/generate_types.py` writes it, and `aarch64/virtual/check.sh` says if this file
-- is not what it writes. A name is changed in `instruction.rt` and not here.

'''
root_dir = f'{root}/compiler/backend/aarch64'
for name, path in (('virtual', f'{root_dir}/virtual/specs/Instructions.antt'),
                   ('refinement', f'{root_dir}/baseline/refinement/specs/Instructions.antt')):
    open(f'{out}/Instructions.{name}.antt', 'w').write(header + body)
    if install:
        open(path, 'w').write(header + body)
