#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The packing of proof records, with a stand-in for the compiler. It proves nothing."""
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import proofs

# Writes a record into the user's cache unless the kit beside it has one, and reports like the driver.
STANDIN = """#!/bin/sh
here=$(cd "$(dirname "$0")/.." && pwd)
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
    touch "$RATTLE_PROOF_CACHE/v1/.lock"
    echo "Proof cache reused 0 of 1 crates, 0 steps" >&2
fi
"""


class Pack(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name).resolve()
        self.prefix = self.work / "kit"
        (self.prefix / "bin").mkdir(parents=True)
        self.command = self.prefix / "bin/rattle-mac"
        self.command.write_text(STANDIN)
        self.command.chmod(0o755)

    def test_records_alone_under_the_kit_path(self):
        output = self.work / "proofs.tar.xz"
        proofs.pack(self.prefix, output)
        with tarfile.open(output) as tar:
            entries = tar.getmembers()
        self.assertEqual([e.name for e in entries],
                         ["share/rattle/proofs/v1/a", "share/rattle/proofs/v1/a/record.json"])
        self.assertEqual({(e.uid, e.gid, e.uname, e.gname, e.mtime) for e in entries}, {(0, 0, "", "", 0)})
        self.assertFalse((self.prefix / "share").exists())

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


if __name__ == "__main__":
    unittest.main()
