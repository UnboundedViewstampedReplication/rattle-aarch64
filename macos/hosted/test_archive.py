#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Independent ELF fixtures for the Darwin development bridge."""
from argparse import Namespace
import hashlib
from pathlib import Path
import platform
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import archive
import layout as L
from test_hosted import RUST, SHIM, fixture

PAGE = L.PAGE
PROGRAM = PAGE * 3
TABLE = 0x3008
BASE = 0x200000


def hosted():
    # A complete, independently constructed miniature hosted executable.
    # Its guest calls exit_group(23). A literal in a gap looks like svc.
    fixed, jumps = L.imports(fixture())
    main = bytearray(fixed)
    struct.pack_into("<Q", main, 24, PROGRAM + PAGE - TABLE - 24)
    external = bytearray(PROGRAM)
    names = b"\0.rattle.imports\0"
    L.HEADER.pack_into(external, 0, L.ELF, 2, 183, 1, BASE+TABLE, 64, 320, 0, 64, 56, 4, 64, 3, 2)
    L.SEGMENT.pack_into(external, 64, 1, 5, 0, BASE, BASE, PAGE, PAGE, PAGE)
    L.SECTION.pack_into(external, 384, 1, 1, 6, BASE+TABLE, TABLE, len(main), 0, 0, 8, 0)
    L.SECTION.pack_into(external, 448, 0, 3, 0, 0, 512, len(names), 0, 0, 1, 0)
    external[512:512+len(names)] = names
    external[TABLE:TABLE+len(main)] = main
    code = bytearray(struct.pack("<4I", 0xd28002e0, 0xd2800bc8, 0xd4000001, 0xd41a0001))
    symbols, strings = bytearray(24), bytearray(b"\0")

    def function(name, at, n):
        symbols.extend(struct.pack("<IBBHQQ", len(strings), 18, 0, 1, at, n))
        strings.extend(name.encode() + b"\0")

    function("_start", PAGE, 12)
    for name, pos in jumps.items():
        address = PAGE + len(code)
        function(name, address, 24)
        pages = -(address >> 12) & 0x1fffff
        adrp = 0x90000010 | ((pages & 3) << 29) | ((pages >> 2) << 5)
        delta = PROGRAM - TABLE - pos
        code.extend(struct.pack("<6I", adrp, 0x91000210, 0xd2800011 | ((delta & 65535) << 5),
                                0xf2a00011 | ((delta >> 16) << 5), 0xcb110210, 0xd61f0200))
    guest = bytearray(2*PAGE + 4096)
    guest[PAGE:PAGE+len(code)] = code
    sym_at = len(guest)
    guest.extend(symbols)
    guest.extend(strings)
    guest.extend(bytes(-len(guest) % 8))
    sections = len(guest)
    guest.extend(bytes(4*64))
    L.HEADER.pack_into(guest, 0, L.ELF, 3, 183, 1, PAGE, 64, sections, 0, 64, 56, 3, 64, 4, 3)
    for i, prot in enumerate((4, 5, 6)):
        at = PAGE*i
        size = 4096 if i == 2 else PAGE
        va = BASE + PROGRAM + at
        L.SEGMENT.pack_into(guest, 64+i*56, 1, prot, at, at, at, size, size, PAGE)
        L.SEGMENT.pack_into(external, 120+i*56, 1, prot, PROGRAM+at, va, va, size, size, PAGE)
    L.SECTION.pack_into(guest, sections+64, 0, 1, 6, PAGE, PAGE, len(code), 0, 0, 4, 0)
    L.SECTION.pack_into(guest, sections+128, 0, 2, 0, 0, sym_at, len(symbols), 3, 1, 8, 24)
    L.SECTION.pack_into(guest, sections+192, 0, 3, 0, 0, sym_at+len(symbols), len(strings), 0, 0, 1, 0)
    return bytes(external + guest)


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve()
        self.data = hosted()

    def test_positions_and_lone_svc_literal(self):
        guest = archive.extract(self.data)
        self.assertEqual(guest.image, self.data[PROGRAM:])
        self.assertEqual(guest.calls, (8,))
        self.assertEqual((guest.table, guest.program), (TABLE, PROGRAM))
        self.assertEqual(guest.jumps, L.imports(fixture())[1])
        original = L.TABLE, L.PROGRAM
        with self.assertRaises(RuntimeError), archive.geometry(guest):
            self.assertEqual((L.TABLE, L.PROGRAM), (TABLE, PROGRAM))
            raise RuntimeError("interrupted link")
        self.assertEqual((L.TABLE, L.PROGRAM), original)

    def test_reject_damaged_inputs(self):
        for at in (0, 16, 120+16, TABLE+24, TABLE+32, TABLE+40, PROGRAM+16, PROGRAM+24,
                   PROGRAM+PAGE+16, PROGRAM+PAGE+24, PROGRAM+PAGE+36):
            changed = bytearray(self.data)
            changed[at] ^= 1
            with self.subTest(at=at), self.assertRaises(ValueError):
                archive.extract(bytes(changed))
        with self.assertRaises(ValueError):
            archive.extract(self.data[:-8])

    def test_require_matching_digests_and_bindings(self):
        cli, shims, output = (self.work / n for n in ("linux", "shims", "new"))
        cli.write_bytes(self.data)
        shims.write_text(RUST.replace(SHIM, SHIM.replace("control", "other")))
        args = Namespace(cli=cli, shims=shims, output=output, cli_sha256="0"*64,
                         shims_sha256=archive.handoff.digest(shims), staticlib=None,
                         staticlib_sha256=None, linker="lld")
        with patch.object(archive.native.build, "require_mac"), patch.object(archive.native, "archive") as cargo:
            with self.assertRaisesRegex(ValueError, "digest"):
                archive.assemble(args)
            args.cli_sha256 = hashlib.sha256(self.data).hexdigest()
            with self.assertRaisesRegex(ValueError, "hosted imports differ"):
                archive.assemble(args)
            args.staticlib = self.work / "host.a"
            with self.assertRaisesRegex(ValueError, "supply both"):
                archive.assemble(args)
            args.staticlib_sha256 = "0"*64
            shims.write_text(RUST)
            args.shims_sha256 = archive.handoff.digest(shims)
            args.staticlib.symlink_to(cli)
            with self.assertRaisesRegex(ValueError, "regular file"):
                archive.assemble(args)
            cargo.assert_not_called()
        self.assertFalse(output.exists())

    @unittest.skipUnless((platform.system(), platform.machine()) == ("Darwin", "arm64"),
                         "Apple Silicon required")
    def test_signed_native_fixture(self):
        guest = archive.extract(self.data)
        work = self.work
        src, lib = work / "shim.rs", work / "host.a"
        src.write_text(RUST)
        archive.run("rustc", "--edition=2024", "--crate-type=staticlib", src, "-o", lib)
        functions = L.abi(RUST)
        archive.check_library(lib, functions)
        with self.assertRaisesRegex(ValueError, "symbols"):
            archive.check_library(lib, {})
        guestfile, image = work / "inner.elf", work / "inner.s"
        guestfile.write_bytes(guest.image)
        archive.mir_replay.translator(work)
        archive.run(work / "translator", guestfile, image)
        method = "lld" if platform.mac_ver()[0].startswith("15.") else "apple"
        with archive.geometry(guest):
            bridge = L.bridge(guest.fixed, guest.jumps, functions)
            cli = archive.native.link(work, image, bridge, lib, method)
        archive.verify_linked(guest, cli)
        self.assertEqual(subprocess.run([cli], timeout=10).returncode, 23)
        with self.assertRaises(subprocess.CalledProcessError):
            archive.smoke(cli, work)
        files = {}
        archive.macho.layout(cli, 2, file_ranges=files)
        for seg, off in (("__RIMPORT", TABLE+24), ("__RRO", 16), ("__RTEXT", 8),
                         ("__RTEXT", 12), ("__RDATA", 16)):
            changed = work / "damaged"
            data = bytearray(cli.read_bytes())
            data[files[seg][0]+off] ^= 1
            changed.write_bytes(data)
            with self.subTest(seg=seg, off=off), self.assertRaises(ValueError):
                archive.verify_linked(guest, changed)


if __name__ == "__main__":
    unittest.main()
