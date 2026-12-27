#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Launch the loop's ELF on ARM64 Linux and compare each process with what ../src proves of it.

usage: launch.py PROGRAM    PROGRAM is the file that ../../loop/literal.py writes

ptrace stops each process before its first instruction. The test reads its registers, pages and memory, runs its first
instruction, and tries to read, write and run at both ends of each segment and of the stack. Then it does so with
altered files, for which one of the theorem's conditions fails. The loop itself never runs.
"""
import ctypes
import errno
import mmap
import os
import platform
import signal
import struct
import sys
import tempfile

PEEK_SIGINFO, SETOPTIONS, GETREGSET, SETREGSET, SINGLESTEP, TRACEME = 0x4202, 0x4200, 0x4204, 0x4205, 9, 0
EXITKILL, PRSTATUS = 0x100000, 1
PAGE = mmap.PAGESIZE
LAUNCHES = 50
SVC = 0xD4000001
STEPPING = 1 << 21
NAMES = ["x%d" % i for i in range(31)] + ["sp", "pc", "pstate"]
READ, WRITE = 63, 64
libc = ctypes.CDLL(None, use_errno=True)
libc.ptrace.restype = ctypes.c_long
libc.ptrace.argtypes = [ctypes.c_long, ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p]


class Iovec(ctypes.Structure):
    _fields_ = [("base", ctypes.c_void_p), ("size", ctypes.c_size_t)]


def ptrace(request, pid, address=0, data=None):
    if libc.ptrace(request, pid, address, data) < 0:
        raise OSError(ctypes.get_errno(), "ptrace request %#x" % request)


class Refused(Exception):
    """Linux did not start the file."""


class Process:
    """A process that is stopped before its first instruction. It reads zeros and writes to a pipe."""

    def __init__(self, path):
        self.reads, self.writes = os.pipe()
        self.pid = os.fork()
        if self.pid == 0:
            try:
                os.dup2(os.open("/dev/zero", os.O_RDONLY), 0)
                os.dup2(self.writes, 1)
                ptrace(TRACEME, 0)
                os.execve(path, ["longest"], {})
            except OSError as e:
                os._exit(e.errno)
            finally:
                os._exit(255)
        _, status = os.waitpid(self.pid, 0)
        if os.WIFEXITED(status):
            self.pid = None
            self.close()
            raise Refused(errno.errorcode[os.WEXITSTATUS(status)])
        assert os.WSTOPSIG(status) == signal.SIGTRAP
        ptrace(SETOPTIONS, self.pid, 0, EXITKILL)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        if self.pid:
            os.kill(self.pid, signal.SIGKILL)
            os.waitpid(self.pid, 0)
        os.close(self.reads)
        os.close(self.writes)

    def registers(self, new=None):
        """X0 to X30, SP, PC and the flags."""
        buffer = ctypes.create_string_buffer(struct.pack("<34Q", *(new or [0] * 34)), 34 * 8)
        iov = Iovec(ctypes.addressof(buffer), 34 * 8)
        ptrace(SETREGSET if new else GETREGSET, self.pid, PRSTATUS, ctypes.byref(iov))
        return list(struct.unpack("<34Q", buffer.raw))

    def step(self):
        """Run one instruction. Give the signal that stops the process, and the address of a fault."""
        ptrace(SINGLESTEP, self.pid)
        _, status = os.waitpid(self.pid, 0)
        assert os.WIFSTOPPED(status), status
        info = ctypes.create_string_buffer(128)
        ptrace(PEEK_SIGINFO, self.pid, 0, info)
        return signal.Signals(os.WSTOPSIG(status)).name, struct.unpack_from("<Q", info.raw, 16)[0]

    def maps(self):
        with open("/proc/%d/maps" % self.pid) as f:
            for line in f:
                span, rights, _, _, _, *name = line.split(None, 5)
                low, high = (int(x, 16) for x in span.split("-"))
                yield low, high, rights[:3], name[0].strip() if name else ""

    def memory(self, address, size):
        with open("/proc/%d/mem" % self.pid, "rb", 0) as f:
            f.seek(address)
            return f.read(size)

    def allows(self, svc, address):
        """Which of r, w and x the address has: Linux copies a word from it and to it for a call, then the process goes
        there. An illegal instruction was fetched before it was refused."""
        start = self.registers()
        given = ""
        for right, number, descriptor in ("r", WRITE, 1), ("w", READ, 0):
            call = list(start)
            call[0], call[1], call[2], call[8], call[32] = descriptor, address, 4, number, svc
            self.registers(call)
            assert self.step()[0] == "SIGTRAP"
            result = ctypes.c_int64(self.registers()[0]).value
            assert result in (4, -errno.EFAULT), result
            given += right if result == 4 else "-"
        there = list(start)
        there[32] = address
        self.registers(there)
        how, where = self.step()
        assert how in ("SIGTRAP", "SIGILL") or (how, where) == ("SIGSEGV", address), (how, hex(where), hex(address))
        self.registers(start)
        return given + ("-" if how == "SIGSEGV" else "x")


class Elf:
    def __init__(self, data):
        self.data = data
        self.entry, headers = struct.unpack_from("<QQ", data, 24)
        size, count = struct.unpack_from("<HH", data, 54)
        self.headers = [headers + size * i for i in range(count)]
        self.segments = []
        for at in self.headers:
            kind, flags, offset, address, _, in_file, in_memory, _ = struct.unpack_from("<IIQQQQQQ", data, at)
            if kind == 1:
                rights = "".join(c if flags & bit else "-" for c, bit in (("r", 4), ("w", 2), ("x", 1)))
                self.segments.append((address, offset, in_file, in_memory, rights))

    def header(self, kind, nth=0):
        return [at for at in self.headers if struct.unpack_from("<I", self.data, at)[0] == kind][nth]

    def changed(self, form, offset, value):
        data = bytearray(self.data)
        assert struct.unpack_from(form, data, offset)[0] != value
        struct.pack_into(form, data, offset, value)
        return bytes(data)


def differences(elf, path):
    """What a new process does otherwise than `LoadsExactly` in ../src/Closed.antt says."""
    found = []
    expect = lambda name, good: found.append(name) if not good else None
    word = struct.unpack_from("<I", elf.data, elf.entry)[0]
    text = next(s for s in elf.segments if s[4][2] == "x") if any(s[4][2] == "x" for s in elf.segments) else None
    with Process(path) as p:
        start = p.registers()
        sp, pc = start[31], start[32]
        base = pc - elf.entry
        maps = list(p.maps())
        expect("starts_at_entry", base % 65536 == 0 and base > 0)
        rights = lambda address: next((r for low, high, r, _ in maps if low <= address < high), "none")
        in_file = set()
        for address, offset, size, whole, asked in elf.segments:
            expect("has_contents", p.memory(base + address, whole) == elf.data[offset:offset + size] + bytes(whole - size))
            pages = range(address // PAGE * PAGE, address + whole, PAGE)
            in_file |= {base + page for page in pages}
            expect("keeps_rights", {rights(base + page) for page in pages} == {asked})
        expect("never_runs_written", not any("w" in r and "x" in r for _, _, r, _ in maps))
        low, high, asked, _ = next(m for m in maps if m[0] <= sp < m[1])
        expect("has_stack", sp % 16 == 0 and asked[:2] == "rw")
        expect("never_runs_stack", asked == "rw-")
        expect("stack_is_apart", not any(low <= page < high for page in in_file))

        # What the processor and Linux let the process do. The code to call Linux with is in the text.
        svc = next((base + address + i for address, offset, size, _, r in elf.segments if r == "r-x"
                    for i in range(0, size, 4) if struct.unpack_from("<I", elf.data, offset + i)[0] == SVC), None)
        if svc:
            ends = [(base + address + i, r) for address, _, _, whole, r in elf.segments for i in (0, whole - 4)]
            for address, r in ends + [(sp, "rw-"), (low, "rw-"), (high - 4, "rw-")]:
                got = p.allows(svc, address)
                expect("%s where the file asks for %s" % (got, r), got == r)

    with Process(path) as p:
        start = p.registers()
        how, where = p.step()
        after = p.registers()
        if how != "SIGTRAP":
            found.append("runs_entry: %s%s" % (how, " at the entry" if where == start[32] else ""))
        else:
            # `mov x19, sp` changes one register. Of the program status, the step's own bit is left out.
            start[33], after[33] = start[33] & ~STEPPING, after[33] & ~STEPPING
            due = start[:19] + [start[31]] + start[20:32] + [start[32] + 4, start[33]]
            others = ["%s is %#x and not %#x" % (n, x, y) for n, x, y in zip(NAMES, after, due) if x != y]
            expect("runs_entry: " + ", ".join(others or ["%#x" % word]), word == 0x910003F3 and not others)
    return sorted(set(found)), base, sp


def main():
    program, = sys.argv[1:]
    if platform.machine() != "aarch64" or PAGE != 4096:
        raise SystemExit("run this on AArch64 Linux with 4 KiB pages")
    with open(program, "rb") as f:
        elf = Elf(f.read())
    print("Linux", platform.release())
    text = elf.header(1, 1)
    altered = [
        ("the code may not run", elf.changed("<I", text + 4, 4), ["runs_entry: SIGSEGV at the entry"]),
        ("the code may be written", elf.changed("<I", text + 4, 7), ["never_runs_written"]),
        ("the stack may run", elf.changed("<I", elf.header(0x6474E551) + 4, 7), ["never_runs_stack"]),
        ("the entry is between two instructions", elf.changed("<Q", 24, elf.entry + 2), ["runs_entry: SIGBUS"]),
        ("the entry is in the data", elf.changed("<Q", 24, 0x20000), ["runs_entry: SIGSEGV at the entry"]),
        ("another first instruction", elf.changed("<I", elf.entry, 0x910003F4), ["runs_entry: "]),
        ("for another processor", elf.changed("<H", 18, 62), "ENOEXEC"),
        ("another first byte", elf.changed("<B", 0, 0x7E), "ENOEXEC"),
    ]
    with tempfile.TemporaryDirectory() as folder:
        def write(name, data):
            path = os.path.join(folder, name)
            with open(path, "wb") as f:
                f.write(data)
            os.chmod(path, 0o700)
            return path

        path = write("longest", elf.data)
        bases, stacks, wrong = set(), set(), set()
        for _ in range(LAUNCHES):
            found, base, sp = differences(elf, path)
            bases.add(base)
            stacks.add(sp)
            wrong |= set(found)
        good = not wrong
        for line in sorted(wrong)[:10]:
            print("FAIL the file as it is:", line)
        print("%s the file as it is: %d launches at %d addresses, with %d stack pointers" % (
            "PASS" if good else "FAIL", LAUNCHES, len(bases), len(stacks)))
        for number, (name, data, expected) in enumerate(altered):
            path = write("altered%d" % number, data)
            try:
                found = differences(Elf(data), path)[0]
            except Refused as e:
                found = str(e)
            if isinstance(expected, str):
                same = found == expected
            else:
                same = all(any(line.startswith(start) for line in found) for start in expected)
            good &= same
            told = found if isinstance(found, str) else ", ".join(found) or "no difference"
            print("PASS" if same else "FAIL", name + ":", told)
    sys.exit(not good)


main()
