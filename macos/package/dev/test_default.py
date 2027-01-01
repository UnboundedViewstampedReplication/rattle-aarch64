#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Which command the launcher starts, and when a plain build stops for want of proof records.

The compilers are stand-ins: it builds and proves nothing. The proof cache is the real one."""
import json
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / "host"), str(HERE.parents[1]),
                str(HERE.parents[1] / "native")]
import build  # noqa: E402
import driver_files  # noqa: E402
import report  # noqa: E402
import test_runner  # noqa: E402
from proof_cache import Cache, NotProved, environment  # noqa: E402


class Default(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        kit = Path(self.tmp.name)
        (kit / "bin").mkdir()
        shutil.copy(HERE / "rattle-mac", kit / "bin/rattle-mac")
        for name in ("rattle-native", "rattle-baseline"):
            (kit / "bin" / name).write_text(f'#!/bin/sh\necho "{name} $*"\n')
            (kit / "bin" / name).chmod(0o755)
        (kit / "share/rattle/host").mkdir(parents=True)
        (kit / "share/rattle/host/build.py").write_text("import sys\nprint('build.py', *sys.argv[1:])\n")
        (kit / "share/rattle/host/rattle-mac-check").write_text("#!/bin/sh\n")
        (kit / "share/rattle/host/rattle-mac-check").chmod(0o755)
        self.kit = kit

    def run_it(self, *words):
        return subprocess.run([self.kit / "bin/rattle-mac", *words], capture_output=True, text=True)

    def started(self, words, expected, noted):
        done = self.run_it(*words)
        self.assertEqual((done.returncode, done.stdout), (0, expected + "\n"), done.stderr)
        self.assertEqual("no theorem covers it" in done.stderr, noted, done.stderr)

    def test_a_plain_build_checks_proofs(self):
        self.started(["a.rt", "-o", "a"], "build.py --prove --default a.rt -o a", False)
        self.started(["p.crates", "-o", "a", "--run", "--", "--unproved"],
                     "build.py --prove --default p.crates -o a --run -- --unproved", False)
        self.started(["a.rt", "--prove", "--o3", "-o", "a"], "build.py --prove a.rt --prove --o3 -o a", False)
        self.started(["a.rt", "--prove", "--quick", "-o", "a"], "build.py --prove a.rt --prove --quick -o a", False)

    def test_library_proof_still_runs_without_output(self):
        self.started(["p.crates", "--prove", "--library"],
                     "build.py --prove p.crates --prove --library", False)

    def test_unproved_is_said(self):
        self.started(["a.rt", "-o", "a", "--unproved"], "rattle-native a.rt -o a", True)
        self.started(["--unproved", "p.crates", "-o", "a"], "rattle-baseline p.crates -o a", True)
        self.started(["a.rt", "--unproved", "--quick", "-o", "a b"], "build.py a.rt --quick -o a b", True)
        self.started(["a.rt", "--unproved", "--emit-asm", "-o", "a.s"], "rattle-baseline a.rt --emit-asm -o a.s", True)

    def test_refusals_give_their_reason(self):
        for words, why in ((["a.rt", "--quick", "-o", "a"], "add --unproved"),
                           (["a.rt", "--emit-asm", "-o", "a"], "the checked build doesn't have it"),
                           (["a.s", "-o", "a"], "libexec/macos/cross.py' FILE.s -o OUTPUT"),
                           (["a.rt", "--prove", "--unproved", "-o", "a"], "doesn't go with --unproved")):
            done = self.run_it(*words)
            self.assertEqual((done.returncode, done.stdout), (2, ""), words)
            self.assertIn(why, done.stderr)

    def test_a_kit_without_its_checker_is_refused(self):
        (self.kit / "share/rattle/host/rattle-mac-check").unlink()
        # The linker of 0.4.1 asks for no checker, and that kit works with a newer launcher.
        self.started(["a.rt", "-o", "a"], "build.py --prove --default a.rt -o a", False)
        with (self.kit / "bin/rattle-native").open("a") as linker:
            linker.write("# runs rattle-mac-check\n")
        for words in (["a.rt", "-o", "a"], ["a.rt", "-o", "a", "--unproved"], ["p.crates", "-o", "a", "--unproved"]):
            done = self.run_it(*words)
            self.assertEqual((done.returncode, done.stdout), (2, ""), words)
            self.assertIn("missing " + str(self.kit.resolve() / "bin/../share/rattle/host/rattle-mac-check"),
                          done.stderr)

    def test_a_kit_without_the_proof_driver_builds_as_before(self):
        (self.kit / "share/rattle/host/build.py").unlink()
        self.started(["a.rt", "-o", "a"], "rattle-native a.rt -o a", False)

    def test_runner_gets_the_original_arguments_and_directory(self):
        tests = self.kit / "share/rattle/host/tests"
        tests.mkdir()
        (tests / "test_runner.py").write_text(
            "import json, os, sys\n"
            "assert sys.flags.isolated and sys.flags.dont_write_bytecode\n"
            "print(json.dumps([os.getcwd(), sys.argv[1:]]))\n"
            "sys.exit(1)\n")
        self.assertIn("rattle-mac test --help", self.run_it("--help").stdout)
        for words in (["--help"], ["--unproved", "a b.crates", "--quick", "--", "--prove", ""]):
            done = self.run_it("test", *words)
            self.assertEqual((done.returncode, done.stderr), (1, ""))
            self.assertEqual(json.loads(done.stdout), [str(Path.cwd()), words])

    def test_missing_runner_stops_before_a_build(self):
        done = self.run_it("test", "--unproved", "a.rt")
        self.assertEqual((done.returncode, done.stdout), (2, ""))
        self.assertIn("lacks the test runner", done.stderr)
        self.assertNotIn("rattle-mac test", self.run_it("--help").stdout)


class Protocol(unittest.TestCase):
    def test_only_a_completed_assertion_is_a_pass(self):
        self.assertIsNone(test_runner.failure(50, "", b""))
        for status in (0, 1, 51, 52, 132, -signal.SIGILL):
            self.assertIsNotNone(test_runner.failure(status, "", b""))

    def test_expected_panic_needs_the_signal_and_its_own_message(self):
        panic = "panics 666f6f"
        self.assertIsNone(test_runner.failure(-signal.SIGILL, panic, b"panicked at file:1:\nfoo!\n"))
        for errors in (b"foo", b"panicked: foo\npanicked: bar\n"):
            self.assertIsNotNone(test_runner.failure(-signal.SIGILL, panic, errors))
        for status in (132, 50, -signal.SIGTRAP):
            self.assertIsNotNone(test_runner.failure(status, panic, b"panicked: foo"))

    def test_corrupt_or_duplicate_discovery_fails(self):
        row = "33c66eece1f91a72 x::test panics "
        self.assertEqual(list(test_runner.parse_list(row)), [("33c66eece1f91a72", "x::test", "panics ")])
        for invalid in (row + "f", "nothing", row + "\n" + row):
            with self.assertRaises(ValueError):
                list(test_runner.parse_list(invalid))


class FileCheck(unittest.TestCase):
    """What a record says of the Mac file, with stand-ins for the verdict and the linker."""

    def said(self, has_checker):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            for name in ("compiler", "native", "checker" if has_checker else "compiler"):
                (work / name).write_text(name)
            program, started = work / "program", []

            def verify(*unused, **also):
                (work / "program.mir").write_bytes(b"MIR")
                (work / "image.elf").write_bytes(b"image")
                return b"MIR"

            def link(command, **unused):
                started.append(command[5:])
                program.write_bytes(b"file")

            with mock.patch.multiple(build, COMPILER=work / "compiler", NATIVE=work / "native",
                                     CHECKER=work / "checker", PREFIX=work), \
                    mock.patch("proof.verify", verify), mock.patch("elf.thread_starts", lambda _: []), \
                    mock.patch.object(build.subprocess, "run", link):
                entry = build.link_verdict(work, program, [], {}, False, None, None, "baseline", False)
            text = "\n".join(report.report(entry, program))
            return started[0], "rattle-mac-check accepted" in text, "without a proof run" in text

    def test_only_an_accepted_file_is_said_to_be_checked(self):
        self.assertEqual(self.said(True), (["--checked"], True, True))
        self.assertEqual(self.said(False), ([], False, False))


class Records(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.top = Path(self.tmp.name)
        self.share = self.top / "share"
        (self.share / "host").mkdir(parents=True)
        (self.share / "logic").mkdir()
        (self.share / "host/Lib.antt").write_text("lib")
        (self.share / "logic/hashes").write_text("")
        (self.top / "antt-core").write_text("core")
        self.compiler = self.top / "rattle-host"
        self.compiler.write_text("compiler 1")

    def logic(self, name, reuse_only):
        """One build's logic step, with an empty cache of its own. Says whether it proved."""
        work, root = self.top / name, self.top / f"{name}.cache"
        work.mkdir()
        root.mkdir(mode=0o700)
        proved = []

        def run(commands):
            proved.append(commands)
            (work / "checked").mkdir()
            (work / "checked/a").write_text("checked")

        cache = Cache(root, self.compiler, self.share, work, reuse_only=reuse_only)
        cache.logic([str(self.compiler), "--crate-name", "app", "--library-crates", "core"],
                    work / "checked", run)
        cache.publish()
        return bool(proved), root

    def test_no_records_then_good_ones_then_another_compilers(self):
        with self.assertRaises(NotProved):
            self.logic("none", True)
        self.assertEqual(list((self.top / "none").iterdir()), [])
        proved, root = self.logic("filling", False)
        self.assertTrue(proved)
        shutil.copytree(root, self.share / "proofs/v1", ignore=shutil.ignore_patterns(".lock"))
        self.assertFalse(self.logic("good", True)[0])
        self.compiler.write_text("compiler 2")
        with self.assertRaises(NotProved):
            self.logic("another", True)

    def test_a_library_crate_without_a_record_stops_too(self):
        cache = Cache(self.top, self.compiler, self.share, self.top, reuse_only=True)
        cache.recipe = lambda *words: "recipe"
        with self.assertRaises(NotProved):
            cache.dependency("core", self.top / "core.rt", [], [], None, self.fail)

    def test_adding_the_runner_keeps_existing_proof_records_usable(self):
        host = self.share / "host"
        for name in driver_files.DRIVER:
            shutil.copyfile(HERE / "host" / name, host / name)
        before = environment(self.compiler, self.share)
        driver_files.stage(HERE.parents[2], host)
        self.assertEqual(environment(self.compiler, self.share), before)

    def test_the_message_names_three_ways(self):
        said = build.unproved_libraries(Path("/a kit"))
        for way in ("'/a kit/bin/rattle-mac' --install-proofs rattle-proofs-V.tar.xz", "add --prove", "add --unproved"):
            self.assertIn(way, said)


if __name__ == "__main__":
    unittest.main()
