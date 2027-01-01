# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""A gdb unwinder for O3 executables on AArch64: `gdb -x unwind.py EXECUTABLE`.

An executable has no unwind tables. An O3 function compares the stack with its limit and branches
before it makes its frame, and gdb's reading of a prologue stops at that branch. So a backtrace loses
the callers of such a function. This reads the prologue itself. It only answers for code that starts as
O3's does, and leaves every other frame to gdb.
"""

import re
import struct

import gdb
from gdb.unwinder import Unwinder

# The prologue is within this many instructions.
LONGEST_PROLOGUE = 24
RET = 0xD65F03C0


def is_sub_sp(word):
    return word & 0xFF8003FF == 0xD10003FF  # sub sp, sp, #size{, lsl #12}


def is_add_sp(word):
    return word & 0xFF8003FF == 0x910003FF


def is_check(word):
    return word & 0xFF8003FF == 0xD10003E9  # sub x9, sp, #size{, lsl #12}


def immediate(word):
    return ((word >> 10) & 0xFFF) << (12 if word & (1 << 22) else 0)


def link_slot(word):
    """The offset from sp at which this instruction stores x30."""
    if word & 0xFFC003FF == 0xF90003FE:  # str x30, [sp, #offset]
        return ((word >> 10) & 0xFFF) * 8
    if word & 0xFFC07FE0 == 0xA9007BE0:  # stp xN, x30, [sp, #offset]
        return ((word >> 15) & 0x3F) * 8 + 8
    return None


def is_transfer(word):
    return (word & 0x7C000000 == 0x14000000  # b, bl
            or word & 0xFF000010 == 0x54000000  # b.cond
            or word & 0x7E000000 in (0x34000000, 0x36000000)  # cbz, cbnz, tbz, tbnz
            or word & 0xFE000000 == 0xD6000000)  # br, blr, ret


def function_start(address):
    text = gdb.execute("info symbol 0x%x" % address, to_string=True)
    found = re.match(r".*?(?: \+ (\d+))? in section ", text, re.S)
    return None if found is None else address - int(found.group(1) or 0)


def word_at(address):
    return struct.unpack("<I", bytes(gdb.selected_inferior().read_memory(address, 4)))[0]


class O3Unwinder(Unwinder):
    def __init__(self):
        super().__init__("rattle-o3")

    def __call__(self, pending):
        pc = int(pending.read_register("pc"))
        sp = int(pending.read_register("sp"))
        level = pending.level() if hasattr(pending, "level") else None
        # A return address may be just past its function's end.
        start = function_start(pc if level == 0 else pc - 4)
        if start is None:
            return None
        try:
            first = word_at(start)
            if not (is_check(first) or is_sub_sp(first)):
                return None
            size, slot, is_checking = 0, None, is_check(first)
            for at in range(start, min(pc, start + 4 * LONGEST_PROLOGUE), 4):
                word = word_at(at)
                if is_checking:
                    # Past the check's `b` to the overflow routine.
                    is_checking = word & 0xFC000000 != 0x14000000
                elif is_sub_sp(word):
                    size += immediate(word)
                elif link_slot(word) is not None:
                    slot = link_slot(word)
                    break
                elif is_transfer(word):
                    break
            # After the epilogue has given the frame back, only `ret` or a tail jump is left.
            here = word_at(pc)
            if pc > start and is_add_sp(word_at(pc - 4)) and (here == RET or here & 0xFC000000 == 0x14000000):
                size, slot = 0, None
            if slot is None:
                link = int(pending.read_register("x30"))
            else:
                link = struct.unpack("<Q", bytes(gdb.selected_inferior().read_memory(sp + slot, 8)))[0]
        except gdb.MemoryError:
            return None
        # A frame with nothing of its own that returns to itself would never end.
        if size == 0 and link == pc:
            return None
        caller = sp + size

        class Id:
            pass

        identity = Id()
        identity.sp = gdb.Value(caller).cast(gdb.lookup_type("long"))
        identity.pc = gdb.Value(start).cast(gdb.lookup_type("long"))
        info = pending.create_unwind_info(identity)
        info.add_saved_register("pc", gdb.Value(link).cast(gdb.lookup_type("long")))
        info.add_saved_register("sp", identity.sp)
        info.add_saved_register("x29", pending.read_register("x29"))
        info.add_saved_register("x30", gdb.Value(link).cast(gdb.lookup_type("long")))
        return info


gdb.unwinder.register_unwinder(None, O3Unwinder(), replace=True)
