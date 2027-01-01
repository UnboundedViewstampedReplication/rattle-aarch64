# SPDX-License-Identifier: Apache-2.0
"""Use a two-stage rebuild or explicit single-stage inputs to test the real MIR reader."""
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

    def test_single_stage_integrity(self):
        import single
        stage = self.work / "one"
        files = stage / "objects"
        files.mkdir(parents=True)
        (stage / "bin").mkdir()
        (stage / "lib").mkdir()
        version = b"0123456789abcdef"
        units = [{"name": name} for name in (*show.build.LIBS.split(","), "bootstrap")]
        hashes = {}
        original = {}
        for unit in units:
            for kind in show.build.KINDS:
                name = unit["name"] + "." + kind
                path = files / name
                path.write_bytes(b"rattle " + version + b" " + kind.encode() + b"\nfixture")
                hashes[name] = show.handoff.digest(path)
                if name in show.build.LIB_FILES:
                    original[name] = hashes[name]
                    (stage / "lib" / name).write_bytes(path.read_bytes())
        for name in ("bootstrap.s", single.COMPILER):
            (stage / name).write_text(name)
            hashes[name] = show.handoff.digest(stage / name)
        provenance = dict(scope="compiler/cli/bootstrap", stages=1,
                          handoff_sha256="a" * 64, inputs_sha256="b" * 64)
        report = stage / "report.json"
        report.write_text(json.dumps(dict(provenance, outputs=hashes)))
        expected = show.handoff.digest(report)

        def verify(revision=version, source=provenance, digest=expected):
            return single.check_stage(stage, units, original, revision, source, digest)

        self.assertEqual(verify(), (files, sorted(files / (u["name"] + ".object")
                                                 for u in units[:-1])))
        with self.assertRaisesRegex(ValueError, "digest"):
            verify(digest="0" * 64)
        with self.assertRaisesRegex(ValueError, "revision"):
            verify(revision=b"1111111111111111")
        with self.assertRaisesRegex(ValueError, "sources"):
            verify(source=dict(provenance, inputs_sha256="c" * 64))
        extra = files / "extra.object"
        extra.write_text("extra")
        with self.assertRaisesRegex(ValueError, "inventory"):
            verify()
        extra.unlink()
        for name in (single.COMPILER, "bootstrap.s", "objects/core.interface",
                     "objects/std.codegen-interface", "objects/bootstrap.object", "lib/std.object"):
            path = stage / name
            original_data = path.read_bytes()
            path.write_bytes(b"modified")
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "differs"):
                verify()
            path.write_bytes(original_data)
        alias = files / "std.object"
        alias.unlink()
        alias.symlink_to(stage / "lib/std.object")
        with self.assertRaisesRegex(ValueError, "non-regular"):
            verify()

    def test_span(self):
        spans = show.sources.functions(EXAMPLE)
        item = spans["weighted_score"]
        lines = EXAMPLE.read_text().splitlines()[item["first_line"] - 1:item["last_line"]]
        self.assertIn("fn weighted_score(", lines[0])
        self.assertEqual(lines[-1], "}")
        self.assertNotIn("fn main()", "\n".join(lines))

    def test_exact_top_level_source(self):
        source = self.work / "selection.rt"
        source.write_text("""mod nested {
    fn weighted_score() -> u8 { 7 }
}
#[inline] fn weighted_score() -> u8
    panics_only_if { ⊥ }
{ 9 } fn main() -> u8 { weighted_score() }
""")
        first, excerpt = show.sources.excerpt(source, "weighted_score")
        self.assertEqual(first, 4)
        self.assertEqual(excerpt, "#[inline] fn weighted_score() -> u8\n"
                         "    panics_only_if { ⊥ }\n{ 9 }")
        self.assertEqual(show.sources.excerpt(source, "main"),
                         (6, "fn main() -> u8 { weighted_score() }"))

    def test_refuse_indirect_or_conditional_source(self):
        source = self.work / "selection.rs"
        for text, why in (("mod other { fn score() {} }", "top-level"),
                          ("make!(fn score() {});", "top-level"),
                          ("#[cfg(any())] fn score() {}", "conditional"),
                          ("#[cfg_attr(test, inline)] fn score() {}", "conditional"),
                          ("fn score() {} fn score() {}", "ambiguous")):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, why):
                source.write_text(text)
                show.sources.excerpt(source, "score")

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

    @unittest.skipUnless(os.environ.get("RATTLE_REBUILT_PREFIX") or os.environ.get("RATTLE_SINGLE_STAGE"),
                         "requires a native rebuild or an explicit single stage")
    def test_compiler(self):
        stage = None
        if os.environ.get("RATTLE_SINGLE_STAGE"):
            self.assertFalse(os.environ.get("RATTLE_REBUILT_PREFIX"))
            prefix = Path(os.environ["RATTLE_NATIVE_PREFIX"]).resolve(strict=True)
            stage = (Path(os.environ["RATTLE_HANDOFF"]).resolve(strict=True),
                     Path(os.environ["RATTLE_SINGLE_STAGE"]).resolve(strict=True),
                     os.environ["RATTLE_STAGE_SHA256"])
        else:
            prefix = Path(os.environ["RATTLE_REBUILT_PREFIX"]).resolve(strict=True)
        text = show.prepare(prefix, EXAMPLE, "weighted_score", self.work, single_stage=stage)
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
