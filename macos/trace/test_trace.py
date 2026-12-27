# SPDX-License-Identifier: Apache-2.0
"""A real Apple Silicon DWARF probe, paired machine-code fixtures and source checks."""
import json
from pathlib import Path
import platform
import tempfile
import unittest

import rat_trace as trace
from sources import functions, edits

MAC = (platform.system(), platform.machine()) == ("Darwin", "arm64")
HERE = Path(__file__).resolve().parent
MODULE = """// A textual fixture for the edit checker.
#[total]
pub fn add(x: u32) -> u32
    requires { x < 42 }
    ensures same { result ≡ x + 1 }
{
    // } and fn fake() { are comments
    x + 1
}

pub fn constant() -> u32 {
    9
}
"""


class Review(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.paths = [Path(tmp.name) / f"{n}.rt" for n in range(3)]
        self.base, self.left, self.right = self.paths
        self.base.write_text(MODULE)

    def test_function_spans_and_overlap(self):
        span = functions(self.base)["add"]
        self.assertEqual((span["first_line"], span["last_line"]), (2, 9))
        self.left.write_text(MODULE.replace("x < 42", "x < 44"))
        self.right.write_text(MODULE.replace("x < 42", "x < 41"))
        result = edits(*self.paths)
        self.assertEqual(result["contract_changes"]["both"], ["add"])
        self.assertEqual(result["overlaps"], [{"left": [3, 4], "right": [3, 4], "same_edit": False}])

    def test_body_and_attribute(self):
        self.left.write_text(MODULE.replace("#[total]", "#[never_panics]"))
        self.right.write_text(MODULE.replace("    9", "    8"))
        result = edits(*self.paths)
        self.assertEqual(result["contract_changes"], {"left": ["add"], "right": [], "both": []})
        self.assertEqual(result["overlaps"], [])

    def test_all_header_clauses_and_nested_groups(self):
        # Exercise the different header token forms, without type checking
        # their deliberately schematic AnTT expressions.
        source = """#![total]
#[inline] pub fn select(value: u32) -> u32
    ghost copy: { Nat }
    requires* label { group { nested } }
    ensures same { result ≡ value }
    always io { kept }
    canceled { kept }
    total_if { yes }
    panics_only_if { ⊥ }
    spec rows { exact }
    for "aarch64-linux" { reference }
{
    value
}
"""
        self.base.write_text(source)
        item = functions(self.base)["select"]
        self.assertEqual((item["first_line"], item["declaration_line"], item["last_line"]),
                         (2, 2, 14))
        self.left.write_text(source.replace("⊥", "⊤"))
        self.right.write_text(source.replace("    value\n", "    0\n"))
        self.assertEqual(edits(*self.paths)["contract_changes"],
                         {"left": ["select"], "right": [], "both": []})

    def test_no_nested_declarations(self):
        self.base.write_text('''mod nested {
    fn unrelated() {}
}
impl Example { fn method() {} }
declare!(fn in_macro() {});
fn keep() {
    fn local() {}
    let text = r##" } " }
fn in_string() {}
"##;
    let c = '}';
    /* nested { /* } */ } */
}
''')
        spans = functions(self.base)
        self.assertEqual(list(spans), ["keep"])
        self.assertEqual(spans["keep"]["last_line"], 13)

    def test_skip_declarations_without_bodies(self):
        self.base.write_text('''#[system_call = "exit"]
unsafe fn raw_exit(code: u8) -> !;
fn terminate() -> ! { loop {} }
''')
        spans = functions(self.base)
        self.assertEqual(list(spans), ["terminate"])
        self.assertEqual(spans["terminate"]["first_line"], 3)

    def test_incomplete_or_ambiguous_source(self):
        for text in ('fn f() panics_only_if { ⊥ }', 'fn f() {',
                     'fn f() unknown { one } { two }', 'fn f() { r#"hello" }'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.base.write_text(text)
                functions(self.base)

    def test_insertions_and_ambiguous_names(self):
        self.left.write_text("// first\n" + MODULE)
        self.right.write_text("// second\n" + MODULE)
        self.assertEqual(edits(*self.paths)["overlaps"][0]["right"], [0, 0])
        self.base.write_text(MODULE + MODULE)
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            functions(self.base)


@unittest.skipUnless(MAC, "requires Apple Silicon and Xcode command line tools")
class NativeTrace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        space = tempfile.TemporaryDirectory()
        cls.addClassCleanup(space.cleanup)
        cls.work = Path(space.name).resolve()
        cls.src, cls.out = cls.work / "first.c", cls.work / "one"
        cls.src.write_bytes((HERE / "score.c").read_bytes())
        trace.build(cls.src, cls.out)
        cls.map = trace.Mapping(cls.out)
        cls.log = cls.work / "first.json"
        trace.record(cls.map, ["7"], cls.log)

    def test_element_native_pc_and_slide(self):
        data = trace.read(self.log, self.map)
        item = data["events"][0]
        self.assertEqual(item["label"], "award")
        frame = self.map.resolve(item["pc"], data["slide"])
        self.assertEqual(frame["function"], "main")
        self.assertIn('RAT_ELEMENT("award")', self.src.read_text().splitlines()[frame["line"]-1])
        self.assertEqual(trace.elements(self.map, self.log)["award"], frame)
        html = self.work / "browse.html"
        trace.page(self.map, self.log, html)
        self.assertIn('href="#site0">award</a>', html.read_text())
        self.assertIn('id="site0"', html.read_text())
        self.assertIn(f'first.c:{frame["line"]}:', html.read_text())
        with self.assertRaises(ValueError):
            self.map.resolve(item["pc"] + 1, data["slide"])
        with self.assertRaises((ValueError, trace.subprocess.CalledProcessError)):
            self.map.resolve(item["pc"], data["slide"] + 0x4000)

    def test_differing_and_matching_calls(self):
        repeat = self.work / "repeat.json"
        trace.record(self.map, ["7"], repeat)
        self.assertEqual(trace.first(self.log, repeat), {"first": None, "count": 4})
        other, directory, log = self.work / "other.c", self.work / "two", self.work / "second.json"
        other.write_text(self.src.read_text().replace("3 * level", "4 * level"))
        trace.build(other, directory)
        alternative = trace.Mapping(directory)
        trace.record(alternative, ["7"], log)
        result = trace.first(self.log, log)
        self.assertEqual(result["first"], 3)
        self.assertEqual((result["left"]["function"], result["left"]["value"]), ("bonus", 21))
        self.assertEqual(result["right"]["value"], 28)
        with self.assertRaisesRegex(ValueError, "different build"):
            trace.read(self.log, alternative)

    def test_unmatched_inputs_and_incomplete_records(self):
        mismatch = self.work / "different.json"
        trace.record(self.map, ["8"], mismatch)
        with self.assertRaisesRegex(ValueError, "different arguments"):
            trace.first(self.log, mismatch)
        raw = json.loads(self.log.read_text())
        raw["trace"]["events"].pop()
        mismatch.write_text(json.dumps(raw))
        with self.assertRaisesRegex(ValueError, "damaged"):
            trace.read(mismatch, self.map)

    def test_refuse_source_change(self):
        original = self.src.read_bytes()
        try:
            self.src.write_bytes(original + b"\n")
            with self.assertRaisesRegex(ValueError, "stale"):
                trace.Mapping(self.out)
        finally:
            self.src.write_bytes(original)


@unittest.skipUnless(MAC, "requires Apple Silicon")
class GuestAddress(unittest.TestCase):
    def test_linux_offset_against_native_anchor(self):
        # The paired binaries are deliberately handwritten. The explicit .rt
        # association tests span handling only, with no provenance implication.
        from test_validate import PairedLinks
        try:
            trace.macho.find_lld()
        except ValueError as err:
            self.skipTest(str(err))
        self.addCleanup(PairedLinks.doClassCleanups)
        PairedLinks.setUpClass()
        with tempfile.TemporaryDirectory() as tmp:
            src, bundle = Path(tmp) / "fixture.rt", Path(tmp) / "map"
            src.write_text(MODULE)
            info = trace.bind(src, PairedLinks.elf, PairedLinks.exe, "_start", "add", bundle)
            mapping = trace.Mapping(bundle)
            slide = 0x34000
            pc = info["anchor"] + info["address"] + slide + 4
            observation = mapping.resolve(pc, slide)
            self.assertEqual(observation["offset"], 4)
            self.assertEqual(observation["declaration_line"], 3)
            self.assertIn("caller supplied", observation["association"])
            with self.assertRaises(ValueError):
                mapping.resolve(pc + 4, slide)
            with self.assertRaises(ValueError):
                trace.bind(src, PairedLinks.elf, PairedLinks.exe, "call_linux", "add", Path(tmp) / "bad")


if __name__ == "__main__":
    unittest.main()
