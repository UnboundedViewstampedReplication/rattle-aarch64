# SPDX-License-Identifier: Apache-2.0
"""Exercise the direct LLVM emitter, real optimizations, rustc control and optional native Rattle."""
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

import lower
import run

ROOT = Path(__file__).resolve().parent
EXAMPLE = ROOT / "example.rt"
NATIVE = os.environ.get("RATTLE_OPT_PREFIX")
TOOLS = bool(shutil.which("clang") and shutil.which("rustc"))


def formula(expression):
    return "#![dialect(Rust)]\nfn evaluate(x: u32) -> u32 { " + expression + " }\n"


class Parser(unittest.TestCase):
    def test_lowering(self):
        ir = lower.Lower(EXAMPLE.read_text()).lower()
        self.assertIn("icmp ult i32", ir)
        self.assertIn("lshr i32 %arg, 2", ir)
        self.assertIn("select i1", ir)
        self.assertNotIn("nsw", ir)
        self.assertNotIn("nuw", ir)

    def test_unsigned_and_precedence(self):
        src = formula("if x >= 1u32 { x | 4u32 ^ 3u32 & x << 2u32 } else { 0u32 }")
        ir = lower.Lower(src).lower()
        for name in ("icmp uge", "shl", "and", "xor", "or"):
            self.assertIn(name + " i32", ir)
        self.assertLess(ir.index("shl i32"), ir.index("and i32"))
        self.assertLess(ir.index("and i32"), ir.index("xor i32"))
        self.assertLess(ir.index("xor i32"), ir.index("or i32"))

    def test_reject_unsupported(self):
        for body in ("x + 1u32", "x / 0u32", "x << 32u32", "x >> x", "x >> 1u32.wrapping_add(x)",
                     "if x { 0u32 } else { x }", "x.wrapping_div(2u32)", "4294967296u32",
                     "let a = b; a", "let x = x; x", "let mut = x; mut", "x } fn other(){ x",
                     "x.wrapping_mul(2u32", "0u32" + " | x" * 300):
            with self.subTest(body=body), self.assertRaises(ValueError):
                lower.Lower(formula(body)).lower()
        with self.assertRaisesRegex(ValueError, "dialect"):
            lower.Lower("fn evaluate(x: u32) -> u32 { x }").lower()

    def test_no_downgrade(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "new"
            with self.assertRaisesRegex(ValueError, "native Rattle"):
                run.check(EXAMPLE, Path(tmp) / "absent", out)
            self.assertFalse(out.exists())
            with self.assertRaisesRegex(ValueError, "u32 inputs"):
                run.check(EXAMPLE, None, out, [-1])
            self.assertFalse(out.exists())


@unittest.skipUnless(TOOLS, "requires Clang and rustc")
class NativeLLVM(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)

    def test_actual_llvm_and_rustc(self):
        folder = self.work / "check"
        report = run.check(EXAMPLE, None, folder, [319, 320, 321])
        self.assertIsNone(report["native_rattle_o3"])
        self.assertEqual(len(report["results"]), 18)
        for row in report["results"]:
            x = row["x"]
            n = (((x + 8) * 3) & lower.MAX) ^ (x >> 2)
            result = (n + 17 if n < 1000 else n - 9) & lower.MAX
            self.assertEqual(result, row["reference"])
            self.assertEqual(result, row["llvm-o3"])
        self.assertNotIn("rattle-o3", report["programs"])
        self.assertIn("@rat_eval(", (folder / "optimized.ll").read_text())
        self.assertNotEqual(run.digest(folder / "evaluate.ll"), run.digest(folder / "optimized.ll"))
        self.assertEqual(report, json.loads((folder / "results.json").read_text()))

    def test_bit_operations_and_mismatch(self):
        src = self.work / "two.rt"
        src.write_text(formula("let a = (x << 24u32) | (x >> 8u32); "
                               "if x >= 2147483648u32 { a } else { a.wrapping_sub(1u32) }"))
        report = run.check(src, None, self.work / "second")
        for row in report["results"]:
            x = row["x"]
            n = ((x << 24) | (x >> 8)) & lower.MAX
            self.assertEqual(row["llvm-o3"], n if x >= 2147483648 else (n - 1) & lower.MAX)
        # Compare different functions on purpose, using actual output of each compiler.
        run.check(EXAMPLE, None, self.work / "first")
        with self.assertRaisesRegex(ValueError, "mismatch at x=0"):
            run.compare_all(self.work, ["first/llvm-o3", "second/reference"], [0])

    @unittest.skipUnless(NATIVE, "requires a native optimizer installation")
    def test_rattle_o3(self):
        report = run.check(EXAMPLE, Path(NATIVE), self.work / "all")
        self.assertEqual(report["native_rattle_o3"]["generator"], "o3")
        self.assertTrue(all(row["rattle-o3"] == row["llvm-o3"] for row in report["results"]))


if __name__ == "__main__":
    unittest.main()
