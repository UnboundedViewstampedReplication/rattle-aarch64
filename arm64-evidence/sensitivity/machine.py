# SPDX-License-Identifier: Apache-2.0
"""Run a linked Mac program of Rattle in Unicorn, down to where its runtime's C code answers a system call.

The code that runs is the file's own: the program, its stubs and the runtime's
gate. The C functions around them are played by this file, which answers like
Linux from a script. So no altered program ever reaches a real system call.
"""

from dataclasses import dataclass, field
import hashlib
import struct

from unicorn import UC_ARCH_ARM64, UC_HOOK_BLOCK, UC_HOOK_CODE, UC_HOOK_INTR, UC_HOOK_MEM_READ, UC_MODE_ARM
from unicorn import UC_PROT_NONE, Uc, UcError
from unicorn import arm64_const as A

PAGE = 0x4000
RET = struct.pack("<I", 0xd65f03c0)
STACK, STACK_SIZE = 0x6000_0000_0000, 128 << 20
THREAD, HEAP = 0x6100_0000_0000, 0x6200_0000_0000
X = [getattr(A, f"UC_ARM64_REG_X{i}") for i in range(31)]


@dataclass
class Case:
    """Arguments, input, and how the system behaves: bytes per read and write, and calls that fail."""
    arguments: tuple = ()
    given: bytes = b""
    chunk: int = 1 << 30
    failing: dict = field(default_factory=dict)  # (call number, how many before it) -> Linux error
    stack: int = 64 << 20  # the limit that shim.c gives


@dataclass
class Outcome:
    end: str
    out: str
    err: str
    calls: str

    def difference(self, other):
        """The first thing of this list in which two runs differ, or None."""
        return next((it for it in ("end", "out", "err", "calls") if getattr(self, it) != getattr(other, it)), None)


class Image:
    """The parts of a Mach-O program that a run needs. Addresses come from the unaltered file."""

    def __init__(self, data):
        self.data = data
        count, size = struct.unpack_from("<II", data, 16)
        self.segments, self.sections, names, at = [], [], None, 32
        for _ in range(count):
            command, length = struct.unpack_from("<II", data, at)
            if command == 0x19:
                name, address, span, offset, held, _, rights, n, _ = struct.unpack_from("<16s4Q4I", data, at + 8)
                self.segments.append((name.rstrip(b"\0").decode(), address, span, offset, held, rights))
                for i in range(n):
                    section, segment, start, extent, place = struct.unpack_from("<16s16sQQI", data, at + 72 + 80 * i)
                    self.sections.append((segment.rstrip(b"\0").decode(), section.rstrip(b"\0").decode(),
                                          start, extent, place))
            elif command == 2:
                names = struct.unpack_from("<4I", data, at + 8)
            at += length
        self.commands_end = at
        table, n, strings, _ = names
        self.symbols = {}
        for i in range(n):
            name, kind, _, _, value = struct.unpack_from("<IBBHQ", data, table + 16 * i)
            if kind & 0x0e == 0x0e and not kind & 0xe0:
                end = data.index(b"\0", strings + name)
                self.symbols[data[strings + name:end].decode()] = value

    def offset(self, address):
        for _, start, _, offset, held, _ in self.segments:
            if start <= address < start + held:
                return offset + address - start
        raise ValueError(f"{address:#x} is not in the file")


def privileged(word):
    """Whether a program may not execute this word, though Unicorn, which runs it at EL1, would."""
    if word & 0xffc00000 == 0xd5000000:
        if word >> 19 & 3:
            return word >> 16 & 7 != 3
        # MSR of a constant, except for the three that only change flags.
        return word >> 12 & 15 == 4 and word & 0x700e0 not in (0, 0x20, 0x40)
    return word & 0xfe9ffc1f == 0xd69f0000 and word >> 21 & 15 in (4, 5)


class Machine:
    def __init__(self, image, entry):
        self.image, self.entry = image, entry

    def run(self, data, case, limit=0, changed=None, visit=None, read=None):
        """Runs these bytes of the file for at most `limit` instructions.

        `changed` is the address of an altered word. `visit` gets the address and size of each run of
        instructions, `read` those of each load."""
        uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        uc.ctl_set_cpu_model(A.UC_CPU_ARM64_MAX)
        for name, address, span, offset, held, rights in self.image.segments:
            if name == "__PAGEZERO" or not span:
                continue
            uc.mem_map(address, (span + PAGE - 1) & -PAGE, rights)
            uc.mem_write(address, bytes(data[offset:offset + held]))
        symbols, state = self.image.symbols, State(uc, case)
        uc.mem_map(STACK, STACK_SIZE)
        uc.mem_map(THREAD, 4 * PAGE)
        # The thread's slot, its frame, and a C stack for the gate, as shim.c sets them up.
        frame = THREAD + PAGE
        uc.mem_write(symbols["_rat_key_offset"], struct.pack("<Q", 8 * 260))
        uc.mem_write(THREAD + 8 * 260, struct.pack("<Q", frame))
        uc.mem_write(frame + 672, struct.pack("<Q", THREAD + 4 * PAGE - 256))
        uc.reg_write(A.UC_ARM64_REG_TPIDRRO_EL0, THREAD)
        words = [b"program", *(it.encode() for it in case.arguments)]
        at, pointers = STACK + STACK_SIZE - 0x4000 - 0x1000, []
        for word in words:
            uc.mem_write(at, word + b"\0")
            pointers.append(at)
            at += len(word) + 1
        table = struct.pack(f"<{len(words) + 6}Q", len(words), *pointers, 0, 0, 0, 0, 0)
        sp = STACK + STACK_SIZE - 0x4000 - 0x2000
        uc.mem_write(sp, table)
        uc.reg_write(A.UC_ARM64_REG_SP, sp)

        call = symbols["_rat_linux_call"]
        uc.mem_write(call, RET)
        uc.hook_add(UC_HOOK_CODE, lambda *_: state.answer(frame), begin=call, end=call)
        uc.hook_add(UC_HOOK_INTR, lambda _, number, __: state.stop(f"exception {number}"))
        if changed is not None and privileged(int.from_bytes(uc.mem_read(changed, 4), "little")):
            uc.hook_add(UC_HOOK_CODE, lambda *_: state.stop("privileged instruction"), begin=changed, end=changed)
        if visit:
            uc.hook_add(UC_HOOK_BLOCK, lambda _, address, size, __: visit(address, size))
        if read:
            uc.hook_add(UC_HOOK_MEM_READ, lambda _, __, address, size, ___, ____: read(address, size))
        try:
            uc.emu_start(self.entry, 0, count=limit)
            end = state.end or ("no end" if uc.reg_read(A.UC_ARM64_REG_PC) else "jump to 0")
        except UcError as error:
            end = state.end or str(error)
        return Outcome(end, state.said(1), state.said(2),
                       f"{len(state.calls)} {hashlib.sha256(repr(state.calls).encode()).hexdigest()[:16]}")


class State:
    """What the system knows of one run."""

    def __init__(self, uc, case):
        self.uc, self.case, self.end = uc, case, None
        self.at, self.top, self.calls, self.written = 0, HEAP, [], {1: b"", 2: b""}
        self.mapped = {}
        self.counts = {}

    def said(self, stream):
        data = self.written[stream]
        return f"{len(data)} bytes {hashlib.sha256(data).hexdigest()[:16]}"

    def stop(self, why):
        self.end = self.end or why
        self.uc.emu_stop()

    def answer(self, frame):
        x = list(struct.unpack("<16Q", self.uc.mem_read(frame, 128)))
        number = x[8]
        before = self.counts.get(number, 0)
        self.counts[number] = before + 1
        error = self.case.failing.get((number, before))
        try:
            result = -error if error else self.call(number, x)
        except UcError:
            result = -14
        self.calls.append((number, *x[:6], result))
        if len(self.calls) > 20000:
            self.stop("too many system calls")
        self.uc.mem_write(frame, struct.pack("<Q", result & 2**64 - 1))

    def call(self, number, x):
        uc = self.uc
        if number == 63:
            if x[0] != 0:
                return -9
            data = self.case.given[self.at:self.at + min(x[2], self.case.chunk)]
            uc.mem_write(x[1], data)
            self.at += len(data)
            return len(data)
        if number == 64:
            if x[0] not in (1, 2):
                return -9
            data = bytes(uc.mem_read(x[1], min(x[2], self.case.chunk, 1 << 20)))
            self.written[x[0]] += data
            if len(self.written[x[0]]) > 1 << 24:
                self.stop("too much output")
            return len(data)
        if number in (66, 287):
            if number == 287 and x[3] != 2**64 - 1:
                return -29
            parts = [struct.unpack("<QQ", uc.mem_read(x[1] + 16 * i, 16)) for i in range(min(x[2], 1024))]
            done = 0
            for at, size in parts:
                count = self.call(64, [x[0], at, min(size, self.case.chunk - done)]) if size else 0
                if count < 0:
                    return done or count
                done += count
                if count < size:
                    break
            return done
        if number in (93, 94):
            self.stop(f"status {x[0] & 255}")
            return 0
        if number == 222:
            size = (x[1] + PAGE - 1) & -PAGE
            if not x[1] or size > 1 << 36:
                return -12
            if x[3] & 0x10:
                return -22
            at, self.top = self.top, self.top + size + PAGE
            uc.mem_map(at, size, x[2] & 3 if x[2] & 3 else UC_PROT_NONE)
            self.mapped[at] = size
            return at
        if number == 215:
            low, high = (x[0] + PAGE - 1) & -PAGE, (x[0] + x[1]) & -PAGE
            if x[0] % 4096 or not any(at <= x[0] and x[0] + x[1] <= at + size for at, size in self.mapped.items()):
                return -22
            if low < high:
                uc.mem_unmap(low, high - low)
            return 0
        if number == 233:
            if x[2] == 4:
                uc.mem_write(x[0], bytes(min(x[1], 1 << 26)))
            return 0
        if number == 278:
            size = min(x[1], 256)
            uc.mem_write(x[0], bytes(i * 37 & 255 for i in range(size)))
            return size
        if number == 113:
            uc.mem_write(x[1], struct.pack("<QQ", 1000 + len(self.calls), 0))
            return 0
        if number == 123:
            uc.mem_write(x[2], struct.pack("<Q", 1))
            return 8
        if number == 124 or (number == 134 and x[0] == 13):
            return 0
        if number == 135 and x[0] == 3:
            return -22 if STACK <= x[1] < STACK + STACK_SIZE else -14
        if number == 163 and x[0] == 3:
            uc.mem_write(x[1], struct.pack("<QQ", self.case.stack, self.case.stack))
            return 0
        if number == 179:
            uc.mem_write(x[0], bytes(32) + struct.pack("<Q", 16 << 30) + bytes(64) + struct.pack("<II", 1, 0))
            return 0
        self.stop(f"system call {number} is not answered")
        return -38
