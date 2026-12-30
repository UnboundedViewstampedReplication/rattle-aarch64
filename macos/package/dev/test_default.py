#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Which compiler the launcher starts, and when a plain build stops for want of proof records.

The compilers are stand-ins: it builds and proves nothing. The proof cache is the real one."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE / "host"), str(HERE.parents[1])]
import build  # noqa: E402
from proof_cache import Cache, NotProved  # noqa: E402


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

    def test_a_kit_without_the_proof_driver_builds_as_before(self):
        (self.kit / "share/rattle/host/build.py").unlink()
        self.started(["a.rt", "-o", "a"], "rattle-native a.rt -o a", False)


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

    def test_the_message_names_three_ways(self):
        said = build.unproved_libraries(Path("/a kit"))
        for way in ("'/a kit/bin/rattle-mac' --install-proofs rattle-proofs-V.tar.xz", "add --prove", "add --unproved"):
            self.assertIn(way, said)


if __name__ == "__main__":
    unittest.main()
