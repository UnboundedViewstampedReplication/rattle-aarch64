#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check how fallback.py sorts functions and instructions, without a Rattle compiler or a Mac."""
import contextlib
import io
import json
from pathlib import Path
import stat
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.dont_write_bytecode = True
import fallback
from fallback import common, levels

ENTRY = 0x1000
PLAIN = struct.pack("<2I", 0xD10043FF, levels.RETURN)
LEFT = levels.FRAME + struct.pack("<2I", 0xD2800000, levels.RETURN)
# A wrapper: a frame, a call of the body after it, and the body at the next multiple of 16.
WRAPPER = levels.FRAME + struct.pack("<2I", levels.GIVE_FRAME, levels.CALL + 5) + struct.pack(
    "<3I", *levels.CLOSE_FRAME) + struct.pack("<I", levels.RETURN) + PLAIN
CODE = [("_start", PLAIN), ("app::own", PLAIN), ("app::left", LEFT), ("app::shared#1f", LEFT), ("app::wrapped", WRAPPER),
        ("app::own.thunk", LEFT)]
NOTES = [["app::left", levels.LEFT, "the flat backend: a reason"], ["app::absent", levels.LEFT, "another"],
         ["app::own", "isn't simplified", "a pass: a reason"]]


def elf(code):
    """A Linux ARM64 file with these functions, each at a multiple of 16."""
    text, names, symbols = b"", b"\0", bytes(24)
    for name, body in code:
        text += bytes(-len(text) % 16)
        symbols += struct.pack("<IBBHQQ", len(names), 2, 0, 1, ENTRY + len(text), len(body))
        names += name.encode() + b"\0"
        text += body
    at, sections = 64, [bytes(64)]
    for kind, flags, address, data, link, step in ((1, 6, ENTRY, text, 0, 0), (2, 0, 0, symbols, 3, 24), (3, 0, 0, names, 0, 0)):
        sections.append(struct.pack("<IIQQQQIIQQ", 0, kind, flags, address, at, len(data), link, 0, 1, step))
        at += len(data)
    header = b"\x7fELF\x02\x01".ljust(16, b"\0") + struct.pack(
        "<HHIQQQIHHHHHH", 3, 183, 1, ENTRY, 0, at, 0, 64, 0, 0, 64, len(sections), 0)
    return header + text + symbols + names + b"".join(sections)


class Sorting(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name)
        self.elf = self.out / "trees-quick.elf"
        self.elf.write_bytes(elf(CODE))

    def test_who_made_each_function(self):
        made = {name: it for name, _, _, it in fallback.functions(self.elf, "quick", {})}
        self.assertEqual(made, {"_start": "linker", "app::own": "own", "app::left": "fallback",
                                "app::shared#1f": "fallback", "app::wrapped": "own", "app::own.thunk": "thunk"})
        made = {name: it for name, _, _, it in fallback.functions(self.elf, "baseline", {})}
        self.assertNotIn("fallback", made.values())

    def test_reasons_and_sizes(self):
        found = fallback.code_of(self.elf, "quick", NOTES)
        self.assertEqual(found["functions_and_bytes"]["fallback"], [2, 2 * len(LEFT)])
        self.assertEqual(found["fallbacks"], [["app::left", len(LEFT), "the flat backend: a reason"],
                                              ["app::shared#1f", len(LEFT), fallback.UNNOTED]])
        self.assertEqual((found["noted_in_all_crates"], found["other_notes"]), (2, {"isn't simplified": 1}))
        self.assertEqual(found["noted_but_not_framed"], [])

    def test_a_noted_function_with_other_code_is_reported(self):
        found = fallback.code_of(self.elf, "quick", [["app::own", levels.LEFT, "a reason"]])
        self.assertEqual(found["noted_but_not_framed"], ["app::own"])

    def test_code_of_operations_without_a_proof(self):
        # scvtf v0.4s, v1.4s; smull2 v2.4s, v3.8h, v4.8h; umull v5.2d, v6.2s, v7.2s; scvtf v0.2d, v1.2d; add v0.4s, v1.4s, v2.4s
        words = {0x4E21D820: ["Cvtdq2ps (scvtf)"], 0x4E64C062: ["Pmaddwd (smull)"], 0x2EA7C0C5: ["Pmuludq (umull)"],
                 0x4E61D820: [], 0x4EA28420: []}
        for word, expected in words.items():
            self.assertEqual(fallback.unproved(struct.pack("<I", word)), expected, hex(word))

    def count(self, lines, status=0):
        """Runs count_one with a stand-in for QEMU that writes these blocks."""
        record = {"programs": {"trees": {"quick": {"notes": NOTES}}}}
        qemu = self.out / "qemu"
        qemu.write_text(f"#!{sys.executable}\nimport sys\nopen(sys.argv[2].partition('output=')[2], 'w').write({lines!r})\n"
                        f"print('answer')\nsys.exit({status})\n")
        qemu.chmod(qemu.stat().st_mode | stat.S_IXUSR)
        named = fallback.fallback_names(self.out, "trees", ["quick"], record)
        self.assertEqual(named, {"app::left", "app::shared"})
        options = SimpleNamespace(out=self.out, qemu=qemu, plugin="count.so")
        return fallback.count_one(options, "trees", "quick", record, named)[1]

    def test_instructions_go_to_the_function_that_holds_them(self):
        base = 0x5500000000
        start = {name: address for name, address, *_ in fallback.functions(self.elf, "quick", {})}
        blocks = [("app::own", 2, 10), ("app::left", 4, 3), ("app::shared#1f", 2, 1)]
        lines = [f"entry {base + ENTRY:x}"] + [f"{base + start[name]:x} {length:x} {runs:x}" for name, length, runs in blocks]
        found = self.count("\n".join([*lines, f"{base + 0x9000:x} 5 2"]) + "\n")
        self.assertEqual(found["instructions"], {"own": 20, "fallback": 14, "thunk": 0, "linker": 0, "outside": 10})
        self.assertEqual(found["named"], [["app::left", "fallback", 3, 12], ["app::shared#1f", "fallback", 1, 2]])

    def test_a_failed_run_is_refused(self):
        with self.assertRaisesRegex(common.Failed, "ended with 3"):
            self.count(f"entry {ENTRY:x}\n", 3)


@unittest.skipUnless((fallback.HERE / "results/count.json").exists(), "no results yet")
class Record(unittest.TestCase):
    def setUp(self):
        self.code, self.count = (fallback.load(fallback.HERE / f"results/{it}.json") for it in ("code", "count"))

    def test_the_readme_has_the_tables_of_the_results(self):
        shown = io.StringIO()
        with contextlib.redirect_stdout(shown):
            fallback.tables(SimpleNamespace(results=fallback.HERE / "results"))
        readme = (fallback.HERE / "README.md").read_text()
        for line in shown.getvalue().splitlines():
            self.assertIn(line, readme)

    def test_every_noted_function_has_the_baselines_frame(self):
        for program, builds in self.code["programs"].items():
            for name in fallback.OPTIMIZED:
                self.assertEqual(builds[name]["noted_but_not_framed"], [], (program, name))

    def test_o3_leaves_the_functions_with_an_operation_that_has_no_proof(self):
        for program, builds in self.code["programs"].items():
            left = {name for name, *_ in builds["O3"]["fallbacks"]}
            self.assertEqual(left, set(builds[fallback.EARLIER]["unproved_vectors"]), program)
            self.assertEqual(builds["O3"]["unproved_vectors"], {}, program)

    def test_no_instruction_ran_outside_the_known_functions(self):
        for row, builds in self.count["rows"].items():
            for name, it in builds.items():
                self.assertLess(it["instructions"]["outside"], sum(it["instructions"].values()) / 1000, (row, name))


if __name__ == "__main__":
    unittest.main()
