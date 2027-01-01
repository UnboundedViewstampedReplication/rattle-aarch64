#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""Compares what Linux made of an executable, before its first instruction and at `main`, with the file.

Usage, on arm64 Linux:
    loaded.py [--selftest] PROGRAM...

Each PROGRAM is started under ptrace with no input and stopped at the trap that ends `execve`, so
before its first instruction. There:
  - pc is the file's entry, at the load address;
  - each segment's pages hold the file's bytes, and zeros from p_filesz on where p_memsz is larger;
  - each page has its segment's rights, and is private;
  - nothing else is mapped but [stack], [vdso] and [vvar].
Then it runs to `main`, by a breakpoint that is taken out again, and only these may have changed: the
places in `.rela.dyn` (each now holds load address + target), `_settings`, `_input_bounds`,
`.bss.tables`, and the stack, which may have grown.

With --selftest it then plants three mistakes and exits with 1 unless each is reported: a byte of a
segment changed in memory, a byte of .bss set, and a copy of the file with other rights, compared
with the original.

It reads the child's memory only, and only of the children that it starts itself. The bytes between
a segment's end and its page's end that the file doesn't cover must be zero; where p_memsz equals
p_filesz, Linux leaves the file's next bytes there, and that is what is compared.
"""

import ctypes
import os
import signal
import struct
import sys
import tempfile
import time

PT_LOAD, PF_X, PF_W, PF_R = 1, 1, 2, 4
PTRACE_TRACEME, PTRACE_PEEKTEXT, PTRACE_POKETEXT, PTRACE_CONT, PTRACE_KILL = 0, 1, 4, 7, 8
PTRACE_GETREGSET, NT_PRSTATUS = 0x4204, 1
BRK = 0xD4200000
PAGE = os.sysconf("SC_PAGESIZE")
CHUNK = 1 << 22

libc = ctypes.CDLL(None, use_errno=True)
libc.ptrace.restype = ctypes.c_long
libc.ptrace.argtypes = [ctypes.c_long, ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p]


def ptrace(request, pid, address=None, data=None):
    ctypes.set_errno(0)
    result = libc.ptrace(request, pid, address, data)
    if result == -1 and ctypes.get_errno():
        raise OSError(ctypes.get_errno(), f"ptrace {request}")
    return result


class Elf:
    def __init__(self, path):
        with open(path, "rb") as file:
            self.data = data = file.read()
        assert data[:6] == b"\x7fELF\x02\x01", "not a little-endian ELF64 file"
        self.entry, phoff, shoff = struct.unpack_from("<QQQ", data, 24)
        phentsize, phnum, shentsize, shnum, shstrndx = struct.unpack_from("<HHHHH", data, 54)
        headers = [struct.unpack_from("<IIQQQQQQ", data, phoff + i * phentsize)
                   for i in range(phnum)]
        self.segments = [(h[1], h[2], h[3], h[5], h[6]) for h in headers if h[0] == PT_LOAD]
        sections = [struct.unpack_from("<IIQQQQIIQQ", data, shoff + i * shentsize)
                    for i in range(shnum)]
        names = sections[shstrndx][4]
        self.sections = {self.string(names + h[0]): h for h in sections}
        symtab = self.sections[".symtab"]
        strings = sections[symtab[6]][4]
        self.symbols = {}
        for at in range(symtab[4], symtab[4] + symtab[5], 24):
            name, _, _, _, value, size = struct.unpack_from("<IBBHQQ", data, at)
            self.symbols[self.string(strings + name)] = (value, size)
        rela = self.sections.get(".rela.dyn")
        self.pointers = [struct.unpack_from("<QQQ", data, rela[4] + at)
                         for at in range(0, rela[5], 24)] if rela else []

    def string(self, at):
        return self.data[at:self.data.index(b"\0", at)].decode()

    def name_of(self, offset):
        for name, (value, size) in self.symbols.items():
            if value <= offset < value + max(size, 1):
                return name
        return "?"

    def expected(self, segment):
        """What the segment's pages hold after `execve`, as (start, end, bytes before the zeros)."""
        _, offset, vaddr, filesz, memsz = segment
        start = vaddr // PAGE * PAGE
        end = (vaddr + memsz + PAGE - 1) // PAGE * PAGE
        first = offset - (vaddr - start)
        if memsz > filesz:
            stop = offset + filesz
        else:
            stop = first + (vaddr + filesz + PAGE - 1) // PAGE * PAGE - start
        return start, end, self.data[first:stop]


class Child:
    def __init__(self, path):
        self.path = os.path.realpath(path)
        self.pid = os.fork()
        if self.pid == 0:
            try:
                null = os.open("/dev/null", os.O_RDWR)
                for descriptor in (0, 1, 2):
                    os.dup2(null, descriptor)
                libc.ptrace(PTRACE_TRACEME, 0, None, None)
                os.execv(self.path, [self.path])
            finally:
                os._exit(127)
        self.wait_for_trap()
        self.memory = os.open(f"/proc/{self.pid}/mem", os.O_RDWR)

    def wait_for_trap(self):
        _, status = os.waitpid(self.pid, 0)
        if not (os.WIFSTOPPED(status) and os.WSTOPSIG(status) == signal.SIGTRAP):
            raise RuntimeError(f"expected a trap, got status {status:#x}")

    def pc(self):
        registers = (ctypes.c_uint64 * 34)()
        iovec = (ctypes.c_uint64 * 2)(ctypes.addressof(registers), ctypes.sizeof(registers))
        ptrace(PTRACE_GETREGSET, self.pid, NT_PRSTATUS, ctypes.addressof(iovec))
        return registers[32], registers[31]

    def maps(self):
        with open(f"/proc/{self.pid}/maps") as file:
            for line in file:
                fields = line.split(maxsplit=5)
                start, end = (int(x, 16) for x in fields[0].split("-"))
                yield (start, end, fields[1], int(fields[2], 16),
                       fields[5].strip() if len(fields) > 5 else "")

    def read(self, address, size):
        got = os.pread(self.memory, size, address)
        assert len(got) == size, f"short read at {address:#x}"
        return got

    def run_to(self, address):
        word = ptrace(PTRACE_PEEKTEXT, self.pid, address) & (1 << 64) - 1
        ptrace(PTRACE_POKETEXT, self.pid, address, word >> 32 << 32 | BRK)
        ptrace(PTRACE_CONT, self.pid)
        self.wait_for_trap()
        assert self.pc()[0] == address, "trapped elsewhere"
        ptrace(PTRACE_POKETEXT, self.pid, address, word)

    def close(self):
        os.close(self.memory)
        os.kill(self.pid, signal.SIGKILL)
        os.waitpid(self.pid, 0)


def changed(child, base, start, end, data):
    """The offsets in [start, end) whose byte isn't `data`'s, or zero past its end."""
    for at in range(start, end, CHUNK):
        size = min(CHUNK, end - at)
        want = data[at - start:at - start + size].ljust(size, b"\0")
        got = child.read(base + at, size)
        if got != want:
            for i in range(0, size, 4096):
                if got[i:i + 4096] != want[i:i + 4096]:
                    for j in range(i, min(i + 4096, size)):
                        if got[j] != want[j]:
                            yield at + j


def ranges(elf, offsets, limit=6):
    out = []
    for offset in offsets:
        if out and offset <= out[-1][1] + 16:
            out[-1][1] = offset
        else:
            out.append([offset, offset])
    text = ", ".join(f"{a:#x}..{b:#x} ({elf.name_of(a)})" for a, b in out[:limit])
    return text + (f" and {len(out) - limit} more" if len(out) > limit else "")


def rights(flags):
    return ("r" if flags & PF_R else "-") + ("w" if flags & PF_W else "-") + (
        "x" if flags & PF_X else "-") + "p"


def check(path, elf, plant=None, say=print):
    """Runs `path` and compares it with `elf`. Returns the facts that don't hold."""
    wrong = []

    def fact(name, holds, detail=""):
        say(("ok    " if holds else "FAILS ") + name + ("" if holds else ": " + detail))
        if not holds:
            wrong.append(name)

    child = Child(path)
    try:
        mapped = list(child.maps())
        own = [m for m in mapped if m[4] == child.path]
        base = min(m[0] for m in own) - min(s[2] for s in elf.segments) // PAGE * PAGE
        if plant:
            plant(child, base, elf)
        # What `Mapped`'s bounds say of the load address.
        stop = max(s[2] + s[4] for s in elf.segments)
        fact("before: the load address is page aligned, at least 4096, and ends below 2^48",
             base % PAGE == 0 and base >= 4096 and base + stop + 4096 <= 2 ** 48, f"{base:#x}")
        pc, sp = child.pc()
        fact(f"before: pc is the entry, base+{elf.entry:#x}", pc == base + elf.entry,
             f"pc is base{pc - base:+#x}")
        fact("before: sp is a multiple of 16", sp % 16 == 0, f"sp {sp:#x}")
        covered = []
        for segment in elf.segments:
            flags, offset, vaddr, filesz, memsz = segment
            start, end, data = elf.expected(segment)
            covered.append((base + start, base + end, rights(flags), offset - (vaddr - start),
                            start + len(data)))
            found = ranges(elf, changed(child, base, start, end, data))
            fact(f"before: bytes of segment {start:#x}..{end:#x} ({filesz:#x} of the file, "
                 f"{end - start - len(data):#x} zeros)", not found, "differ at " + found)
        for start, end, want, offset, _ in covered:
            bad, at = [], start
            while at < end:
                area = next((m for m in mapped if m[0] <= at < m[1]), None)
                if area is None:
                    bad.append(f"base+{at - base:#x} is not mapped")
                    break
                if area[2] != want:
                    bad.append(f"base+{area[0] - base:#x} is {area[2]}")
                if area[4] and (area[4] != child.path
                                or area[3] + at - area[0] != offset + at - start):
                    bad.append(f"base+{at - base:#x} is {area[4]} at {area[3]:#x}")
                at = area[1]
            fact(f"before: {start - base:#x}..{end - base:#x} is {want}", not bad, "; ".join(bad))
        others = [m for m in mapped
                  if not any(start <= m[0] and m[1] <= end for start, end, *_ in covered)]
        unknown = [m for m in others if m[4] not in ("[stack]", "[vdso]", "[vvar]",
                                                     "[vvar_vclock]")]
        fact("before: nothing else is mapped but " + " ".join(m[4] for m in others), not unknown,
             "; ".join(f"{m[0]:#x}-{m[1]:#x} {m[2]} {m[4]}" for m in unknown))
        fact("before: the stack is rw-p", all(m[2] == "rw-p" for m in others if m[4] == "[stack]"),
             "it isn't")

        main = [v for k, v in elf.symbols.items() if k.endswith("::main")]
        fact("one symbol ends in ::main", len(main) == 1, f"{len(main)} do")
        if wrong:
            return wrong
        before = {(start, end): child.read(start, end - start) for start, end, w, *_ in covered
                  if "w" in w}
        child.run_to(base + main[0][0])
        written = [elf.symbols[n] for n in ("_settings", "_input_bounds") if n in elf.symbols]
        tables = elf.sections.get(".bss.tables")
        if tables:
            written.append((tables[3], tables[5]))
        may = [(p, p + 8) for p, _, _ in elf.pointers] + [(a, a + n) for a, n in written]
        fact("at main: each of the %d pointers holds load address + target" % len(elf.pointers),
             all(struct.unpack("<Q", child.read(base + p, 8))[0] == base + t
                 for p, _, t in elf.pointers), "some don't")
        count = 0
        for segment in elf.segments:
            start, end, data = elf.expected(segment)
            found = [o for o in changed(child, base, start, end, data)]
            count += len(found)
            stray = [o for o in found if not any(a <= o < b for a, b in may)]
            fact(f"at main: segment {start:#x} changed only where it may ({len(found)} bytes)",
                 not stray, "also at " + ranges(elf, stray))
        after = list(child.maps())
        stack = lambda ms: [m for m in ms if m[4] == "[stack]"]
        rest = lambda ms: [m for m in ms if m[4] != "[stack]"]
        fact("at main: the mappings are the same, but the stack", rest(after) == rest(mapped),
             f"{rest(mapped)} then {rest(after)}")
        fact("at main: the stack has the same rights and end, and only grew",
             all(a[2] == b[2] and a[1] == b[1] and b[0] <= a[0]
                 for a, b in zip(stack(mapped), stack(after))), f"{stack(mapped)} {stack(after)}")
    finally:
        child.close()
    return wrong


def flip(at_symbol_or_offset):
    def plant(child, base, elf):
        address = base + at_symbol_or_offset(elf)
        byte = child.read(address, 1)[0]
        os.pwrite(child.memory, bytes([byte ^ 1]), address)
    return plant


def a_byte_of_text(elf):
    return next(s for s in elf.segments if s[0] & PF_X)[2] + 100


def a_byte_of_bss(elf):
    segment = next(s for s in elf.segments if s[4] > s[3])
    return segment[2] + segment[4] - 1


def with_other_rights(elf, folder):
    """A copy of the file whose read-only first segment may be written too."""
    data = bytearray(elf.data)
    phoff, = struct.unpack_from("<Q", data, 32)
    phentsize, phnum = struct.unpack_from("<HH", data, 54)
    for i in range(phnum):
        at = phoff + i * phentsize
        kind, flags = struct.unpack_from("<II", data, at)
        if kind == PT_LOAD and flags == PF_R:
            struct.pack_into("<I", data, at + 4, PF_R | PF_W)
            break
    path = os.path.join(folder, "other-rights")
    with open(path, "wb") as file:
        file.write(data)
    os.chmod(path, 0o755)
    return path


def main():
    selftest = "--selftest" in sys.argv
    programs = [a for a in sys.argv[1:] if a != "--selftest"]
    failed = False
    for program in programs:
        began = time.time()
        elf = Elf(program)
        print(f"== {program} ({len(elf.data)} bytes, page size {PAGE})")
        failed |= bool(check(program, elf))
        if selftest:
            quiet = []
            with tempfile.TemporaryDirectory() as folder:
                copy = with_other_rights(elf, folder)
                for name, path, plant in (
                        ("a changed byte of the text", program, flip(a_byte_of_text)),
                        ("a byte set in .bss", program, flip(a_byte_of_bss)),
                        ("a segment that may be written", copy, None)):
                    found = check(path, elf, plant, say=quiet.append)
                    print(("ok    " if found else "FAILS ") + f"planted: {name} is reported: "
                          + "; ".join(found))
                    failed |= not found
        print(f"   {time.time() - began:.1f} s")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
