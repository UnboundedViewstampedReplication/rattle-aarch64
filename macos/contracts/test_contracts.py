#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Portable preflight and separate real Apple Silicon AnTT and bootstrap tests."""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

import check
import translate
import watch

HERE = Path(__file__).resolve().parent
RELAY = (HERE / "relay.rt").read_bytes()
BROKEN = RELAY.replace("result ≡ x".encode(), "result ≡ y".encode())
CORE = os.environ.get("RATTLE_CORE")
PREFIX = os.environ.get("RATTLE_NATIVE_PREFIX")


def example(body, claim="x", count=1):
    args = ", ".join(f"{p}: bool" for p in "xyz"[:count])
    return (f"#[total] pub fn bit_test({args}) -> bool "
            f"ensures {{ result ≡ {claim} }} {{ {body} }}\n").encode()


KERNEL_CASES = (example("x"), RELAY, example("x || !x", "true"),
                example("x && !x", "false"), example("z && y || z && !y", "z", 3))


class Language(unittest.TestCase):
    def test_exact_model_and_control(self):
        c = translate.Parser(RELAY).parse()
        self.assertEqual(c.args, ("x", "y"))
        self.assertEqual(c.claim, "x")
        self.assertEqual(c.name, "bit_relay")
        self.assertEqual(c.statement(), "(x : Bit) → (y : Bit) → Same (computed x y) x")
        self.assertIn("computed = λ x y. (choose y x (choose (choose x low high) low high))",
                      c.core())
        self.assertEqual(c.core().count("reflexive (computed"), 4)
        self.assertNotIn("axiom", c.core())
        self.assertEqual(c.control(RELAY).body, c.body)
        self.assertIn("Same (computed x y) high", c.control(RELAY).core())
        self.assertEqual(c.harness()[1], b"false\nfalse\ntrue\ntrue\n")
        self.assertEqual(c.harness()[0].count("logic::bit_relay("), 4)
        self.assertTrue(all(a == w for _, a, w in c.table()))
        self.assertEqual([b for b, a, w in translate.Parser(BROKEN).parse().table() if a != w],
                         [(False, True), (True, False)])

    def test_operators_and_all_arities(self):
        for body, claim, count in [
            ("x", "x", 1), ("x || !x", "true", 1),
            ("x && !x", "false", 1), ("y && !x || x && y", "y", 2),
            ("if y || x && z { z } else { if !x { z } else { z } }", "z", 3),
            ("(if x { y } else { false }) || (!x && y)", "y", 2),
        ]:
            with self.subTest(body=body):
                data = example(body, claim, count)
                c = translate.Parser(data).parse()
                self.assertEqual(len(list(c.table())), 2 ** count)
                self.assertEqual(c.core().count("reflexive (computed"), 2 ** count)
                self.assertTrue(all(a == w for _, a, w in c.table()))
                self.assertTrue(any(a != w for _, a, w in c.control(data).table()))
        c = translate.Parser(example("x || y && !z", count=3)).parse()
        self.assertEqual(c.body, ("||", "x", ("&&", "y", ("!", "z"))))

    def test_whole_file_required(self):
        for source in [
            b"", b"\xff", RELAY * 2, RELAY + b"// ignore", RELAY + b"\x00",
            b" " * translate.MAX_BYTES + RELAY, RELAY.replace(b"pub", b"unsafe pub"),
            RELAY.replace(b"#[total]", b""), RELAY.replace(b"bool", b"u8"),
            RELAY.replace(b"bit_relay", b"main"), RELAY.replace(b"y:", b"x:"),
            RELAY.replace(b"ensures", b"requires"), RELAY.replace(b"result", b"x"),
            RELAY.replace(" ≡ ".encode(), "≡".encode()),
            example("x", "!x"), example("x", "z"), example("x", "x || false"),
            example("x; x"), example("bit_test(x)"), example("x = false"),
            example("x /* comment */"), example("x | x"), example("x & x"),
            example("x != false"), example("x &&"), example("!"), example("x y"),
            example("x && z"), example("if x { x }"), example("if x { x } else { x } && x"),
            example("if x { x } else { }"), example("!" * 160 + "x"),
        ]:
            with self.subTest(source=source[:90]), self.assertRaises(ValueError):
                translate.Parser(source).parse()

    def test_bad_evidence_does_not_count(self):
        c = translate.Parser(RELAY).parse()
        for result in [None, [], [0, "passed\n", ""], [0, "kernel: new\npassed\n", ""],
                       [1, "kernel: new\n", "other: TypeMismatch:"],
                       [3, "kernel: new\n", '"Contract.post": TypeMismatch:'],
                       [1, "kernel: new\n", '"Contract.post": ResourceLimitExceeded:']]:
            for reject in (False, True):
                with self.subTest(result=result), self.assertRaises(ValueError):
                    check.validate(result, c, reject=reject)


class Files(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name).resolve()
        self.source = self.work / "source.rt"
        self.source.write_bytes(RELAY)
        self.cache = self.work / "cache"
        self.state = self.work / "status"


class Preflight(Files):
    def test_snapshot_identity_and_regular_files(self):
        tool = self.work / "fixture"
        tool.write_bytes(b"fixture")
        tool.chmod(0o700)
        _, original = check.snapshot(self.source, tool)
        tool.write_bytes(b"changed")
        self.assertNotEqual(original, check.snapshot(self.source, tool)[1])
        tool.write_bytes(b"fixture")
        self.source.write_bytes(RELAY + b"\n")
        self.assertNotEqual(original, check.snapshot(self.source, tool)[1])
        link = self.work / "link.rt"
        link.symlink_to(self.source)
        with self.assertRaises(ValueError):
            check.snapshot(link, tool)

    def test_local_record_corruption(self):
        check.private(self.cache)
        entry = self.cache / "record"
        check.store(entry, {"sample": 12})
        self.assertEqual(check.load(entry), {"sample": 12})
        entry.write_bytes(entry.read_bytes().replace(b"12}", b"13}"))
        with self.assertRaises(ValueError):
            check.load(entry)
        self.cache.chmod(0o755)
        with self.assertRaises(ValueError):
            check.private(self.cache)

    def test_stale_status_even_without_worker(self):
        self.source.write_bytes(b"invalid")
        tool = Path(sys.executable).resolve()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(watch.watch(self.source, tool, self.state, once=True)["status"], "error")
        self.assertEqual(watch.status(self.source, tool, self.state)["status"], "error")
        self.source.write_bytes(RELAY)
        self.assertEqual(watch.status(self.source, tool, self.state)["status"], "stale")
        self.source.unlink()
        self.assertEqual(watch.status(self.source, tool, self.state)["status"], "stale")

    def test_unrelated_state_preserved(self):
        self.state.mkdir(mode=0o700)
        record = self.state / "status.json"
        record.write_text("unrelated")
        with self.assertRaises(ValueError):
            watch.watch(self.source, Path(sys.executable).resolve(), self.state, once=True)
        self.assertEqual(record.read_text(), "unrelated")

    def test_no_checker_no_publication(self):
        output = self.work / "app"
        with self.assertRaises(ValueError):
            check.check(self.source, self.work / "absent", self.cache, self.work, output)
        self.assertFalse(output.exists())
        self.assertFalse(self.cache.exists())

    def test_ci_inputs(self):
        if PREFIX and not CORE:
            self.fail("RATTLE_NATIVE_PREFIX requires RATTLE_CORE")


@unittest.skipUnless(CORE, "set RATTLE_CORE to run the real native kernel")
class Native(Files):
    def setUp(self):
        super().setUp()
        self.tool = Path(CORE).absolute()

    def test_real_kernel(self):
        for source in KERNEL_CASES:
            with self.subTest(source=source):
                self.source.write_bytes(source)
                report = check.check(self.source, self.tool)
                self.assertFalse(report["receipt_reused"])
                self.assertEqual(report["source_sha256"], check.sha(source))
                self.assertEqual(report["control"], "IndexMismatch")
                self.assertFalse(report["rattle_verdict"])

    def test_counterexample(self):
        self.source.write_bytes(BROKEN)
        with self.assertRaisesRegex(check.Rejected, "x=false, y=true"):
            check.check(self.source, self.tool, self.cache)
        self.assertFalse(self.cache.exists())

    def test_real_receipts(self):
        self.assertFalse(check.check(self.source, self.tool, self.cache)["receipt_reused"])
        first = next(self.cache.glob("*.json"))
        self.assertTrue(check.check(self.source, self.tool, self.cache)["receipt_reused"])
        self.source.write_bytes(RELAY + b"\n")
        self.assertFalse(check.check(self.source, self.tool, self.cache)["receipt_reused"])
        self.assertEqual(len(list(self.cache.glob("*.json"))), 2)
        self.source.write_bytes(RELAY)
        data = check.load(first)
        data["control"] = data["accepted"]
        check.store(first, data)
        with self.assertRaises(ValueError):
            check.check(self.source, self.tool, self.cache)
        first.write_text("corrupt")
        with self.assertRaises(ValueError):
            check.check(self.source, self.tool, self.cache)

    def test_live_and_stopped(self):
        tool = self.work / "checker"
        shutil.copy(self.tool, tool)
        process = subprocess.Popen([sys.executable, "-B", HERE / "watch.py", "start", self.source,
                                    "--checker", tool, "--state", self.state, "--interval", "0.1"],
                                   stdout=subprocess.DEVNULL)
        def wait_for(expected):
            until = time.monotonic() + 130
            while process.poll() is None and time.monotonic() < until:
                state = watch.status(self.source, tool, self.state)
                if state["status"] == expected:
                    return
                if state["status"] == "error":
                    self.fail(state)
                time.sleep(0.1)
            self.fail(f"watcher failed to reach {expected}")
        try:
            wait_for("checked")
            self.source.write_bytes(BROKEN)
            wait_for("rejected")
            self.source.write_bytes(RELAY)
            wait_for("checked")
        finally:
            process.terminate()
            process.wait(timeout=10)
        self.assertEqual(watch.status(self.source, tool, self.state)["status"], "checked")
        self.source.write_bytes(RELAY + b"\n")
        self.assertEqual(watch.status(self.source, tool, self.state)["status"], "stale")
        self.source.write_bytes(RELAY)
        tool.write_bytes(b"changed")
        self.assertEqual(watch.status(self.source, tool, self.state)["status"], "stale")

    @unittest.skipUnless(PREFIX, "set RATTLE_NATIVE_PREFIX to build and execute")
    def test_real_bootstrap(self):
        output = self.work / "relay"
        command = [sys.executable, "-B", HERE / "check.py", self.source, "--checker", self.tool,
                   "--prefix", Path(PREFIX), "-o", output]
        self.source.write_bytes(BROKEN)
        result = subprocess.run(command, capture_output=True, timeout=130)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(b"IndexMismatch", result.stderr)
        self.assertFalse(output.exists())
        self.source.write_bytes(RELAY)
        result = subprocess.run(command, capture_output=True, timeout=2000)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertFalse(report["macho_proved"])
        self.assertEqual(report["source_sha256"], check.sha(RELAY))
        self.assertEqual(report["macho_sha256"], check.install.digest(output))
        self.assertEqual(subprocess.check_output([output], timeout=30), b"false\nfalse\ntrue\ntrue\n")


if __name__ == "__main__":
    unittest.main()
