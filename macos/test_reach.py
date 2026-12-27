#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Take branches at both ends of their reach inside signed Mac images.

Each jump in REACH lands on the last word it can encode, ahead and back.
One word further needs the longer form that the ARM64 back end writes: the
opposite condition over a b, or a veneer for a b or bl. One guest follows
every one of them. The gate branch of a system call is the one the Mac
linker resolves, so it gets its own images. No Rattle compiler is needed.
"""
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import tempfile
import unittest

import cross
import macho
from test_cross import IMAGE

HERE = Path(__file__).resolve().parent
MAC = (platform.system(), platform.machine()) == ("Darwin", "arm64")
BASE = 0x101000000  # As in compiler/cli/src/macos.rt.
CALLED, FIRST, SLOT = 0x100, 0x2000, 128
# Source, bytes spanned each way, mask and value of the fixed bits, then the
# position and width of the distance in words.
REACH = {
    "b": ("b", 1 << 27, 0xfc000000, 0x14000000, 0, 26),
    "bl": ("bl", 1 << 27, 0xfc000000, 0x94000000, 0, 26),
    "b.eq": ("b.eq", 1 << 20, 0xff00001f, 0x54000000, 5, 19),
    "cbz": ("cbz x2,", 1 << 20, 0xff00001f, 0xb4000002, 5, 19),
    "tbz": ("tbz x2, #0,", 1 << 15, 0xfff8001f, 0x36000002, 5, 14),
}
# The opposite condition and the bits that differ from the one above.
OPPOSITE = {"b.eq": ("b.ne", 1), "cbz": ("cbnz x2,", 1 << 24), "tbz": ("tbnz x2, #0,", 1 << 24)}


def target(word, at, name):
    """The offset that this branch at `at` goes to."""
    _, _, mask, fixed, low, width = REACH[name]
    if word & mask != fixed:
        raise ValueError(f"{word:#010x} at {at:#x} is not {name}")
    words = word >> low & (1 << width) - 1
    return at + 4 * (words - (words >> width - 1 << width))


def page_target(adrp, add, at):
    """The address that `adrp x16` at the address `at` and `add x16, x16` make."""
    if adrp & 0x9f00001f != 0x90000010 or add & 0xffc003ff != 0x91000210:
        raise ValueError("not a veneer")
    pages = (adrp >> 5 & 0x7ffff) << 2 | adrp >> 29 & 3
    return ((at >> 12) + pages - (pages >> 20 << 21) << 12) + (add >> 10 & 4095)


def exit_stub():
    """What macos.rt puts for the exit call. The last word is the gate branch."""
    return ["mov x8, #94", "mrs x16, TPIDRRO_EL0", "and x16, x16, #0xfffffffffffffff8",
            "adrp x17, _rat_key_offset@PAGE", "ldr x17, [x17, _rat_key_offset@PAGEOFF]",
            "ldr x16, [x16, x17]", "str x0, [x16]", "b _rat_gate"]


def assembly(parts, constants=macho.PAGE):
    """An image whose code has these instructions at these offsets and zeros between."""
    out, end = [], 0
    for at, lines in sorted(parts.items()):
        if at < end:
            raise ValueError(f"code at {at:#x} overlaps the code before it")
        out += [f".space {at - end}", *lines]
        end = at + 4 * sum(not line.endswith(":") for line in lines)
    code = BASE + constants
    head, tail = IMAGE.split(".p2align 2\n", 1)
    head = head.replace("0x101004000", hex(code)).replace("0x101008000", hex(code + macho.ceil(end)))
    head = head.replace(".byte 0\n", f".space {constants}\n")
    tail = tail.split(".section __RDATA", 1)[1].replace("+ 16384", f"+ {constants}")
    return f"{head}.p2align 2\n" + "\n".join(out) + "\n.section __RDATA" + tail


def course():
    """Every branch at and past its limits, with the program that calls them."""
    parts, cases = {}, []
    # Reach each case through a register. Report 42 or the first that is wrong.
    main = []
    for name, (code, limit, *_) in REACH.items():
        for distance in (limit - 4, -limit, limit, -limit - 4):
            n = len(cases) + 1
            near = -limit <= distance < limit
            low = FIRST + SLOT*n
            at, to = (low, low + distance) if distance > 0 else (low - distance, low)
            before, after = ["mov x0, #0"], ["ret"]
            if name == "b.eq":
                before += ["cmp x2, #0"]
            elif name == "bl":
                before, after = ["mov x27, x30", *before], [f"add x0, x0, #{CALLED}", "ret x27"]
            if near:
                jump = [f"{code} L_to{n}"]
            elif name in OPPOSITE:
                jump = [f"{OPPOSITE[name][0]} L_over{n}", f"b L_to{n}", f"L_over{n}:"]
            else:
                jump = [f"{code} L_veneer{n}"]
                after += [f"L_veneer{n}:", f"adrp x16, L_to{n}@PAGE",
                          f"add x16, x16, L_to{n}@PAGEOFF", "br x16"]
            parts[at - 4*len(before)] = [f"L_from{n}:", *before, *jump, *after]
            parts[to] = [f"L_to{n}:", f"mov x0, #{n}", "ret"]
            cases.append((name, at, to, near))
            for x2 in (0, 1) if name in OPPOSITE else (0,):
                want = 0 if x2 else n + CALLED * (name == "bl")
                main += [f"mov x2, #{x2}", f"adrp x9, L_from{n}@PAGE",
                         f"add x9, x9, L_from{n}@PAGEOFF", "blr x9",
                         f"cmp x0, #{want}", f"mov x0, #{n}", "b.ne L_exit"]
    parts[0] = [*main, "mov x0, #42", "L_exit:", *exit_stub()]
    return assembly(parts), cases


def far_exit(offset, constants=macho.PAGE):
    """Exit with 42 through a gate branch at this offset of the code."""
    stub = exit_stub()
    return assembly({0: ["mov x0, #42", "adrp x9, L_far@PAGE", "add x9, x9, L_far@PAGEOFF", "br x9"],
                     offset - 4*(len(stub) - 1): ["L_far:", *stub]}, constants)


class Code:
    """The code of a linked image, read from the signed file."""
    def __init__(self, program):
        files = {}
        segments, _ = macho.layout(program, 2, file_ranges=files)
        self.address = segments["__RTEXT"][0]
        with program.open("rb") as f:
            f.seek(files["__RTEXT"][0])
            self.bytes = f.read(files["__RTEXT"][1])

    def words(self, at, count=1):
        return struct.unpack_from(f"<{count}I", self.bytes, at)


def gate_relocation(obj):
    """The file offset of the one BRANCH26 relocation in an object's guest code."""
    data = obj.read_bytes()
    at, found = 32, []
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        command, length = struct.unpack_from("<II", data, at)
        sections = struct.unpack_from("<I", data, at + 64)[0] if command == 0x19 else 0
        for section in range(at + 72, at + 72 + 80*sections, 80):
            if data[section+16:section+32].rstrip(b"\0") == b"__RTEXT":
                first, count = struct.unpack_from("<II", data, section + 56)
                found += [n for n in range(first, first + 8*count, 8)
                          if struct.unpack_from("<I", data, n + 4)[0] >> 28 == 2]
        at += length
    offset, = found
    return offset


def symbol(program, name):
    for line in subprocess.check_output(["nm", program], text=True).splitlines():
        if line.endswith(" T " + name):
            return int(line.split()[0], 16)
    raise ValueError(f"no {name} in {program}")


def linkers():
    # See link.sh for why macOS 15 has no Apple case.
    apple = int(platform.mac_ver()[0].split(".")[0]) > 15
    return ("lld", "apple") if apple else ("lld",)


class NativeLinkerTests(unittest.TestCase):
    def test_branch(self):
        # rattle-native encodes the gate branches itself. A guest within its
        # size limit cannot get this far, so call the encoder directly.
        limit = 1 << 27
        good = {0: 0x14000000, 4: 0x14000001, -4: 0x17ffffff,
                limit - 4: 0x15ffffff, -limit: 0x16000000}
        bad = (limit, -limit - 4, 2, limit - 2, 1 << 40, -(1 << 40))
        with tempfile.TemporaryDirectory() as tmp:
            source, program = Path(tmp) / "branch.c", Path(tmp) / "branch"
            source.write_text(f"""#include "{HERE / 'native/guest.h'}"
#include <stdio.h>
#include <stdlib.h>
int main(int argc, char **argv) {{
    (void)argc; (void)parse; (void)emit;
    int64_t pc = 1LL << 41;
    printf("%#x", branch(pc, pc + atoll(argv[1])));
}}
""")
            subprocess.run([shutil.which("cc") or "clang", "-D_GNU_SOURCE", source, "-o", program],
                           check=True)
            for distance in (*good, *bad):
                with self.subTest(distance=distance):
                    run = subprocess.run([program, str(distance)], capture_output=True, text=True)
                    if distance in good:
                        self.assertEqual((run.returncode, run.stdout), (0, hex(good[distance])))
                    else:
                        self.assertEqual((run.returncode, run.stdout), (1, ""))
                        self.assertIn("ARM64 branch out of range", run.stderr)


@unittest.skipUnless(MAC, "requires Apple Silicon")
class ImageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="reach ")
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.count = 0

    def link(self, text, linker):
        """Build through link.sh, as cross.py does."""
        self.count += 1
        source = self.work / f"{self.count}.s"
        source.write_text(text)
        cross.check_image(source)
        program = source.with_suffix("")
        run = subprocess.run(["/bin/sh", cross.LINK, source, program], capture_output=True,
                             text=True, errors="replace", timeout=300,
                             env={**os.environ, "RATTLE_LINKER": linker})
        return program, run

    def build(self, text, linker):
        program, run = self.link(text, linker)
        self.assertEqual(run.returncode, 0, run.stderr[-2000:])
        return program

    def finish(self, program):
        subprocess.run(["codesign", "--verify", "--strict", program], check=True)
        return subprocess.run([program], timeout=60).returncode

    def test_limits(self):
        text, cases = course()
        for linker in linkers():
            with self.subTest(linker=linker):
                program = self.build(text, linker)
                code = Code(program)
                for n, (name, at, to, near) in enumerate(cases, 1):
                    with self.subTest(branch=name, distance=to - at):
                        self.assertEqual(code.words(to, 2), (0xd2800000 | n << 5, 0xd65f03c0))
                        word, = code.words(at)
                        if near:
                            self.assertEqual(target(word, at, name), to)
                        elif name in OPPOSITE:
                            self.assertEqual(target(word ^ OPPOSITE[name][1], at, name), at + 8)
                            self.assertEqual(target(*code.words(at + 4), at + 4, "b"), to)
                        else:
                            veneer = target(word, at, name)
                            adrp, add, br = code.words(veneer, 3)
                            self.assertEqual(page_target(adrp, add, code.address + veneer),
                                             code.address + to)
                            self.assertEqual(br, 0xd61f0200)
                self.assertEqual(self.finish(program), 42)

    def test_past_the_limits(self):
        # The assembler must refuse the short form, and leave no program.
        for name, (code, limit, *_) in REACH.items():
            for distance in (limit, -limit - 4):
                with self.subTest(branch=name, distance=distance):
                    at, to = (64, 64 + distance) if distance > 0 else (64 - distance, 64)
                    program, run = self.link(assembly({
                        0: exit_stub(), at: [f"{code} L_to"], to: ["L_to:", "ret"]}), "lld")
                    self.assertNotEqual(run.returncode, 0)
                    self.assertIn("fixup value out of range", run.stderr)
                    self.assertFalse(program.exists())

    def test_invalid_relocation(self):
        source, obj = self.work / "gate.s", self.work / "gate.o"
        source.write_text(IMAGE)
        macho.build(source, obj, True)
        at = gate_relocation(obj)
        good = obj.read_bytes()
        info, = struct.unpack_from("<I", good, at + 4)
        # Bit 24 says that the field is relative to the instruction. Bits 25
        # and 26 hold the width, and bit 27 says that a symbol is named.
        for bit in (None, 24, 25, 27):
            with self.subTest(bit=bit):
                bad = bytearray(good)
                struct.pack_into("<I", bad, at + 4, info ^ (1 << bit if bit else 0))
                obj.write_bytes(bad)
                program = self.work / f"program{bit}"
                if bit is None:
                    macho.build(obj, program)
                    self.assertEqual(self.finish(program), 1)
                else:
                    with self.assertRaises(subprocess.CalledProcessError):
                        macho.build(obj, program)
                    self.assertFalse(program.exists())

    def test_gate(self):
        for linker in linkers():
            with self.subTest(linker=linker):
                # The gate comes before the guest. Find how far, then put the
                # branch to it on each side of its last word.
                small = self.build(far_exit(1 << 14), linker)
                gate = symbol(small, "_rat_gate")
                last = (1 << 27) - (Code(small).address - gate)
                for offset in (last - 4, last, last + 4):
                    with self.subTest(distance=offset - last - (1 << 27)):
                        program, run = self.link(far_exit(offset), linker)
                        # Apple's ld-27200 also refuses the last word.
                        if offset == last + 4 or (linker, offset) == ("apple", last) and run.returncode:
                            self.assertNotEqual(run.returncode, 0)
                            self.assertIn("out of range", run.stderr)
                            self.assertFalse(program.exists())
                            continue
                        self.assertEqual(run.returncode, 0, run.stderr[-2000:])
                        code = Code(program)
                        self.assertEqual(symbol(program, "_rat_gate"), gate)
                        self.assertEqual(target(*code.words(offset), offset, "b"), gate - code.address)
                        self.assertEqual(self.finish(program), 42)

    def test_gate_behind_data(self):
        # Read-only data sits between the gate and the code, so it counts too.
        for linker in linkers():
            with self.subTest(linker=linker):
                program, run = self.link(far_exit(1 << 14, 1 << 27), linker)
                self.assertNotEqual(run.returncode, 0)
                self.assertIn("out of range", run.stderr)
                self.assertFalse(program.exists())


if __name__ == "__main__":
    unittest.main()
