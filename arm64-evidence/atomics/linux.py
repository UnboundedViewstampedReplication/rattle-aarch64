# SPDX-License-Identifier: Apache-2.0
"""Load an AArch64 Linux executable and run it from its entry, with threads, in the emulator."""

import random
import re
import struct

import a64

STACK, STACK_SIZE = 0x7000_0000_0000, 16 << 20
MAPS = 0x6000_0000_0000
YIELD = 0xD503203F
EAGAIN, ENOMEM, EINVAL, ENOSYS = 11, 12, 22, 38
# AT_PAGESZ, and AT_HWCAP with the atomics of ARMv8.1
AUXILIARY = [6, 4096, 16, 1 << 8]


class Image:
    def __init__(self, path):
        self.bytes = data = open(path, "rb").read()
        if data[:4] != b"\x7fELF" or data[18:20] != b"\xb7\0":
            raise ValueError("not an ELF file for AArch64")
        header = struct.unpack_from("<HHIQQQIHHHHHH", data, 16)
        self.entry = header[3]
        self.segments = []
        for i in range(header[9]):
            kind, flags, offset, address, _, stored, size, _ = struct.unpack_from("<IIQQQQQQ", data, header[4] + i * header[8])
            if kind == 1:
                self.segments.append((address, size, data[offset:offset + stored], flags))
        self.symbols = {}
        sections = [struct.unpack_from("<IIQQQQIIQQ", data, header[5] + i * header[10]) for i in range(header[11])]
        for _, kind, _, _, offset, size, link, _, _, _ in sections:
            if kind != 2:
                continue
            names = sections[link][4]
            for at in range(offset, offset + size, 24):
                name, _, _, section, value, _ = struct.unpack_from("<IBBHQQ", data, at)
                if section:
                    end = data.index(b"\0", names + name)
                    self.symbols[data[names + name:end].decode()] = value

        self.functions = {}
        for symbol, value in self.symbols.items():
            # Rattle's names are paths. Rust's end with the length of the last part and then that part.
            name = symbol.rsplit("::", 1)[-1]
            if symbol.startswith("_R"):
                name = next((part[2] for part in re.finditer(r"(?=(\d+)([a-z]\w*)$)", symbol)
                             if int(part[1]) == len(part[2])), "")
            self.functions.setdefault(name, set()).add(value)

    def function(self, name):
        found = self.functions.get(name, ())
        if len(found) != 1:
            raise ValueError(f"{len(found)} functions called {name}")
        return next(iter(found))


class Thread:
    def __init__(self, number, x, v, sp, pc, nzcv):
        self.number, self.x, self.v, self.sp, self.pc, self.nzcv = number, x, v, sp, pc, nzcv
        self.waits_at = None
        self.clears = 0


class Process(a64.Machine):
    """Enough of Linux for a program that starts threads, waits for them and prints.

    The threads take turns of a random length, so a turn can end between the load and the exchange of a retry loop.
    """

    def __init__(self, image, seed):
        super().__init__()
        self.random = random.Random(seed)
        for address, size, data, _ in image.segments:
            self.regions.append((address, address + size, bytearray(data.ljust(size, b"\0"))))
        self.regions.insert(0, (STACK, STACK + STACK_SIZE, bytearray(STACK_SIZE)))
        self.maps = MAPS
        self.threads, self.current, self.started = [], None, 1
        self.turn_ends = False

    def find(self, address, size):
        regions = self.regions
        for i, (start, end, data) in enumerate(regions):
            if start <= address and address + size <= end:
                if i > 3:
                    regions.insert(0, regions.pop(i))
                return data, address - start
        raise a64.Stop(f"no memory at {address:#x}, at the instruction {self.pc:#x}")

    def before(self, word):
        if word == YIELD:
            self.turn_ends = True

    def starts(self):
        """Is told of each new thread first."""

    # ---- Linux

    def system_call(self):
        number, (a, b, c, d, e) = self.x[8], self.x[:5]
        result = 0
        if number == 222:  # mmap
            size = b + 4095 & ~4095
            if d & 0x10 and any(start <= a and a + size <= end for start, end, _ in self.regions):
                result = a
            elif size > 1 << 32:
                result = -ENOMEM
            else:
                result, self.maps = self.maps, self.maps + size + (1 << 20)
                self.regions.append((result, result + size, bytearray(size)))
        elif number == 215:  # munmap
            self.regions = [it for it in self.regions if not (a <= it[0] and it[1] <= a + b)]
        elif number == 220:  # clone
            self.started += 1
            self.starts()
            result = 1000 + self.started
            child = Thread(self.started, list(self.x), list(self.v), b, self.pc + 4, self.nzcv)
            child.x[0] = 0
            child.clears = e if a & 0x200000 else 0
            if a & 0x100000:
                self.put(c, 4, result)
            self.threads.append(child)
        elif number == 98:  # futex
            operation = b & 0x7F
            if operation in (0, 9):
                if self.word(a, 4) != c & 0xFFFFFFFF:
                    result = -EAGAIN
                else:
                    self.current.waits_at, self.turn_ends = a, True
            elif operation in (1, 10):
                result = self.wake(a, c & 0xFFFFFFFF)
            else:
                result = -ENOSYS
        elif number == 93:  # exit
            thread = self.current
            self.threads.remove(thread)
            if thread.clears:
                self.put(thread.clears, 4, 0)
                self.wake(thread.clears, 1)
            self.turn_ends = True
        elif number == 94:  # exit_group
            raise a64.Stop(f"the program exits with {a}")
        elif number == 163:  # getrlimit
            self.put(b, 8, 1 << 20)
            self.put(b + 8, 8, 1 << 20)
        elif number == 179:  # sysinfo
            for at in range(0, 112, 8):
                self.put(a + at, 8, 0)
            self.put(a + 32, 8, 1 << 30)
            self.put(a + 104, 4, 1)
        elif number == 135:  # rt_sigprocmask, which the start uses to touch the stack
            result = -EINVAL if a > 2 else 0
        elif number in (134, 226, 233, 124, 96, 99, 132):  # signals, mprotect, madvise, yield and the like
            self.turn_ends = number == 124
        else:
            raise a64.Unknown(f"the system call {number}")
        self.x[0] = result & a64.ONES

    def wake(self, address, count):
        woken = 0
        for thread in self.threads:
            if thread.waits_at == address and woken < count:
                thread.waits_at = None
                woken += 1
        return woken

    # ---- Turns

    def enter(self, thread):
        self.current = thread
        self.x, self.v, self.sp, self.pc, self.nzcv = thread.x, thread.v, thread.sp, thread.pc, thread.nzcv

    def leave(self, thread):
        thread.sp, thread.pc, thread.nzcv = self.sp, self.pc, self.nzcv

    def go(self, end, limit):
        """Until the first thread is at `end`."""
        first, done = self.threads[0], 0
        while done < limit:
            ready = [it for it in self.threads if it.waits_at is None]
            if not ready:
                raise a64.Stop("every thread waits")
            thread = self.random.choice(ready)
            self.enter(thread)
            self.turn_ends = False
            turn = 1 << 30 if len(ready) == 1 else self.random.randrange(1, 200)
            for _ in range(turn):
                pc = self.pc
                if pc == end and thread is first:
                    self.leave(thread)
                    return
                word = self.word(pc, 4)
                done += 1
                if word & 0xFFE0001F == 0xD4000001:
                    self.system_call()
                    self.pc = pc + 4
                else:
                    self.before(word)
                    a64.decoded(word)(self)
                    self.pc = pc + 4 if self.pc == pc else pc if self.pc is None else self.pc
                if self.turn_ends or len(ready) != 1 and done >= limit:
                    break
                # A lone thread may have started or woken another.
                if turn == 1 << 30 and len(self.threads) > 1 and not done & 63:
                    break
            self.leave(thread)
        raise a64.Stop(f"it does not end in {limit} instructions")

    def begin(self, entry, main):
        """From where Linux starts the program to where its `main` starts."""
        top = STACK + STACK_SIZE - 0x4000
        name = top + 0x200
        self.put(name, 8, int.from_bytes(b"program\0", "little"))
        # One argument, no variables, and the auxiliary vector.
        for i, value in enumerate((1, name, 0, 0, *AUXILIARY, 0, 0)):
            self.put(top + 8 * i, 8, value)
        self.threads = [Thread(1, [0] * 32, [0] * 32, top, entry, 0)]
        self.go(main, 5_000_000)
