#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The data of NativeHello.antt, from a program that rattle-native wrote.

usage: native.py write FILE   print the module for FILE
       native.py check FILE   FILE has the header and the import tables that the module states
"""
from pathlib import Path
import struct
import sys

MODULE = Path(__file__).resolve().parent.parent / "src" / "NativeHello.antt"


def parts(data):
    count, size = struct.unpack_from("<II", data, 16)
    at, info = 32, None
    for _ in range(count):
        kind, length = struct.unpack_from("<II", data, at)
        if kind == 0x80000022:
            info = struct.unpack_from("<10I", data, at + 8)
        at += length
    bind, bind_size, lazy, lazy_size = info[2], info[3], info[6], info[7]
    return {
        "header": data[:32 + size],
        "bind": data[bind:bind + bind_size],
        "lazy_bind": data[lazy:lazy + lazy_size],
    }


def listed(name, data):
    lines, line = [], f"{name} = ["
    for byte in data:
        item = f"0x{byte:02X},"
        if len(line) + len(item) + 1 > 100:
            lines.append(line)
            line = "    "
        line += item if line == "    " else " " + item
    lines.append(line.rstrip(",") + " ]")
    return f"abbrev pub {name} : List ℕ\n" + "\n".join(lines) + "\n"


def module(data):
    text = (
        "-- SPDX-License-Identifier: Apache-2.0\n"
        "-- A program that `rattle-native` of the kit 0.3.2 wrote from `hello.rt`: its header and load\n"
        "-- commands, and the two tables of its imports. macho/native.py makes this file.\n"
        "from Prim.Native.Nat use ℕ\nfrom std.List use List, [], ◌∷◌\n\n"
        f"abbrev pub file_size : ℕ\nfile_size = {len(data)}\n"
    )
    return text + "".join("\n" + listed(name, part) for name, part in parts(data).items())


if __name__ == "__main__":
    what, data = sys.argv[1], Path(sys.argv[2]).read_bytes()
    if what == "write":
        sys.stdout.write(module(data))
    elif what == "check":
        if MODULE.read_text() != module(data):
            sys.exit("the file differs from NativeHello.antt")
        print("the file is the one that NativeHello.antt describes")
    else:
        sys.exit(__doc__)
