# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# onelib.py: run in rattle/ after the mounts and the overlay.
# 1. A library that exists for x86-64 and for AArch64 is mounted from AArch64's folder everywhere, so that one name means one text.
# 2. bootstrap/{backend,proof} mount the crates and libraries that their files name.
import json, os, re, subprocess
files = subprocess.run("find . -name antt-project.json -not -path './antt/*'", shell=True, capture_output=True, text=True).stdout.split()
P, at = {}, {}
for f in files:
    try: P[f] = json.load(open(f))
    except Exception: continue
    at.setdefault(P[f].get('name'), []).append(os.path.dirname(f))
arm = {n: p[0] for n, ps in at.items() if len(ps) > 1 for p in [[x for x in ps if '/aarch64/' in x and '/view/' not in x]] if len(p) == 1}
n = 0
for f, d in P.items():
    here, new = os.path.dirname(f), {}
    for k, v in d.get('mounts', {}).items():
        w = v.replace('build/mounts-proofs/', 'build/mounts/')
        try: name = json.load(open(os.path.join(here, w, 'antt-project.json'))).get('name')
        except Exception: name = None
        if name in arm: w = os.path.relpath(arm[name], here)
        new[k] = w; n += w != v
    if here in ('./bootstrap/backend', './bootstrap/proof'):
        text = subprocess.run("find src -name '*.antt' -exec cat {} +", shell=True, cwd=here, capture_output=True, text=True).stdout
        for crate in sorted(set(re.findall(r'\bRattle\.([a-z0-9_]+)\.', text))):
            if 'Rattle.' + crate not in new and os.path.isdir('build/mounts/' + crate): new['Rattle.' + crate] = '../../build/mounts/' + crate; print(here, '+', crate)
        for lib in sorted(set(re.findall(r'(?m)^\s*(?:pub )?(?:from|use) ([A-Z][A-Za-z0-9]+)\.', text))):
            if lib in new or lib == d['name'] or lib == 'Prim': continue
            p = [arm[lib]] if lib in arm else at.get(lib, [])
            if len(p) == 1: new[lib] = os.path.relpath(p[0], here); print(here, '+', lib)
            else: print(here, 'names', lib, 'which is', len(p), 'libraries')
    if new != d.get('mounts', {}): d['mounts'] = new; json.dump(d, open(f + '.new', 'w'), indent=2); os.replace(f + '.new', f)
print('one library per name:', ' '.join(sorted(arm)), n, 'mounts changed')
