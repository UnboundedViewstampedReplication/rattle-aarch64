#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
"""Tests on a linked program and its running process the premises of `tables_are_linked`
(../../../baseline/linking/lemmas/Recipes.antt) and of the runtime theory's `Mapped`
(../../../runtime/theory/lemmas/Memory/Items.antt, and what `IsStaticPie` and `FitsIn` say of the segments) that
reading decides, and that linked.py doesn't
test. Linux on aarch64.

Usage: tables_linked.py PROGRAM MAIN OBJECT..., as for linked.py, where one of the objects is the
`.defs` file that runtime.sh writes: the settings, the bounds and the built-in table are the runtime's.

Not read: `HoldsTables`, `Choices`' descriptors (only the descriptors that `main` reaches), the built-in
table's bytes against `built_in_bytes`, `is_valid`, `agrees` outside the definitions, `has_strings`,
`has_lists`, `can_link` (unproved.py has its share), `instances`, `vdso`.
It exits with 1 if a premise doesn't hold.
"""

import os
import signal
import struct
import subprocess
import sys
import time

import linked
import objects
import unproved

mapped = linked.mapped

SETTINGS = (objects.RUNTIME, "Settings", None)
BOUNDS = (objects.STATIC, unproved.INPUT_BOUNDS, None)
BUILT_IN = (objects.RUNTIME, "Table", 253)


def main():
    image = linked.Image(sys.argv[1])
    definitions = [it for path in sys.argv[3:] for it in objects.definitions(path)]
    loaded, _ = unproved.reached(definitions, sys.argv[2])
    by_symbol = {it["symbol"]: it for it in loaded}
    found, _, _ = linked.offsets(image, by_symbol, sys.argv[2])
    failed = []

    def fact(name, wrong, note=""):
        failed.extend([name] if wrong else [])
        print(("FAILS " if wrong else "ok    ") + name + note
              + (f": {len(wrong)} places, such as {wrong[:4]}" if wrong else ""))

    def has(symbol, name, holds):
        it = by_symbol.get(symbol)
        shown = None if it is None else (it["kind"], it["size"], it["align"])
        fact(name, [] if it is not None and holds(it) else [shown], f" {shown}")
        return it

    settings = has(SETTINGS, "has_settings, has_page: the settings are Zeroed (128 + tables) 8",
                   lambda it: it["kind"] == "Zeroed" and it["align"] == 8 and it["size"] >= 128 + 4096)
    fact("settings_size, settings_plain: 112 bytes or more, not the cache's",
         [] if settings and settings["size"] >= 112 and settings["kind"] != "Cache" else ["settings"])
    has(BOUNDS, "input_bounds: Zeroed 48 8",
        lambda it: (it["kind"], it["size"], it["align"]) == ("Zeroed", 48, 8))
    has(BUILT_IN, "built_in: a constant, without pointers, aligned to 8",
        lambda it: it["kind"] == "Constant" and it["align"] == 8 and not it["pointers"])
    fact("pointers_fit: each pointer is inside its definition, with an addend below 2^48",
         [(it["name"], offset) for it in loaded for offset, _, addend in it["pointers"]
          if offset + 8 > it["size"] or addend >= 1 << 48])
    # Segments are (flags, offset, vaddr, filesz, memsz, align); of the flags, 4 is read, 2 write.
    segments = image.elf.segments
    fact("IsStaticPie and FitsIn: PT_LOAD segments, each readable and not empty, the first at 0, within 2^31",
         [] if segments and all(s[0] & 6 and s[4] > 0 and s[5] <= 1 << 31 for s in segments)
         and segments[0][2] == 0 == segments[0][1]
         and max(s[2] + s[4] for s in segments) <= (1 << 31) - 4096 else segments,
         f" ({len(segments)} segments)")
    several = [it for it in loaded if len(it["pointers"]) > 1]
    fact("pointers_apart: each definition's pointers are 8 bytes apart",
         [it["name"] for it in several
          if any(b - a < 8 for a, b in zip(sorted(p[0] for p in it["pointers"]),
                                           sorted(p[0] for p in it["pointers"])[1:]))],
         f" ({len(several)} definitions with two or more)")
    descriptors = [it for it in loaded if it["symbol"][0] == objects.DESCRIPTORS]
    fact("descriptor, descriptors: a constant of 8 bytes, one pointer to its thunk",
         [it["name"] for it in descriptors
          if it["kind"] != "Constant" or it["size"] != 8
          or it["pointers"] != [(0, (objects.THUNK, it["symbol"][1], None), 0)]
          or (objects.THUNK, it["symbol"][1], None) not in by_symbol],
         f" ({len(descriptors)} reached)")

    # As linked.py: its output goes to a full pipe, so it waits in its first write, inside `main`.
    reader, writer = os.pipe()
    os.set_blocking(writer, False)
    try:
        while True:
            os.write(writer, bytes(4096))
    except BlockingIOError:
        os.set_blocking(writer, True)
    process = subprocess.Popen([image.elf.path], stdout=writer)
    try:
        time.sleep(0.5)
        assert process.poll() is None, "the program ended; it has to write to its standard output"
        if mapped.libc.ptrace(mapped.PTRACE_ATTACH, process.pid, None, None) != 0:
            raise OSError("PTRACE_ATTACH")
        os.waitpid(process.pid, 0)
        base = min(start for start, _, _, path in mapped.maps(process.pid) if path == image.elf.path)
        memory = os.open(f"/proc/{process.pid}/mem", os.O_RDONLY)
        at, _ = image.elf.symbols["_settings"]
        start, size = struct.unpack("<2Q", os.pread(memory, 16, base + at))
        table = start - base
        print(f"      table space: base+{table:#x}, {size:#x} bytes; settings at base+{at:#x}")
        fact("IsSettings: the settings words give the item's `tables`",
             [] if settings and size == settings["size"] - 128 else [hex(size)])

        it = by_symbol.get(BUILT_IN)
        if it is None or BUILT_IN not in found:
            fact("built_in_kept: nothing written in the built-in table", ["not found in the file"])
        else:
            low = found[BUILT_IN]
            have = os.pread(memory, it["size"], base + low)
            fact("built_in_kept: nothing written in the built-in table",
                 [] if have == image.bytes(low, it["size"]) else [hex(low)],
                 f" ({it['size']} bytes)")
    finally:
        process.send_signal(signal.SIGKILL)
        process.wait()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
