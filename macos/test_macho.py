# SPDX-License-Identifier: Apache-2.0
"""Exercise the Mach-O pipeline on Apple Silicon without a Linux compiler."""
from pathlib import Path
import platform
import subprocess
import tempfile
import unittest

import macho
from test_cross import IMAGE


def large(size):
    # Access the last byte of a static zero-initialized array without
    # committing 2 GiB of physical memory or disk space.
    return IMAGE.replace(".section __DATA,__const", f"""
.zerofill __RDATA,__bss,L_bss,{size},12
.section __DATA,__const""").replace("ldr x0, [sp]", """
adrp x9, L_bss@PAGE
add x9, x9, L_bss@PAGEOFF
mov x10, #0x7fff0000
sub x10, x10, #1
ldrb w0, [x9,x10]
cbnz w0, L_bad
mov w0, #9
strb w0, [x9,x10]
ldrb w1, [x9,x10]
cmp w0,w1
b.eq L_ok
L_bad: mov x0,#111
b L_exit
L_ok:
ldr x0, [sp]
L_exit:""")


@unittest.skipUnless((platform.system(), platform.machine()) == ("Darwin", "arm64"),
                     "requires Apple Silicon")
class NativeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="image test ")
        self.addCleanup(tmp.cleanup)
        work = Path(tmp.name)
        self.image = work / "image.s"
        self.obj = work / "image.o"
        self.exe = work / "hello"
        self.image.write_text(IMAGE)

    def verify(self, path):
        subprocess.run(["codesign", "--verify", "--strict", path], check=True)
        for args in ([], ["one", "two"]):
            result = subprocess.run([path, *args], capture_output=True, timeout=10)
            self.assertEqual((result.returncode, result.stdout, result.stderr),
                             (len(args) + 1, b"", b""))

    def test_padded_relocatable(self):
        self.image.write_text(IMAGE.replace("0x101004000", "0x101010000")
                              .replace("0x101008000", "0x101020000")
                              .replace("+ 16384", "+ 65536"))
        macho.build(self.image, self.obj, True)
        self.assertEqual(macho.extent(macho.layout(self.obj, 1)[1]), [65536, 65536, 16384])
        self.assertIn(b"_rat_entry", subprocess.check_output(["nm", "-g", self.obj]))
        self.image.unlink()
        macho.build(self.obj, self.exe)
        self.verify(self.exe)
        self.assertEqual(macho.layout(self.exe, 2)[0]["__PAGEZERO"], (0, 4 << 30, 0))
        # Repeated invocation must not replace an existing program.
        with self.assertRaises(ValueError):
            macho.build(self.obj, self.exe)

    def test_large_text_return_label(self):
        # A temporary label above 2^23 bytes cannot be represented as a
        # section-relative addend in the ADRP and ADD relocations.
        image = IMAGE.replace("0x101008000", "0x101808000").replace(
            "ldr x0, [sp]", """b L_stub0
.space 8388608
L_back0:
ldr x0, [sp]""").replace("b _rat_gate", """b _rat_gate
L_stub0:
adrp x17, L_back0@PAGE
add x17, x17, L_back0@PAGEOFF
br x17""")
        self.image.write_text(image)
        macho.build(self.image, self.exe)
        self.verify(self.exe)

    def test_large_bss(self):
        self.image.write_text(large(0x7fff0000))
        macho.build(self.image, self.exe)
        self.verify(self.exe)
        segments, sections = macho.layout(self.exe, 2)
        # Neither the guard nor any mapped segment can intersect the
        # ARM64 dyld region or GPU carveout on macOS 26 and 27.
        self.assertEqual(segments["__PAGEZERO"], (0, 4 << 30, 0))
        for name, (start, size, _) in segments.items():
            if name != "__PAGEZERO":
                self.assertGreaterEqual(start, 448 << 30, name)
        with self.exe.open("rb") as f:
            self.assertTrue(int.from_bytes(f.read(28)[24:28], "little") & 0x200000)  # MH_PIE
        self.assertEqual(sections["__RDATA", "__bss"][1], 0x7fff0000)
        self.assertGreater(segments["__RDATA"][1], 0x7fff0000)
        self.assertLess(self.exe.stat().st_size, 1024*1024)

    def test_wrong_guard(self):
        # Even a valid small PIE must never be treated as an unsigned
        # large image. Reject it before changing a byte.
        macho.build(self.image, self.exe)
        before = self.exe.read_bytes()
        with self.assertRaisesRegex(ValueError, "executable base"):
            macho.sign_large(self.exe)
        self.assertEqual(self.exe.read_bytes(), before)

    def test_oversized(self):
        self.image.write_text(large(1 << 31))
        with self.assertRaisesRegex(ValueError, "exceeds 2 GiB"):
            macho.build(self.image, self.exe)
        self.assertFalse(self.exe.exists())

    def test_bad_layout(self):
        for text in ("0x101000000", "0x101000001", "0x10100c000"):
            self.image.write_text(IMAGE.replace("0x101004000", text))
            with self.assertRaises(ValueError):
                macho.build(self.image, self.obj, True)
            self.assertFalse(self.obj.exists())
        self.obj.write_bytes(b"junk")
        with self.assertRaisesRegex(ValueError, "truncated"):
            macho.build(self.obj, self.exe)


if __name__ == "__main__":
    unittest.main()
