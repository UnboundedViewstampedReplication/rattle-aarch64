#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the comparison of levels and the recorded run without a Rattle compiler."""
import base64
import contextlib
import copy
import io
import json
from pathlib import Path
import platform
import struct
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest import mock

sys.dont_write_bytecode = True
import levels
from levels import corpus

MANIFEST = corpus.load(corpus.MANIFEST)
CASES = {it["label"]: it for it in MANIFEST["cases"]}
REPORTS = Path.home() / "Library/Logs/DiagnosticReports"


def frozen(case):
    """What the program did on Linux, as a run records it."""
    row = {"label": case["label"], "sha256": ""}
    for protocol in corpus.PROTOCOLS:
        expect = case["expect"][protocol]
        streams = {it: base64.b64encode(levels.expected(expect[it])).decode() for it in levels.STREAMS}
        row[protocol] = [levels.packed({"ending": expect["ending"], **streams}, expect)]
    return row


class Differences(unittest.TestCase):
    def setUp(self):
        self.record = {"programs": [frozen(it) for it in MANIFEST["cases"]]}
        self.rows = {it["label"]: it for it in self.record["programs"]}
        self.panicking = next(it for it in MANIFEST["cases"]
                              if it["expect"]["declared"]["ending"] == "signal SIGILL")
        self.count = len(self.rows)

    def found(self, protocol="declared"):
        return levels.differences("o3", self.record, MANIFEST)[protocol]

    def test_frozen_results_are_the_same_and_need_no_bytes(self):
        self.assertNotIn("base64", json.dumps(self.record))
        for protocol in corpus.PROTOCOLS:
            found = self.found(protocol)
            self.assertEqual((found["raw"]["same"], found["normalized"]["same"]), (self.count, self.count))
            self.assertEqual(found["different_between_runs"], {})

    def test_a_panic_that_exits_with_101_is_only_the_same_once_normalized(self):
        self.rows[self.panicking["label"]]["declared"][0]["ending"] = "exit 101"
        found = self.found()
        self.assertEqual(found["raw"]["different"], {self.panicking["id"]: ["exit 101, not signal SIGILL"]})
        self.assertEqual(found["normalized"]["same"], self.count)
        self.assertEqual(found["endings_linux_then_mac"]["signal SIGILL -> exit 101"], 1)

    def test_another_signal_is_a_difference_in_both(self):
        self.rows[self.panicking["label"]]["declared"][0]["ending"] = "signal SIGSEGV"
        found = self.found()
        self.assertEqual((found["raw"]["same"], found["normalized"]["same"]), (self.count - 1, self.count - 1))

    def test_a_changed_byte_is_a_difference_in_both(self):
        for stream in levels.STREAMS:
            label = self.panicking["label"]
            expect = CASES[label]["expect"]["declared"]
            result = levels.unpacked(self.rows[label]["declared"][0], expect)
            result[stream] = base64.b64encode(base64.b64decode(result[stream]) + b"!").decode()
            self.rows[label]["declared"] = [levels.packed(result, expect)]
            self.assertEqual(levels.unpacked(self.rows[label]["declared"][0], expect), result)
            found = self.found()
            self.assertEqual(found["raw"]["same"], self.count - 1)
            self.assertIn(stream, found["normalized"]["different"][self.panicking["id"]])

    def test_a_result_with_a_wrong_digest_is_refused(self):
        row = copy.deepcopy(self.rows[self.panicking["label"]]["declared"][0])
        row["stderr"]["base64"] = base64.b64encode(b"other").decode()
        with self.assertRaises(ValueError):
            levels.unpacked(row, self.panicking["expect"]["declared"])

    def test_missing_and_unsteady_programs_are_counted(self):
        first, second = list(self.rows)[:2]
        self.rows[first]["missing"] = True
        self.rows[second]["bare"] *= 2
        found = self.found("bare")
        self.assertEqual(found["not_built"], [CASES[first]["id"]])
        self.assertEqual(found["different_between_runs"], {CASES[second]["id"]: 2})
        self.assertEqual(found["raw"]["same"], self.count - 1)


def wrapper(give=levels.GIVE_FRAME, skipped=5, fill=levels.RETURN):
    """O3's wrapper of shared code at a multiple of 16, without what it does before the call. The body is a `ret`."""
    return levels.FRAME + struct.pack("<7I", give, levels.CALL + skipped, *levels.CLOSE_FRAME, fill, levels.RETURN)


class Steps(unittest.TestCase):
    def test_notes(self):
        said = ("note: `app::many` is left to the baseline generator (select: a call has too many words)\n"
                "note: `core::sort::<u8>` stays shared in `app::main` and 2 more (specialize: no fuel)\n")
        self.assertEqual(levels.notes(said), [
            ["app::many", levels.LEFT, "select: a call has too many words"],
            ["core::sort::<u8>", "stays shared in `app::main` and 2 more", "specialize: no fuel"]])

    def test_only_code_that_is_in_the_program_counts_as_left(self):
        rows = (("app::main", bytes(8)), ("app::up::call-0", levels.FRAME), ("app::shared", wrapper()),
                ("app::odd", levels.FRAME), ("core::cast#1f", levels.FRAME), ("core::free", bytes(8)),
                ("app::f.thunk", levels.FRAME))
        noted = {"app::up::call-0", "app::Gone::VALUE", "core::cast", "core::free", "app::shared"}
        with tempfile.TemporaryDirectory() as folder:
            elf = Path(folder) / "elf"
            elf.write_bytes(b"".join(code.ljust(48, b"\0") for _, code in rows))
            found = [(name, 48 * n, len(code), 48 * n) for n, (name, code) in enumerate(rows)]
            with mock.patch.object(levels.validate, "_functions", return_value=found):
                about = levels.functions(elf, "app", "o3", noted)
                self.assertEqual(levels.functions(elf, "app", "baseline", set())["framed"], 4)
        self.assertEqual(about, {"own_functions": 4, "library_functions": 2, "thunks": 1, "wrappers": 1,
                                 "left": ["app::up::call-0", "core::cast#1f"], "other_framed": ["app::odd"]})

    def test_a_wrapper_calls_the_body_that_follows_it(self):
        self.assertTrue(levels.wraps(wrapper(), 0))
        for code, address in ((wrapper(give=levels.GIVE_FRAME + 1), 0), (wrapper(skipped=6), 0), (wrapper(fill=0), 0),
                              (wrapper(), 4), (wrapper()[:-4], 0), (levels.FRAME, 0)):
            self.assertFalse(levels.wraps(code, address))

    def test_every_case_has_one_main_file(self):
        for case in MANIFEST["cases"]:
            self.assertTrue((levels.RATTLE / levels.main_file(case)).is_file())

    def test_a_stopped_run_goes_on(self):
        with tempfile.TemporaryDirectory() as folder:
            args = SimpleNamespace(out=Path(folder), levels=("baseline", "o3"), only="^dialect/", disk=0, jobs=2)
            done = []

            def one(level, case):
                done.append((level, case["id"]))
                return {"label": case["label"]}

            with contextlib.redirect_stdout(io.StringIO()):
                steps = levels.each("build", args, one)
                next(steps)
                steps.close()
                before = len(done)
                self.assertGreater(before, 0)
                list(levels.each("build", args, one))
            self.assertEqual(len(done), len(set(done)))
            self.assertEqual(len(done), 2 * sum(it["id"].startswith("dialect/") for it in MANIFEST["cases"]))

    def test_too_little_disk_stops_it(self):
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(SystemExit):
            levels.enough_disk(Path(folder), 1e9)

    @unittest.skipUnless(platform.system() == "Darwin", "needs macOS")
    def test_a_crash_keeps_its_signal_and_leaves_no_report(self):
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / "rattle-levels-crash"
            source = "int main(int n, char **w) { if (n == 1) __asm__(\"udf #0\"); __builtin_debugtrap(); }"
            subprocess.run(["xcrun", "clang", "-x", "c", "-", "-o", program], input=source, text=True, check=True)
            with levels.no_crash_reports() as answered:
                for words, status in (([], -4), (["trap"], -5)):
                    self.assertEqual(subprocess.run([program, *words], preexec_fn=lambda: None).returncode, status)
            self.assertEqual(answered["crashes"], 2)
            time.sleep(5)
            self.assertEqual(list(REPORTS.glob(program.name + "*")), [])


@unittest.skipUnless(levels.RESULTS.is_dir(), "no recorded run")
class Recorded(unittest.TestCase):
    def test_the_summary_is_of_the_raw_results(self):
        recorded = corpus.load(levels.RESULTS / "summary.json")
        self.assertEqual(recorded, json.loads(json.dumps(levels.summary(levels.RESULTS, levels.COMPARED))))

    def test_both_levels_have_every_program_of_the_set(self):
        for level in levels.COMPARED:
            for kind in ("raw", "build"):
                rows = corpus.load(levels.RESULTS / f"{kind}-{level}.json")["programs"]
                self.assertEqual([it["label"] for it in rows], list(CASES))

    def test_the_common_set_reads_a_level(self):
        """`corpus.py compare` has to count the same."""
        for level in levels.COMPARED:
            with tempfile.TemporaryDirectory() as folder:
                path, said = Path(folder) / "record.json", io.StringIO()
                levels.record(SimpleNamespace(level=level, results=levels.RESULTS, file=path))
                with contextlib.redirect_stdout(said):
                    corpus.compare(SimpleNamespace(result=path))
            for protocol, found in levels.differences(
                    level, corpus.load(levels.RESULTS / f"raw-{level}.json"), MANIFEST).items():
                self.assertIn(f"{protocol}: {found['raw']['same']} of {len(CASES)} the same raw, "
                              f"{found['normalized']['same']} normalized, {len(found['not_built'])} missing",
                              said.getvalue())

    def test_no_path_of_the_machine(self):
        for path in levels.RESULTS.iterdir():
            self.assertNotRegex(path.read_text(), "/Users/|/var/folders/")


if __name__ == "__main__":
    unittest.main()
