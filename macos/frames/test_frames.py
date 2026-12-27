#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check that no call of the Mac layer loses a register or touches the program's stack.

Then plants faults in copies of the layer, which have to show in the column of
the call that they are in.
"""
from pathlib import Path
import platform
import re
import shutil
import tempfile
import unittest

import frames

MAC = (platform.system(), platform.machine()) == ("Darwin", "arm64")
NOT_MEASURED = {93, 94}  # exit and exit_group, which don't come back

# What a new thread doesn't get from its parent, though Linux hands it on. The runtime's
# thread start reads none of it.
NEW_THREAD = {f"v{n}" for n in range(32)} | {"fpcr", "fpsr"}

# Each fault is in the path of getuid alone, since the guest itself depends on other calls.
# x19 points to the thread's frame there, which holds the program's x10 at 80, its flags
# at 128, its stack pointer at 144 and its v11 at 336.
CALL = "    bl _getuid\n    b L_identity\n"
FAULTS = {
    "a scratch register": ("str xzr, [x19, #80]", "registers", "x10"),
    "a kept register": ("mov x23, #0", "registers", "x23"),
    "a kept vector register": ("str xzr, [x19, #336]", "registers", "v11"),
    "the flags": ("str xzr, [x19, #128]", "registers", "nzcv"),
    "a rounding mode": ("mov x9, #0x800000\n    msr fpcr, x9", "registers", "fpcr"),
    "a write under the stack pointer": ("ldr x9, [x19, #144]\n    str x9, [x9, #-32]", "below", 32),
    "a write to a stack argument": ("ldr x9, [x19, #144]\n    str x9, [x9, #24]", "arguments", 24),
}
LOSES_TWO = "    bl _loses\n    b L_identity\n_loses:\n    mov x23, #0\n    movi v11.16b, #0\n    b _getuid\n"
DEEP = """static __attribute__((noinline)) void deep(void) {
    volatile char room[40000];
    __asm__ volatile("" : : "r"(room)); /* or Clang keeps only the byte below */
    room[%d] = 1;
}
"""


class Frames(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="rattle frames ")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()

    def rows(self, runtime=frames.RUNTIME, room=False):
        frames.build(self.work, runtime)
        return frames.run(self.work, room)

    def check(self, rows):
        for row in rows:
            with self.subTest(f"{row['mode']}: {row['call']}, {row['case']}"):
                self.assertEqual(row["expected"], "expected", row["reply"])
                if row["case"] == "in the new thread":
                    self.assertLessEqual(set(row["registers"].split()), NEW_THREAD)
                else:
                    self.assertEqual(row["registers"], "kept")
                self.assertEqual((row["below"], row["arguments"], row["above"]), (0, None, None))

    @unittest.skipUnless(MAC, "needs Apple Silicon")
    def test_layer(self):
        rows, stacks = self.rows()
        self.check(rows)
        self.assertEqual({r["number"] for r in rows if r["mode"] == "main"},
                         {str(n) for n in frames.supported() - NOT_MEASURED})
        self.assertEqual({r["mode"] for r in rows}, set(stacks))
        for row in rows:
            if row["most"] is not None:
                self.assertLess(4 * row["most"], stacks["thread"][1], row)

    @unittest.skipUnless(MAC, "needs Apple Silicon")
    def test_c_functions(self):
        rows, _ = self.rows(frames.watching(frames.RUNTIME, self.work / "runtime"))
        self.check(rows)
        for row in rows:
            if row["case"] != "in the new thread":
                self.assertEqual(row["native"], "kept", row)

    def plant(self, file, old, new):
        """The rows from a copy of the layer with other text in one place."""
        self.copies = getattr(self, "copies", 0) + 1
        runtime = self.work / f"runtime {self.copies}"
        shutil.copytree(frames.RUNTIME, runtime)
        source = (runtime / file).read_text()
        self.assertEqual(source.count(old), 1, old)
        (runtime / file).write_text(source.replace(old, new))
        return runtime

    @unittest.skipUnless(MAC, "needs Apple Silicon")
    def test_faults_in_the_gate(self):
        for name, (code, column, value) in FAULTS.items():
            with self.subTest(name):
                rows, _ = self.rows(self.plant("gate.s", CALL, CALL.replace("\n", f"\n    {code}\n", 1)))
                for row in rows:
                    if row["call"] == "getuid":
                        self.assertEqual(row[column], value)
                self.check([row for row in rows if row["call"] != "getuid"])

    @unittest.skipUnless(MAC, "needs Apple Silicon")
    def test_c_function_that_loses_registers(self):
        runtime = self.plant("gate.s", CALL, LOSES_TWO)
        rows, _ = self.rows(frames.watching(runtime, self.work / "watching"))
        for row in rows:
            if row["call"] == "getuid":
                # The gate itself puts v11 back.
                self.assertEqual((row["native"], row["registers"]), ("x23 d11", "x23"))

    @unittest.skipUnless(MAC, "needs Apple Silicon")
    def test_deep_c_function(self):
        """One that writes at its deepest byte, and one that leaves most of its room alone."""
        for byte in 0, 39999:
            with self.subTest(byte):
                runtime = self.plant("shim.c", "case 124: sched_yield();", "case 124: deep();")
                shim = runtime / "shim.c"
                shim.write_text(shim.read_text().replace("void rat_linux_call(", DEEP % byte + "void rat_linux_call("))
                rows, _ = self.rows(runtime, room=True)
                row, = (r for r in rows if r["call"] == "sched_yield" and r["mode"] == "main")
                self.assertGreaterEqual(row["room"], 40000)
                (self.assertLess if byte else self.assertGreaterEqual)(row["most"], 40000)

    def test_every_call_has_a_case(self):
        guest = (frames.HERE / "guest.c").read_text()
        cases = re.findall(r'(?m)^    (?:RUN|CHECK)\("([^"]+)", (\w+), "([^"]*)"', guest)
        self.assertEqual({int(n, 0) for _, n, _ in cases}, frames.supported() - NOT_MEASURED)
        self.assertEqual(len(cases), len(set(cases)))

    def test_results_name_the_same_cases(self):
        lines = [line.split("\t") for line in (frames.HERE / "results.tsv").read_text().splitlines()]
        guest = (frames.HERE / "guest.c").read_text()
        cases = re.findall(r'(?m)^    (?:RUN|CHECK)\("([^"]+)", (\w+), "([^"]*)"', guest)
        self.assertEqual(lines[0], frames.RESULT)
        self.assertEqual([(int(n), call, case) for n, call, case, *_ in lines[1:] if case != "in the new thread"],
                         [(int(n, 0), call, case) for call, n, case in cases])


if __name__ == "__main__":
    unittest.main()
