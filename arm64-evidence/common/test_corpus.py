#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Shows that `run` records what a program does, and that `compare` and `check` refuse what isn't as frozen."""

import concurrent.futures
import contextlib
import copy
import io
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.dont_write_bytecode = True
import corpus

UPSTREAM = Path(os.environ.get("RATTLE", corpus.HERE.parents[1] / "rattle")).resolve()
MANIFEST = corpus.load(corpus.MANIFEST)


def frozen():
    """A record with exactly the frozen results."""
    rows = []
    for case in MANIFEST["cases"]:
        row = {"label": case["label"], "sha256": ""}
        for protocol in corpus.PROTOCOLS:
            expect = case["expect"][protocol]
            streams = {it: corpus.expected_bytes(expect[it], UPSTREAM.parent) for it in ("stdout", "stderr")}
            row[protocol] = [corpus.encoded({"ending": expect["ending"], **streams})]
        rows.append(row)
    return {"host": {}, "runs": 1, "programs": rows}


def call(function, **args):
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        failed = function(SimpleNamespace(**args))
    return bool(failed), said.getvalue()


class Compare(unittest.TestCase):
    def setUp(self):
        self.record = frozen()
        self.rows = {it["label"]: it for it in self.record["programs"]}
        self.count = len(self.rows)

    def compare(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "result.json")
            corpus.write_json(path, self.record)
            return call(corpus.compare, result=path)

    def totals(self, protocol, raw, normalized, missing=0):
        return f"{protocol}: {raw} of {self.count} the same raw, {normalized} normalized, {missing} missing"

    def test_the_frozen_results_pass(self):
        failed, said = self.compare()
        self.assertFalse(failed)
        self.assertEqual(said.splitlines(), [self.totals(it, self.count, self.count) for it in corpus.PROTOCOLS])

    def test_one_changed_byte_fails(self):
        for stream in ("stdout", "stderr"):
            with self.subTest(stream):
                self.setUp()
                result = self.rows["library_bits"]["declared"][0]
                result[stream] = corpus.encoded({"it": corpus.decoded(result)[stream] + b"\n"})["it"]
                failed, said = self.compare()
                self.assertTrue(failed)
                self.assertIn(f"declared library/bits: {stream}\n", said)
                self.assertIn(self.totals("declared", self.count - 1, self.count - 1), said)
                self.assertIn(self.totals("bare", self.count, self.count), said)

    def test_a_panic_that_exits_with_101_is_the_same_only_once_normalized(self):
        panics = [it for it in MANIFEST["cases"] if it["expect"]["bare"]["ending"] == "signal SIGILL"]
        self.assertTrue(panics)
        for case in panics:
            self.rows[case["label"]]["bare"][0]["ending"] = "exit 101"
        failed, said = self.compare()
        self.assertTrue(failed)
        self.assertIn(self.totals("bare", self.count - len(panics), self.count), said)

    def test_another_ending_is_never_the_same(self):
        self.rows["library_bits"]["bare"][0]["ending"] = "signal SIGILL"
        self.assertIn(self.totals("bare", self.count - 1, self.count - 1), self.compare()[1])

    def test_a_missing_program_fails(self):
        self.record["programs"][0] = {"label": self.record["programs"][0]["label"], "missing": True}
        failed, said = self.compare()
        self.assertTrue(failed)
        self.assertIn(self.totals("bare", self.count - 1, self.count - 1, 1), said)

    def test_two_different_runs_fail(self):
        runs = self.rows["library_bits"]["bare"]
        runs.append(copy.deepcopy(runs[0]) | {"ending": "exit 1"})
        failed, said = self.compare()
        self.assertTrue(failed)
        self.assertIn("2 different runs", said)


class Run(unittest.TestCase):
    def program(self, text, **protocol):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "program")
            path.write_text("#!/bin/sh\n" + text)
            path.chmod(0o755)
            return corpus.execute(path, {"arguments": [], "ulimits": []} | protocol)

    def test_both_outputs_and_the_exit(self):
        self.assertEqual(self.program("printf 'a\\0b'; printf c >&2; exit 7"),
                         {"ending": "exit 7", "stdout": b"a\0b", "stderr": b"c"})

    def test_a_signal_isnt_an_exit(self):
        self.assertEqual(self.program("kill -ILL $$")["ending"], "signal SIGILL")
        self.assertEqual(self.program("exit 132")["ending"], "exit 132")

    def test_the_input_is_empty_and_the_folder_too(self):
        self.assertEqual(self.program("cat; ls -A; echo $#")["stdout"], b"0\n")

    def test_the_scratch_folder_holds_only_the_output(self):
        self.assertEqual(self.program('ls -A "$1"', arguments=[corpus.SCRATCH])["stdout"], b"output\n")

    def test_the_stack_limit(self):
        self.assertEqual(self.program("ulimit -s", ulimits=["-s 1024"])["stdout"], b"1024\n")

    def test_the_stack_limit_from_another_thread(self):
        """`run_cases` starts programs from other threads, where macOS refuses to lower the limit directly."""
        text = "ulimit -s; ulimit -c; env | sort; echo $#; kill -PIPE $$"
        given = {"ulimits": ["-s 1024"], "arguments": ["one", corpus.SCRATCH]}
        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            other = pool.submit(self.program, text, **given).result()
        self.assertEqual((other["ending"], other["stderr"]), ("signal SIGPIPE", b""))
        self.assertEqual(other["stdout"].splitlines()[:2], [b"1024", b"0"])
        self.assertEqual(other["stdout"].splitlines()[-1], b"2")
        names = {it.split(b"=")[0].decode() for it in other["stdout"].splitlines()[2:-1]}
        self.assertLessEqual(names - {"PWD", "OLDPWD", "SHLVL", "_"}, set(corpus.ENVIRONMENT))


class Check(unittest.TestCase):
    def test_the_checkout_is_as_frozen(self):
        failed, said = call(corpus.check, rattle=UPSTREAM)
        self.assertFalse(failed, said)

    def test_a_changed_source_fails(self):
        changed = copy.deepcopy(MANIFEST)
        changed["cases"][0]["sources"][0]["sha256"] = "0" * 64
        with tempfile.TemporaryDirectory() as folder:
            path, before = Path(folder, "manifest.json"), corpus.MANIFEST
            corpus.write_json(path, changed)
            corpus.MANIFEST = path
            try:
                failed, said = call(corpus.check, rattle=UPSTREAM)
            finally:
                corpus.MANIFEST = before
        self.assertTrue(failed)
        self.assertIn(changed["cases"][0]["sources"][0]["path"], said)


if __name__ == "__main__":
    unittest.main()
