#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Checks a certificate against the exact bytes of an AArch64 ELF program.

  check.py CERTIFICATE PROGRAM

It uses no part of the compiler. It takes the file's SHA-256, its launch facts, and then runs the words
from `app::main` on its own model of the few instructions that a bounded integer program needs, until the
system call `exit_group`. The exit byte must be the one in the certificate. Anything that it doesn't model
is refused. This is a test of one run of one file, not a proof."""
import hashlib
import json
import struct
import sys
from pathlib import Path

LIMIT = 200_000
STACK_TOP, STACK_SIZE = 0x7F00_0000_0000, 1 << 20
MASK = (1 << 64) - 1


class Refused(Exception):
    pass


def launch(data):
    """The launch facts of a static AArch64 executable, and its loadable segments and functions."""
    if data[:6] != b"\x7fELF\x02\x01":
        raise Refused("not a little-endian ELF64 file")
    kind, machine = struct.unpack_from("<HH", data, 16)
    entry, phoff, shoff = struct.unpack_from("<QQQ", data, 24)
    phentsize, phnum, shentsize, shnum = struct.unpack_from("<HHHH", data, 54)
    if machine != 183 or kind not in (2, 3):
        raise Refused("not an AArch64 executable")
    segments, relocations, rela = [], {}, None
    for i in range(phnum):
        p_type, flags, offset, address, _, filesz, memsz, _ = struct.unpack_from(
            "<IIQQQQQQ", data, phoff + i * phentsize)
        if p_type == 3:
            raise Refused("the program asks for a dynamic loader")
        if p_type == 2:
            # A static position-independent program may name itself, but nothing may need relocating.
            tags = dict(struct.unpack_from("<QQ", data, at) for at in range(offset, offset + filesz, 16))
            if tags.get(2) or tags.get(18) or tags.get(35):
                raise Refused("a kind of relocation that this check doesn't apply")
            rela = (tags.get(7, 0), tags.get(8, 0))
        if p_type == 1:
            if flags & 3 == 3:
                raise Refused("a segment is both writable and executable")
            if filesz > memsz or offset + filesz > len(data):
                raise Refused("a segment leaves the file")
            segments.append((address, memsz, offset, filesz, flags))
    # Relative relocations, applied for the program at address 0, where its symbols are.
    if rela and rela[1]:
        address, length = rela
        start = next((o + address - a for a, _, o, n, _ in segments if a <= address < a + n), None)
        if start is None:
            raise Refused("the relocations are outside the file")
        for at in range(start, start + length, 24):
            where, info, addend = struct.unpack_from("<QQq", data, at)
            if info != 1027:  # R_AARCH64_RELATIVE
                raise Refused("a kind of relocation that this check doesn't apply")
            relocations.update({where + i: addend >> 8 * i & 255 for i in range(8)})
    code = [s for s in segments if s[4] & 1]
    if not any(a <= entry < a + n for a, n, *_ in code):
        raise Refused("the entry is not in an executable segment")
    functions = {}
    for i in range(shnum):
        at = shoff + i * shentsize
        if struct.unpack_from("<I", data, at + 4)[0] != 2:
            continue
        start, length = struct.unpack_from("<QQ", data, at + 24)
        link = struct.unpack_from("<I", data, at + 40)[0]
        strings = struct.unpack_from("<Q", data, shoff + link * shentsize + 24)[0]
        for symbol in range(start, start + length, 24):
            name, info, _, _, value, _ = struct.unpack_from("<IBBHQQ", data, symbol)
            if info & 15 == 2:
                first = strings + name
                functions[data[first:data.index(0, first)].decode()] = value
    facts = {"type": "exec" if kind == 2 else "dyn", "entry": entry,
             "segments": [[a, n, f] for a, n, _, _, f in segments]}
    return facts, segments, functions, relocations


def signed(value, bits):
    return value - (1 << bits) if value >> (bits - 1) & 1 else value


def bitmask(n, immr, imms, width):
    """The value of a logical immediate."""
    length = (n << 6 | ~imms & 63).bit_length() - 1
    if length < 1:
        raise Refused("a reserved logical immediate")
    size = 1 << length
    ones, turn = (imms & size - 1) + 1, immr & size - 1
    element = (1 << ones) - 1
    element = (element >> turn | element << (size - turn)) & (1 << size) - 1
    return sum(element << at for at in range(0, width, size))


class Machine:
    def __init__(self, data, segments, start, relocations, fill):
        self.fill = fill
        self.data, self.segments, self.pc = data, segments, start
        self.x = [0] * 31
        self.sp, self.flags, self.written = STACK_TOP, (0, 0, 0, 0), dict(relocations)
        self.x[29], self.x[30] = STACK_TOP, 0

    def byte(self, address):
        if address in self.written:
            return self.written[address]
        if STACK_TOP - STACK_SIZE <= address < STACK_TOP:
            return self.fill
        for start, size, offset, filesz, _ in self.segments:
            if start <= address < start + size:
                return self.data[offset + address - start] if address - start < filesz else 0
        raise Refused(f"a read outside the program at {address:#x}")

    def load(self, address, size):
        return sum(self.byte(address + i) << 8 * i for i in range(size))

    def store(self, address, size, value):
        stack = STACK_TOP - STACK_SIZE <= address and address + size <= STACK_TOP
        data = any(f & 2 and a <= address and address + size <= a + n for a, n, _, _, f in self.segments)
        if not stack and not data:
            raise Refused(f"a write outside the stack and the data at {address:#x}")
        for i in range(size):
            self.written[address + i] = value >> 8 * i & 255

    def get(self, r, sp=False):
        return self.sp if r == 31 and sp else 0 if r == 31 else self.x[r]

    def set(self, r, value, wide=True, sp=False):
        value &= MASK if wide else 0xFFFFFFFF
        if r != 31:
            self.x[r] = value
        elif sp:
            self.sp = value

    def add(self, a, b, carry, width, set_flags):
        mask = (1 << width) - 1
        total = (a & mask) + (b & mask) + carry
        result = total & mask
        if set_flags:
            overflow = signed(a & mask, width) + signed(b & mask, width) + carry != signed(result, width)
            self.flags = (result >> width - 1, int(result == 0), int(total > mask), int(overflow))
        return result

    def holds(self, condition):
        n, z, c, v = self.flags
        base = (z, c, n, v, c and not z, n == v, n == v and not z, 1)[condition >> 1]
        return bool(base) != (condition & 1 == 1 and condition != 15)

    def shifted(self, value, kind, amount, width):
        mask = (1 << width) - 1
        value &= mask
        if kind == 0:
            return value << amount & mask
        if kind == 1:
            return value >> amount
        if kind == 2:
            return signed(value, width) >> amount & mask
        return (value >> amount | value << width - amount) & mask

    def run(self):
        """Runs to `exit_group` and gives its byte."""
        for _ in range(LIMIT):
            if not any(f & 1 and a <= self.pc < a + n for a, n, _, _, f in self.segments):
                raise Refused(f"execution leaves the code at {self.pc:#x}")
            w = self.load(self.pc, 4)
            done = self.step(w)
            if done is not None:
                return done
        raise Refused("the program runs past the bound")

    def step(self, w):
        rd, rn, rm = w & 31, w >> 5 & 31, w >> 16 & 31
        wide = w >> 31 == 1
        width = 64 if wide else 32
        after = self.pc + 4
        if w == 0xD4000001:  # svc #0
            if self.x[8] != 94:
                raise Refused(f"the system call {self.x[8]}")
            return self.x[0] & 255
        if w == 0xD503201F:  # nop
            pass
        elif w & 0x1F000000 == 0x10000000:  # adr, adrp
            offset = signed((w >> 5 & 0x7FFFF) << 2 | w >> 29 & 3, 21)
            self.set(rd, (self.pc & ~0xFFF) + (offset << 12) if wide else self.pc + offset)
        elif w & 0x7C000000 == 0x14000000:  # b, bl
            if wide:
                self.x[30] = after
            after = self.pc + 4 * signed(w & 0x3FFFFFF, 26)
        elif w & 0xFF000010 == 0x54000000:  # b.cond
            if self.holds(w & 15):
                after = self.pc + 4 * signed(w >> 5 & 0x7FFFF, 19)
        elif w & 0x7E000000 == 0x34000000:  # cbz, cbnz
            value = self.get(rd) & (1 << width) - 1
            if (value != 0) == bool(w >> 24 & 1):
                after = self.pc + 4 * signed(w >> 5 & 0x7FFFF, 19)
        elif w & 0xFF9FFC1F == 0xD61F0000:  # br, blr, ret
            target = self.get(rn)
            if w >> 21 & 3 == 1:
                self.x[30] = after
            after = target
        elif w & 0x1F000000 == 0x11000000:  # add, sub immediate
            value = (w >> 10 & 0xFFF) << 12 * (w >> 22 & 1)
            sub, flags = w >> 30 & 1, w >> 29 & 1
            result = self.add(self.get(rn, True), ~value if sub else value, sub, width, flags)
            self.set(rd, result, wide, sp=not flags)
        elif w & 0x1F200000 == 0x0B000000:  # add, sub shifted register
            value = self.shifted(self.get(rm), w >> 22 & 3, w >> 10 & 63, width)
            sub, flags = w >> 30 & 1, w >> 29 & 1
            self.set(rd, self.add(self.get(rn), ~value if sub else value, sub, width, flags), wide)
        elif w & 0x1F800000 == 0x12800000:  # movn, movz, movk
            kind, at = w >> 29 & 3, 16 * (w >> 21 & 3)
            value = (w >> 5 & 0xFFFF) << at
            if kind == 0:
                value = ~value
            elif kind == 3:
                value |= self.get(rd) & ~(0xFFFF << at)
            elif kind != 2:
                raise Refused(f"the word {w:#010x}")
            self.set(rd, value, wide)
        elif w & 0x1F000000 == 0x0A000000:  # and, orr, eor, ands with a register
            value = self.shifted(self.get(rm), w >> 22 & 3, w >> 10 & 63, width)
            if w >> 21 & 1:
                value = ~value
            self.logical(w >> 29 & 3, rd, self.get(rn), value, width, wide, False)
        elif w & 0x1F800000 == 0x12000000:  # and, orr, eor, ands with an immediate
            value = bitmask(w >> 22 & 1, w >> 16 & 63, w >> 10 & 63, width)
            self.logical(w >> 29 & 3, rd, self.get(rn), value, width, wide, True)
        elif w & 0x1F800000 == 0x13000000:  # sbfm, bfm, ubfm
            kind, immr, imms = w >> 29 & 3, w >> 16 & 63, w >> 10 & 63
            source = self.get(rn) & (1 << width) - 1
            if imms >= immr:
                length, field, at = imms - immr + 1, source >> immr, 0
            else:
                length, field, at = imms + 1, source, width - immr
            field &= (1 << length) - 1
            if kind == 1:  # bfm keeps the other bits
                self.set(rd, self.get(rd) & ~((1 << length) - 1 << at) | field << at, wide)
            else:
                if kind == 0:
                    field = signed(field, length)
                self.set(rd, field << at, wide)
        elif w & 0x7FE00000 == 0x1B000000:  # madd, msub
            product = self.get(rn) * self.get(rm)
            addend = self.get(w >> 10 & 31)
            self.set(rd, addend - product if w >> 15 & 1 else addend + product, wide)
        elif w & 0x7FE00000 == 0x1AC00000:  # udiv, sdiv, lslv, lsrv, asrv, rorv
            kind = w >> 10 & 63
            a, b = self.get(rn) & (1 << width) - 1, self.get(rm) & (1 << width) - 1
            if kind == 2:
                result = a // b if b else 0
            elif kind == 3:
                a, b = signed(a, width), signed(b, width)
                result = 0 if not b else abs(a) // abs(b) * (-1 if (a < 0) != (b < 0) else 1)
            elif 8 <= kind <= 11:
                result = self.shifted(a, kind - 8, b % width, width)
            else:
                raise Refused(f"the word {w:#010x}")
            self.set(rd, result, wide)
        elif w & 0x3FE00800 == 0x1A800000:  # csel, csinc, csinv, csneg
            if self.holds(w >> 12 & 15):
                result = self.get(rn)
            else:
                result, invert, up = self.get(rm), w >> 30 & 1, w >> 10 & 1
                result = ~result if invert else result
                result += up
            self.set(rd, result, wide)
        elif w & 0x3A000000 == 0x28000000 and not w >> 26 & 1:  # stp, ldp
            size = 8 if w >> 31 else 4
            mode, is_load, second = w >> 23 & 3, w >> 22 & 1, w >> 10 & 31
            offset = signed(w >> 15 & 127, 7) * size
            base = self.get(rn, True)
            address = base if mode == 1 else base + offset
            if w >> 30 & 1:
                raise Refused(f"the word {w:#010x}")
            for i, r in enumerate((rd, second)):
                if is_load:
                    self.set(r, self.load(address + i * size, size))
                else:
                    self.store(address + i * size, size, self.get(r))
            if mode in (1, 3):
                self.set(rn, base + offset, sp=True)
        elif w & 0x3F200C00 == 0x38200000 and w >> 12 & 15 in (0, 8):  # ldadd, swp: one thread
            size = 1 << (w >> 30)
            address, value = self.get(rn, True), self.get(rm)
            old = self.load(address, size)
            self.store(address, size, value if w >> 15 & 1 else old + value)
            self.set(rd, old, size == 8)
        elif w & 0x3B000000 in (0x39000000, 0x38000000) and not w >> 26 & 1:  # loads and stores
            size, kind = 1 << (w >> 30), w >> 22 & 3
            base = self.get(rn, True)
            back = None
            if w >> 24 & 1:
                address = base + (w >> 10 & 0xFFF) * size
            elif not w >> 21 & 1:
                offset, mode = signed(w >> 12 & 0x1FF, 9), w >> 10 & 3
                address = base if mode == 1 else base + offset
                back = base + offset if mode in (1, 3) else None
            else:
                raise Refused(f"the word {w:#010x}")
            if kind == 0:
                self.store(address, size, self.get(rd))
            else:
                value = self.load(address, size)
                if kind >= 2:
                    value = signed(value, 8 * size)
                self.set(rd, value, kind != 3)
            if back is not None:
                self.set(rn, back, sp=True)
        else:
            raise Refused(f"the word {w:#010x} at {self.pc:#x}")
        self.pc = after
        return None

    def logical(self, kind, rd, a, b, width, wide, immediate):
        result = (a & b, a | b, a ^ b, a & b)[kind] & (1 << width) - 1
        if kind == 3:
            self.flags = (result >> width - 1, int(result == 0), 0, 0)
        self.set(rd, result, wide, sp=immediate and kind != 3)


def check(certificate, data):
    if hashlib.sha256(data).hexdigest() != certificate["elf_sha256"]:
        raise Refused("the file is not the one that the certificate names")
    facts, segments, functions, relocations = launch(data)
    if facts != certificate["launch"]:
        raise Refused("the launch facts are not the certificate's")
    if "app::main" not in functions:
        raise Refused("the file has no app::main")
    # Stack that was never written holds anything: two fillings must give the same byte.
    byte, other = (Machine(data, segments, functions["app::main"], relocations, fill).run()
                   for fill in (0, 0xA5))
    if byte != other:
        raise Refused("the exit byte depends on stack that was never written")
    if byte != certificate["exit_byte"]:
        raise Refused(f"the words give exit byte {byte}, the certificate {certificate['exit_byte']}")
    return byte


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    try:
        byte = check(json.loads(Path(sys.argv[1]).read_text()), Path(sys.argv[2]).read_bytes())
    except Refused as reason:
        raise SystemExit(f"refused: {reason}")
    print(f"accepted: exit byte {byte}")


if __name__ == "__main__":
    main()
