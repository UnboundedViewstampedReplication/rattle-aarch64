#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Independent arm64 fixtures. No Rattle compiler or AnTT is substituted."""
from pathlib import Path
import platform
import struct
import subprocess
import tempfile
import unittest

import layout as L
import native

SHIM = "rattle_shim_control_0123456789abcdef"
RUST = f"""
#[unsafe(no_mangle)]
pub unsafe extern "C" fn {SHIM}(a: usize, b: usize, c: usize, d: usize, e: usize, f: usize, g: usize, h: usize, i: bool, j: bool) -> usize {{
    if !i && j {{ a+b+c+d+e+f+g+h }} else {{ 0 }}
}}
"""


def fixture():
    # An independent miniature of table.rt's six-section format.
    table = bytearray(L.MAIN)
    for name in sorted(L.LIBC | {SHIM}):
        table.extend(b"\xf4" + name.encode() + b"\0")
        table.extend(bytes(-len(table) % 8))
        table.extend(L.GOT)
    strings = b"\0.rattle.imports\0"
    out = bytearray(64 + 6*64)
    L.HEADER.pack_into(out, 0, L.ELF, 1, 183, 1, 0, 0, 64, 0, 64, 56, 0, 64, 6, 5)
    L.SECTION.pack_into(out, 128, 1, 1, 6, 0, len(out), len(table), 0, 0, 8, 0)
    L.SECTION.pack_into(out, 384, 0, 3, 0, 0, len(out)+len(table), len(strings), 0, 0, 1, 0)
    return bytes(out + table + strings)


def joined(table):
    image = bytearray(L.descriptor(table))
    image += bytes(L.PROGRAM-len(image))
    struct.pack_into("<Q", image, 32, L.PAGE)
    struct.pack_into("<H", image, 56, 5)
    struct.pack_into("<Q", image, L.TABLE+24, L.PROGRAM + L.PAGE - L.TABLE-24)
    inner = bytearray(512)
    L.HEADER.pack_into(inner, 0, L.ELF, 3, 183, 1, L.PAGE, 64, 0, 0, 64, 56, 3, 64, 0, 0)
    for i, prot in enumerate((4, 5, 6)):
        L.SEGMENT.pack_into(inner, 64+56*i, 1, prot, 0, L.PAGE*i, 0, 4, 4, L.PAGE)
    return image + inner


class TestHosted(unittest.TestCase):
    def test_layout(self):
        table, jumps = L.imports(fixture())
        self.assertEqual(L.LIBC | {SHIM}, set(jumps))
        self.assertEqual(L.abi(RUST), {SHIM: [8]*8+[1, 1]})
        fixed, program = L.unpack(joined(table), table)
        self.assertEqual(program[:7], L.ELF)
        asm = L.bridge(fixed, jumps, L.abi(RUST))
        self.assertIn("_rat_host_spawn@GOTPAGE", asm)
        self.assertIn("strb w9, [sp, #1]", asm)

    def test_reject(self):
        table, jumps = L.imports(fixture())
        with self.assertRaises(ValueError):
            L.bridge(table, jumps, {})
        with self.assertRaises(ValueError):
            L.abi(RUST.replace("bool", "i128"))
        for bad in [fixture()[:-1], fixture().replace(b"exit", b"quit"),
                    fixture().replace(b"\xf4", b"\xcc"), fixture().replace(L.GOT, bytes(12))]:
            with self.assertRaises(ValueError):
                L.imports(bad)
        for offset in (32, L.TABLE + 24, L.TABLE + 48, L.PROGRAM + 24):
            bad = joined(table)
            bad[offset] ^= 16
            with self.assertRaises(ValueError):
                L.unpack(bad, table)

    @unittest.skipUnless((platform.system(), platform.machine()) == ("Darwin", "arm64"),
                         "Apple Silicon required")
    def test_darwin(self):
        table, jumps = L.imports(fixture())
        fixed, _ = L.unpack(joined(table), table)
        imports = L.bridge(fixed, jumps, L.abi(RUST))

        def call(name):
            # routines.rt::stub subtracts a link-time constant from LoadAddress.
            distance = L.PROGRAM - L.TABLE - jumps[name]
            return f"""
    adrp x16, _rat_image@PAGE
    add x16, x16, _rat_image@PAGEOFF
    movz x17, #{distance & 65535}
    movk x17, #{distance >> 16}, lsl #16
    sub x16, x16, x17
    blr x16
"""

        # Exercise main's argv/envp setup, the calculated import offsets,
        # two packed bool parameters, and a syscall on the spawned thread.
        guest = f"""// link: -Wl,-segaddr,__RRO,0x101000000 -Wl,-segprot,__RRO,r,r -Wl,-segaddr,__RTEXT,0x101010000 -Wl,-segprot,__RTEXT,rx,rx -Wl,-segaddr,__RDATA,0x101020000 -Wl,-segprot,__RDATA,rw,rw
.section __RRO,__const
.globl _rat_image
_rat_image: .quad 1
.section __RTEXT,__text,regular,pure_instructions
.p2align 2
L_entry:
    cmp x19, x1
    b.hs L_fail
    cmp x0, #2
    b.ne L_fail
    ldr x3, [x1, #8]
    ldrb w3, [x3]
    cmp w3, #65
    b.ne L_fail
    sub x3, x2, x1
    cmp x3, #24
    b.ne L_fail
    sub sp, sp, #32
    mov x0, #1
    mov x1, #2
    mov x2, #3
    mov x3, #4
    mov x4, #5
    mov x5, #6
    mov x6, #7
    mov x7, #8
    stp xzr, x0, [sp]
    {call(SHIM)}
    cmp x0, #36
    b.ne L_fail
    mov x0, sp
    mov x1, #0
    adr x2, L_worker
    mov x3, #0
    {call("pthread_create")}
    cbnz w0, L_fail
    ldr x0, [sp]
    add x1, sp, #8
    bl _pthread_join
    cbnz w0, L_fail
    ldr x0, [sp, #8]
    cbnz x0, L_fail
    mov x0, #0
    {call("exit")}
L_fail:
    mov x0, #13
    {call("exit")}
L_worker:
    mov x8, #124
    mrs x16, TPIDRRO_EL0
    and x16, x16, #0xfffffffffffffff8
    adrp x17, _rat_key_offset@PAGE
    ldr x17, [x17, _rat_key_offset@PAGEOFF]
    ldr x16, [x16, x17]
    str x0, [x16]
    adr x17, L_done
    str x17, [x16, #152]
    b _rat_gate
L_done:
    ret
.section __RDATA,__data
.quad 1
.section __DATA,__const
.p2align 3
.globl _rat_entry
_rat_entry:
.quad _rat_image + 65536
"""
        with tempfile.TemporaryDirectory() as tmp:
            binaries = []
            for name in ("first", "second build"):
                work = Path(tmp).resolve() / name
                work.mkdir()
                library = work / "libcontrol.a"
                assembly = work / "control.s"
                src = work / "control.rs"
                assembly.write_text(guest)
                src.write_text(RUST)
                # Exercise the Darwin debug map even when rustc ships a stripped
                # standard library. Panic messages still use the same relative name.
                native.run("rustc", "--edition=2024", "--crate-type=staticlib", "-Cdebuginfo=1",
                           src.name, "-o", library, cwd=work)
                method = "lld" if platform.mac_ver()[0].startswith("15.") else "apple"
                app = native.link(work, assembly, imports, library, method)
                native.run(app, "A", timeout=10)
                with self.assertRaises(subprocess.CalledProcessError) as failure:
                    native.run(app, "B", timeout=10)
                self.assertEqual(failure.exception.returncode, 13)
                binaries.append(app)
            self.assertFalse(binaries[0].samefile(binaries[1]))
            self.assertEqual(native.handoff.digest(binaries[0]), native.handoff.digest(binaries[1]))
            self.assertTrue(binaries[0].read_bytes() == binaries[1].read_bytes(),
                            "signed files differ")
            for app in binaries:
                self.assertFalse(bytes(app.parent) in app.read_bytes(), "build path in signed Mach-O")


if __name__ == "__main__":
    unittest.main()
