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
     [("(keep into 2 n ++ keep into 3 n)", "keep into 2 n")], {"constant_runs"}, "Expression"),
    *((f"{register} as a temporary", "ExpressionWords",
       [("X11, X10, X9 ] free", f"X11, X10, {register} ] free"), (" X16, X2,", f" X16, {register}, X2,")],
       {"temporary_field", "temporary_plain"}, "Expression") for register in ("X18", "X19")),
    ("the right operand in the left one's temporary", "ExpressionRun",
     [("free_after _ (suc free) = free", "free_after _ (suc free) = suc free")], {"left_stays"}, "Expression"),
    ("a push of 8 bytes", "ExpressionWords", [("negsuc 15", "negsuc 7")], {"encoded_push"}, "Expression"),
    ("a pop before the right operand", "ExpressionRun",
     [("(push ∷ (right_code ++ [ pop ]))", "(push ∷ (pop ∷ right_code))")], {"operands"}, "Expression"),
    ("one push too few counted", "ExpressionRun",
     [("(suc right_pushes) right_pushes", "right_pushes right_pushes")], {"operands"}, "Expression"),
    ("no return", "ExpressionCorrect",
     [("code_into e X0 6 ++ [ Ret ]", "code_into e X0 6"), ("Relative, Ret, Sp,", "Relative, Sp,")],
     {"correct", "own_frame"}, "Expression"),
    ("a sum that may not overflow in MIR", "ExpressionSource",
     [("BinaryOp.add Mode.wrapping", "BinaryOp.add Mode.strict")], {"assigns"}),
    ("a difference with its operands swapped in MIR", "ExpressionSource",
     [("(operator_of how) (integer u64) left right)", "(operator_of how) (integer u64) right left)")], {"assigns"}),
    ("half the stack asked of the caller", "ExpressionStacked",
     [("(enough : 16 * stack_slots e ≤ size)", "(enough : 8 * stack_slots e ≤ size)")], {"room"}),
    ("one bit of a sample's words", "ExpressionExample", [("0x9B0A7D29", "0x9B0A7D28")], {"mixed_words"}),
    ("AND for OR", "ExpressionRun", [("operate or_bits into left right = Alu Or",
                                      "operate or_bits into left right = Alu And")], {"computes"}, "Expression"),
    ("XOR for OR in MIR", "ExpressionSource",
     [("operator_of or_bits = BinaryOp.bit_or", "operator_of or_bits = BinaryOp.bit_xor")], {"assigns"}),
    ("the opposite branch", "ExpressionRun", [("fails less = AboveOrEqual", "fails less = Below")], {"decides"},
     "Expression"),
    ("a branch that differs for equal numbers", "ExpressionRun",
     [("fails at_most = Above\n", "fails at_most = AboveOrEqual\n")], {"decides"}, "Expression"),
    ("a branch for signed numbers", "ExpressionRun",
     [("fails less = AboveOrEqual", "fails less = GreaterOrEqual"),
      ("Condition, Equal,", "Condition, Equal, GreaterOrEqual,")],
     {"decides"}, "Expression"),
    ("a comparison with its operands swapped", "ExpressionRun",
     [("compare less a b = ltb a b", "compare less a b = ltb b a")], {"decides"}, "Expression"),
    ("a branch to the jump before the second arm", "ExpressionRun",
     [("(8 + 4 * length if_true)", "(4 + 4 * length if_true)")], {"arms_run"}, "Expression"),
    ("a jump into the second arm", "ExpressionRun", [("(4 + 4 * length if_false)", "4")], {"arms_run"}, "Expression"),
    ("no jump over the second arm", "ExpressionRun",
     [("(if_true ++ (Relative Branch (4 + 4 * length if_false) ∷ if_false))", "(if_true ++ if_false)")], {"arms_run"},
     "Expression"),
    ("the arms the other way round", "ExpressionRun",
     [("arms how (code_into if_true into free) (code_into if_false into free)",
       "arms how (code_into if_false into free) (code_into if_true into free)")], {"code_runs"}, "Expression"),
    ("the pushes of the second arm not counted", "ExpressionRun",
     [("(max (pushes if_true free) (pushes if_false free))", "(pushes if_true free)")], {"code_runs"}, "Expression"),
    ("twice the reach of a branch", "ExpressionWords",
     [("most_words = 2 ^ 18", "most_words = 2 ^ 19")], {"code_encoded"}, "Expression"),
    ("another comparison in MIR", "ExpressionSource",
     [("comparison_of less = BinaryOp.lt", "comparison_of less = BinaryOp.le")], {"tests"}),
    ("one bit of a sample's branch", "ExpressionExample", [("0x54000081", "0x54000080")], {"branching_words"}),
]

if __name__ == "__main__":
    antt, project = (Path(arg).resolve() for arg in sys.argv[1:3])
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(lambda row: control(antt, project, *row), CONTROLS))
    for good, line in results:
        print("PASS" if good else "FAIL", line)
    sys.exit(not all(good for good, _ in results))
