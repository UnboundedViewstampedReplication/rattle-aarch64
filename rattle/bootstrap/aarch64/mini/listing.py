# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# listing.py: run in rattle/ after generate.sh and the overlay: the listing mount of the arm64 view, which is the
# arm64 runtime's specs over bootstrap/aarch64/mounts/listing/Listing.antt. A fact beside the code is not listed.
import json, os, re, shutil
out = 'build/mounts/listing'
listed = ['Inputs', 'Launch', 'Routines', 'Vdso', 'Forms', 'Events', 'Flags', 'Stat', 'Times']
texts = {m: open(f'view/runtime/specs/{m}.antt').read() for m in listed}
texts['Sequences'] = open('view/a64_assembler/specs/Sequences.antt' if os.path.exists('view/a64_assembler') else 'compiler/backend/aarch64/assembler/specs/Sequences.antt').read()
edits = {'Routines': ('FillsHole hole at from to =\n    ((hole.offset < 2 ^ 31) × (hole.slot < 2 ^ 31)) × FillsHoleCode hole at from to\n', 'FillsHole hole = FillsHoleCode hole\n'),
         'Forms': ('Unwritten _ _ _ = ⊥\n', 'Unwritten = Refuse\n')}
shutil.rmtree(out + '/src'); os.makedirs(out + '/src')
for m, t in texts.items():
    t = re.sub(r'Rattle\.a64_assembler\.specs\.Assembler\b', 'RattleListing.Listing', t)
    t = re.sub(r'Rattle\.a64_assembler\.specs\.Sequences\b', 'RattleListing.Sequences', t)
    t = re.sub(r'Rattle\.runtime\.specs\.(%s)\b' % '|'.join(listed), r'RattleListing.\1', t)
    if m in edits:
        a, b = edits[m]; assert t.count(a) == 1, m; t = t.replace(a, b)
        if m == 'Forms': t = t.replace('RefersToLabel, WithLabel,', 'Refuse, RefersToLabel, WithLabel,', 1)
    open(f'{out}/src/{m}.antt', 'w').write(t)
shutil.copy('bootstrap/aarch64/mounts/listing/Listing.antt', out + '/src/Listing.antt')
open(out + '/src/Lib.antt', 'w').write(''.join(f'pub mod {m}\n' for m in sorted(texts) + ['Listing']))
p = json.load(open(out + '/antt-project.json'))
p['mounts']['Rattle.a64_assembler'] = '../a64_assembler'
json.dump(p, open(out + '/antt-project.json', 'w'), indent=2)
