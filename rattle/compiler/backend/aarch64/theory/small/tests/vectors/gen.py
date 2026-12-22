#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""gen.py VECTORS PROJECT CLASSES [LIMIT]: writes an AnTT project that runs the small machine on the hardware
vectors of `model/tests/vectors`. SMALL, the small machine's folder, is in the environment.

For each vector that the processor ran to the end (`ok`), the project has
  - a `summary` of what the small machine makes of the vector's state, which `compare.py` checks against
    what the processor did,
  - the claim `MayGive64 inst state result`, where the instruction takes a result, with the processor's
    result, and a proof of it, and
  - the claim `CanExecute64 inst next state`, with a proof of it.
AnTT refuses a claim that is false.
"""
import json, os, pickle, re, sys

VEC, OUT, CLASSES = sys.argv[1], sys.argv[2], sys.argv[3].split(',')
LIMIT = int(sys.argv[4]) if len(sys.argv) > 4 else 10**9
SMALL = os.environ['SMALL']

MEM_BASE = 0x300000001000
SP_DEFAULT = 0x300000001080


def parse_state(text):
    return {k: int(v, 16) for k, v in (p.split('=') for p in text.split())}


def rows(cls):
    n = 0
    with open(os.path.join(VEC, cls + '.tsv')) as f:
        for line in f:
            if line.startswith('#') or not line.strip():
                continue
            c = line.rstrip('\n').split('\t')
            yield dict(id=c[0], cls=c[1], inst=c[2], asm=c[3], word=c[4], inp=parse_state(c[5]), memin=c[6],
                       out=parse_state(c[7]), memout=c[8], end=c[9])
            n += 1
            if n >= LIMIT:
                return


# A provenance for each setting of the flags that an instruction of ours can leave. The other seven
# settings (V alone, Z with V, N with C and V, and the ones with N and Z) no instruction makes.
PROV = {
    0: 'added 64 1 1 0',
    2: 'compared 6 5',
    3: 'compared_floats (Ieee.nan false true 0) (Ieee.fin false 1 (pos 0))',
    4: 'masked 64 0',
    6: 'compared 5 5',
    7: 'added 64 9223372036854775808 9223372036854775808 0',
    8: 'masked 64 9223372036854775808',
    9: 'added 64 9223372036854775807 1 0',
    10: 'compared 9223372036854775809 1',
}


def reads_flags(inst):
    return bool(re.match(r'(Alu|Alu32|AluImm|AluImm32|AluShifted) (AddCarry|AddCarryFlags|SubBorrow|SubBorrowFlags) ', inst)
                or inst.startswith('Set ') or inst.startswith('Select ') or inst.startswith('Relative (BranchIf '))


def first_register(inst, kind):
    m = re.search(r'\b(%s)(\d+)\b' % kind, inst)
    return int(m.group(2)) if m else None


NEEDS_RESULT_X = re.compile(r'^(Bits|BitsOn32) ')
NEEDS_RESULT_V = re.compile(r'^(Float (?!FAbs|FNegate)|FloatMulAdd |IntToFloat |IntToFloat32 |FloatToFloat )')


def result_of(r):
    """The result that the instruction takes: the processor's, from the destination."""
    inst = r['inst']
    if NEEDS_RESULT_X.match(inst):
        d = first_register(inst, 'X')
        return r['out'].get('x%d' % d, r['inp'].get('x%d' % d, 0))
    if NEEDS_RESULT_V.match(inst):
        d = first_register(inst, 'V')
        return r['out'].get('v%d' % d, r['inp'].get('v%d' % d, 0)) % 2**64
    return 0


def pairs(d, kind):
    out = []
    for k, v in d.items():
        m = re.fullmatch(kind + r'(\d+)', k)
        if m:
            out += [int(m.group(1)), v]
    return out


def lst(xs):
    return '[ %s ]' % ', '.join(map(str, xs)) if xs else '[]'


def may_text(i, r, state_text, res):
    inst = r['inst']
    if NEEDS_RESULT_X.match(inst):
        proof = 'refl'
    elif NEEDS_RESULT_V.match(inst):
        proof = '(omega, refl)'
    else:
        return ''
    return 'may_%d : MayGive64 (%s) %s %d\nunfolding count_leading_zeros reverse_bits reverse_bytes lookup\nmay_%d = %s' % (
        i, inst, state_text, res, i, proof)


def can_proof(inst):
    """A proof of `CanExecute64`, by what the instruction needs."""
    t = re.sub(r'[(){}=;]', ' ', inst).split()
    op = t[0]
    m = re.search(r'base = (\w+)', inst)
    base = m.group(1) if m else None
    stack = 'refl' if base == 'Sp' else 'tt'
    if op in ('Load', 'LoadSigned', 'LoadIndexed', 'Store', 'StoreIndexed', 'LoadFp', 'LoadFpIndexed', 'StoreFp',
              'StoreFpIndexed', 'LoadVector', 'StoreVector'):
        return stack
    if op in ('LoadAcquire', 'StoreRelease', 'Atomic'):
        return '(%s, refl)' % stack
    neq = '(λ e. absurd omega)'
    if op in ('LoadPair', 'StorePair'):
        wb = 'tt' if t[1] == 'Offset' or base == 'Sp' else '(%s, %s)' % (neq, neq)
        return '(%s, (%s, %s))' % (stack, neq, wb) if op == 'LoadPair' else '(%s, %s)' % (stack, wb)
    if op in ('Set', 'Select'):
        return 'refl'
    if re.match(r'(Alu|Alu32|AluImm|AluImm32|AluShifted) (AddCarry|AddCarryFlags|SubBorrow|SubBorrowFlags) ', inst):
        return 'refl'
    if op == 'Relative':
        if t[1] == 'BranchIf':
            return '((omega, refl), refl)'
        if t[1] in ('Branch', 'BranchLink', 'BranchIfZero', 'BranchIfNonzero'):
            return '(omega, refl)'
        return 'tt'
    if op in ('CallIndirect', 'JumpIndirect', 'Ret'):
        return '(omega, refl)'
    return 'tt'


WIDTH = {'Bits8': 1, 'Bits16': 2, 'Bits32': 4, 'Bits64': 8}
skipped = {}


def register_value(inp, name):
    return inp.get('sp', SP_DEFAULT) if name == 'Sp' else inp.get('x' + name[1:], 0)


def known_to_fail(r):
    """Why CanExecute64 is false of a vector that the processor ran, if it is: these are meant."""
    inst, inp = r['inst'], r['inp']
    t = re.sub(r'[(){}=;]', ' ', inst).split()
    if t[0] in ('Atomic', 'LoadAcquire', 'StoreRelease'):
        base = re.search(r'base (\w+)', ' '.join(t)).group(1)
        off = re.search(r'offset (pos|negsuc) (\d+)', inst)
        n = 0 if off is None else (int(off.group(2)) if off.group(1) == 'pos' else -int(off.group(2)) - 1)
        width = WIDTH[t[2] if t[0] == 'Atomic' else t[1]]
        if (register_value(inp, base) + n) % 2**64 % width:
            return 'an atomic, acquire or release access that is not naturally aligned (LSE2 runs it)'
    if t[0] in ('CallIndirect', 'JumpIndirect', 'Ret'):
        target = inp.get('x30', 0) if t[0] == 'Ret' else register_value(inp, t[1])
        if target >= 2**48:
            return 'a branch to a target of 2 ^ 48 or more (the processor ignores its top byte)'
    return None


def case_text(i, r):
    inp = r['inp']
    nz = inp.get('nzcv', 0)
    if nz in PROV:
        prov = PROV[nz]
    elif reads_flags(r['inst']):
        return None
    else:
        prov = 'unknown_flags'
    regs = pairs(inp, 'x') + [31, inp.get('sp', SP_DEFAULT)]
    vecs = pairs(inp, 'v')
    mem = []
    if r['memin'] != '-':
        addr, hexb = r['memin'].split(':')
        assert int(addr, 16) == MEM_BASE
        mem = list(bytes.fromhex(hexb))
    next_ = inp['pc'] + 4
    res = result_of(r)
    state_text = '(initial %s %s %d (%s) %s)' % (lst(regs), lst(vecs), inp.get('tpidr', 0), prov, lst(mem))
    can = ''
    why = known_to_fail(r)
    if why:
        skipped[why] = skipped.get(why, 0) + 1
    elif not re.match(r'(Syscall|Undefined|Breakpoint)', r['inst']):
        can = 'can_%d : CanExecute64 (%s) %d %s\nunfolding lookup sign_extend\ncan_%d = %s' % (
            i, r['inst'], next_, state_text, i, can_proof(r['inst']))
    return ('summary %d (%s) %d %d %s' % (i, r['inst'], next_, res, state_text), may_text(i, r, state_text, res), can)


def main():
    os.makedirs(os.path.join(OUT, 'src'), exist_ok=True)
    j = json.load(open(os.path.join(SMALL, 'antt-project.json')))
    j['name'] = 'A64SmallVectors'
    j['mounts'] = {k: os.path.normpath(os.path.join(SMALL, v)) for k, v in j['mounts'].items()}
    j['mounts']['A64Small'] = SMALL
    json.dump(j, open(os.path.join(OUT, 'antt-project.json'), 'w'), indent=2)
    # Every name of `Instruction`, for the instructions that the vectors write out.
    spec = open(os.path.join(SMALL, '..', '..', 'assembler', 'specs', 'Instructions.antt')).read()
    items = sorted({re.sub(r'.* as ', '', x).strip() for x in spec.split(' use\n', 1)[1].replace('\n', ' ').split(',')} - {''})
    open(os.path.join(OUT, 'src', 'Harness.antt'), 'w').write(open(os.path.join(SMALL, 'tests', 'vectors', 'Harness.antt')).read())
    kept, cases = [], {}
    for cls in CLASSES:
        cases[cls] = []
        for r in rows(cls):
            if r['end'] != 'ok':
                continue
            t = case_text(len(kept), r)
            if t is None:
                continue
            kept.append((cls, r))
            cases[cls].append(t)
    mods = []
    for cls in CLASSES:
        text = ['-- generated by gen.py',
                'from A64Small.Flags64 use added, compared, compared_floats, masked, unknown_flags',
                'from A64Small.Machine64 use CanExecute64, MayGive64, reverse_bits, reverse_bytes',
                'from A64SmallVectors.Harness use initial, lookup, summary',
                'from Prim.Native.Nat use ℕ',
                'from Rattle.a64_assembler.specs.Instructions use ' + ', '.join(items),
                'from RattleLemmas.Bits use count_leading_zeros',
                'from Rattle.a64_assembler.specs.Loaded use sign_extend',
                'use RattleIeee.Float as Ieee',
                'from RattleIntegers.Integer use negsuc, pos',
                'from std.Bool use false, true', 'from std.Path use refl', 'from std.List use List, [], ◌∷◌', '',
                'pub results : List (List ℕ)', 'results = [']
        text += ['  ' + c[0] + (',' if k + 1 < len(cases[cls]) else '') for k, c in enumerate(cases[cls])]
        text += [']', '']
        text += [c[1] + '\n' for c in cases[cls] if c[1]]
        text += [c[2] + '\n' for c in cases[cls] if c[2]]
        name = 'C' + cls.capitalize()
        open(os.path.join(OUT, 'src', name + '.antt'), 'w').write('\n'.join(text) + '\n')
        mods.append(name)
    open(os.path.join(OUT, 'src', 'Lib.antt'), 'w').write('pub mod Harness\n' + ''.join('pub mod %s\n' % m for m in mods))
    pickle.dump(kept, open(os.path.join(OUT, 'rows.pickle'), 'wb'))
    print('wrote %d cases' % len(kept))
    for why, n in sorted(skipped.items()):
        print('  no claim of CanExecute64 for %d vectors of %s' % (n, why))


main()
