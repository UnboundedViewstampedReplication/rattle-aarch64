#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
#
# packages.py [--check]: writes compiler/backend/aarch64/proofs/{mini,mini_proof,mini_cat}, which are generated: each
# file of bootstrap/{backend,proof} with bootstrap/aarch64's files over it, its libraries renamed to the crates.
# With --check it writes nothing and fails if a committed file differs, is missing, or is left over.
import os, re, sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), '../../..'))
def show(p): return open(os.path.join(ROOT, p)).read()
def tree(p): return sorted(os.path.relpath(os.path.join(d, n), ROOT) for d, _, ns in os.walk(os.path.join(ROOT, p)) for n in ns)

files = {}   # (part, path below src/) -> (text, origin)
for part in ('backend', 'proof'):
    for p in tree(f'bootstrap/{part}/src'): files[part, p.split('/src/', 1)[1]] = (show(p), 'upstream')
files['listing', 'Listing.antt'] = (show('bootstrap/mounts/listing/Listing.antt'), 'upstream')
for root in [ROOT]:
    for part, sub in (('backend', 'bootstrap/aarch64/backend/src'), ('proof', 'bootstrap/aarch64/proof/src'), ('listing', 'bootstrap/aarch64/mounts/listing')):
        top = os.path.join(root, sub)
        for d, _, names in os.walk(top):
            for n in names:
                if n.endswith('.antt'): p = os.path.join(d, n); files[part, os.path.relpath(p, top)] = (open(p).read(), root)

# the listing: the arm64 runtime's specs over the list of fragments
A = 'compiler/backend/aarch64'
listed = ['Inputs', 'Launch', 'Routines', 'Vdso', 'Forms', 'Events', 'Flags', 'Stat', 'Times']
texts = {m: show(f'{A}/runtime/specs/{m}.antt') for m in listed}; texts['Sequences'] = show(f'{A}/assembler/specs/Sequences.antt')
for m, t in texts.items():
    t = re.sub(r'Rattle\.a64_assembler\.specs\.Assembler\b', 'RattleListing.Listing', t)
    t = re.sub(r'Rattle\.a64_assembler\.specs\.Sequences\b', 'RattleListing.Sequences', t)
    t = re.sub(r'Rattle\.runtime\.specs\.(%s)\b' % '|'.join(listed), r'RattleListing.\1', t)
    # Where a spec states a fact beside the code, the listing has only the code; the theorem still needs the fact.
    for a, b in {'Routines': ('FillsHole hole at from to =\n    ((hole.offset < 2 ^ 31) × (hole.slot < 2 ^ 31)) × FillsHoleCode hole at from to\n',
                              'FillsHole hole = FillsHoleCode hole\n'),
                 'Forms': ('Unwritten _ _ _ = ⊥\n', 'Unwritten = Refuse\n')}.items():
        if a == m:
            assert t.count(b[0]) == 1, m; t = t.replace(*b)
            if m == 'Forms': t = t.replace('RefersToLabel, WithLabel,', 'Refuse, RefersToLabel, WithLabel,', 1)
    files['listing', m + '.antt'] = (t, 'runtime specs')

LIC = '-- Copyright 2026 Anthropic PBC\n-- SPDX-License-Identifier: Apache-2.0\n\n'
def lib(mods): return LIC + ''.join(f'pub mod {m}\n' for m in mods)
names = {'RattleMini': 'mini', 'RattleMiniProof': 'mini_proof', 'A64': 'a64_model', 'X86': 'a64_linux_chip', 'X86User': 'a64_linux_user', 'A64Native': 'a64_native', 'A64Processor': 'a64_processor', 'A64Small': 'a64_small', 'VirtualTheory': 'virtual_theory'}
def renamed(t):
    t = re.sub(r'(^|[^A-Za-z0-9_.])RattleListing\.', r'\1Rattle.mini.specs.Listing.', t, flags=re.M)
    for a, b in names.items():
        if not re.search(r'^\s*use \S+ as %s\s*$' % a, t, flags=re.M):
            t = re.sub(r'(^|[^A-Za-z0-9_.])%s\.' % a, r'\1Rattle.%s.specs.' % b, t, flags=re.M)
    return t

out = {}
P = A + '/proofs'
# The modules about cat: a crate of their own over mini_proof.
CAT = ['CatBytes', 'CatGoals', 'CatInstance', 'CatTie', 'CatWhole', 'FramesValid', 'Index', 'InstanceSource', 'Mounted']
for (part, path), (t, _) in files.items():
    crate = 'mini_proof' if part == 'proof' else 'mini'
    below = 'Listing/' + path if part == 'listing' else path
    if part == 'proof' and path[:-5] in CAT: crate = 'mini_cat'
    t = re.sub(r'(^|[^A-Za-z0-9_.])RattleMiniProof\.(%s)\b' % '|'.join(CAT), r'\1Rattle.mini_cat.specs.\2', t, flags=re.M)
    out[f'{P}/{crate}/specs/{below}'] = renamed(t)
out[f'{P}/mini/specs/Listing.antt'] = lib(sorted(p[:-5] for (part, p) in files if part == 'listing' and '/' not in p))
out[f'{P}/mini/specs/Lib.antt'] += 'pub mod Listing\n'

# The proof crate has only what its two theorems are made of: the modules that Theorem and Cat reach by name, and the
# headers over them. The rest are mirrored files that nothing here uses, and some don't check over arm64.
def prune(crate, roots):
    top = f'{P}/{crate}/specs/'
    mods = {p[len(top):-5].replace('/', '.'): p for p in out if p.startswith(top) and p != top + 'Lib.antt'}
    seen, todo = set(), list(roots)
    while todo:
        m = todo.pop()
        if m in seen or m not in mods: continue
        seen.add(m)
        for x in re.findall(r'Rattle\.%s\.specs\.([A-Za-z0-9_.]+)' % crate, re.sub(r'--.*', '', out[mods[m]])):
            parts = x.rstrip('.').split('.')
            todo += next((['.'.join(parts[:i])] for i in range(len(parts), 0, -1) if '.'.join(parts[:i]) in mods), [])
    keep = {'.'.join(m.split('.')[:i]) for m in seen for i in range(1, len(m.split('.')) + 1)}
    for m, p in mods.items():
        if m not in keep: del out[p]
    for p in list(out):
        if not p.startswith(top): continue
        here = '' if p == top + 'Lib.antt' else p[len(top):-5].replace('/', '.') + '.'
        out[p] = re.sub(r'(?m)^pub mod (\S+)\n', lambda g: g[0] if here + g[1] in keep else '', out[p])
    print(crate, 'left out:', ' '.join(sorted(set(mods) - keep)), file=sys.stderr)
# What mini_cat takes from mini_proof has to stay in it.
taken = {x for p, t in out.items() if p.startswith(f'{P}/mini_cat/') for x in re.findall(r'Rattle\.mini_proof\.specs\.([A-Za-z0-9_.]+)', t)}
taken = [next(m for m in ('.'.join(x.rstrip('.').split('.')[:i]) for i in range(len(x.split('.')), 0, -1)) if f'{P}/mini_proof/specs/' + m.replace('.', '/') + '.antt' in out) for x in sorted(taken)]
prune('mini_proof', ['Theorem', 'Cat', *taken])
out[f'{P}/mini_cat/specs/Lib.antt'] = lib(CAT)

def build(name, deps, why):
    return f'''# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

load("//bazel:rules.bzl", "rattle_library")
load("//tests:defs.bzl", "theorem_test")

# {why}. Written by bootstrap/aarch64/mini/packages.py; run with `--define=a64_logic=on --define=a64_assembler=on`.
rattle_library(
    name = "{name}",
    proves_on_build = False,
    const_eval = True,
    logic = "//compiler:backend_logic",
    tags = ["manual"],
    threads = 8,
    deps = [
''' + ''.join(f'        "{d}",\n' for d in sorted(deps)) + '    ],\n)\n' + f'''
theorem_test(
    name = "{name}_test",
    size = "small",
    crate = ":{name}",
    tags = ["manual"],
)
'''

deps = ['//compiler/backend/x86/assembler', '//compiler/backend/aarch64/assembler:a64_assembler', '//compiler/base', '//compiler/limits',
        '//compiler/backend/link', '//compiler/backend/object', '//compiler/backend/runtime', '//compiler/backend/codegen/baseline/refinement:x64_refinement', '//library/std']
more = ['//compiler/backend/aarch64/proofs/mini', '//compiler/backend/x86/assembler/theory:assembler_theory', '//compiler/backend/aarch64/proofs/a64_linux_chip',
        '//compiler/backend/aarch64/proofs/a64_linux_user', '//compiler/backend/refinement/x86:x86_processor', '//compiler/backend/runtime/theory:runtime_theory', '//compiler/backend/refinement/linux:linux',
        *['//compiler/backend/aarch64/proofs/' + c for c in ('a64_model', 'a64_native', 'a64_processor', 'a64_small', 'virtual_theory', 'x64_linking')]]
cat = deps + more + ['//compiler/backend/aarch64/proofs/mini_proof', '//compiler/encoding', '//compiler/backend/aarch64/proofs/codegen']
for name, d, why in (('mini', deps, "bootstrap/backend with arm64's overlays, over the arm64 twins"), ('mini_proof', deps + more, 'bootstrap/proof with its overlays, on top of mini'),
                     ('mini_cat', cat, 'the modules of bootstrap/aarch64/proof that are about cat, on top of mini_proof')):
    out[f'{P}/{name}/BUILD.bazel'] = build(name, d, why)
    out[f'{P}/{name}/src/lib.rt'] = f'// Copyright 2026 Anthropic PBC\n// SPDX-License-Identifier: Apache-2.0\n\n//! {why}, as a crate\'s specs. It has no code.\n'

if sys.argv[1:] == ['--check']:
    have = [p for c in ('mini', 'mini_proof', 'mini_cat') for p in tree(f'{P}/{c}')]
    bad = [p for p in have if p not in out] + [p for p, t in sorted(out.items()) if p not in have or show(p) != t]
    for p in bad: print('differs from packages.py:', p)
    print(len(out), 'generated files,', len(bad), 'differ')
    sys.exit(1 if bad else 0)
for p in (p for c in ('mini', 'mini_proof', 'mini_cat') for p in tree(f'{P}/{c}')):
    if p not in out: os.remove(os.path.join(ROOT, p))
for p, t in out.items():
    os.makedirs(os.path.dirname(os.path.join(ROOT, p)), exist_ok=True)
    open(os.path.join(ROOT, p), 'w').write(t)
