#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The packing of proof records, with a stand-in for the compiler. It proves nothing."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zlib

import proofs
import install_proofs

# Writes a record into the user's cache unless the kit beside it has one, and reports like the driver.
STANDIN = """#!/bin/sh
here=$(cd "$(dirname "$0")/.." && pwd)
if [ "$1" = --install-proofs ]; then
    exec python3 -B "$here/share/rattle/host/install_proofs.py" "$2"
fi
if [ "$2" != --prove ]; then
    [ -z "$BROKEN" ]
    exit
fi
if [ -f "$here/share/rattle/proofs/v1/a/record.json" ] && [ -z "$FORGETS" ]; then
    echo "Proof cache hit logic checked by packing" >&2
    echo "Proof cache reused 1 of 1 crates, 4 steps (core by packing)" >&2
elif [ -f "$RATTLE_PROOF_CACHE/v1/a/record.json" ]; then
    echo "Proof cache reused 1 of 1 crates, 4 steps (core by packing)" >&2
else
    echo proved >> "$here/../proved"
    mkdir -p "$RATTLE_PROOF_CACHE/v1/a" && echo '{}' > "$RATTLE_PROOF_CACHE/v1/a/record.json"
    echo terms > "$RATTLE_PROOF_CACHE/v1/a/core.theorem"
    touch "$RATTLE_PROOF_CACHE/v1/.lock"
    echo "Proof cache reused 0 of 1 crates, 0 steps" >&2
fi
"""


class Kit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name).resolve()
        self.prefix = self.work / "kit"
        (self.prefix / "bin").mkdir(parents=True)
        self.command = self.prefix / "bin/rattle-mac"
        self.command.write_text(STANDIN)
        self.command.chmod(0o755)
        (self.prefix / "bin/rattle-host").write_text("compiler 1")
        (self.prefix / "bin/antt-core").write_text("checker")
        share = self.prefix / "share/rattle"
        (share / "host").mkdir(parents=True)
        (share / "logic").mkdir()
        (share / "host/Lib.antt").write_text("lib")
        for name in ("install_proofs.py", "proof_cache.py", "proof_inputs.py"):
            shutil.copy(Path(__file__).resolve().parent / "host" / name, share / "host" / name)


class Pack(Kit):
    def test_records_alone_under_the_kit_path(self):
        output = self.work / "proofs.tar.xz"
        proofs.pack(self.prefix, output)
        with tarfile.open(output) as tar:
            entries = tar.getmembers()
        self.assertEqual([e.name for e in entries],
                         [f"share/rattle/proofs/v1/{name}" for name in ("kit.json", "a", "a/core.theorem", "a/record.json")])
        self.assertEqual((self.work / "proofs.tar.xz.sha256").read_text().split(),
                         [install_proofs.sha256(output), "proofs.tar.xz"])
        self.assertEqual({(e.uid, e.gid, e.uname, e.gname, e.mtime) for e in entries}, {(0, 0, "", "", 0)})
        self.assertFalse((self.prefix / "share/rattle/proofs").exists())

    def test_no_archive_if_a_moved_kit_proves_again(self):
        self.command.write_text(STANDIN.replace('[ -z "$FORGETS" ]', "false"))
        with self.assertRaisesRegex(ValueError, "did not take every library record"):
            proofs.pack(self.prefix, self.work / "proofs.tar.xz")
        self.assertFalse((self.work / "proofs.tar.xz").exists())

    def test_a_kit_that_cannot_build_the_program_proves_nothing(self):
        with patch.dict(os.environ, BROKEN="1"), self.assertRaises(subprocess.CalledProcessError):
            proofs.pack(self.prefix, self.work / "proofs.tar.xz")
        self.assertFalse((self.work / "proved").exists())

    def test_a_later_failure_keeps_the_records(self):
        output = self.work / "proofs.tar.xz"
        with patch.dict(os.environ, FORGETS="1"), self.assertRaisesRegex(ValueError, "did not take"):
            proofs.pack(self.prefix, output)
        records = self.work / "proofs.tar.xz.records"
        self.assertTrue((records / "v1/a/record.json").is_file())
        proofs.pack(self.prefix, output)
        self.assertEqual((self.work / "proved").read_text(), "proved\n")
        self.assertTrue(output.is_file())
        self.assertFalse(records.exists())

    def test_a_named_folder_of_records_stays(self):
        named = self.work / "mine"
        named.mkdir()
        (named / "notes.txt").write_text("kept\n")
        proofs.pack(self.prefix, self.work / "proofs.tar.xz", records=named)
        self.assertEqual((named / "notes.txt").read_text(), "kept\n")
        self.assertTrue((named / "v1/a/record.json").is_file())

    def test_a_kit_with_records_is_refused(self):
        (self.prefix / "share/rattle/proofs").mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, "has proof records already"):
            proofs.pack(self.prefix, self.work / "proofs.tar.xz")

class Install(Kit):
    """The command of the kit that takes the file."""
    def setUp(self):
        super().setUp()
        self.archive = self.work / "proofs.tar.xz"
        proofs.pack(self.prefix, self.archive)
        self.share = self.prefix / "share/rattle"
        shutil.copy(self.archive.with_name("proofs.tar.xz.sha256"), self.share / "proofs.sha256")

    def install(self, archive=None):
        return subprocess.run([self.command, "--install-proofs", archive or self.archive],
                              capture_output=True, text=True)

    def refused(self, why, archive=None):
        before = sorted(p.relative_to(self.share).as_posix() for p in self.share.rglob("*"))
        done = self.install(archive)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(why, done.stderr)
        self.assertEqual(sorted(p.relative_to(self.share).as_posix() for p in self.share.rglob("*")), before)

    def list_it(self, archive):
        (self.share / "proofs.sha256").write_text(f"{install_proofs.sha256(archive)}  x\n")

    def test_installed_compressed_and_again(self):
        for _ in range(2):
            done = self.install()
            self.assertEqual(done.returncode, 0, done.stderr)
            entry = self.share / "proofs/v1/a"
            self.assertEqual(sorted(p.name for p in entry.iterdir()), ["core.theorem.z", "record.json"])
            self.assertEqual(zlib.decompress((entry / "core.theorem.z").read_bytes()), b"terms\n")

    def test_a_kit_without_a_list(self):
        (self.share / "proofs.sha256").unlink()
        self.refused("names no proof records")

    def test_an_incomplete_file(self):
        self.archive.write_bytes(self.archive.read_bytes()[:self.archive.stat().st_size // 2])
        self.refused("not the file that this kit names")
        self.list_it(self.archive)
        done = self.install()
        self.assertNotEqual(done.returncode, 0)
        self.assertFalse((self.share / "proofs").exists())

    def test_another_compiler(self):
        (self.prefix / "bin/rattle-host").write_text("compiler 2")
        self.refused("another compiler or kit")

    def test_a_newer_set_stays(self):
        self.assertEqual(self.install().returncode, 0)
        kept = self.share / "proofs/v1/kit.json"
        value = json.loads(kept.read_text())
        kept.write_text(json.dumps({**value, "made": value["made"] + 100}))
        self.refused("older than the installed records")


if __name__ == "__main__":
    unittest.main()
