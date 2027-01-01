# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# flat.py: run in rattle/ before generate.sh. Its `locate` knows a module only as X.antt:
# - the A64 model writes some as X/Lib.antt, which antt reads the same way: renamed;
# - the composed crates lack the headers of their folders, since Rattle's build declares those modules by itself: written, with a `pub mod` line for each file.
import os
n = m = 0
for top in sorted(os.listdir('view')):
    for here, dirs, files in os.walk(os.path.join('view', top), topdown=False):
        parts = os.path.relpath(here, os.path.join('view', top)).split(os.sep)
        if len(parts) < 2 or parts[0] not in ('specs', 'lemmas', 'proofs') or os.path.exists(here + '.antt'): continue
        if 'Lib.antt' in files: os.rename(os.path.join(here, 'Lib.antt'), here + '.antt'); n += 1; continue
        names = sorted({f[:-5] for f in os.listdir(here) if f.endswith('.antt')})
        if names: open(here + '.antt', 'w').write(''.join(f'pub mod {x}\n' for x in names)); m += 1
print('modules written as X/Lib.antt, now X.antt:', n, '; headers written:', m)
# `x64_linking.specs.Objects` passes `Defines` on from `table_linking`, and names the optimizer's crates besides: read it where it is defined.
k = 0
for top, _, files in os.walk('view'):
    for f in files:
        if not f.endswith('.antt'): continue
        p = os.path.join(top, f); s = open(p).read(); t = s.replace('from Rattle.x64_linking.specs.Objects use Defines\n', 'from Rattle.table_linking.specs.Objects use Defines\n')
        if t != s: open(p, 'w').write(t); k += 1
# What the loader's lemmas take from those two files, cut out as it stands: `AreAdjacent` and `Loads`. The rest speaks of the optimizer.
def cut(p, head, start, end):
    s = open(p).read(); i = s.index(start); j = s.index(end, i); open(p, 'w').write(head + s[i:j])
if os.path.isdir('view/x64_linking'):
    open('view/x64_linking/specs/Lemmas.antt', 'w').write('pub mod Functions\npub mod Image\npub mod Loading\npub mod Placed\npub mod Veneered\n')
    # Of Image, the linked program (`linked_of`), which Placed and Items take; what comes after it reads the optimizer's tables.
    p = 'view/x64_linking/lemmas/Image.antt'; s = open(p).read(); s = s[:s.index('-- The contents whose bytes the program never writes.')]
    for gone in ('from Rattle.x64_linking.specs.Lemmas.Functions use IsConstantIn, NamesTables, id_of\n', 'from Rattle.x64_linking.specs.Objects use Choices, system_call_id\n'): assert gone in s; s = s.replace(gone, '')
    open(p, 'w').write(s)
    cut('view/x64_linking/specs/Objects.antt', """from Rattle.object.specs.Object use Definition
pub from Rattle.table_linking.specs.Objects use Defines
from std.List use List, ◌∷◌
from std.Logic use ◌⊎◌
from std.Path use ◌≡◌

""", 'abbrev pub AreAdjacent', 'mod _ (definitions')
    cut('view/x64_linking/lemmas/Functions.antt', """from Prim.Native.Nat use ℕ
from Rattle.assembler.specs.Loaded use IsLoaded, Linked
from Rattle.object.specs.Code use Code
from Rattle.object.specs.Object use Definition, symbol_of
from Rattle.object.types use contents-Contents as Kinds, symbol-Symbol as Symbol
from Rattle.x64_linking.specs.Objects use AreAdjacent, Defines
from native.List use length
from std.List use List
from std.Path use ◌≡◌

""", 'pub record Loads', '-- The pointers that are constants')
# The processor's constants are AArch64's: machine number 183, padding, the branches' reach.
import re
p = 'bootstrap/mounts/sources'; s = open(p).read(); t = re.sub(r'(?m)^machine_constants folder \S+$', 'machine_constants folder compiler/backend/aarch64/machine', s); assert t != s; open(p, 'w').write(t + 'machine_constants constants src/lib.rt\n')
p = 'bootstrap/mounts/generate.sh'; s = open(p).read(); t = s.replace('known compiler/backend/machine/src/lib.rt', 'known compiler/backend/aarch64/machine/src/lib.rt'); assert t != s
# The listing of AArch64's routines: more modules, over the native assembler and its sequences; a form that nothing meets lists as `Refuse`.
i = t.index('for module in Inputs Launch Routines Vdso; do'); j = t.index("sed 's/Mounted_runtime/", i)
t = t[:i] + r'''as_data() {
  sed 's/Rattle\.a64_assembler\.specs\.Assembler\b/RattleListing.Listing/; s/Rattle\.a64_assembler\.specs\.Sequences\b/RattleListing.Sequences/; s/Rattle\.runtime\.specs\./RattleListing./
    s/^FillsHole hole at from to =$/FillsHole hole =/; s/^    ((hole.offset < 2 ^ 31) × (hole.slot < 2 ^ 31)) × FillsHoleCode hole at from to$/    FillsHoleCode hole/
    s/^Unwritten _ _ _ = ⊥$/Unwritten = Refuse/; s/^    Binds, ForEach, Fragment, Is, RefersToLabel, WithLabel, ◌▹◌$/    Binds, ForEach, Fragment, Is, RefersToLabel, Refuse, WithLabel, ◌▹◌/' "$1"
}
listed='Events Flags Forms Inputs Launch Routines Stat Times Vdso'
for module in $listed; do as_data ${folder[runtime]}/specs/$module.antt > $src/$module.antt; done
as_data ${folder[a64_assembler]}/specs/Sequences.antt > $src/Sequences.antt
printf 'pub mod %s\n' Listing Sequences $listed | sort > $src/Lib.antt
''' + t[j:]
open(p, 'w').write(t)
# `&'static str` names no type of the mounts' small language. No spec looks inside `Unfaithful`.
for p in ('view/assembler/src/instruction.rt',):
    s = open(p).read(); u = s.replace("pub why: &'static str,", 'pub why: Vec<u8>,'); assert u != s; open(p, 'w').write(u)
# The model and the theories are crates in this view, as crate_antt's `rename` has it: `A64Small.X` is `Rattle.a64_small.specs.X`.
CRATE = dict(A64='a64_model', A64Native='a64_native', A64Processor='a64_processor', A64Small='a64_small', VirtualTheory='virtual_theory', X86='a64_linux_chip', X86User='a64_linux_user')
k2 = 0
for b in ('bootstrap/backend/src', 'bootstrap/proof/src'):
    for d, _, fs in os.walk(b):
        for f in fs:
            q = os.path.join(d, f); s = t = open(q).read()
            for lib, crate in CRATE.items(): t = re.sub(r'(?m)(^|[^A-Za-z0-9_.])%s\.(?=[A-Z])' % lib, r'\1Rattle.%s.specs.' % crate, t)
            if t != s: open(q, 'w').write(t); k2 += 1
print('files that named a library that is a crate here:', k2)
# The verdict's crates, as `Tie` reads them from a file of MIR: `codegen` is x86-64's specs with AArch64's in their place
# (as its BUILD file has it), and the types that the compiler makes from Rust are those that `recheck` writes out.
import shutil
for layer in ('compiler/backend/codegen', 'compiler/backend/aarch64/codegen'):
    for d in ('specs', 'lemmas'):
        if os.path.isdir(f'{layer}/{d}'): shutil.copytree(f'{layer}/{d}', f'view/codegen/{d}', dirs_exist_ok=True, copy_function=shutil.copyfile)
for d, _, fs in os.walk('view/codegen'):
    for f in fs:
        q = os.path.join(d, f); s = t = open(q).read()
        for lib, crate in CRATE.items():
            if not re.search(r'(?m)^\s*(?:pub )?use \S+ as %s\s*$' % lib, s): t = re.sub(r'(?m)(^|[^A-Za-z0-9_.])(?:package\.)?%s\.(?=[A-Z])' % lib, r'\1Rattle.%s.specs.' % crate, t)
        if t != s: open(q, 'w').write(t)
p = 'bootstrap/mounts/sources'; s = open(p).read(); have = {l.split()[0] for l in s.splitlines() if l.strip() and l[0] != '#'}
open(p, 'a').write(''.join(f'{c} folder {f}\n' for c, f in (('codegen', 'view/codegen'), ('core', 'library/core'), ('base', 'compiler/base'), ('encoding', 'compiler/encoding'), ('mir', 'compiler/mir')) if c not in have))
p = 'bootstrap/mounts/generate.sh'; s = open(p).read(); mark = "  find $src -maxdepth 1 -name '*.antt'"; assert s.count(mark) == 1
open(p, 'w').write(s.replace(mark, r"""  if [ -f bootstrap/recheck/types/$crate-types.antt ]; then cp bootstrap/recheck/types/$crate-types.antt $src/types.antt; fi
  if [ -f bootstrap/recheck/types/$crate-crate-declarations.antt ]; then
    mkdir -p $src/crate; cp bootstrap/recheck/types/$crate-crate-declarations.antt $src/crate/declarations.antt; echo 'pub mod declarations' > $src/crate.antt; fi
""" + mark))
TIE = ['codegen.Formats.Unit', 'codegen.Program', 'encoding.File', 'encoding.Format', 'encoding.Formats.ConfigCompilationConfig', 'encoding.Formats.ItemItemId', 'encoding.Formats.Pair', 'encoding.Primitives', 'object.Formats.Rope']
# Roots: every crate module that the backend and its proof name (the overlay is over them already).
text = ''.join(open(os.path.join(d, f)).read() for b in ('bootstrap/backend/src', 'bootstrap/proof/src') for d, _, fs in os.walk(b) for f in fs if f.endswith('.antt'))
roots = sorted({c + '.' + m for c, m in re.findall(r'\bRattle\.([a-z0-9_]+)\.specs\.([.A-Za-z0-9]*[A-Za-z0-9])', text)})
known = {l.split()[0] for l in open('bootstrap/mounts/sources') if l.strip() and l[0] != '#'}
for c in sorted({r.split('.')[0] for r in roots} - known): print('no folder for the crate', c)
roots = sorted(set(roots) | set(TIE))
open('bootstrap/mounts/modules-a64', 'w').write(''.join(r + '\n' for r in roots if r.split('.')[0] in known))
print('roots:', len(roots))
print('imports of Defines moved:', k, '; machine constants: AArch64')
