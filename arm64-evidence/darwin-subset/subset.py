#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Write map.tsv: where each constructor of the Darwin model is encoded, decoded and run, here and there.

usage: subset.py PEER [--write]    PEER is the checkout that fetch.sh makes. Without --write, map.tsv has to be as computed

The lines are looked up in the sources, so a constructor with no clause in one of them stops the script.
"""
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
BACKEND = ROOT / "rattle/compiler/backend/aarch64"
ENCODING = BACKEND / "assembler/specs/Encoding.antt"
INSN = BACKEND / "model/a64/src/Insn"

# The constructor, its assembly, the bits that are fixed (mask, value), and in A64 the clause of `encode_word` or
# `relative`, the file and function that decode it, and the clause of `exec`.
ROWS = [
    ("Movz", "movz Xd, #imm16, lsl #16*hw", 0xFF800000, 0xD2800000, "(MovZero ", "Int", "decode_move_wide", "(MovZero "),
    ("Movk", "movk Xd, #imm16, lsl #16*hw", 0xFF800000, 0xF2800000, "(MovKeep ", "Int", "decode_move_wide", "(MovKeep "),
    ("AddImm", "add Xd|SP, Xn|SP, #imm12{, lsl #12}", 0xFF800000, 0x91000000, "(AluImm ", "Int", "decode_add_sub_immediate", "(AluImm "),
    ("SubImm", "sub Xd|SP, Xn|SP, #imm12{, lsl #12}", 0xFF800000, 0xD1000000, "(AluImm ", "Int", "decode_add_sub_immediate", "(AluImm "),
    ("AddReg", "add Xd, Xn, Xm", 0xFFE0FC00, 0x8B000000, "(Alu ", "Int", "decode_add_sub", "(Alu "),
    ("SubReg", "sub Xd, Xn, Xm", 0xFFE0FC00, 0xCB000000, "(Alu ", "Int", "decode_add_sub", "(Alu "),
    ("SubsReg", "subs Xd, Xn, Xm", 0xFFE0FC00, 0xEB000000, "(Alu ", "Int", "decode_add_sub", "(Alu "),
    ("Mul", "mul Xd, Xn, Xm", 0xFFE0FC00, 0x9B007C00, "(Mul ", "Int", "decode_three_source", "(Mul "),
    ("AndReg", "and Xd, Xn, Xm", 0xFFE0FC00, 0x8A000000, "(Alu ", "Int", "decode_logic", "(Alu "),
    ("OrrReg", "orr Xd, Xn, Xm", 0xFFE0FC00, 0xAA000000, "(Alu ", "Int", "decode_logic", "(Alu "),
    ("EorReg", "eor Xd, Xn, Xm", 0xFFE0FC00, 0xCA000000, "(Alu ", "Int", "decode_logic", "(Alu "),
    ("Ldr64", "ldr Xt, [Xn|SP, #8*imm12]", 0xFFC00000, 0xF9400000, "(Load ", "Mem", "immediate", "(Load "),
    ("Str64", "str Xt, [Xn|SP, #8*imm12]", 0xFFC00000, 0xF9000000, "(Store ", "Mem", "immediate", "(Store "),
    ("Ldrb", "ldrb Wt, [Xn|SP, #imm12]", 0xFFC00000, 0x39400000, "(Load ", "Mem", "immediate", "(Load "),
    ("Strb", "strb Wt, [Xn|SP, #imm12]", 0xFFC00000, 0x39000000, "(Store ", "Mem", "immediate", "(Store "),
    ("Stp64", "stp Xt1, Xt2, [Xn|SP, #8*simm7]", 0xFFC00000, 0xA9000000, "(StorePair ", "Mem", "pair_word", "(StorePair "),
    ("Ldp64", "ldp Xt1, Xt2, [Xn|SP, #8*simm7]", 0xFFC00000, 0xA9400000, "(LoadPair ", "Mem", "pair_word", "(LoadPair "),
    ("Adrp", "adrp Xd, #4096*simm21", 0x9F000000, 0x90000000, "(LoadPage ", "Branch", "decode_address", "(Relative (LoadPage "),
    ("B", "b #4*simm26", 0xFC000000, 0x14000000, "Branch ", "Branch", "decode_branch", "(Relative Branch "),
    ("BCond", "b.cond #4*simm19", 0xFF000010, 0x54000000, "(BranchIf ", "Branch", "decode_if", "(Relative (BranchIf "),
    ("Cbz", "cbz Xt, #4*simm19", 0xFF000000, 0xB4000000, "(BranchIfZero ", "Branch", "decode_branch", "(Relative (BranchIfZero "),
    ("Cbnz", "cbnz Xt, #4*simm19", 0xFF000000, 0xB5000000, "(BranchIfNonzero ", "Branch", "decode_branch", "(Relative (BranchIfNonzero "),
    ("Bl", "bl #4*simm26", 0xFC000000, 0x94000000, "BranchLink ", "Branch", "decode_branch", "(Relative BranchLink "),
    ("Blr", "blr Xn", 0xFFFFFC1F, 0xD63F0000, "(CallIndirect ", "Branch", "decode_indirect", "(CallIndirect "),
    ("Ret", "ret", 0xFFFFFFFF, 0xD65F03C0, "Ret ", "Branch", "decode_indirect", "Ret "),
    ("Nop", "nop", 0xFFFFFFFF, 0xD503201F, "Nop ", "Branch", "decode_system", "Nop "),
]
HEADER = ("darwin", "assembly", "mask", "value", "line of Encode.antt", "of Decode.antt", "of Semantics.antt",
          "a64", "line of Encoding.antt", "a64 decode", "a64 exec")
RELATIVE = {"Adrp", "B", "BCond", "Cbz", "Cbnz", "Bl"}


def constructor(word):
    """The constructor of the Darwin model that a word is, or None. `b.nv` has no condition there."""
    for name, _, mask, value, *_ in ROWS:
        if word & mask == value:
            return None if name == "BCond" and word & 15 == 15 else name
    return None


def find(lines, pattern, what):
    hits = [n for n, line in enumerate(lines, 1) if re.search(pattern, line)]
    if not hits:
        raise SystemExit(f"no {what}")
    return hits[0]


def table(peer):
    darwin = {name: (peer / f"arm64-model/antt/Arm64/{name}.antt").read_text().splitlines()
              for name in ("Insn", "Encode", "Decode", "Semantics")}
    start = find(darwin["Insn"], r"^pub data Insn ", "Insn")
    names = []
    for line in darwin["Insn"][start:]:
        if line and not line.startswith(" "):
            break
        names += re.findall(r"^  (\w+) : ", line)
    if names != [row[0] for row in ROWS]:
        raise SystemExit(f"the constructors differ: {set(names) ^ {row[0] for row in ROWS}}")
    encoding = ENCODING.read_text().splitlines()
    ours = (HERE / "src/Map.antt").read_text()
    out = [HEADER]
    for name, asm, mask, value, word, group, decoder, run in ROWS:
        insn = rf"Insn\.{name}\b"
        source = (INSN / f"{group}.antt").read_text().splitlines()
        function = "relative" if name in RELATIVE else "encode_word"
        mapped = re.search(rf"^ours \(?{insn}.*?=(.*?)(?=^ours|\Z)", ours, re.M | re.S)
        if not mapped:
            raise SystemExit(f"Map.antt has no {name}")
        a64 = " ".join(mapped[1].split())
        a64 = re.sub(r"\((?:zero_)?register_of (\w+)\)", r"\1", a64)
        a64 = re.sub(r"^some \((.*)\)$|^some ", r"\1", a64)
        out.append((
            name, asm, f"{mask:08x}", f"{value:08x}",
            find(darwin["Encode"], rf"^encode \(?{insn}", f"encode {name}"),
            find(darwin["Decode"], insn, f"decode {name}"),
            find(darwin["Semantics"], rf"^step_insn \(?{insn}", f"step {name}"),
            a64,
            find(encoding, rf"^{function} {re.escape(word)}", f"word {name}"),
            f"{group}.antt:{find(source, rf'^{decoder} ', decoder)} {decoder}",
            f"{group}.antt:{find(source, rf'^exec {re.escape(run)}', 'exec ' + name)}"))
    return "".join("\t".join(map(str, row)) + "\n" for row in out)


if __name__ == "__main__":
    text = table(Path(sys.argv[1]).resolve())
    path = HERE / "map.tsv"
    if "--write" in sys.argv:
        path.write_text(text)
    elif path.read_text() != text:
        raise SystemExit("map.tsv is not what the sources say")
    print(f"{len(ROWS)} constructors, each with an encoder, a decoder and a step rule in both models")
