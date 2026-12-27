#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Alter the compiler, the source function or a sample's words, and see what the checker says.

usage: changed.py ANTT PROJECT    PROJECT is the folder that check.sh prepares, with the modules of ../src

A control passes if the checker refuses the declarations named here. The edits are made in a copy of the project.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "max"))
from controls import control

CONTROLS = [
    ("nothing", "ExpressionExample", [], set()),
    ("a difference with its operands swapped", "ExpressionRun",
     [("Alu Sub into left right", "Alu Sub into right left")], {"computes"}, "Expression"),
    ("a product that adds X15", "ExpressionRun",
     [("MulAdd into left right Zr", "MulAdd into left right X15")], {"computes"}, "Expression"),
    ("a sum that does not wrap", "Expression", [("apply plus a b = (a + b) % 2 ^ 64", "apply plus a b = a + b")],
     {"apply_small"}),
    ("the last digit of a constant left out", "ExpressionRun",
     [("(keep into 2 n ++ keep into 3 n)", "keep into 2 n")], {"code_runs", "constant_runs"}, "Expression"),
    *((f"{register} as a temporary", "ExpressionWords",
       [("X11, X10, X9 ] free", f"X11, X10, {register} ] free"), (" X16, X2,", f" X16, {register}, X2,")],
       {"temporary_field", "temporary_plain"}, "Expression") for register in ("X18", "X19")),
    ("the right operand in the left one's temporary", "ExpressionRun",
     [("free_after _ free = free", "free_after _ free = suc free")], {"code_runs", "left_stays"}, "Expression"),
    ("a push of 8 bytes", "ExpressionWords", [("negsuc 15", "negsuc 7")], {"encoded_push"}, "Expression"),
    ("a pop before the right operand", "ExpressionRun",
     [("(push ∷ (code_into r X15 0 ++ [ pop, operate op into X16 X15 ]))",
       "(push ∷ (pop ∷ (code_into r X15 0 ++ [ operate op into X16 X15 ])))")], {"code_runs"}, "Expression"),
    ("one push too few counted", "ExpressionRun", [("(suc (pushes r 0))", "(pushes r 0)")], {"code_runs"},
     "Expression"),
    ("no return", "ExpressionCorrect",
     [("code_into e X0 6 ++ [ Ret ]", "code_into e X0 6"), ("    Ret, Sp,", "    Sp,")], {"correct", "own_frame"},
     "Expression"),
    ("a sum that may not overflow in MIR", "ExpressionSource",
     [("BinaryOp.add Mode.wrapping", "BinaryOp.add Mode.strict")], {"assigns"}),
    ("a difference with its operands swapped in MIR", "ExpressionSource",
     [("(integer u64) left right)", "(integer u64) right left)")], {"assigns"}),
    ("half the stack asked of the caller", "ExpressionStacked",
     [("(enough : 16 * stack_slots e ≤ size)", "(enough : 8 * stack_slots e ≤ size)")], {"room"}),
    ("one bit of a sample's words", "ExpressionExample", [("0x9B0A7D29", "0x9B0A7D28")], {"mixed_words"}),
]

if __name__ == "__main__":
    antt, project = (Path(arg).resolve() for arg in sys.argv[1:3])
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(lambda row: control(antt, project, *row), CONTROLS))
    for good, line in results:
        print("PASS" if good else "FAIL", line)
    sys.exit(not all(good for good, _ in results))
