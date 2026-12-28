# SPDX-License-Identifier: Apache-2.0
"""Whether two instruction words do the same, tried on random machine states."""

from itertools import chain
import random
import struct

from unicorn import UC_ARCH_ARM64, UC_HOOK_INTR, UC_HOOK_MEM_WRITE, UC_MODE_ARM, Uc, UcError
from unicorn import UC_ERR_FETCH_PROT, UC_ERR_FETCH_UNMAPPED
from unicorn import arm64_const as A

from machine import X, privileged

# Room for every direct branch around the word, which is at CODE.
REACH = 0x800_0000
CODE, DATA, SIZE = 0x12_1000_0000, 0x12_3000_0000, 0x2_0000
V = [getattr(A, f"UC_ARM64_REG_Q{i}") for i in range(32)]
KEPT = [*X, A.UC_ARM64_REG_SP, A.UC_ARM64_REG_NZCV, *V]


def ordered(word):
    """Loads and stores with another order than plain ones, exclusive ones, atomics and barriers.

    One thread can't tell their orders apart."""
    return (word & 0x3f000000 == 0x08000000 or word & 0x3b200c00 == 0x38200000 or word & 0x3f200c00 == 0x19000000
            or word & 0x3b800000 == 0x28000000 or word & 0xfffff01f == 0xd503301f)


def of_system(word):
    """The system register that `mrs` or `msr` names, or None. The emulator holds 0 in most of them."""
    return word >> 5 & 0x7fff if word & 0xffd00000 == 0xd5100000 else None


class Twins:
    def __init__(self, seed, states=200):
        self.uc = uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        uc.ctl_set_cpu_model(A.UC_CPU_ARM64_MAX)
        uc.mem_map(CODE - REACH, 2 * REACH)
        uc.mem_map(DATA, SIZE)
        rng = random.Random(seed)
        self.memory = rng.randbytes(SIZE)
        uc.mem_write(DATA, self.memory)
        self.states, self.seen = [], {}
        for _ in range(states):
            for register, value in zip(KEPT, self.state(rng)):
                uc.reg_write(register, value)
            self.states.append(uc.context_save())
        self.writes, self.exception = [], None
        uc.hook_add(UC_HOOK_MEM_WRITE, lambda _, __, at, size, value, ___: self.writes.append((at, size, value)))
        uc.hook_add(UC_HOOK_INTR, self.interrupted)

    def interrupted(self, uc, number, _):
        self.exception = number
        uc.emu_stop()

    @staticmethod
    def state(rng):
        def value():
            kind = rng.random()
            if kind < 0.5:
                return DATA + rng.randrange(SIZE // 4, 3 * SIZE // 4, 16)
            if kind < 0.6:
                return 0
            if kind < 0.7:
                return rng.randrange(65)
            if kind < 0.8:
                return 2**64 - 1 - rng.randrange(65)
            return rng.getrandbits(64) if kind < 0.95 else rng.getrandbits(32)
        return [*(value() for _ in X), DATA + rng.randrange(SIZE // 4, 3 * SIZE // 4, 16), rng.getrandbits(4) << 28,
                *(rng.getrandbits(128) for _ in V)]

    def aimed(self, *words):
        """States with one value in all registers: each bit, and what a comparison of these words could look for."""
        near = {word >> 10 & 0xfff for word in words} | {(word >> 10 & 0xfff) << 12 for word in words}
        near |= {word >> 16 & 31 for word in words} | {0}
        near = {sign * it + by & 2**64 - 1 for it in near for by in (-1, 0, 1) for sign in (-1, 1)}
        for value in sorted(near | {1 << i for i in range(64)}):
            self.uc.context_restore(self.states[0])
            for register in X:
                self.uc.reg_write(register, value)
            yield self.uc.context_save()

    def after(self, word, state):
        uc = self.uc
        self.writes, self.exception = [], None
        uc.context_restore(state)
        uc.mem_write(CODE, struct.pack("<I", word))
        uc.ctl_remove_cache(CODE, CODE + 0x1000)
        fault = False
        try:
            uc.emu_start(CODE, 0, count=1)
        except UcError as error:
            # Going on elsewhere is what a branch does, and the state says where.
            fault = error.errno not in (UC_ERR_FETCH_UNMAPPED, UC_ERR_FETCH_PROT)
        left = tuple(uc.reg_read_batch([*KEPT, A.UC_ARM64_REG_PC]))
        for at, size, _ in self.writes:
            low, high = max(at, DATA), min(at + size, DATA + SIZE)
            if low < high:
                uc.mem_write(low, self.memory[low - DATA:high - DATA])
        # What a trap leaves behind doesn't matter, only that there is one.
        return ("trap",) if fault or self.exception is not None else (left, tuple(self.writes))

    def compare(self, one, other):
        """"same" if no state tells them apart and at least one runs, "order" if another thread could, or "other".

        Two words that never run are "other": a function's tables decode as such words."""
        if privileged(one) or privileged(other) or of_system(one) != of_system(other):
            return "other"
        if (one, other) not in self.seen:
            self.seen[one, other] = self.tried(one, other)
        return self.seen[one, other]

    def tried(self, one, other):
        runs = False
        for state in chain(self.states, self.aimed(one, other)):
            first = self.after(one, state)
            if first != self.after(other, state):
                return "other"
            runs |= first != ("trap",)
        return "other" if not runs else "order" if ordered(one) or ordered(other) else "same"
