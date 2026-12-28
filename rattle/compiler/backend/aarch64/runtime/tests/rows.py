# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# rows.py: writes `specs/Calls.antt` from the table in `src/calls.rt`.
#   python3 tests/rows.py > specs/Calls.antt
import re
import sys

text = open(sys.argv[1] if len(sys.argv) > 1 else "src/calls.rt").read()
rows = re.findall(r'\(\s*"([a-z0-9_]+)"\s*,\s*(\d+)\s*,\s*(0x[0-9a-fA-F]+|\d+)\s*,\s*([A-Z0-9_]+)\s*\)', text)
forms = {m.group(1): int(m.group(2)) for m in re.finditer(r"pub const ([A-Z0-9_]+): u8 = (\d+);", text)}
print("""-- Copyright 2026 Anthropic PBC
-- SPDX-License-Identifier: Apache-2.0

-- The calls of `src/calls.rt`: for each call of the language, the number of the AArch64 call that
-- answers it, a bit for each argument that is a `u32`, and the form of its routine (`Forms.antt`).
-- The names and bits are those of the x86-64 table. Written by `tests/rows.py` from `calls.rt`.

from Prim.Native.Nat use ℕ
from Prim.Native.String use String
from RattleLinux.SystemCalls use same_name
from native.Bool use eqb, leb
from std.Bool use Bool, cond, ◌||◌
from std.List use List, [], ◌∷◌
from std.Option use Option, none, some

abbrev pub rows : List (String × ℕ × ℕ × ℕ)
rows = [""")
print(",\n".join('  ("%s", %s, %d, %d)' % (n, num, int(narrow, 0), forms[form]) for n, num, narrow, form in rows))
print("""]

abbrev pub row_named : String → List (String × ℕ × ℕ × ℕ) → Option (ℕ × ℕ × ℕ)
row_named name [] = none
row_named name ((it, number, narrow, form) ∷ rest) =
    cond (same_name it name) (some (number, narrow, form)) (row_named name rest)

-- The AArch64 number, the `u32` bits and the form of a call of the language, or zeros.
abbrev pub routine_of : String → ℕ × ℕ × ℕ
routine_of name = elim (row_named name rows) [ some row ↦ row | none ↦ (0, 0, 0) ]""")
# What the theorem covers is stated here, not read from the table.
print("""
-- The forms that the theorem covers: those that the routine passes to Linux as they are (0 and 1),
-- and the translated ones whose request the read-back names: `open`, `openat`, `openat2`, `pipe2`,
-- `pipe`, `fstat`, `newfstatat`, `readlink`, `dup2`, `poll` and `select` (2, 3, 4, 5, 6, 10, 11, 18,
-- 24, 30 and 31).
abbrev pub is_covered : ℕ → Bool
is_covered form =
    leb form 1 || eqb form 2 || eqb form 3 || eqb form 4 || eqb form 5 || eqb form 6 || eqb form 18
    || eqb form 10 || eqb form 11 || eqb form 24 || eqb form 30 || eqb form 31""")
