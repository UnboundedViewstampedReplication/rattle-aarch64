#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Name statics of no bytes in Mac images, and check which section each one gets.

Rattle's Mac writer leaves guest statics without a name. These images name them,
at the start, in the middle and at the end of a data section and alone in a
section of its own. The object file and the program of each linker have to file
each one under its own section, also where the next section has the same
address. No Rattle compiler is needed.
"""
import os
from pathlib import Path
import platform
import struct
import subprocess
import sys
import tempfile
import unittest

import cross
import macho
from test_cross import IMAGE
from test_reach import exit_stub

sys.path.insert(0, str(Path(__file__).resolve().parent / "checks"))
import sections

MAC = (platform.system(), platform.machine()) == ("Darwin", "arm64")
RO, DATA = 0, 2*macho.PAGE
# Label, section and offset in the image. The ones in capitals have bytes.
STATICS = [
    ("none_first", ("__RRO", "__const"), RO), ("ONE", ("__RRO", "__const"), RO),
    ("none_mid", ("__RRO", "__const"), RO + 1), ("TWO", ("__RRO", "__const"), RO + 1),
    ("none_wide", ("__RRO", "__const"), RO + 64), ("none_last", ("__RRO", "__const"), RO + 64),
    ("none_ro", ("__RRO", "__none"), RO + 64),
    ("none_var", ("__RDATA", "__data"), DATA), ("THREE", ("__RDATA", "__data"), DATA),
    ("none_end", ("__RDATA", "__data"), DATA + 1),
    ("none_rw", ("__RDATA", "__none"), DATA + 1),
    ("ZEROS", ("__RDATA", "__bss"), DATA + 4096), ("none_zero", ("__RDATA", "__bss"), DATA + 4096 + 32),
]
OWN = {"none_ro", "none_rw"}


def assembly(own):
    """An image with these statics that exits with 42 if each one is in its place."""
    statics = [it for it in STATICS if own or it[0] not in OWN]
    code = []
    for n, (name, _, offset) in enumerate(statics, 1):
        code += [f"adrp x9, {name}@PAGE", f"add x9, x9, {name}@PAGEOFF", "adrp x10, _rat_image@PAGE",
                 "add x10, x10, _rat_image@PAGEOFF", "sub x9, x9, x10", f"mov x10, #{offset}",
                 "cmp x9, x10", f"mov x0, #{n}", "b.ne L_exit"]
    for n, (name, value) in enumerate((("ONE", 1), ("TWO", 2), ("THREE", 3), ("ZEROS", 0)), 50):
        code += [f"adrp x9, {name}@PAGE", f"ldrb w9, [x9, {name}@PAGEOFF]", f"cmp x9, #{value}",
                 f"mov x0, #{n}", "b.ne L_exit"]
    head, tail = IMAGE.split(".byte 0\n", 1)
    head += "none_first:\nONE:\n.byte 1\nnone_mid:\nTWO:\n.byte 2\n.p2align 6\nnone_wide:\nnone_last:\n"
    data = "none_var:\nTHREE:\n.byte 3\nnone_end:\n"
    if own:
        head += ".section __RRO,__none\nnone_ro:\n"
        data += ".section __RDATA,__none\nnone_rw:\n"
    data += ".section __RDATA,__bss,zerofill\n.p2align 12\nZEROS:\n.space 32\nnone_zero:\n"
    last = tail[tail.index(".section __DATA,__const"):]
    return "\n".join([head + ".section __RTEXT,__text,regular,pure_instructions\n.p2align 2", *code,
                      "mov x0, #42", "L_exit:", *exit_stub(), ".section __RDATA,__data", data + last]), statics


def symbol_offset(path, name):
    """Where the file keeps this symbol's entry."""
    data = path.read_bytes()
    at = 32
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        command, length = struct.unpack_from("<II", data, at)
        if command == 2:
            start, count, names, _ = struct.unpack_from("<4I", data, at + 8)
            for entry in range(start, start + 16*count, 16):
                label = names + struct.unpack_from("<I", data, entry)[0]
                if sections.text(data[label:data.index(b"\0", label) + 1]) == name:
                    return entry
        at += length
    raise ValueError(f"no {name}")


class ReaderTests(unittest.TestCase):
    """The checks themselves, on files that no tool has to make."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "file"

    def macho(self, kind=0xe, index=2, address=0x1000):
        """Eight bytes in the first section, none in the second and one symbol."""
        parts = [struct.pack("<16s16sQQ32x", name, b"__DATA", address, size)
                 for name, address, size in ((b"__data", 0xff8, 8), (b"__none", 0x1000, 0))]
        commands = struct.pack("<II16s4Q4I", 0x19, 72 + 160, b"__DATA", 0xff8, 8, 0, 0, 3, 3, 2, 0)
        commands += b"".join(parts)
        start = 32 + len(commands) + 24
        commands += struct.pack("<6I", 2, 24, start, 1, start + 16, 7)
        self.path.write_bytes(struct.pack("<8I", 0xfeedfacf, 0x100000c, 0, 1, 2, len(commands), 0, 0)
                              + commands + struct.pack("<IBBHQ", 1, kind, index, 0, address) + b"\0_none\0")
        return sections.macho(self.path)

    def elf(self, index=1, address=0x1000, size=0):
        """A section of eight bytes, a symbol in it and the tables."""
        names = b"\0.data\0"
        symbol = bytes(24) + struct.pack("<IBBHQQ", 1, 0x11, 0, index, address, size)
        table = 64 + len(symbol) + len(names) + 1
        headers = [bytes(64)] + [struct.pack("<IIQQQQIIQQ", *it) for it in (
            (1, 1, 3, 0xff8, 0, 8, 0, 0, 1, 0), (0, 2, 0, 0, 64, 48, 3, 1, 8, 24),
            (0, 3, 0, 0, 112, len(names), 0, 0, 1, 0))]
        header = struct.pack("<16sHHIQQQIHHHHHH", b"\x7fELF\x02\x01\x01", 3, 183, 1, 0, 0, table,
                             0, 64, 56, 0, 64, 4, 3)
        self.path.write_bytes(header + symbol + names + b"\0" + b"".join(headers))
        return sections.elf(self.path)

    def test_macho(self):
        parts, symbols = self.macho()
        self.assertEqual([it.size for it in parts], [8, 0])
        self.assertEqual(symbols, [sections.Symbol("_none", 2, 0x1000)])
        # The end of the section before is as good an address for no bytes.
        self.assertEqual(self.macho(index=1)[1], [sections.Symbol("_none", 1, 0x1000)])
        self.assertEqual(self.macho(kind=1, index=0)[1], [])

    def test_wrong_macho(self):
        for wrong in ({"index": 0}, {"index": 3}, {"address": 0x1001}, {"address": 0xfff},
                      {"index": 1, "address": 0xff7}, {"kind": 1}):
            with self.subTest(**wrong), self.assertRaises(ValueError):
                self.macho(**wrong)

    def test_elf(self):
        self.assertEqual(self.elf()[1], [sections.Symbol(".data", 1, 0x1000)])
        for wrong in ({"index": 0}, {"index": 4}, {"index": 2}, {"address": 0x1001}, {"size": 1}):
            with self.subTest(**wrong), self.assertRaises(ValueError):
                self.elf(**wrong)


@unittest.skipUnless(MAC, "requires Apple Silicon")
class ImageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="sections ")
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)

    def places(self, path, statics):
        """The section and the offset in the image of each static, from the file."""
        parts, symbols = sections.macho(path)
        found = {it.name: it for it in symbols}
        base = found["_rat_image"].address
        return {name: (parts[found[name].index - 1][:2], found[name].address - base)
                for name, _, _ in statics}

    def check(self, own):
        text, statics = assembly(own)
        source = self.work / "image.s"
        source.write_text(text)
        cross.check_image(source)
        obj = self.work / "image.o"
        macho.build(source, obj, True)
        named = {name: section for name, section, _ in statics}
        self.assertEqual({name: it[0] for name, it in self.places(obj, statics).items()}, named)
        for linker in sections.linkers():
            with self.subTest(linker=linker):
                program = self.work / linker
                sections.quiet(["/bin/sh", cross.LINK, source, program],
                               env={**os.environ, "RATTLE_LINKER": linker})
                sections.quiet(["codesign", "--verify", "--strict", program])
                self.assertEqual(self.places(program, statics),
                                 {name: (section, offset) for name, section, offset in statics})
                self.assertEqual(subprocess.run([program], timeout=60).returncode, 42)

    def test_wrong_section(self):
        # The end of __data is also where the empty section after it is, so the
        # linker takes this silently. Only the comparison with the source tells.
        source, obj, program = (self.work / name for name in ("image.s", "image.o", "program"))
        source.write_text(assembly(own=True)[0])
        macho.build(source, obj, True)
        parts, _ = sections.macho(obj)
        data = [it[:2] for it in parts].index(("__RDATA", "__data")) + 1
        with obj.open("r+b") as f:
            f.seek(symbol_offset(obj, "none_rw") + 5)
            f.write(bytes([data]))
        macho.build(obj, program)
        statics = [it for it in STATICS if it[0] == "none_rw"]
        for path in (obj, program):
            self.assertEqual(self.places(path, statics)["none_rw"][0], ("__RDATA", "__data"))

    def test_among_others(self):
        self.check(own=False)

    def test_sections_of_their_own(self):
        self.check(own=True)


if __name__ == "__main__":
    unittest.main()
