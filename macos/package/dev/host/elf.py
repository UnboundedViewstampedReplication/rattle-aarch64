# SPDX-License-Identifier: Apache-2.0
"""Which functions of an AArch64 image start a thread."""
import bisect
import struct

# The runtime routine that every thread launch calls.
SPAWN = "_spawn"
SYMBOLS, EXECUTABLE = 2, 4


def thread_starts(image):
    """The functions of the image's code that branch to the runtime's thread routine."""
    data = image.read_bytes()
    if data[:6] != b"\x7fELF\x02\x01":
        raise ValueError("expected a 64-bit little-endian ELF image")
    table, = struct.unpack_from("<Q", data, 0x28)
    size, count = struct.unpack_from("<HH", data, 0x3a)
    sections = [struct.unpack_from("<IIQQQQII", data, table + i * size) for i in range(count)]
    symbols = {}
    for _, kind, _, _, offset, length, link, _ in sections:
        if kind != SYMBOLS:
            continue
        names = sections[link][4]
        for at in range(offset, offset + length, 24):
            name, info, _, _, value, _ = struct.unpack_from("<IBBHQQ", data, at)
            if info & 15 == 2:  # a function
                end = data.index(b"\0", names + name)
                symbols[value] = data[names + name:end].decode(errors="replace")
    if not symbols:
        raise ValueError("the image has no symbols")
    target = next((value for value, name in symbols.items() if name == SPAWN), None)
    starts, callers = sorted(symbols), set()
    for _, _, flags, address, offset, length, _, _ in sections:
        if target is None or not flags & EXECUTABLE:
            continue
        for at, (word,) in enumerate(struct.iter_unpack("<I", data[offset:offset + length // 4 * 4])):
            if word & 0x7c000000 != 0x14000000:  # B or BL
                continue
            delta = word & 0x3ffffff
            source = address + 4 * at
            if source + 4 * (delta - ((delta & 0x2000000) << 1)) == target:
                found = bisect.bisect_right(starts, source)
                caller = symbols[starts[found - 1]] if found else "?"
                if caller != SPAWN:
                    callers.add(caller)
    return sorted(callers)
