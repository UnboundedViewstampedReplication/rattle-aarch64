#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Write src/Text.antt from the four functions and the call in main of a linked ELF.

usage: words.py ELF [--check]    with --check, compare with src/Text.antt instead
"""
import hashlib
from pathlib import Path
import struct
import sys

NAMES = ["bill", "discount", "excess", "smaller"]
HERE = Path(__file__).resolve().parent


def read(elf):
    """The words of the image at their virtual addresses, and the functions' ranges."""
    if elf[:6] != b"\x7fELF\x02\x01" or struct.unpack_from("<HH", elf, 16) != (3, 183):
        raise SystemExit("not a position independent little endian AArch64 ELF")
    phoff, shoff = struct.unpack_from("<QQ", elf, 32)
    phentsize, phnum, shentsize, shnum = struct.unpack_from("<HHHH", elf, 54)
    code = []
    for n in range(phnum):
        kind, flags, offset, vaddr, _, filesz, memsz, _ = struct.unpack_from("<IIQQQQQQ", elf, phoff + n * phentsize)
        if kind == 1 and flags & 1:
            if flags != 5 or filesz != memsz:
                raise SystemExit("the code segment is writable or not all in the file")
            code.append((vaddr, elf[offset:offset + filesz]))
    if len(code) != 1:
        raise SystemExit("expected one code segment")
    start, text = code[0]
    symbols = {}
    for n in range(shnum):
        _, kind, _, _, offset, size, link, _, _, entsize = struct.unpack_from("<IIQQQQIIQQ", elf, shoff + n * shentsize)
        if kind != 2:
            continue
        strings = struct.unpack_from("<IIQQQQIIQQ", elf, shoff + link * shentsize)[4]
        for at in range(offset, offset + size, entsize):
            name, _, _, _, value, length = struct.unpack_from("<IBBHQQ", elf, at)
            end = elf.index(b"\0", strings + name)
            symbols[elf[strings + name:end].decode()] = (value, length)

    def words(value, length):
        at = value - start
        if at < 0 or length % 4 or at + length > len(text):
            raise SystemExit("a function is outside the code segment")
        return list(struct.unpack_from(f"<{length // 4}I", text, at))

    return symbols, words


def target(at, word):
    """Where `bl` at this address goes, or None for another instruction."""
    if word >> 26 != 0x25:
        return None
    distance = (word & 0x3FFFFFF) - ((word & 0x2000000) << 1)
    return at + 4 * distance


def module(elf):
    symbols, words = read(elf)
    places = {name: symbols[f"calls::{name}"] for name in ["main"] + NAMES}

    def call(caller, callee):
        """The address of the one `bl` in the caller that goes to the callee's first instruction."""
        start, length = places[caller]
        sites = [start + 4 * n for n, w in enumerate(words(start, length)) if target(start + 4 * n, w) == places[callee][0]]
        if len(sites) != 1:
            raise SystemExit(f"{caller} has {len(sites)} calls of {callee}, not one")
        return sites[0]

    site = call("main", "bill")
    out = ["-- SPDX-License-Identifier: Apache-2.0", "",
           "-- Written by words.py from the linked ELF, whose SHA-256 is",
           f"-- {hashlib.sha256(elf).hexdigest()}.",
           "-- Each address counts from the load address, and each word is an instruction.", "",
           "from Prim.Native.Nat use ℕ", "from std.List use List, [], ◌∷◌", "",
           "-- The `bl` in main that calls bill.",
           "abbrev pub call_site : ℕ", f"call_site = {site:#x}", "",
           "abbrev pub call_word : ℕ", f"call_word = {words(site, 4)[0]:#010x}"]
    for caller, callee in zip(NAMES, NAMES[1:]):
        out += ["", f"-- The `bl` in {caller} that calls {callee}.",
                f"abbrev pub {caller}_call : ℕ", f"{caller}_call = {call(caller, callee):#x}"]
    for name in NAMES:
        value, length = places[name]
        body = words(value, length)
        out += ["", f"abbrev pub {name}_at : ℕ", f"{name}_at = {value:#x}", "",
                f"abbrev pub {name}_words : List ℕ", f"{name}_words ="]
        rows = [", ".join(f"{w:#010x}" for w in body[n:n + 8]) for n in range(0, len(body), 8)]
        out += ["    [ " + ",\n      ".join(rows) + " ]"]
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    text = module(Path(sys.argv[1]).read_bytes())
    path = HERE / "src/Text.antt"
    if sys.argv[2:] == ["--check"]:
        if path.read_text() != text:
            raise SystemExit("src/Text.antt is not from this ELF")
        print("src/Text.antt has the words of", sys.argv[1])
    else:
        path.write_text(text)
