#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Alter the caller, its source, `add` or the stack that they get, and see what the checker says.

usage: wrong.py ANTT PROJECT    PROJECT is the folder that check.sh prepares, with the modules of ../src

A control passes if the checker refuses the declarations named here. The edits are made in a copy of the project.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "max"))
from controls import control


def word(old, new):
    """The word in the premise on the image and in its step."""
    return [(f") 0x{old:08X}\n", f") 0x{new:08X}\n"), (f"word = 0x{old:08X};", f"word = 0x{new:08X};")]


def move(old, new, source):
    """Another source for `mov x0, x1`."""
    return [*word(old, new), ("Alu Or X0 Zr X1", f"Alu Or X0 Zr X{source}"), ("I.bit_or X0 Zr X1", f"I.bit_or X0 Zr X{source}"),
            ("update held.registers.x 0 (x 1);", f"update held.registers.x 0 (x {source});"),
            ("small_after held.registers.x 0 (x 1)", f"small_after held.registers.x 0 (x {source})"),
            ("held.registers.x_small (s.registers.x_small 1)", f"held.registers.x_small (s.registers.x_small {source})"),
            ("(copied (x s 1) (s.registers.x_small 1))", f"(copied (x s {source}) (s.registers.x_small {source}))")]


# The caller's own number waits in X9, which a callee may change.
IN_X9 = [("X29, X30, Zr", "X29, X30, X9, Zr"), *word(0xAA0003F3, 0xAA0003E9),
         ("Alu Or X19 Zr X0", "Alu Or X9 Zr X0"), ("I.bit_or X19 Zr X0", "I.bit_or X9 Zr X0"),
         ("update saved.registers.x 19 (x 0);", "update saved.registers.x 9 (x 0);"),
         ("small_after saved.registers.x 19 (x 0)", "small_after saved.registers.x 9 (x 0)"),
         ("update (saved s).registers.x 19 v", "update (saved s).registers.x 9 v"),
         ("back.registers.x 19 ≡ s.registers.x 0", "back.registers.x 9 ≡ s.registers.x 0"),
         *word(0x8B130000, 0x8B090000), ("Fetches image n 0x8B130000", "Fetches image n 0x8B090000"),
         ("Alu Add X0 X0 X19", "Alu Add X0 X0 X9"), ("I.add X0 X0 X19", "I.add X0 X0 X9")]
RELOAD = "(record { base = Sp; offset = pos 16 })"
RELOAD_LOW = "(record { base = Sp; offset = pos 8 })"

# The module to check, the edits in each module, and what has to be refused.
CONTROLS = [
    ("nothing", "LinkedExample", {}, set()),
    ("the first number waits in X9 and not X19", "AddThreeCall",
     {"AddThree": IN_X9, "AddThreeCall": [("returned.saved 19 omega omega ∙ same_x 19",
                                           "returned.saved 9 omega omega ∙ same_x 9")]}, {"resumes"}),
    ("mov x0, x2 for the first argument", "AddThreeCall", {"AddThree": move(0xAA0103E0, 0xAA0203E0, 2)}, {"passes"}),
    ("x0 not set for the call", "AddThreeCall", {"AddThree": move(0xAA0103E0, 0xAA0003E0, 0)}, {"passes"}),
    ("ldr x19, [sp, #8] on the way out", "AddThree",
     {"AddThree": [*word(0xF9400BF3, 0xF94007F3), (f"Load Bits64 X19 {RELOAD}", f"Load Bits64 X19 {RELOAD_LOW}"),
                   (f"M.ldr Bits64 X19 {RELOAD}", f"M.ldr Bits64 X19 {RELOAD_LOW}")]}, {"step9", "leaves"}),
    ("16 bytes freed and not 32", "AddThree",
     {"AddThree": [*word(0xA8C27BFD, 0xA8C17BFD), ("LoadPair PostIndex X29 X30 (record { base = Sp; offset = pos 32 })",
                                                 "LoadPair PostIndex X29 X30 (record { base = Sp; offset = pos 16 })"),
                   ("M.ldp PostIndex X29 X30 (record { base = Sp; offset = pos 32 })",
                    "M.ldp PostIndex X29 X30 (record { base = Sp; offset = pos 16 })")]}, {"step10", "leaves"}),
    ("add x0, x0, x0 after the call", "AddThree",
     {"AddThree": [*word(0x8B130000, 0x8B000000), ("Fetches image n 0x8B130000", "Fetches image n 0x8B000000"),
                   ("Alu Add X0 X0 X19", "Alu Add X0 X0 X0"), ("I.add X0 X0 X19", "I.add X0 X0 X0")]}, {"step8", "leaves"}),
    ("add(a, b) in MIR", "AddThreeSource",
     {"AddThreeSource": [("[ Operand.copy 1, Operand.copy 2 ]", "[ Operand.copy 0, Operand.copy 1 ]")]}, {"means"}),
    ("- a in MIR", "AddThreeSource",
     {"AddThreeSource": [("BinaryOp.add Mode.wrapping", "BinaryOp.sub Mode.wrapping")]}, {"then_adds"}),
    ("16 bytes of stack for the caller", "Linked", {"Linked": [("(some 32) (cond", "(some 16) (cond")]}, {"each", "linked"}),
    ("a callee with 16 bytes of stack of its own", "Linked", {"Linked": [("(some 0) none", "(some 16) none")]},
     {"each", "linked"}),
    ("bl one word further", "LinkedExample", {"LinkedExample": [("0x05, 0x00, 0x00, 0x94", "0x06, 0x00, 0x00, 0x94")]},
     {"code"}),
    ("bl one word further, and its proof", "LinkedExample",
     {"LinkedExample": [("0x05, 0x00, 0x00, 0x94", "0x06, 0x00, 0x00, 0x94"),
                        ("0x05 0x00 0x00 0x94", "0x06 0x00 0x00 0x94"), ("distance = 5;", "distance = 6;")]}, {"code"}),
    ("one bit of the callee's add in the image", "LinkedExample",
     {"LinkedExample": [("0x01,\n    0x8B", "0x02,\n    0x8B")]}, {"addition"}),
]


def altered(antt, project, name, module, edits, refused):
    """Edit all modules but the last, and let `control` do the last and the check."""
    *first, (last, last_edits) = edits.items() or [(module, [])]
    with tempfile.TemporaryDirectory(prefix="compose-", dir=project.parent) as folder:
        folder = Path(folder) / "project"
        folder.mkdir()
        shutil.copytree(project / "src", folder / "src")
        shutil.copy(project / "antt-project.json", folder)
        for other, changes in first:
            path = folder / f"src/{other}.antt"
            text = path.read_text()
            for old, new in changes:
                if text.count(old) != 1:
                    raise SystemExit(f"{name}: {old!r} is {text.count(old)} times in {path.name}")
                text = text.replace(old, new)
            path.write_text(text)
        return control(antt, folder, name, module, last_edits, refused, last)


if __name__ == "__main__":
    antt, project = (Path(arg).resolve() for arg in sys.argv[1:3])
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(lambda row: altered(antt, project, *row), CONTROLS))
    for good, line in results:
        print("PASS" if good else "FAIL", line)
    sys.exit(not all(good for good, _ in results))
