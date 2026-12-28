#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the suite's reading of the BUILD files, its use of upstream's script and the recorded results.

It needs no Rattle compiler, and runs on Linux too."""
import concurrent.futures
import contextlib
import csv
import io
from pathlib import Path
import shutil
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest import mock

sys.dont_write_bytecode = True
import suite
from suite import corpus

SUITE = suite.Suite()


class Declarations(unittest.TestCase):
    def test_every_program_of_the_common_set_is_there_as_it_is_declared(self):
        for case in corpus.load(corpus.MANIFEST)["cases"]:
            test, = {name for name, it in SUITE.tests.items() for label in case["tests"]
                     if label.removeprefix("//tests/") in {f"{name.partition(':')[0]}:{one}" for one in it.get("declared", ())}}
            rule = SUITE.tests[test]["rule"]
            self.assertIsNone(SUITE.tests[test]["excluded"], test)
            self.assertEqual((rule["status"], rule["ulimits"]),
                             (case["upstream"]["status"], case["protocols"]["declared"]["ulimits"]), test)

    def test_an_o3_program_that_no_macro_made_is_a_test_of_its_own(self):
        self.assertEqual(SUITE.tests["programs/assuming:assuming.o3"]["modes"], ("o3",))
        self.assertNotIn("arrays/lengths:lengths.o3", SUITE.tests)
        self.assertNotIn("arrays/lengths:lengths.baseline", SUITE.tests)

    def test_a_large_image_is_refused_before_it_is_written_as_text(self):
        """One such text had 10 GB, and three at once filled a disk."""
        def step(_, kind, crate, output, *words):
            with open(output, "wb") as file:
                file.truncate(suite.LARGEST + 1)
            return ""

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(suite.Builder, "step", step), \
                mock.patch.object(suite.levels, "command") as command:
            builder = suite.Builder(Path("rattle"), Path(folder), SUITE)
            builder.parts.mkdir()
            with self.assertRaises(suite.levels.Failed) as caught:
                builder.program(SUITE.tests["main:unit"], "baseline", Path(folder))
            self.assertEqual(caught.exception.args[0], "translate")
            command.assert_not_called()

    def test_what_a_crate_is_compiled_with(self):
        conditions = SUITE.crate("tests/dialect/conditions", "conditions")
        self.assertEqual(conditions.words, ["--crate-name", "conditions", "--feature", "conditions/loud"])
        self.assertIn(("tests/dialect/conditions/gauges", "gauges"), conditions.deps)
        released = SUITE.crate("tests/dialect/conditions/assertions/released", "released")
        self.assertEqual(released.words[2:], ["--no-debug-assertions", "released"])
        self.assertEqual(SUITE.crate("library/core", "core").deps, [])
        self.assertEqual(SUITE.crate("tests/config", "deeper_overflows").sizes, ["--stack-size", "134217728"])
        self.assertEqual(SUITE.crate("tests/config", "deeper_finishes").sizes, [])

    def test_crates_come_after_those_that_they_use(self):
        for name, test in SUITE.tests.items():
            if test["excluded"]:
                continue
            before = set()
            for it in SUITE.below(SUITE.crate(test["package"], test["name"])):
                self.assertLessEqual(set(it.deps), before, name)
                self.assertTrue((SUITE.files.root / it.root).is_file(), it.root)
                before.add(it.key)

    def test_threads_can_ask_for_a_package_that_nobody_has_read(self):
        run = SUITE.files.run

        def slowly(*words):
            time.sleep(0.05)
            return run(*words)

        with mock.patch.object(SUITE.files, "packages", {}), mock.patch.object(SUITE.files, "run", slowly), \
                concurrent.futures.ThreadPoolExecutor(3) as pool:
            found = list(pool.map(lambda _: SUITE.crate("library/core", "core").words, range(3)))
        self.assertEqual(found, [["--crate-name", "core", "--library-crates", "core"]] * 3)

    def test_only_foreign_starts_x86_and_huge_programs_and_crate_tests_are_left_out(self):
        reasons = {it["excluded"] for it in SUITE.tests.values()}
        self.assertEqual(reasons, {None, suite.X86, suite.HOSTED, suite.JOINED, suite.CRATE, suite.HUGE})


class Script(unittest.TestCase):
    """Upstream's own shell script, run with small shell programs in place of the tests' own."""

    def run_as(self, test, body):
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder, "program")
            program.write_text("#!/bin/sh\n" + body)
            program.chmod(0o755)
            with suite.levels.no_crash_reports():
                return suite.execute(SUITE.script(SUITE.tests[test], program))

    def test_the_declared_status_and_output_pass(self):
        output = SUITE.files.root / "tests/programs/allowing/output"
        found = self.run_as("programs/allowing:allowing", f"cat '{output}'; echo said >&2; exit 7")
        self.assertEqual((found["status"], found["passed"], found["stderr"]["text"]), (7, True, "said\n"))
        self.assertEqual(found["stdout"]["sha256"], corpus.digest(output.read_bytes()))

    def test_another_status_or_output_fails(self):
        output = SUITE.files.root / "tests/programs/allowing/output"
        for body in (f"cat '{output}'; exit 6", "exit 7", f"cat '{output}'; echo; exit 7"):
            self.assertFalse(self.run_as("programs/allowing:allowing", body)["passed"], body)

    def test_an_output_that_no_fixture_declares_fails(self):
        self.assertTrue(self.run_as("programs/hello:hello", f"cat '{SUITE.files.root}/tests/programs/hello/output'")["passed"])
        self.assertTrue(self.run_as("programs/dekker:dekker", "exit 0")["passed"])
        self.assertFalse(self.run_as("programs/dekker:dekker", "echo more")["passed"])

    def test_a_signal_gives_the_shell_s_status(self):
        found = self.run_as("main:never", "kill -ILL $$")
        self.assertEqual((found["status"], found["passed"]), (132, True))

    def test_input_arguments_and_variables_arrive(self):
        self.assertTrue(self.run_as("programs/cat:cat", "cat")["passed"])
        found = self.run_as("programs/inputs/echo:echo", 'printf "%s\\n" "$#" "$2" "$3"')
        self.assertEqual(found["stdout"]["text"], "3\n\ntwo words\n")
        self.assertTrue(self.run_as("programs/inputs/variable:variable", '[ "$MODEL$MODE" = otherfast ] && exit 102')["passed"])

    def test_files_that_a_genrule_makes_arrive(self):
        found = self.run_as("programs/quadratic/solve:solve",
                            "[ $(wc -c) = 24 ] && printf '\\0\\0\\0\\0\\0\\0\\010\\100'")
        self.assertEqual((found["status"], found["passed"], found["stdout"]["bytes"]), (0, True, 8))

    def test_a_program_gets_its_scratch_folder_and_the_record_hides_its_name(self):
        found = self.run_as("programs/dekker:dekker", 'echo "$1" >&2; [ -d "$1" ]')
        self.assertEqual((found["passed"], found["stderr"]["text"]), (True, "$TOP/scratch\n"))

    def test_the_term_signal_comes_after_the_first_output(self):
        output = SUITE.files.root / "tests/programs/linux/signals/output"
        found = self.run_as("programs/linux/signals:signals",
                            f"trap 'exit 15' TERM\ncat '{output}'\nwhile :; do sleep 0.05; done")
        self.assertEqual((found["status"], found["passed"]), (15, True))

    def test_a_program_that_hangs_is_a_timeout(self):
        with mock.patch.object(suite, "TIMEOUT", 1):
            found = self.run_as("programs/dekker:dekker", "sleep 60")
        self.assertEqual((found["status"], found["passed"]), ("timeout", False))

    def test_a_refused_limit_is_found_before_the_test(self):
        huge = SimpleNamespace(tests={"it": {"rule": {"ulimits": ["-s 8192", "-n nonsense"]}}})
        self.assertEqual(suite.refused(huge), ["-n nonsense"])


SOURCES = corpus.load(suite.RESULTS / "details.json")["sources"]
# The `rattle` folder before 0e862899b, which added language/float_equality.
BEFORE = "7ae0392ad6797cc8dc733f64f8834e8aab48233c"


@unittest.skipUnless(suite.available(SOURCES), "this clone lacks the sources that the results are of")
class Recorded(unittest.TestCase):
    def check(self, results=suite.RESULTS, reasons=suite.REASONS):
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            wrong = suite.check(SimpleNamespace(results=results, reasons=reasons))
        return wrong, said.getvalue()

    def edited(self, mode, change):
        """The result of `check` after a change of one mode's lines."""
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder, "results")
            shutil.copytree(suite.RESULTS, copy)
            lines = (copy / f"{mode}.tsv").read_text().splitlines(keepends=True)
            change(lines)
            (copy / f"{mode}.tsv").write_text("".join(lines))
            return self.check(copy)

    def test_the_record_is_complete_and_explained(self):
        wrong, said = self.check()
        self.assertFalse(wrong, said)

    def test_a_test_that_upstream_added_later_is_not_missing(self):
        later = "language/float_equality:float_equality"
        self.assertIn(later, SUITE.tests)
        self.assertNotIn(later, suite.declared_in(BEFORE).tests)

    def test_a_missing_test_is_noticed(self):
        self.assertTrue(self.edited("quick", lambda lines: lines.pop(5))[0])

    def test_a_pass_with_another_status_is_noticed(self):
        def change(lines):
            at = next(n for n, it in enumerate(lines) if it.startswith("main:unit\tpass\t0"))
            lines[at] = lines[at].replace("pass\t0", "pass\t1", 1)
        self.assertTrue(self.edited("o3", change)[0])

    def test_a_failure_without_a_reason_is_noticed(self):
        def change(lines):
            at = next(n for n, it in enumerate(lines) if it.startswith("main:unit\tpass"))
            lines[at] = lines[at].replace("pass", "fail", 1)
        self.assertTrue(self.edited("baseline", change)[0])

    def test_a_reason_for_a_test_that_passed_is_noticed(self):
        with tempfile.TemporaryDirectory() as folder:
            reasons = Path(folder, "reasons.tsv")
            shutil.copy(suite.REASONS, reasons)
            with open(reasons, "a", encoding="utf-8") as file:
                csv.writer(file, delimiter="\t").writerow(["main:unit", "o3", "macos", "none"])
            self.assertTrue(self.check(reasons=reasons)[0])


if __name__ == "__main__":
    unittest.main()
