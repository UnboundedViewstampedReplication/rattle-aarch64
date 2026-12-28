# SPDX-License-Identifier: Apache-2.0
"""Each mapping call of the Mac runtime has a full barrier on both sides, each thread's start one before."""

import re
import struct
import subprocess

import common
import empty
import paths

BOTH = ("_mmap", "_munmap")
BEFORE = ("_pthread_create",)
FULL = (0xD5033BBF, 0xD5033FBF)  # dmb ish, dmb sy
NOP = 0xD503201F
# The calls in shim.c, whose two wrappers the compiler copies into each place that uses them.
EXPECTED = {"_mmap": 3, "_munmap": 3, "_pthread_create": 1}


def signed(value, bits):
    return value - (value >> bits - 1 << bits)


def target(word, at):
    """Where the direct branch `word` at `at` goes, or None if it isn't one."""
    if word & 0x7C000000 == 0x14000000:  # b, bl
        return at + 4 * signed(word & 0x3FFFFFF, 26)
    if word & 0xFE000000 == 0x54000000 or word & 0x7E000000 == 0x34000000:  # b.cond, cbz, cbnz
        return at + 4 * signed(word >> 5 & 0x7FFFF, 19)
    if word & 0x7E000000 == 0x36000000:  # tbz, tbnz
        return at + 4 * signed(word >> 5 & 0x3FFF, 14)
    return None


def leaves(word):
    """A branch, a return or an exception: the next word may not be the next to run."""
    return word >> 26 & 7 == 5 and word >> 24 != 0xD5


def accesses(word):
    return word >> 27 & 1 == 1 and word >> 25 & 1 == 0


def words(program):
    """{address: word} of each executable segment, and the extent of the runtime's own code."""
    data, found = common.sections(program)
    names, at, places = {}, 32, {}
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        command, size = struct.unpack_from("<II", data, at)
        if command == 0x19:
            names[data[at + 8:at + 24].rstrip(b"\0").decode()] = struct.unpack_from("<Q", data, at + 24)[0]
        at += size
    for name, offset, length in common.executable_segments(data):
        count = length // 4
        for i, word in enumerate(struct.unpack_from(f"<{count}I", data, offset)):
            places[names[name] + 4 * i] = word
    text = next(s for s in found if s[:2] == ("__TEXT", "__text"))
    return places, range(text[2], text[2] + text[4], 4)


def window(places, call, step):
    """The words from the call to the first full barrier, going `step`; none may branch or touch memory."""
    at = call + step
    while places.get(at) not in FULL:
        word = places.get(at)
        side = "before" if step < 0 else "after"
        common.need(word is not None and not leaves(word), f"no barrier {side} the call at {call:#x}")
        common.need(not accesses(word),
                    f"no barrier {side} the call at {call:#x}: a load or store at {at:#x} comes first")
        at += step
    return at


def placed(program, expected=EXPECTED):
    """{call: (name, barrier before, barrier after or None)}, for each call of the three services.
    With `expected` None, any count of calls, and a service that the program doesn't take."""
    stubs = {address: name for address, name in paths.stubs(program).items() if name in BOTH + BEFORE}
    common.need(expected is None or sorted(stubs.values()) == sorted(BOTH + BEFORE),
                f"stubs: {sorted(stubs.values())}")
    # A second binding would be a pointer to the function, called without its stub.
    bound = re.findall(r"bind\s+\S+/(\S+)", common.run("xcrun", "dyld_info", "-fixups", program))
    for name in stubs.values():
        common.need(bound.count(name) == 1, f"{name} is bound {bound.count(name)} times")
    places, text = words(program)
    jumps = [(at, target(word, at)) for at, word in places.items()]
    calls = {}
    for at, to in jumps:
        if to in stubs:
            common.need(at in text and places[at] >> 26 == 0x25, f"{at:#x} reaches {stubs[to]} by no call")
            after = window(places, at, 4) if stubs[to] in BOTH else None
            calls[at] = (stubs[to], window(places, at, -4), after)
    for at, to in jumps:
        for call, (name, before, _) in calls.items():
            common.need(to is None or not before < to <= call,
                        f"the jump at {at:#x} skips the barrier before {name}")
    found = {name: sum(name == call[0] for call in calls.values()) for name in BOTH + BEFORE}
    common.need(expected is None or found == expected, f"calls: {found}, not {expected}")
    return calls


def check(arguments):
    prefix = common.kit(arguments.kit)
    with common.scratch() as folder:
        program = empty.program(prefix, empty.RUNTIME, folder / "current", "paths.rt")
        done = subprocess.run([program], capture_output=True, text=True, timeout=60)
        common.need((done.returncode, done.stdout) == (0, "100000\n"), f"the program: {done}")
        calls = placed(program)
        for name, count in EXPECTED.items():
            where = "on both sides" if name in BOTH else "before it"
            print(f"{name}: {count} calls, each with a full barrier {where}")

        # Controls: each barrier taken out, and a jump made to land behind one.
        for _, before, after in calls.values():
            for barrier in (before, after):
                if barrier is not None:
                    paths.refused(placed, paths.patched(program, folder / "out", barrier, NOP))
        count = sum(1 + (after is not None) for _, _, after in calls.values())
        print(f"control: refused without any one of the {count} barriers")
        for call in calls:
            paths.refused(placed, paths.patched(program, folder / "out", call, NOP))
        print(f"control: refused without any one of the {len(calls)} calls")
        places, text = words(program)
        call = next(iter(calls))
        jump = next(at for at in text if places[at] >> 26 == 5 and at not in calls)
        moved = 0x14000000 | (call - jump) // 4 & 0x3FFFFFF
        print("control:", paths.refused(placed, paths.patched(program, folder / "jump", jump, moved)))
