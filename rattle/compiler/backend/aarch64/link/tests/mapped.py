#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""Tests on a running program what aarch64's `Mapped` assumes about a loaded Rattle program.

Usage, on aarch64 Linux: mapped.py RATTLE CORE [RUNS], where CORE is library/core/src/lib.rt.

It builds mapped.rt with RATTLE, then RUNS times (default 20, a new load address each time) starts
it, stops it with ptrace inside `main`, and compares its memory and /proc/PID/maps with the file.
It exits with 1 if a fact doesn't hold.

Not testable from outside: that X86User.Abi.Elf's parser accepts the file (`parses`), and that
nothing later remaps the file's pages (only the moment of the stop is seen).
"""

import ctypes
import os
import signal
import struct
import subprocess
import sys
import tempfile
import time

PT_LOAD, PF_X, PF_W = 1, 1, 2
RELATIVE = 1027
PTRACE_ATTACH, PTRACE_DETACH, PTRACE_GETREGSET, NT_PRSTATUS = 16, 17, 0x4204, 1
libc = ctypes.CDLL(None, use_errno=True)
libc.ptrace.restype = ctypes.c_long
libc.ptrace.argtypes = [ctypes.c_long, ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p]


class Elf:
    def __init__(self, data):
        self.data = data
        assert data[:6] == b"\x7fELF\x02\x01", "not a little-endian ELF64 file"
        phoff, shoff = struct.unpack_from("<QQ", data, 32)
        phentsize, phnum, shentsize, shnum, shstrndx = struct.unpack_from("<HHHHH", data, 54)
        self.segments = []
        for i in range(phnum):
            kind, flags, offset, vaddr, _, filesz, memsz, align = struct.unpack_from(
                "<IIQQQQQQ", data, phoff + i * phentsize)
            if kind == PT_LOAD:
                self.segments.append((flags, offset, vaddr, filesz, memsz, align))
        headers = [struct.unpack_from("<IIQQQQIIQQ", data, shoff + i * shentsize)
                   for i in range(shnum)]
        names = headers[shstrndx][4]
        self.sections = {self.string(names + h[0]): h for h in headers}
        symtab = self.sections[".symtab"]
        strings = headers[symtab[6]][4]
        self.symbols = {}
        for at in range(symtab[4], symtab[4] + symtab[5], 24):
            name, _, _, _, value, size = struct.unpack_from("<IBBHQQ", data, at)
            self.symbols[self.string(strings + name)] = (value, size)
        rela = self.sections.get(".rela.dyn")
        self.pointers = [struct.unpack_from("<QQQ", data, rela[4] + at)
                         for at in range(0, rela[5], 24)] if rela else []

    def string(self, at):
        return self.data[at:self.data.index(b"\0", at)].decode()


def stop_in_main(process, elf):
    """Attaches until the program counter is in `main`; returns the load address."""
    main, size = next(v for k, v in elf.symbols.items() if k.endswith("::main"))
    for _ in range(100):
        time.sleep(0.02)
        if libc.ptrace(PTRACE_ATTACH, process.pid, None, None) != 0:
            raise OSError(ctypes.get_errno(), "PTRACE_ATTACH")
        os.waitpid(process.pid, 0)
        registers = (ctypes.c_uint64 * 34)()
        iovec = (ctypes.c_uint64 * 2)(ctypes.addressof(registers), ctypes.sizeof(registers))
        libc.ptrace(PTRACE_GETREGSET, process.pid, NT_PRSTATUS, ctypes.addressof(iovec))
        base = min(start for start, _, _, path in maps(process.pid) if path == elf.path)
        if base + main <= registers[32] < base + main + size:
            return base
        libc.ptrace(PTRACE_DETACH, process.pid, None, None)
    raise RuntimeError("the program never stopped inside main")


def maps(pid):
    with open(f"/proc/{pid}/maps") as file:
        for line in file:
            fields = line.split(maxsplit=5)
            start, end = (int(x, 16) for x in fields[0].split("-"))
            yield start, end, fields[1], fields[5].strip() if len(fields) > 5 else ""


class Skipped:
    """The offsets in some ranges, each `(start, size)`."""

    def __init__(self, ranges_):
        self.ranges = ranges_

    def __contains__(self, offset):
        return any(start <= offset < start + size for start, size in self.ranges)


def differences(memory, base, start, expected, skip, chunk=1 << 20):
    """The offsets from `base` in [start, start + length) whose byte isn't the expected one."""
    data, length = expected
    for at in range(0, length, chunk):
        size = min(chunk, length - at)
        want = data[at:at + size].ljust(size, b"\0")
        got = os.pread(memory, size, base + start + at)
        assert len(got) == size, f"short read at base+{start + at:#x}"
        if got != want:
            for i in range(size):
                if got[i] != want[i] and start + at + i not in skip:
                    yield start + at + i


def ranges(offsets):
    out = []
    for offset in offsets:
        if out and offset <= out[-1][1] + 16:
            out[-1][1] = offset
        else:
            out.append([offset, offset])
    return out


def name_of(elf, offset):
    for name, (value, size) in elf.symbols.items():
        if value <= offset < value + max(size, 1):
            return name
    return "?"


def check(elf, results, bases):
    process = subprocess.Popen([elf.path])
    try:
        base = stop_in_main(process, elf)
        bases.add(base)
        stop = max(vaddr + memsz for _, _, vaddr, _, memsz, _ in elf.segments)
        mapped = list(maps(process.pid))

        def fact(name, holds, detail=""):
            old = results.get(name, (True, ""))
            results[name] = (old[0] and bool(holds), old[1] or ("" if holds else detail))

        fact("is_page_aligned: base % 4096 = 0", base % 4096 == 0, f"base {base:#x}")
        fact("is_above_null: 4096 <= base", base >= 4096, f"base {base:#x}")
        fact("in_user_space: base + stop + 4096 <= 2^48", base + stop + 4096 <= 2**48,
             f"base {base:#x}, stop {stop:#x}")

        # What may differ from the file: the places of the pointers, and what `written_by_start` in
        # ../specs/Memory.antt names, which is `_settings`, `_input_bounds` and the caches of the
        # table runtime. (Its holes, in statics, this program has none of.)
        written = [elf.symbols[name] for name in ("_settings", "_input_bounds")]
        tables = elf.sections.get(".bss.tables")
        if tables:
            written.append((tables[3], tables[5]))
        skip = Skipped([(place, 8) for place, _, _ in elf.pointers] + written)
        memory = os.open(f"/proc/{process.pid}/mem", os.O_RDONLY)
        try:
            fact("pointer list: every entry is R_AARCH64_RELATIVE",
                 all(kind == RELATIVE for _, kind, _ in elf.pointers))
            wrong = [place for place, _, target in elf.pointers
                     if struct.unpack("<Q", os.pread(memory, 8, base + place))[0] != base + target]
            fact(f"is_relocated: each of the {len(elf.pointers)} places holds base + target",
                 not wrong, f"places {[hex(p) for p in wrong]}")
            numbers = next(v for k, v in elf.symbols.items() if k.endswith("::NUMBERS"))[0]
            fact("a static pointer holds base + target at main",
                 struct.unpack("<2Q", os.pread(memory, 16, base + numbers)) == tuple(
                     base + next(v for k, v in elf.symbols.items() if k.endswith(end))[0]
                     for end in ("::NUMBER", "::OTHER")))
            for flags, offset, vaddr, filesz, memsz, _ in elf.segments:
                kind = "text" if flags & PF_X else "writable" if flags & PF_W else "read-only"
                bytes_ = elf.data[offset:offset + filesz]
                for part, start, expected in (
                        ("file bytes", vaddr, (bytes_, filesz)),
                        ("zeros past p_filesz", vaddr + filesz, (b"", memsz - filesz))):
                    if expected[1] == 0:
                        continue
                    found = ranges(differences(memory, base, start, expected, skip))
                    fact(f"memory = loaded, {kind} segment, {part} ({expected[1]:#x} bytes)",
                         not found,
                         "differs at " + ", ".join(
                             f"{a:#x}..{b:#x} ({name_of(elf, a)})" for a, b in found[:8])
                         + (f" and {len(found) - 8} more ranges" if len(found) > 8 else ""))
        finally:
            os.close(memory)

        for flags, _, vaddr, _, memsz, _ in elf.segments:
            want = "r" + ("w" if flags & PF_W else "-") + ("x" if flags & PF_X else "-")
            at, end = base + vaddr, base + (vaddr + memsz + 4095) // 4096 * 4096
            wrong = []
            while at < end:
                area = next((m for m in mapped if m[0] <= at < m[1]), None)
                if area is None:
                    wrong.append(f"base+{at - base:#x} is not mapped")
                    break
                if area[2][:3] != want:
                    wrong.append(f"base+{at - base:#x}..{min(end, area[1]) - base:#x} is {area[2]}")
                at = area[1]
            fact(f"has_rights: segment at {vaddr:#x} is {want}", not wrong, "; ".join(wrong))
        fact("no mapping of the process is both writable and executable",
             not any("w" in m[2] and "x" in m[2] for m in mapped))
    finally:
        process.send_signal(signal.SIGKILL)
        process.wait()


def main():
    rattle = os.path.abspath(sys.argv[1])
    core = os.path.abspath(sys.argv[2])
    runs = int(sys.argv[3]) if len(sys.argv) > 3 else 20
    source = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mapped.rt")
    with tempfile.TemporaryDirectory() as folder:
        out = os.path.join(folder, "mapped")
        subprocess.run([rattle, "build", "core=" + core, "m=" + source + ",core",
                        "--crate-name", "m", "--library-crates", "core", "--output", out,
                        "--unproved"], check=True, cwd=folder)
        with open(out, "rb") as file:
            elf = Elf(file.read())
        elf.path = os.path.realpath(out)
        results, bases = {}, set()
        for _ in range(runs):
            check(elf, results, bases)
    print(f"page size {os.sysconf('SC_PAGESIZE')}, {runs} runs, {len(bases)} load addresses, "
          f"{min(bases):#x} to {max(bases):#x}")
    for name, (holds, detail) in results.items():
        print(("ok    " if holds else "FAILS ") + name + ("" if holds else ": " + detail))
    return 0 if all(holds for holds, _ in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
