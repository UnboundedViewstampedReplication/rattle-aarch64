#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the smoke probes, their map and the search for X18 without a Rattle compiler."""
import csv
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

import probes
import registers
import smoke

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RESULTS = HERE / "results.json"
OBJDUMP = next((tool for tool in ("llvm-objdump", "objdump") if shutil.which(tool)), None)


class Probes(unittest.TestCase):
    def test_same_as_the_peer(self):
        rows = [(p.name, not p.refusal, p.source) for p in probes.PROBES]
        self.assertEqual((len(rows), len({row[0] for row in rows})), (35, 35))
        self.assertEqual(sum(not row[1] for row in rows), 4)
        self.assertEqual(probes.digest(rows), probes.PEER)
        # The peer's script itself, if it is there: arm64-selfhost-smoke.sh.
        script = os.environ.get("WCYGAN_SMOKE")
        if script:
            found = re.findall(r"run_probe \"(\w+)\" (\d) \"[^\"]*\" \\\n'(.*?)'\n", Path(script).read_text(), re.S)
            self.assertEqual(probes.digest((name, code == "0", source) for name, code, source in found), probes.PEER)

    def test_map(self):
        with (HERE / "map.tsv").open(encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f, delimiter="\t"))
        self.assertEqual([row["probe"] for row in rows], [p.name for p in probes.PROBES])
        # The Mac workflows check out only a part of the repository.
        whole = (ROOT / "rattle/tests/language").is_dir()
        for row in rows:
            self.assertTrue(all(row.values()), row)
            self.assertTrue(not whole or (ROOT / row["closest_source_test"]).is_file(), row)

    @unittest.skipUnless(shutil.which("rustc"), "needs rustc")
    def test_programs_are_valid_rust(self):
        with tempfile.TemporaryDirectory() as tmp:
            for probe in probes.PROBES:
                with self.subTest(probe.name):
                    output = Path(tmp) / probe.name
                    self.assertTrue(smoke.rustc(probe.program(), output))
                    seen = smoke.observe(output)
                    # Each program's output depends on its input, or a run would say little.
                    self.assertGreater(len(set(seen.values())), 1)
                    # Rust drops what Rattle refuses to lose, and has the other three errors too.
                    kind = "bin" if probe.has_main else "lib"
                    self.assertEqual(smoke.rustc(probe.source, output, kind),
                                     not probe.refusal or probe.name == "match_line")


class Registers(unittest.TestCase):
    def test_named(self):
        for text in ("mov x18, x0", "str w18, [x0]", "ldr x0, [x18]", "ldr x0, [x1, w18, uxtw]", "blr\tx18",
                     "madd x0, x1, x2, x18", "ldp x18, x0, [sp], #16", "casp x18, x19, x0, x1, [x2]"):
            self.assertTrue(registers.named(text), text)
        for text in ("fmov d18, x0", "ldr q18, [x0, #0x180]", "mov.16b v18, v0", "add x0, x1, #0x18",
                     "add x0, x1, #18", "bl 0x5c <_x18>", "mov w0, #0x18 ; =24 x18", "b 0x18", "ldr x0, [x1, #0x18]"):
            self.assertFalse(registers.named(text), text)

    def object(self, work, source=HERE / "x18.s"):
        """An ARM64 Mac object, which any Clang can make."""
        output = Path(work) / (source.stem + ".o")
        subprocess.run(["clang", "-target", "arm64-apple-macos15", "-march=armv8.1-a", "-c", source,
                        "-o", output], check=True)
        return output

    @unittest.skipUnless(shutil.which("clang") and OBJDUMP, "needs clang and llvm-objdump")
    def test_constants(self):
        """A function may end in words that aren't instructions, if it can't run into them."""
        with tempfile.TemporaryDirectory() as work:
            for name, last in (("after", "ret"), ("into", "nop")):
                source = Path(work) / (name + ".s")
                source.write_text(f"ldr q0, L_constant\ncbz x0, L_end\nnop\nL_end: {last}\n"
                                  "L_constant: .fill 4, 4, 0xffffffff\n")
                built = self.object(work, source)
                if name == "after":
                    self.assertEqual(registers.scan(built, [(0, 32)], (0, 32), (OBJDUMP,))["constant_words"], 4)
                else:
                    with self.assertRaisesRegex(ValueError, "runs into"):
                        registers.scan(built, [(0, 32)], (0, 32), (OBJDUMP,))

    @unittest.skipUnless(shutil.which("clang") and OBJDUMP, "needs clang and llvm-objdump")
    def test_scan(self):
        lines = (HERE / "x18.s").read_text().splitlines()
        with tempfile.TemporaryDirectory() as work:
            built = self.object(work)
            found = registers.scan(built, command=(OBJDUMP,))
            self.assertEqual(len(found["x18"]), sum(line.endswith("// uses") for line in lines))
            self.assertFalse(found["x18_in_tables"])
            # The same words again, with all but the first 92 bytes as a table and then as a function.
            words = found["words"] * 4
            split = registers.scan(built, [(0, 92)], (0, words), (OBJDUMP,))
            self.assertEqual((len(split["x18"]), len(split["x18_in_tables"])), (2, len(found["x18"]) - 2))
            self.assertEqual((split["function_words"], split["table_words"]), (23, words // 4 - 23))
            whole = registers.scan(built, [(0, 92), (92, words - 92)], (0, words), (OBJDUMP,))
            self.assertEqual((whole["x18"], whole["table_words"]), (found["x18"], 0))
            with self.assertRaisesRegex(ValueError, "left out"):
                registers.scan(built, [(0, words + 4)], (0, words), (OBJDUMP,))
            with self.assertRaisesRegex(ValueError, "overlapping"):
                registers.scan(built, [(0, 8), (4, 8)], (0, words), (OBJDUMP,))


    def test_words_without_symbols(self):
        """A function, a table with a word that looks like `mov x18, x0`, and a function that ends in a trap."""
        function = [*registers.PROLOGUE, 0x54000060, 0xAA0003F2, 0x94000000, 0xD65F03C0, 0, 0]
        table = [0x00310006, 0xAA0003F2, 0x000E0031, 0, 0xAA0003F2, 0x00060031, 0, 0]
        words = [*function, *table, *registers.PROLOGUE, 0xD65F03C0, 0]
        text = registers.Text(words, {8, 10, 13})
        self.assertEqual(text.starts(3), [0])
        self.assertEqual([text.starts(i) for i in (9, 12)], [[], []])
        # With 0 after it, it could be a function of one instruction and a trap.
        self.assertEqual(registers.Text([*words[:13], 0, *words[14:]], {8, 10}).starts(12), [12])
        self.assertEqual(text.starts(18), [16])


@unittest.skipUnless(RESULTS.is_file(), "no recorded run")
class Recorded(unittest.TestCase):
    def test_compiler(self):
        """The search for X18 in the compiler was in the one that built the programs."""
        found = json.loads((HERE / "compiler.json").read_text())
        self.assertEqual(found["sha256"], json.loads(RESULTS.read_text())["compiler"]["sha256"])
        self.assertEqual((found["x18_in_runtime"], found["control"]["missed"]), ([], 0))
        # Each word that could be an instruction would be a function of its own.
        for shown, starts in found["of_these_possible"].items():
            self.assertEqual([shown.split(":")[0]], starts)

    def test_record(self):
        report = json.loads(RESULTS.read_text())
        self.assertEqual(list(report["probes"]), sorted(p.name for p in probes.PROBES))
        self.assertEqual(report["peer_commit"], probes.COMMIT)
        for probe in probes.PROBES:
            row = report["probes"][probe.name]
            self.assertEqual("refused" in row, bool(probe.refusal))
            self.assertEqual("as_it_is" in row, probe.has_main)
            self.assertEqual(list(row["output"]), sorted(map(str, probes.INPUTS)))
            for key in ("programs", "as_it_is"):
                if key in row:
                    self.checked(row[key])
        self.checked(report["darwin_kv"]["programs"])
        self.assertEqual(report["darwin_kv"]["source_sha256"], smoke.mir_replay.digest(HERE / "darwin_kv.rt"))

    def checked(self, programs):
        self.assertEqual(sorted(programs), sorted(smoke.LEVELS))
        for program in programs.values():
            self.assertIn("adhoc", program["signature"])
            self.assertEqual(program["registers"]["x18"], 0)
            self.assertGreater(program["registers"]["function_words"], 0)


if __name__ == "__main__":
    unittest.main()
