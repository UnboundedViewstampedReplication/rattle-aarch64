# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""final.py JOB FILES MODE CACHE...: lays mini's modules beside cat's caches and writes the core text of MODE's cases."""
import hashlib, os, re, subprocess, sys, time, resource
if sys.argv[1] == 'timed':
    t = time.time(); e = subprocess.run(sys.argv[2:]).returncode; u = resource.getrusage(resource.RUSAGE_CHILDREN)
    print(f'timed: {time.time()-t:.0f} s wall, {u.ru_utime+u.ru_stime:.0f} s cpu, {u.ru_maxrss/1e6:.2f} GB peak', flush=True); sys.exit(e if e >= 0 else 99)
P = 'RattleMiniProof.'
if sys.argv[1] == 'sha':  # the words as the checker prints them, in the order that its own text gives them
    out, files = sys.argv[2], sys.argv[3]
    body = {}
    for line in open(out, errors='replace'):
        m = re.match(r'(?:sealed )?"' + re.escape(P) + r'F0Pieces\.(disks|disk\d+(?:_\d+)*)(?:\.@unfolding)?" = (.*)', line)
        if m: body[m[1]] = m[2]
    seen = set()
    def words(n):  # a body names other lists, and then they are joined in the order of the text, or it is a list of numbers
        seen.add(n)
        refs = re.findall(r'"' + re.escape(P) + r'F0Pieces\.(disk\d+(?:_\d+)*)"', body[n])
        nums = re.findall(r'\\nat (\d+)', body[n])
        assert not (refs and nums), n
        return [w for r in refs for w in words(r)] if refs else [int(x) for x in nums]
    ws = words('disks')
    got = hashlib.sha256(b''.join(w.to_bytes(8, 'little') for w in ws)).hexdigest()
    data = open(files + '/cat.bytes', 'rb').read(); want = hashlib.sha256(data).hexdigest()
    print(f"the statement's words: {len(ws)} words, read from {len(seen)} lists from `disks` down, sha256 {got}")
    print(f'the file:              {len(data) // 8} words, sha256 {want}')
    sys.exit(0 if got == want else 1)
if sys.argv[1] == 'short':
    p = sys.argv[2]; lines = open(p, errors='replace').read().split('\n'); open(p, 'w').write('\n'.join(l[:1500] for l in lines)); sys.exit()
J, files, mode, caches = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]
cat = {}
for d in caches:
    for f in os.listdir(d):
        if f.endswith('.oantt'): cat[f] = os.path.join(d, f)
mini = [f for f in os.listdir(J + '/mini') if f.endswith('.oantt')]
def deps(p):
    d = []
    for l in open(p, 'rb'):
        if not l.startswith(b'--@'): break
        w = l.decode().split()
        if len(w) > 2 and w[1] in ('import', 'saw'): d.append(w[2])
        elif len(w) > 2 and w[1] == 'imports-written': d += w[2:]
    return d
own = [f[:-6] for f in mini if f not in cat]
G = {m: [x for x in deps(f'{J}/mini/{m}.oantt') if x != m] for m in own}
G = {m: [x for x in v if x in G] for m, v in G.items()}
L = {}
sys.setrecursionlimit(100000)
def level(m):
    if m not in L:
        L[m] = None; L[m] = 1 + max((level(x) or 0 for x in G[m]), default=-1)
    return L[m]
for m in G: level(m)
layers = [f'{J}/lay/{k:03d}' for k in range(max(L.values()) + 1)]
for d in layers: os.makedirs(d, exist_ok=True)
for m, k in L.items(): os.link(f'{J}/mini/{m}.oantt', f'{J}/lay/{k:03d}/{m}.oantt')
open(J + '/layers', 'w').write(''.join(d + '\n' for d in layers))
# Every sealed block of mini's modules and of the quoted crates: assuming its symbol only lets the kernel unfold it.
syms = set()
for name, path in [(f[:-6], f'{J}/mini/{f}') for f in mini] + [(f[:-6], p) for f, p in cat.items() if f.startswith('Quoted-')]:
    data = open(path, 'rb').read()
    syms.update(x.decode() for x in re.findall(re.escape((name + '.@{').encode()) + rb'[^}\x00-\x1f]*\}', data))
face = ' ∧ '.join('Υ "%s"' % n for n in sorted(syms))
print(f'mini modules beside cat\'s: {len(own)} in {len(layers)} layers; {len(syms)} symbols')
s = open(files + '/instance.core.antt').read()
args = re.search(r'(?m)^"Instance\.theorem" = "[^"]*meets_when_built" (.*) \(record \{\}\) \("Program\.theorem" \{0\}\)\s*$', s)[1]
# args: (limits) (crates) main claim
def split(a):
    out, depth, cur, quote = [], 0, '', False
    for c in a:
        if c == '"': quote = not quote
        if not quote:
            depth += c == '('; depth -= c == ')'
        if c == ' ' and depth == 0 and not quote:
            out.append(cur); cur = ''
        else: cur += c
    out.append(cur); return out
limits, crates, main, claim = split(args)
def q(n): return f'"{P}{n}"'
def refl(t, v): return f'"std.Path.refl" {{0}} {t} {v}'
count = len(re.findall(r'(?m)^unfoldable pub disk\d+ : ', open(files + '/F0Pieces.antt').read()))
def final(main, words):
    w = q('F0Pieces.' + words); m = f'{limits} {crates} {main}'
    same = refl(q('CatInstance.ProgramType'), f'({q("CatInstance.LinkedOf")} {limits} {crates})')
    plain = refl(q('CatGoals.Bool0'), q('CatGoals.yes'))
    made = f'{q("F0Final.made")} {m} {w} ({refl(chr(34)+"Prim.Native.Nat.ℕ"+chr(34), chr(40)+chr(92)+"nat "+str(count)+chr(41))}) ({refl("(" + chr(34) + "std.List.Defs.List" + chr(34) + " {0} " + q("F0Final.Words") + ")", "(" + q("F0Final.WantedWords") + " " + w + ")")})'
    return (f'{q("F0Final.Statement")} {m} {claim} {w}',
            f'{q("F0Final.final")} {m} {claim} {w} ({same}) ("Program.theorem" {{0}}) ({plain}) ({made})')
planted = f'(\\nat {int(re.search(r"[0-9]+", main)[0]) + 1})'
cases = {'record': {'final': final(main, 'disks')},
         'controls': {'piece': final(main, 'baddisks'), 'main': final(planted, 'disks'),
                      'dropped': (f'{q("F0Final.DroppedSame")} {limits} {crates} {main}',
                                  refl(q('CatInstance.ProgramType'), f'({q("CatInstance.LinkedOf")} {limits} {crates})'))}}
cases = {n: c for m, v in cases.items() if mode in (m, 'all') for n, c in v.items()}
for n, (kind, term) in cases.items():
    open(f'{J}/{n}.core.antt', 'w').write(f'"F0.final" : [{face}] → {kind}\n"F0.final" = λ [{face}]. {term}\n')
open(J + '/cases', 'w').write(''.join(n + '\n' for n in cases))
shows = ['F0.final', 'Program.theorem', P + 'F0Final.Statement', P + 'F0Pieces.disks'] if mode != 'controls' else []
if mode != 'controls':
    shows += [P + 'F0Pieces.' + x for x in re.findall(r'(?m)^unfoldable pub (disk\d+(?:_\d+)*) : ', open(files + '/F0Pieces.antt').read())]
open(J + '/shows', 'w').write(''.join(x + '\n' for x in shows))
