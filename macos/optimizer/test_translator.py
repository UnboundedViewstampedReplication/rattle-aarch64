# SPDX-License-Identifier: Apache-2.0
"""Exercise the actual Mac writer on a tiny ELF with interleaved data and code."""
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

import mir_replay

TEXT = 0x4000
SECTIONS = 256
SYMBOLS = 512
SVC = 0xd4000001
NAMED = SVC + 284 * 32
MOVZ = 0xd2800008
LITERAL = 0xd41a0001


def fixture():
    # Two four-byte functions, a recipe between them and a trailing literal.
    # A sequence of MOVZ and SVC in that recipe must also stay verbatim.
    data = bytearray(TEXT + 24)
    struct.pack_into("<16sHHIQQQIHHHHHH", data, 0, b"\x7fELF\x02\x01\x01", 3, 183, 1,
                     TEXT, 64, SECTIONS, 0, 64, 56, 3, 64, 3, 0)
    for i, (flags, addr, size) in enumerate(((4, 0, 64), (5, TEXT, 24), (6, 2*TEXT, 0))):
        struct.pack_into("<IIQQQQQQ", data, 64+i*56, 1, flags, addr if size else 0,
                         addr, addr, size, size, TEXT)
    struct.pack_into("<IIQQQQIIQQ", data, SECTIONS+64, 0, 1, 6, TEXT, TEXT, 24, 0, 0, 4, 0)
    struct.pack_into("<IIQQQQIIQQ", data, SECTIONS+128, 0, 2, 0, 0, SYMBOLS, 72, 0, 0, 8, 24)
    for i, offset in enumerate((0, 16)):
        struct.pack_into("<IBBHQQ", data, SYMBOLS+(i+1)*24, 0, 0x12, 0, 1, TEXT+offset, 4)
    struct.pack_into("<6I", data, TEXT, SVC, MOVZ, SVC, LITERAL, NAMED, NAMED)
    return data


class Translation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.work = Path(temp.name)
        mir_replay.translator(cls.work)

    def convert(self, data):
        elf = self.work / "input"
        image = self.work / "output.s"
        image.unlink(missing_ok=True)
        elf.write_bytes(data)
        result = subprocess.run([self.work / "translator", elf, image], capture_output=True, timeout=15)
        return result, image

    def test_only_calls_inside_functions_change(self):
        result, image = self.convert(fixture())
        self.assertEqual(result.returncode, 0, result.stderr)
        text = image.read_text()
        self.assertEqual(text.count("\nb L_stub"), 2)
        self.assertIn(f"L_back0:\n.long {MOVZ}\n.long {SVC}\n.long {LITERAL}\n"
                      f"b L_stub1\nL_back1:\n.long {NAMED}\n", text)

    def test_invalid_layouts(self):
        header, first = SECTIONS+128, SYMBOLS+24
        for offset, fmt, value in (
            (header+4, "I", 0), (header+56, "Q", 8), (header+32, "Q", 24<<20),
            (first+24+8, "Q", TEXT), (first+16, "Q", 1<<63),
            (24, "Q", TEXT+4), (first+16, "Q", 7), (first+6, "H", 5),
            (SECTIONS+64+24, "Q", 0), (40, "Q", (1<<64)-1),
        ):
            with self.subTest(offset=offset, value=value):
                data = fixture()
                struct.pack_into("<" + fmt, data, offset, value)
                result, image = self.convert(data)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b"error:", result.stderr)
                self.assertFalse(image.exists())


if __name__ == "__main__":
    unittest.main()
