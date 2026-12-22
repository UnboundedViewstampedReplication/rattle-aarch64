#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""compare.py ROWS CLASS NF-OUTPUT: compares what the small machine made of each vector with what the
processor did: the registers, the vector registers, `TPIDR_EL0`, the 256 bytes of memory, where control
goes, the flags, and the size and the kind of the access."""
import collections, pickle, re, sys

MEM_BASE = 0x300000001000
SP_DEFAULT = 0x300000001080
L = 4 + 3 + 32 + 24 + 24 + 1 + 256  # the length of a `summary` in `Harness.antt`

rows = pickle.load(open(sys.argv[1], 'rb'))
cls = sys.argv[2]
text = open(sys.argv[3]).read()
nums = [int(x) for x in re.findall(r'\b\d+\b', '\n'.join(l for l in text.splitlines() if not l.startswith('src/')))]
mine = [r for c, r in rows if c == cls]
assert len(nums) == L * len(mine), 'the machine made %d numbers for %d cases: %s' % (len(nums), len(mine), text[:300])

WIDTH = {'Bits8': 1, 'Bits16': 2, 'Bits32': 4, 'Bits64': 8}
PREC = {'Single': 4, 'Double': 8}


def expected_access(inst):
    t = inst.split()
    op = t[0]
    if op in ('Load', 'LoadSigned', 'LoadIndexed', 'LoadAcquire'): return (1, WIDTH[t[1]])
    if op in ('Store', 'StoreIndexed', 'StoreRelease'): return (2, WIDTH[t[1]])
    if op == 'LoadPair': return (1, 16)
    if op == 'StorePair': return (2, 16)
    if op in ('LoadFp', 'LoadFpIndexed'): return (1, PREC[t[1]])
    if op in ('StoreFp', 'StoreFpIndexed'): return (2, PREC[t[1]])
    if op == 'LoadVector': return (1, 16)
    if op == 'StoreVector': return (2, 16)
    if op == 'Atomic': return (3, WIDTH[t[2]])
    return (0, 0)


def sets_flags(inst):
    return bool(re.match(r'(Alu|Alu32|AluImm|AluImm32|AluShifted) (AddFlags|AddCarryFlags|SubFlags|SubBorrowFlags|AndFlags) ', inst)
                or inst.startswith('FloatCompare '))


PROV = {0, 2, 3, 4, 6, 7, 8, 9, 10}  # the settings of the flags that gen.py can stand for

bad = collections.Counter()
examples = {}
excluded = 0
for k, r in enumerate(mine):
    c = nums[k * L:(k + 1) * L]
    cid, known, nzcv, dest, ak, ast, asz = c[:7]
    xs, vs, us, tp, mem = c[7:39], c[39:63], c[63:87], c[87], c[88:]
    inp, out = r['inp'], r['out']
    after = dict(inp)
    after.update(out)
    exp_x = [after.get('x%d' % j, 0) for j in range(31)] + [after.get('sp', SP_DEFAULT)]
    exp_v = [after.get('v%d' % j, 0) % 2**64 for j in list(range(8)) + list(range(16, 32))]
    exp_u = [after.get('v%d' % j, 0) // 2**64 for j in list(range(8)) + list(range(16, 32))]
    exp_tp = after.get('tpidr', 0)
    in_mem = exp_mem = [0] * 256
    if r['memin'] != '-':
        in_mem = list(bytes.fromhex(r['memin'].split(':')[1]))
        exp_mem = list(in_mem)
    if r['memout'] != '-':
        exp_mem = list(bytes.fromhex(r['memout'].split()[0].split(':')[-1]))
    inst = r['inst']
    toks = inst.replace('(', ' ').replace(')', ' ').split()
    keep = [toks[0]]
    for t in toks[1:3]:
        if re.fullmatch(r'[XV]\d+|Sp|\d+', t):
            break
        keep.append(t)
    form = ' '.join(keep)

    def fail(what, detail=''):
        bad[(form, what)] += 1
        examples.setdefault((form, what), (r['id'], inst, detail))

    if xs != exp_x:
        fail('x', 'x%d got %s want %s' % next((j, hex(a), hex(b)) for j, (a, b) in enumerate(zip(xs, exp_x)) if a != b))
    if vs != exp_v:
        fail('v', 'v%d got %s want %s' % next((j, hex(a), hex(b)) for j, (a, b) in enumerate(zip(vs, exp_v)) if a != b))
    if us != exp_u:
        fail('v high', 'v%d got %s want %s' % next((j, hex(a), hex(b)) for j, (a, b) in enumerate(zip(us, exp_u)) if a != b))
    if tp != exp_tp:
        fail('tpidr')
    if mem != exp_mem:
        fail('memory', 'differs at %s' % [j for j in range(256) if mem[j] != exp_mem[j]][:8])
    if dest >= 2**48:
        excluded += 1  # `CanExecute64` needs a target below 2 ^ 48: the processor ignores the top byte, and the machine doesn't
    elif dest != after['pc']:
        fail('destination', 'got %x want %x' % (dest, after['pc']))
    exp_nz, nz_in = after.get('nzcv', 0), inp.get('nzcv', 0)
    if sets_flags(inst):
        if known != 1 or nzcv != exp_nz:
            fail('flags', 'known %d got %d want %d' % (known, nzcv, exp_nz))
    elif nz_in in PROV:
        if known != 1 or nzcv != exp_nz:
            fail('flags kept', 'known %d got %d want %d' % (known, nzcv, exp_nz))
    elif known != 0:
        fail('flags kept unknown')
    ek, es = expected_access(inst)
    if ak != ek or (ek and asz != es):
        fail('access kind/size', 'got %d %d want %d %d' % (ak, asz, ek, es))
    if ek:
        if not (MEM_BASE <= ast and ast + asz <= MEM_BASE + 256):
            fail('access window', hex(ast))
        else:
            changed = [j for j in range(256) if in_mem[j] != exp_mem[j]]
            if ek in (2, 3) and any(not (ast - MEM_BASE <= j < ast - MEM_BASE + asz) for j in changed):
                fail('access covers writes', 'changed %s access %d+%d' % (changed[:4], ast - MEM_BASE, asz))

print('%s: %d cases (%d with a target that CanExecute64 excludes), %d failures in %d forms' % (
    cls, len(mine), excluded, sum(bad.values()), len(set(f for f, _ in bad))))
for key, n in sorted(bad.items()):
    print('  %-40s %-18s %4d   e.g. %s' % (key[0], key[1], n, examples[key]))
sys.exit(1 if bad else 0)
