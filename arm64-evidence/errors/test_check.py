#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check that check.py finds each planted fault of a compiler, with a stand-in for the compiler."""
import contextlib
import io
import json
import os
from pathlib import Path
import signal
import sys
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True
import check

# It refuses each line with `bad` in it. FAULT names what it does wrong.
COMPILER = '''#!%s
import os, signal, sys, time
from pathlib import Path
fault, words = os.environ.get("FAULT", ""), sys.argv[1:]
output, source = Path(words[words.index("--output") + 1]), Path(words[-1])
if words[0] == "interface" and "--codegen-output" in words:
    output.write_text("interface")
    Path(words[words.index("--codegen-output") + 1]).write_text("layouts")
    sys.exit()
for option in ("--interface", "--codegen-interface"):
    assert Path(words[words.index(option) + 1]).is_file()
lines = source.read_text().splitlines()
bad = [(n, it) for n, it in enumerate(lines, 1) if "bad" in it]
if fault == "accepts" or not bad and fault != "replays":
    output.write_text("object")
    sys.exit()
bad = bad[:-1] if fault == "misses one" else bad
report = ""
for n, it in bad:
    column, name, n = it.index("bad") + 1, "good" if fault == "other class" else "bad", 2 if fault == "one place" else n
    column += fault == "other column"
    margin = " " * len(str(n))
    report += f"error: `{name}` isn't allowed\\n{margin}--> {source}:{n}:{column}\\n{margin} |\\n{n} | {it}\\n{margin} | {' ' * (column - 1)}^^^\\n\\n"
report += f"found {len(bad)} error{'s' * (len(bad) != 1)}\\n"
if fault == "replays":
    report = source.with_suffix(".stderr").read_text()
if fault == "crashes after":
    report += "panicked at app.rs:1:1:\\n"
if fault != "crashes silently":
    sys.stderr.write(report)
    sys.stderr.flush()
if fault.startswith("crashes"):
    # A signal that leaves a crash report on a Mac would fill its log folder.
    os.kill(os.getpid(), signal.SIGILL if sys.platform == "linux" else signal.SIGKILL)
if fault == "writes":
    output.write_text("object")
if fault == "writes elsewhere":
    output.with_name("app").write_text("program")
if fault == "writes beside":
    source.with_suffix(".o").write_text("object")
if fault == "prints":
    print("compiled")
if fault == "hangs":
    time.sleep(60)
sys.exit(2 if fault == "status" else 1)
''' % sys.executable

CORE = 'load("//bazel:rules.bzl", "rattle_library")\nrattle_library(name = "core", uses_core = False)\n'
TESTS = '''load("//tests:defs.bzl", "errors_test")
[errors_test(name = src.removesuffix(".rt") + "_test", src = src, expected = src.removesuffix(".rt") + ".stderr",
             deps = ["//library/core"]) for src in glob(["*.rt"])]
'''
SOURCE = "// A test.\nfn first() { bad }\nfn fine() {}\nfn second() { bad }\n"
REPORT = """error: `bad` isn't allowed
 --> it.rt:2:14
  |
2 | fn first() { bad }
  |              ^^^

error: `bad` isn't allowed
 --> it.rt:4:15
  |
4 | fn second() { bad }
  |               ^^^

found 2 errors
"""

SIGNAL = "SIGILL" if sys.platform == "linux" else "SIGKILL"
# What check.py has to say of each fault, for the source as it is.
FAULTS = {
    "accepts": ["accepted", "wrote", "report"],
    "crashes": ["crash"],
    "crashes silently": ["crash", "report"],
    "crashes after": ["crash", "report"],
    "status": ["status"],
    "hangs": ["timeout"],
    "writes": ["wrote"],
    "writes elsewhere": ["wrote"],
    "prints": ["stdout"],
    "other class": ["class"],
    "misses one": ["class"],
    "other column": ["location"],
}


class Check(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.top = Path(folder.name).resolve()
        for path, text in {"library/core/BUILD.bazel": CORE, "library/core/src/lib.rt": "", "tests/errors/BUILD.bazel": TESTS,
                           "tests/errors/it.rt": SOURCE, "tests/errors/it.stderr": REPORT}.items():
            (self.top / "rattle" / path).parent.mkdir(parents=True, exist_ok=True)
            (self.top / "rattle" / path).write_text(text)
        self.compiler = self.top / "compiler"
        self.compiler.write_text(COMPILER)
        self.compiler.chmod(0o755)
        for name, value in {"ROOT": self.top / "rattle", "FOLDERS": ("library", "tests")}.items():
            patch = mock.patch.object(check, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_each_report_is_kept(self):
        """Tests that run at once don't share a file."""
        folder = self.top / "rattle/tests/errors"
        for n in range(24):
            for suffix, text in ((".rt", SOURCE), (".stderr", REPORT)):
                (folder / f"it{n}{suffix}").write_text(text.replace("it.rt", f"it{n}.rt"))
        out = self.top / "many"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(check.run_all(self.compiler, out, 4))
        kept = {it.name: it.read_text() for it in (out / "reports").glob("*.stderr")}
        self.assertEqual(kept, {f"tests.errors.{it.stem}_test.stderr": it.read_text() for it in folder.glob("*.stderr")})
        self.assertEqual(len(kept), 25)

    def run_with(self, fault, seconds=30):
        out = self.top / (fault.replace(" ", "-") or "none")
        with mock.patch.dict(os.environ, {"FAULT": fault}), mock.patch.object(check, "SECONDS", seconds):
            with contextlib.redirect_stdout(io.StringIO()):
                ok = check.run_all(self.compiler, out, 1)
        record = json.loads((out / "results.json").read_text())
        self.assertEqual(ok, record["passed"])
        self.assertEqual(record["tests"], 1)
        return record, record["results"][0]["faults"]

    def test_right_compiler(self):
        record, faults = self.run_with("")
        self.assertEqual((record["passed"], faults, record["errors"]), (True, [], 2))
        self.assertEqual(record["good_source"][:2], ["accepted", "wrote"])

    def test_each_fault(self):
        for fault, kinds in FAULTS.items():
            with self.subTest(fault):
                record, faults = self.run_with(fault, 1 if fault == "hangs" else 30)
                self.assertFalse(record["passed"])
                self.assertEqual([kind for kind, _ in faults if not kind.startswith("moved ")], kinds)
                self.assertEqual([kind[6:] for kind, _ in faults if kind.startswith("moved ")], kinds)
                if "crash" in kinds:
                    self.assertIn(["crash", SIGNAL], faults)

    def test_recorded_place(self):
        """A compiler that repeats a recorded report is right until the source moves."""
        for fault in ("replays", "one place"):
            with self.subTest(fault):
                record, faults = self.run_with(fault)
                self.assertFalse(record["passed"])
                self.assertIn("moved location", [kind for kind, _ in faults])
        self.assertEqual([kind for kind, _ in self.run_with_new("replays")], ["moved location"])

    def run_with_new(self, fault):
        (self.top / fault).rename(self.top / "earlier")
        return self.run_with(fault)[1]

    def test_changed_sources(self):
        record, _ = self.run_with("writes beside")
        self.assertEqual((record["passed"], record["sources_unchanged"]), (False, False))

    def test_same(self):
        self.run_with("")
        first, second = self.top / "none/results.json", self.top / "second.json"
        record = json.loads(first.read_text())
        for change, wanted in (({}, True), ({"passed": False}, False), ({"sources": "0"}, False), ({"results": []}, False)):
            second.write_text(json.dumps(record | change))
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(check.is_same(first, second), wanted, change)


class Reports(unittest.TestCase):
    def test_parse(self):
        found = check.parse(REPORT)
        self.assertEqual([(it.kind, it.places[0].line, it.places[0].column) for it in found],
                         [("`…` isn't allowed", 2, 14), ("`…` isn't allowed", 4, 15)])

    def test_damaged_reports(self):
        for change in (("found 2", "found 3"), ("found 2 errors\n", ""), ("4 | fn", "5 | fn"), ("^^^\n\n", "^^^\n"),
                       ("error: `bad`", "warning: `bad`"), ("found", "panicked\nfound"), ("  |              ^^^", "  |             ^^^")):
            with self.subTest(change), self.assertRaises(ValueError):
                check.parse(REPORT.replace(*change))

    def test_misplaced(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "it.rt").write_text(SOURCE)
            self.assertEqual(check.misplaced(check.parse(REPORT), Path(folder)), [])
            (Path(folder) / "it.rt").write_text(check.ADDED + SOURCE)
            self.assertEqual(len(check.misplaced(check.parse(REPORT), Path(folder))), 2)
            moved = check.moved(check.parse(REPORT), "it.rt")
            self.assertEqual(check.misplaced(moved, Path(folder)), [])


@unittest.skipUnless((check.ROOT / "tests/errors").is_dir(), "needs the whole checkout")
class Suite(unittest.TestCase):
    def test_every_report_is_read(self):
        """Each expected report belongs to a test, but for the one of another machine and the test runner's own."""
        wanted = check.tests()
        used = {f"{it.package}/{it.expected}" for it in wanted}
        every = {it.relative_to(check.ROOT).as_posix() for top in check.FOLDERS for it in (check.ROOT / top).rglob("*.stderr")}
        self.assertEqual(every - used, {"tests/language/errors/target.stderr", "tests/runner/captures.stderr"})
        self.assertEqual(len(wanted), len(used))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(check.list_tests())

    def test_recorded_runs(self):
        """What results.json records of each run is what every test's expected report gives."""
        lines = "".join(f"{it.label} 1 {check.digest((check.ROOT / it.package / it.expected).read_bytes())}\n" for it in check.tests())
        record = json.loads((Path(__file__).parent / "results.json").read_text())
        self.assertEqual({it["host"].split()[0] for it in record["runs"]}, {"macOS", "Linux"})
        for it in record["runs"]:
            self.assertEqual((it["passed"], it["failed"], it["reports"]), (True, 0, check.digest(lines.encode())))


if __name__ == "__main__":
    unittest.main()
