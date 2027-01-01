# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# diag.py: in the work folder after a piece had no value: writes modules that ask each condition of is_complete and is_whole, and each item.
import re
base = open('src/StepPiece0.antt').read()
head = base[:base.index('abbrev pub value')]
head += '''from RattleMini.Program use has_static, is_complete, runtime, runtime_or_nothing
from RattleMini.Program use define as contents
from RattleMini.Linker use are_distinct, is_filled, is_placed, is_whole
from RattleMini.Linker.Directory use places
from RattleLanguage.Options use all, is_some
from std.List use map
from std.Bool use Bool, false, true
from Rattle.link.types use Bss, Data, Rodata, Text, ThreadLocals
'''
def write(name, type, term):
    open(f'src/{name}.antt', 'w').write(head + f'abbrev pub value : {type}\nvalue = {term}\n')
k = '(places Layout)'
r = f'(runtime_or_nothing Whole Statics {k} tt)'
write('DiagA', 'List Bool', f'is_complete Whole Statics {k} ∷ is_some (runtime Whole Statics {k}) ∷ is_whole Layout {r} ∷ is_filled Layout Rodata Layout.sizes.rodata ∷ is_filled Layout Text Layout.sizes.text ∷ is_filled Layout Data Layout.sizes.variables ∷ is_filled Layout Bss Layout.sizes.bss ∷ is_filled Layout ThreadLocals Layout.sizes.locals ∷ are_distinct {r} ∷ all (is_placed Layout) {r} ∷ all (has_static Whole Statics {k}) Statics ∷ []')
items = [l.rstrip('\n').split(' ', 5) for l in open('items')]
for n in range(0, len(items), 60):
    terms = [f'elim (places Layout ({i[5]})) [ some at ↦ is_some (contents Whole Statics {k} ({i[5]}) at) | none ↦ false ]' for i in items[n:n+60]]
    write(f'DiagI{n//60}', 'List Bool', ' ∷ '.join(f'({t})' for t in terms) + ' ∷ []')
