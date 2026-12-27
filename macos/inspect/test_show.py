# SPDX-License-Identifier: Apache-2.0
"""Only RATTLE_REBUILT_PREFIX enables a real compiler and MIR reader run."""
import json
import os
from pathlib import Path
import platform
import tempfile
import unittest

import show

MAC = (platform.system(), platform.machine()) == ("Darwin", "arm64")
EXAMPLE = show.MAC / "checks/score.rs"


class Inspection(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="function inspection ")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()

    def test_artifacts(self):
        prefix = self.work / "prefix"
        compiler = prefix / "bin/rattle-bootstrap"
        compiler.parent.mkdir(parents=True)
        compiler.write_text("test compiler")
        objects = prefix / "objects"
        objects.mkdir()
        hashes = {"bin/rattle-bootstrap": show.handoff.digest(compiler)}
        for name in ("bootstrap", "core"):
            for kind in show.build.KINDS:
                path = objects / f"{name}.{kind}"
                path.write_text(path.name)
                hashes[path.name] = show.handoff.digest(path)
        report = {"scope": "compiler/cli/bootstrap", "crates": 2,
                  "native_1": hashes, "native_2": hashes}
        (prefix / "comparison.json").write_text(json.dumps(report))
        self.assertEqual(show.inputs(prefix), (compiler, objects, [objects / "core.object"]))
        (objects / "core.interface").write_text("changed")
        with self.assertRaisesRegex(ValueError, "artifact"):
            show.inputs(prefix)

    def test_span(self):
        spans = show.sources.functions(EXAMPLE)
        item = spans["weighted_score"]
        lines = EXAMPLE.read_text().splitlines()[item["first_line"] - 1:item["last_line"]]
        self.assertIn("fn weighted_score(", lines[0])
        self.assertEqual(lines[-1], "}")
        self.assertNotIn("fn main()", "\n".join(lines))

    @unittest.skipUnless(MAC, "requires Apple Silicon and the paired ELF/Mach-O fixture")
    def test_instruction_range(self):
        from test_validate import PairedLinks
        self.addCleanup(PairedLinks.doClassCleanups)
        PairedLinks.setUpClass()
        text = show.disassembly(PairedLinks.elf, PairedLinks.exe, "_start")
        self.assertEqual(len(text.splitlines()), 2)
        self.assertIn("ldr", text)
        self.assertIn("mov", text)
        with self.assertRaisesRegex(ValueError, "missing function"):
            show.disassembly(PairedLinks.elf, PairedLinks.exe, "no_such_function")

    @unittest.skipUnless(os.environ.get("RATTLE_REBUILT_PREFIX"),
                         "set RATTLE_REBUILT_PREFIX to the complete native rebuild")
    def test_compiler(self):
        prefix = Path(os.environ["RATTLE_REBUILT_PREFIX"]).resolve(strict=True)
        text = show.prepare(prefix, EXAMPLE, "weighted_score", self.work)
        self.assertIn("fn weighted_score(", text)
        self.assertIn("MIR guest::weighted_score\n", text)
        self.assertIn("Return(", text)
        self.assertIn("ARM64 guest::weighted_score\n", text)
        result = show.compare.run("sample", [self.work / "guest", "7"], b"", 15)
        self.assertEqual(result, show.compare.Result(0, b"371\n", b""))
        reader, mir = self.work / "viewer", self.work / "guest.mir"
        truncated = self.work / "truncated.mir"
        truncated.write_bytes(mir.read_bytes()[:16])
        for file, target, status in ((mir, "guest::missing", 4),
                                     (truncated, "guest::weighted_score", 3)):
            result = show.compare.run("negative control", [reader, file, target], b"", 30)
            self.assertEqual((result.status, result.stdout), (status, b""))
        print("PASS P12 source, named MIR, verified code range and two rejection controls")


if __name__ == "__main__":
    unittest.main()
