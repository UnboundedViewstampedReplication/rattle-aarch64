# SPDX-License-Identifier: Apache-2.0
"""Compare independently linked ELF and Mach-O files from the same ARM64 instructions."""
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import unittest

import macho
from test_cross import IMAGE
import validate

ELF = """
.text
.global _start
.type _start, %function
_start:
ldr x0,[sp]
mov x8,#94
.size _start,.-_start
.global call_linux
.type call_linux, %function
call_linux:
svc #0
.size call_linux,.-call_linux
"""


@unittest.skipUnless((platform.system(), platform.machine()) == ("Darwin", "arm64"),
                     "requires Apple Silicon")
class PairedLinks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        work = Path(tmp.name)
        cls.elf = work / "linux"
        cls.exe = work / "mac"
        cls.bad = work / "damaged"
        src = work / "linux.s"
        src.write_text(ELF)
        obj = work / "linux.o"
        subprocess.run(["xcrun", "clang", "-target", "aarch64-linux-gnu",
                        "-c", src, "-o", obj], check=True)
        driver = Path(macho.find_lld())
        if driver.name == "ld64.lld":
            driver = Path(shutil.which("ld.lld") or driver.with_name("ld.lld"))
        command = [driver] if driver.name == "ld.lld" else [driver, "-flavor", "gnu"]
        subprocess.run([*command, "-pie", "-Ttext=0x4000", "-o", cls.elf, obj], check=True)
        src = work / "mac.s"
        src.write_text(IMAGE)
        macho.build(src, cls.exe)

    def test_compare_and_reject_damage(self):
        self.assertIn(("_start", 0x4000, 8), validate.symbols(self.elf))
        offsets = validate.check(self.elf, self.exe, ["_start"])
        self.assertEqual(subprocess.run([self.exe, "one"], timeout=10).returncode, 2)
        # Work only on a data copy. The altered file is never executed.
        data = bytearray(self.exe.read_bytes())
        data[offsets["_start"]+4] ^= 1
        self.bad.write_bytes(data)
        with self.assertRaisesRegex(ValueError, r"_start\+0x4 differs"):
            validate.check(self.elf, self.bad, ["_start"])

    def test_incomplete_or_uncomparable(self):
        for labels in ([], ["_start", "_start"], ["unknown"], ["_start", "unknown"]):
            with self.assertRaises(ValueError):
                validate.check(self.elf, self.exe, labels)
        with self.assertRaisesRegex(ValueError, "rewritten system call"):
            validate.check(self.elf, self.exe, ["call_linux"])
        with self.assertRaises(ValueError):
            validate.symbols(self.exe)
        truncated = self.bad.with_name("truncated")
        truncated.write_bytes(self.elf.read_bytes()[:64])
        with self.assertRaises(ValueError):
            validate.symbols(truncated)


if __name__ == "__main__":
    unittest.main()
