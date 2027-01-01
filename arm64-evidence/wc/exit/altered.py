#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Alter the two words, the program or the process, and see what the checker says.

usage: altered.py ANTT PROJECT    PROJECT is the folder that check.sh prepares, with the modules of ../src

A control passes if the checker refuses the declarations named here. The edits are made in a copy of the project.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "max"))
from controls import control


def word(old, new):
    return [(f" at 0x{old:08X}", f" at 0x{new:08X}"), (f"Move image 0x{old:08X}", f"Move image 0x{new:08X}")]


ADD = 0x8B010000
CONTROLS = [
    ("nothing", "Addition", [], set()),
    ("mov x0, #43 for #42", "Constant", word(0xD2800540, 0xD2800560), {"loads"}),
    ("mov x1, #42 for x0", "Constant", word(0xD2800540, 0xD2800541), {"loads"}),
    ("one bit of the constant in the image", "TwoWordsExample", [("0x40, 0x05, 0x80, 0xD2", "0x60, 0x05, 0x80, 0xD2")],
     {"constant_code"}),
    ("main returns 43 in MIR", "Exit42", [("(integer u8) 42)", "(integer u8) 43)"), ("int u8 (pos 42)", "int u8 (pos 43)")],
     {"allowed"}),
    ("the status is the low byte of X1", "Exit42",
     [("(ended (last.registers.x 0 % 256))", "(ended (last.registers.x 1 % 256))"),
      ("ended (s.x 0 % 256)", "ended (s.x 1 % 256)")], {"allowed", "execution", "exits_42", "states"}),
    ("one bit of the add's word", "Addition", word(ADD, 0x8B020000), {"adds"}),
    ("add x0, x0, x0", "Addition",
     word(ADD, 0x8B000000) + [("(Alu Add X0 X0 X1)", "(Alu Add X0 X0 X0)"), ("I.add X0 X0 X1", "I.add X0 X0 X0")],
     {"adds"}),
    ("sub x0, x0, x1", "Addition",
     word(ADD, 0xCB010000) + [("use Add, Alu", "use Sub, Alu"), ("(Alu Add X0 X0 X1)", "(Alu Sub X0 X0 X1)"),
                              ("I.add X0 X0 X1", "I.sub X0 X0 X1")], {"adds"}),
    ("a sum that does not wrap", "Addition", [("sum a b = (a + b) % 2 ^ 64", "sum a b = a + b")],
     {"sum_exact", "sum_fits", "sum_wraps", "wraps"}),
    ("a - b in MIR", "Addition", [("BinaryOp.add Mode.wrapping", "BinaryOp.sub Mode.wrapping")], {"means"}),
    ("one bit of the add in the image", "TwoWordsExample", [("0x00, 0x00, 0x01, 0x8B", "0x00, 0x00, 0x02, 0x8B")],
     {"addition_code", "adds", "both_implement"}),
]

if __name__ == "__main__":
    antt, project = (Path(arg).resolve() for arg in sys.argv[1:3])
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(lambda row: control(antt, project, *row), CONTROLS))
    for good, line in results:
        print("PASS" if good else "FAIL", line)
    sys.exit(not all(good for good, _ in results))
