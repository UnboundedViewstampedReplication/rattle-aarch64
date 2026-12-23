#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
"""Tests on a linked program and its running process what `Unproved` (../src/Program.antt) says of
the linker, the kernel and the start code. Linux on aarch64.

Usage: linked.py PROGRAM MAIN OBJECT..., with MAIN and the objects as for unproved.py. It stops the
program with ptrace at its first write to standard output, which has to come from `main`.

The definitions' offsets are those that the file shows: it starts at `main` and follows each
relocation and pointer. So it sees the definitions that `main` reaches, not the runtime's.
"""

import collections
import os
import signal
import struct
import subprocess
import sys
import time

import objects
import unproved

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "../../../link/tests"))
import mapped  # noqa: E402


def signed(value, bits):
    return value - (1 << bits) if value >> (bits - 1) else value


class Image:
    def __init__(self, path):
        with open(path, "rb") as file:
            self.elf = mapped.Elf(file.read())
        self.elf.path = os.path.realpath(path)

    def bytes(self, address, size):
        """The file's loaded bytes at a virtual address."""
        for _, offset, vaddr, filesz, memsz, _ in self.elf.segments:
            if vaddr <= address and address + size <= vaddr + memsz:
                have = self.elf.data[offset + address - vaddr:offset + min(filesz, address - vaddr + size)]
                return have.ljust(size, b"\0")
        raise ValueError(f"{address:#x} is not loaded")

    def word(self, address):
        return struct.unpack("<I", self.bytes(address, 4))[0]

    def section_of(self, address):
        for name, h in self.elf.sections.items():
            if h[2] & 2 and h[3] <= address < h[3] + h[5]:
                return name
        return "?"


def targets_of(image, definition, at):
    """The address that each relocation of the code at `at` refers to."""
    pages = {}
    for offset, field, symbol in definition["relocations"]:
        place = at + offset
        if field == "Branch26":
            yield symbol, place + 4 * signed(image.word(place) % (1 << 26), 26)
        elif field == "Page21":
            word = image.word(place)
            pages[symbol] = (place & ~0xfff) + 4096 * signed(
                (word >> 29 & 3) | (word >> 5 & 0x7ffff) << 2, 21)
        elif field == "Low12":
            word = image.word(place)
            scale = 0 if word >> 24 & 0x1f == 0x11 else word >> 30
            yield symbol, pages[symbol] + ((word >> 10 & 0xfff) << scale)
        elif field == "WordLow":
            high = offset + 4
            assert (high, "WordHigh", symbol) in definition["relocations"]
            low, top = image.word(place), image.word(place + 4)
            distance = low + (top << 32)
            yield symbol, (place + signed(distance, 64)) % (1 << 64)


def offsets(image, by_symbol, main):
    start = next(s for s, it in by_symbol.items() if it["name"] == main and s[0] == objects.FUNCTION)
    pointers = {place: target for place, _, target in image.elf.pointers}
    found, wanted, clashes, unlisted = {start: image.elf.symbols[main][0]}, [start], [], []

    def give(symbol, address):
        if symbol not in found:
            found[symbol] = address
            wanted.append(symbol)
        elif found[symbol] != address:
            clashes.append((symbol, hex(found[symbol]), hex(address)))

    while wanted:
        symbol = wanted.pop()
        it = by_symbol.get(symbol)
        if it is None:
            continue
        at = found[symbol]
        for target, address in targets_of(image, it, at):
            give(target, address)
        for offset, target, addend in it["pointers"]:
            if at + offset not in pointers:
                unlisted.append(f"{it['name']}+{offset}")
            else:
                give(target, pointers[at + offset] - addend)
    return found, clashes, unlisted


def main():
    image = Image(sys.argv[1])
    definitions = [it for path in sys.argv[3:] for it in objects.definitions(path)]
    loaded, _ = unproved.reached(definitions, sys.argv[2])
    by_symbol = {it["symbol"]: it for it in loaded}
    found, clashes, unlisted = offsets(image, by_symbol, sys.argv[2])
    failed = []

    def fact(name, wrong, note=""):
        failed.extend([name] if wrong else [])
        print(("FAILS " if wrong else "ok    ") + name + note
              + (f": {len(wrong)} places, such as {wrong[:4]}" if wrong else ""))

    here = [(found[s], it) for s, it in by_symbol.items() if s in found]
    print(f"{len(here)} of {len(by_symbol)} definitions found in the file")
    fact("each symbol is at one offset", clashes)
    fact("each offset is a multiple of 16",
         [(it["name"], hex(at)) for at, it in here if at % 16])
    different, sections = [], collections.Counter()
    for at, it in here:
        sections[it["kind"], image.section_of(at) if it["size"] else "empty"] += 1
        if it["kind"] == "Code":
            own = bytearray(it["bytes"])
            have = bytearray(image.bytes(at, len(own)))
            for offset, _, _ in it["relocations"]:
                own[offset:offset + 4] = have[offset:offset + 4] = bytes(4)
            if own != have:
                different.append(it["name"])
    print(f"      where they are: {dict(sections)}")
    fact("laid_same: the file's code is the definition's, but for its fields", different)
    fact("pointers_are: each pointer of a definition is in the file's list", unlisted)

    spans = sorted((at, at + it["size"], it["kind"], it["name"]) for at, it in here)

    def definition_at(address):
        return next((s for s in spans if s[0] <= address < s[1]), None)

    own, others = 0, collections.Counter()
    bad = []
    for place, _, _ in image.elf.pointers:
        span = definition_at(place)
        if span is None:
            others[image.section_of(place), mapped.name_of(image.elf, place)] += 1
        else:
            own += 1
            data = by_symbol[next(s for s in found if found[s] == span[0]
                                  and s in by_symbol and by_symbol[s]["name"] == span[3])]
            if place - span[0] not in [o for o, _, _ in data["pointers"]] or place + 8 > span[1]:
                bad.append(hex(place))
    fact("pointers_listed: each entry in a found definition is one of its pointers", bad,
         f" ({own} of {len(image.elf.pointers)} entries; the rest in {dict(others)})")

    # Its output goes to a full pipe, so it waits in its first write, inside `main`.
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
        skip = mapped.Skipped([(place, 8) for place, _, _ in image.elf.pointers])
        written = []
        for _, _, vaddr, _, memsz, _ in image.elf.segments:
            have = (image.bytes(vaddr, memsz), memsz) if memsz < 1 << 24 else None
            if have:
                written += mapped.differences(memory, base, vaddr, have, skip)
            else:
                offset_in_file = next(s for s in image.elf.segments if s[2] == vaddr)
                filesz = offset_in_file[3]
                data = image.elf.data[offset_in_file[1]:offset_in_file[1] + filesz]
                written += mapped.differences(memory, base, vaddr, (data, memsz), skip)
        kinds = collections.Counter()
        in_code = []
        for offset in written:
            span = definition_at(offset)
            name = span[3] if span else mapped.name_of(image.elf, offset)
            kinds[name, span[2] if span else image.section_of(offset)] += 1
            if image.section_of(offset) == ".text" or (span and span[2] == "Code"):
                in_code.append(hex(offset))
        fact("holes_are_data, start_names_are_data: nothing written in code", in_code,
             f" (bytes that differ from the file: {dict(kinds)})")
        settings, length = image.elf.symbols["_settings"]
        start, size = struct.unpack("<2Q", os.pread(memory, 16, base + settings))
        print(f"      settings words: {start:#x} (base+{start - base:#x}, "
              f"{image.section_of(start - base)}), {size:#x}")
        fact("space_fits: aligned, at least a page, in user space",
             [hex(start)] if start % 8 or size < 4096 or start < 4096 or start + size >= 1 << 48 else [])
        # What the image shows: the code, the constants and the settings' 112 bytes.
        shown = [(low, high) for low, high, kind, _ in spans if kind in ("Code", "Constant")]
        shown.append((settings, settings + 112))
        text = image.elf.sections[".text"]
        shown.append((text[3], text[3] + text[5]))
        table = start - base
        fact("space_hidden: the table space has no byte that the image shows",
             [hex(low) for low, high in shown if low < table + size and table < high])
        cache = image.elf.sections.get(".bss.tables")
        fact("space_apart: the table space is apart from the caches",
             [hex(cache[3])] if cache and cache[3] < table + size and table < cache[3] + cache[5] else [])
        fact("settings_size, settings_fit: the settings' item holds them and the table space",
             [hex(length)] if length < 112 or not (settings <= table <= settings + length - size) else [])
        # The built-in table is a constant.
        fact("built_in_kept: nothing written in the constants",
             [hex(at) for at in written if image.section_of(at) == ".rodata"])
    finally:
        process.send_signal(signal.SIGKILL)
        process.wait()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
