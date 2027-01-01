#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""python3 -B macos/declared/words.py PROGRAM...: find the adapter of each C function of declarations.rt
in a built program and compare it, word by word, with the words written below."""

import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "observe"))
import barriers  # noqa: E402
import common  # noqa: E402

# What the adapter README says of a call to C: a frame of the saved registers, `x0` to `x7` and `d0` to
# `d7`, checked against the limit in `x27`; each argument read from where Rattle has it (six registers,
# then the stack), extended from its width, a Boolean made 0 or 1; the call; the result in `x9`.
SAVE = """stp x29, x30, [sp, #-16]!
mov x29, sp
sub x17, sp, #160
cmp x17, x27
b.ge .+8
b .+0
mov sp, x17
stp x0, x1, [x29, #-160]
stp x2, x3, [x29, #-144]
stp x4, x5, [x29, #-128]
stp x6, x7, [x29, #-112]
stur d0, [x29, #-96]
stur d1, [x29, #-88]
stur d2, [x29, #-80]
stur d3, [x29, #-72]
stur d4, [x29, #-64]
stur d5, [x29, #-56]
stur d6, [x29, #-48]
stur d7, [x29, #-40]"""
LEAVE = """mov sp, x29
ldp x29, x30, [sp], #16
ret"""
# The arguments and the result of each.
BODIES = {
    "getpgid": ("ldur x0, [x29, #-160]\nsxtw x0, w0", "sxtw x9, w0"),
    "declared_widths": ("ldur x0, [x29, #-160]\nuxtb w0, w0\nldur x1, [x29, #-152]\nsxth x1, w1\n"
                        "ldur x2, [x29, #-144]\nmov w2, w2\nldur x3, [x29, #-136]", "mov x9, x0"),
    "declared_both": ("ldur x0, [x29, #-160]\nlsl x0, x0, #63\nlsr x0, x0, #63\nldur x1, [x29, #-152]\n"
                      "lsl x1, x1, #63\nlsr x1, x1, #63", "lsl x9, x0, #63\nlsr x9, x9, #63"),
    "declared_eight": ("\n".join(f"ldur x{i}, [x29, #{-160 + 8 * i}]" for i in range(6))
                       + "\nldr x6, [x29, #16]\nldr x7, [x29, #24]", "mov x9, x0"),
}
# A branch's distance is the link's: only the instruction is compared.
BRANCHES = (0x14000000, 0x94000000)


def expected(folder):
    """{name: words}, assembled from the text above."""
    found = {}
    for name, (arguments, result) in BODIES.items():
        source, built = folder / f"{name}.s", folder / f"{name}.o"
        source.write_text("\n".join((SAVE, arguments, "bl .+0", result, LEAVE)) + "\n")
        common.run("xcrun", "clang", "-arch", "arm64", "-c", source, "-o", built)
        data, sections = common.sections(built)
        _, _, _, offset, length = next(s for s in sections if s[1] == "__text")[:5]
        found[name] = list(struct.unpack_from(f"<{length // 4}I", data, offset))
    return found


def adapters(program):
    """{name: address of its adapter's first word}, found from the branch to each C name."""
    places, _ = barriers.words(program)
    names = {}
    for line in common.run("nm", "-n", program).splitlines():
        if len(fields := line.split()) == 3:
            names[int(fields[0], 16)] = fields[2]
    for line in common.run("xcrun", "otool", "-Iv", program).splitlines():
        if line.startswith("0x"):
            names[int(line.split()[0], 16)] = line.split()[-1]
    wanted = {"_" + name: name for name in BODIES}

    def calls(at):
        to = barriers.target(places.get(at, 0), at)
        return wanted.get(names.get(to))

    # The image's stub for a C function branches to it, or to the runtime's way there.
    stubs = {}
    for at, word in places.items():
        if word >> 26 != 5:
            continue
        to = barriers.target(word, at)
        found = calls(at) or next((calls(to + 4 * i) for i in range(15) if calls(to + 4 * i)), None) if to else None
        if found:
            stubs[at] = found
    result = {}
    for at, word in places.items():
        name = stubs.get(barriers.target(word, at))
        if name and word >> 26 == 0x25:
            start = at
            while places.get(start) != 0xA9BF7BFD:  # stp x29, x30, [sp, #-16]!
                common.need(start in places, f"{name}: no frame before the call at {at:#x}")
                start -= 4
            common.need(name not in result, f"{name} has two adapters")
            result[name] = start
    common.need(sorted(result) == sorted(BODIES), f"adapters found: {sorted(result)}")
    return places, result


def compare(program, words):
    """Raise at the first word that differs."""
    places, found = adapters(program)
    for name, start in sorted(found.items(), key=lambda item: item[1]):
        for index, wanted in enumerate(words[name]):
            word = places.get(start + 4 * index)
            same = word == wanted or wanted in BRANCHES and word is not None and word & 0xFC000000 == wanted
            common.need(same, f"{name}: word {index} at {start + 4 * index:#x} is {word:#010x}, not {wanted:#010x}")
    return places, found


def edited(program, target, address, word):
    """A copy of the program with one word replaced, signed again."""
    data = bytearray(Path(program).read_bytes())
    at = 32
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        command, size = struct.unpack_from("<II", data, at)
        if command == 0x19:
            start, length, offset = struct.unpack_from("<QQQ", data, at + 24)
            if start <= address < start + length:
                struct.pack_into("<I", data, offset + address - start, word)
        at += size
    target.write_bytes(data)
    target.chmod(0o755)
    common.run("codesign", "-f", "-s", "-", target)
    return target


def main(programs):
    with tempfile.TemporaryDirectory(prefix="rattle-words-") as folder:
        folder = Path(folder)
        words = expected(folder)
        for program in programs:
            places, found = compare(program, words)
            for name in BODIES:
                print(f"{program}: {name}: {len(words[name])} words as expected")
            # Control: one changed word of each adapter is the one that is reported.
            for name, start in found.items():
                index = words[name].index(0xD65F03C0) - 3  # the last word of the result
                changed = edited(program, folder / "edited", start + 4 * index, 0xD503201F)
                try:
                    compare(changed, words)
                except common.Failed as failure:
                    common.need(str(failure).startswith(f"{name}: word {index} at"), f"reported: {failure}")
                    print(f"control: {failure}")
                else:
                    raise common.Failed(f"the change in {name} passed")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    try:
        main(sys.argv[1:])
    except common.Failed as failure:
        sys.exit(f"FAIL: {failure}")
    print("PASS")
