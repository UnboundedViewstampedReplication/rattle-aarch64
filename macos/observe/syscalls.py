# SPDX-License-Identifier: Apache-2.0
"""No instruction of a built program calls the kernel: every SVC word in its executable segments."""

import struct

import common

# One real call, and the same word as a constant in an executable segment. Never run.
FIXTURE = """
.section __TEXT,__text,regular,pure_instructions
.globl _main
.p2align 2
_main:
    svc #0x80
    ret
.section __TEXT,__const
.p2align 2
    .long 0xd4001001
"""

# The attributes by which a section says that it holds instructions.
CODE = 0x80000000 | 0x400


def scan(path):
    """(file offset, kind) of each aligned SVC word in the executable segments of the file.

    It is a `constant` if it lies in a section that doesn't hold instructions, and counts as an
    `instruction` anywhere else."""
    data, sections = common.sections(path)
    constants = [(offset, offset + size) for _, _, _, offset, size, flags, initial in sections
                 if initial & 4 and offset and not flags & CODE]
    segments = common.executable_segments(data)
    common.need(segments, f"{path}: no executable segment")
    found, scanned = [], 0
    for _, offset, length in segments:
        scanned += length
        for at in range(offset, offset + length, 4):
            if struct.unpack_from("<I", data, at)[0] & 0xFFE0001F == 0xD4000001:
                constant = any(low <= at and at + 4 <= high for low, high in constants)
                found.append((at, "constant" if constant else "instruction"))
    return found, scanned


def check(arguments):
    prefix = common.kit(arguments.kit)
    examined = [
        ("hello", common.ROOT / "macos/hello.rt", ()),
        ("hello, quick", common.ROOT / "macos/hello.rt", ("--quick",)),
        ("threaded", common.ROOT / "macos/observe/threaded.rt", ()),
        ("threaded, quick", common.ROOT / "macos/observe/threaded.rt", ("--quick",)),
    ]
    with common.scratch() as folder:
        for number, (name, source, flags) in enumerate(examined):
            program = common.build(prefix, source, folder / f"program{number}", *flags)
            found, scanned = scan(program)
            print(f"{name}: {scanned} executable bytes, {len(found)} SVC words")
            for at, kind in found:
                print(f"  file offset {at:#x}: {kind}")
            common.need(not any(kind == "instruction" for _, kind in found),
                        f"{name} calls the kernel itself")

        source = folder / "fixture.s"
        source.write_text(FIXTURE)
        fixture = folder / "fixture"
        common.run("xcrun", "clang", "-arch", "arm64", source, "-o", fixture)
        found, _ = scan(fixture)
        kinds = [kind for _, kind in found]
        common.need(kinds == ["instruction", "constant"], f"the fixture reads as {found}")
        print(f"control: the fixture is flagged, a call at {found[0][0]:#x} "
              f"and a constant at {found[1][0]:#x}")
