#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Generate one closed AnTT equality per compiler input for each operation."""
from pathlib import Path
import re
import sys

FORMS = set("movz movk addi subi add sub subs mul and orr eor ldr str ldrb strb stp ldp "
            "adrp b beq cbz cbnz bl blr ret nop".split())


def vectors(path):
    rows = []
    for line in path.read_text().splitlines():
        name, word, expr = line.split('\t')
        if not (re.fullmatch(r'[a-z]+[0-9]+', name) and re.fullmatch(r'[0-9a-f]{8}', word)
                and re.fullmatch(r'[a-zA-Z0-9() {};=]+', expr)):
            raise ValueError(f'bad input {line}')
        rows.append((name, int(word, 16), expr))
    if len(rows) != 250 or any(len(set(col)) != 250 for col in zip(*rows)):
        raise ValueError('expected 250 distinct names, encodings and instructions')
    if {name.rstrip('0123456789') for name, _, _ in rows} != FORMS:
        raise ValueError('expected all 26 instruction families')
    return rows


def generate(rows, mode):
    if mode == "Mutated":
        name, bits, expr = rows[0]
        rows = [(name, bits ^ 1, expr)]
    inverse = mode == "Roundtrip"
    names = sorted(set(re.findall(r'\b[A-Z][A-Za-z0-9]*', ' '.join(r[2] for r in rows))))
    print("from Rattle.a64_assembler.specs.Instructions use " + ", ".join(names))
    unfold = "encode encode_word"
    if mode != "Mutated":
        unfold += " access scaled unscaled pair pair_offset relative"
        print("from RattleIntegers.Integer use pos")
        print("from std.Bool use true, false")
    print("from Rattle.a64_assembler.specs.Encoding use " + ", ".join(unfold.split()) +
          ("" if inverse else ", word"))
    if inverse:
        print("from RattleMiniProof.Readback use read")
        print("from std.Option use some")
        unfold += " A64.Insn.Atomic.first"
    print("from std.Path use refl, ◌≡◌")
    for name, bits, expr in rows:
        lhs = f"encode ({expr})"
        goal = f"read ({lhs}) ≡ some ({expr})" if inverse else f"{lhs} ≡ word 0x{bits:08X}"
        print(f"\npub check_{name} : {goal}\nunfolding {unfold}\ncheck_{name} = refl")


if __name__ == '__main__':
    source = vectors(Path(sys.argv[1]))
    if sys.argv[2] not in ('Encode', 'Roundtrip', 'Mutated'):
        raise SystemExit('operation must be Encode, Roundtrip or Mutated')
    generate(source, sys.argv[2])
