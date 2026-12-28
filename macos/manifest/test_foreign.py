# SPDX-License-Identifier: Apache-2.0
"""Write the image of a program that has an export, as a mixed link does."""
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "hosted"), str(HERE.parent / "optimizer")]
import foreign
import mir_replay
from test_translator import SECTIONS, SYMBOLS, fixture

STRINGS = b"\0export twice\0app::main\0"


def program(strings=STRINGS):
    data = fixture()
    at = SYMBOLS + 72
    data[at:at+len(strings)] = strings
    struct.pack_into("<H", data, 60, 4)
    struct.pack_into("<I", data, SECTIONS+128+40, 3)
    struct.pack_into("<IIQQQQIIQQ", data, SECTIONS+192, 0, 3, 0, 0, at, len(strings), 0, 0, 1, 0)
    for i, name in enumerate((b"export twice", b"app::main")):
        struct.pack_into("<I", data, SYMBOLS+(i+1)*24, STRINGS.index(name))
    return bytes(data)


class Exports(unittest.TestCase):
    def test_a_program_with_an_export_is_no_library(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            mir_replay.translator(work)

            def image(data):
                (work / "program.elf").write_bytes(data)
                subprocess.run([work / "translator", work / "program.elf", work / "program.s"], check=True, timeout=15)
                return (work / "program.s").read_text()

            library = image(program())
            self.assertIn(".globl _twice\n", library)
            self.assertIn("bl _rat_adopt\n", library)
            plain = image(program(STRINGS.replace(b"export ", b"another")))
            self.assertNotIn("_rat_adopt", plain)
            self.assertEqual(image(foreign.unmarked(program())), plain)


if __name__ == "__main__":
    unittest.main()
