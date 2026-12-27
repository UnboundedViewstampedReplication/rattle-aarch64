#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the check on substitute programs, good and bad. No Rattle compiler is needed.

Set RATTLE_ZLIB_ARCHIVE to the pinned archive that check.py names.
"""
import copy
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import build
import check
import rust

ARCHIVE = os.environ.get("RATTLE_ZLIB_ARCHIVE")

# FAULT is replaced by a line that spoils one program.
COMPRESS = """#!{python} -IS
import os, sys, zlib
data, level = sys.stdin.buffer.read(), int(sys.argv[1])
out = zlib.compress(data, min(level, 9))
FAULT
sys.stdout.buffer.write(out)
"""
DECOMPRESS = """#!{python} -IS
import sys, zlib
data, it, out = sys.stdin.buffer.read(), zlib.decompressobj(), b""
try:
    out = it.decompress(data) + it.flush()
    status = 0 if it.eof and not it.unused_data else 2
except zlib.error:
    status = 2
FAULT
if status == 0:
    sys.stdout.buffer.write(out)
sys.exit(status)
"""
REFERENCE = """#!{python} -IS
import struct, sys, zlib
data, at = sys.stdin.buffer.read(), 0
while at < len(data):
    size, = struct.unpack_from("<I", data, at)
    it = zlib.decompressobj()
    try:
        out = it.decompress(data[at+4:at+4+size]) + it.flush()
        good = it.eof and not it.unused_data
    except zlib.error:
        good = False
    FAULT
    sys.stdout.buffer.write(struct.pack("<I", len(out)) + out if good else bytes([255] * 4))
    at += 4 + size
"""


def rules(folder):
    """The deps of each target in a BUILD.bazel file, by name."""
    found = {}

    class Names(dict):
        def __missing__(self, _):
            return lambda *_, **options: found.update({options.get("name"): options.get("deps")})

    exec((folder / "BUILD.bazel").read_text(), Names(PROCESSOR=None))
    return found


class SourceTests(unittest.TestCase):
    def test_crates_match_bazel(self):
        labels = {"//library/std": "std", "//examples/zlib:codec": "codec"}
        labels.update({"//" + folder: name for name, (folder, _) in build.CRATES.items()})
        for name, (folder, deps) in build.CRATES.items():
            wanted = [labels[it] for it in rules(build.ROOT / folder)[name]]
            self.assertCountEqual(wanted, ("std", *deps), name)
        command = build.command("rattle", "reference", "o3", "out")
        self.assertEqual([it.split("=")[0] for it in command[-3:]], ["cli", "format", "reference"])

    def test_contracts_are_left_out(self):
        source = """#![total]
ghost { use A.B as c };
asm fn f<'a>(x: &'a [u8]) -> u8
    requires short { { x } ≤ 4 }
    ensures { result ≡ 1 -- a } here
    }
    for "x86-64-v4" { machine_code [ ret ] }
{
    // ensures { this comment stays
    prove! { x };
    let requires = ('{', b'}', "ghost {");
}
"""
        wanted = """
fn f<'a>(x: &'a [u8]) -> u8
{
    // ensures { this comment stays
    let requires = ('{', b'}', "ghost {");
}
"""
        self.assertEqual(rust.rust(source).split(), (wanted + rust.rust("")).split())


@unittest.skipUnless(ARCHIVE, "RATTLE_ZLIB_ARCHIVE is not set")
class CheckTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.archive = Path(ARCHIVE).read_bytes()
        small = {name: data[:3000] for name, data in check.inputs(self.archive).items()
                 if name in ("empty", "hello", "c-source")}
        small["tar"] = check.inputs(self.archive)["tar"][:60000]
        for patched in (patch.object(check, "inputs", lambda _: small),
                        patch.object(check, "host", lambda: "a substitute")):
            patched.start()
            self.addCleanup(patched.stop)

    def programs(self, **faults):
        made = {}
        for name, text in (("compress", COMPRESS), ("decompress", DECOMPRESS), ("reference", REFERENCE)):
            path = self.work / name
            path.write_text(text.replace("{python}", sys.executable).replace("FAULT", faults.get(name, "pass")))
            path.chmod(0o755)
            made[name] = path
        return made

    def run_check(self, manifest=None, **faults):
        with patch("builtins.print"):
            return check.check(self.programs(**faults), self.archive, manifest, 40, 200)

    def test_good_programs_and_manifest(self):
        found, counts = self.run_check()
        self.assertEqual(counts["native streams"], 4 * 11)
        self.assertEqual(counts["corrupt forms refused"], 4 * 11 * 7)
        self.assertGreater(counts["altered streams accepted by both"], 0)
        self.assertGreater(counts["altered streams refused by both"], 100)
        self.assertEqual(self.run_check(found)[1]["streams equal to the pinned ones"], 44)
        for change in (lambda m: m["streams"]["hello"][10].__setitem__(1, "0" * 64),
                       lambda m: m["streams"]["hello"].pop(),
                       lambda m: m["streams"].pop("empty"),
                       lambda m: m["inputs"].pop("empty")):
            other = copy.deepcopy(found)
            change(other)
            with self.assertRaises(ValueError):
                check.compare(found, other)

    def test_faults_are_found(self):
        for program, fault, message in (
                ("compress", "out = zlib.compress(data, os.getpid() % 9 + 1 if level == 10 else level)", "second run"),
                ("compress", "out = out[:-1] + bytes([out[-1] ^ 1]) if level == 10 else out", "level 10, pinned zlib"),
                ("compress", "out = zlib.compress(data[:-1], level % 10)", "pinned zlib"),
                ("compress", "out = b'\\x78\\x9c' + out[2:]", "header"),
                ("decompress", "status = 0", "wrong checksum"),
                ("decompress", "out = b'x' if status else out[:-1]", "native decoder"),
                ("reference", "good = True", "reference decoder")):
            with self.subTest(fault), self.assertRaisesRegex(ValueError, message):
                self.run_check(**{program: fault})

    def test_archive_is_pinned(self):
        with self.assertRaisesRegex(ValueError, check.SHA256):
            check.Zlib(self.archive + b"x", self.work)


if __name__ == "__main__":
    unittest.main()
