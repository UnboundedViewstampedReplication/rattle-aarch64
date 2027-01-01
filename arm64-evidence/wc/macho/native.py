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


def names(table):
    """The symbols of a binding table, in the order in which it binds them."""
    found, at, name = [], 0, None
    while at < len(table):
        high, low = table[at] >> 4, table[at] & 15
        at += 1
        if high == 4:
            end = table.index(0, at)
            name, at = table[at:end], end + 1
        elif high in (2, 6, 7, 8):
            while table[at] & 128:
                at += 1
            at += 1
        elif high == 9:
            found.append(name)
        elif high not in (0, 1, 5):
            raise ValueError(f"unexpected opcode {high}")
    return found


def named(label, table):
    items = names(table)
    text = f"-- {len(items)} names.\nabbrev pub {label} : List (List ℕ)\n{label} = [\n"
    for i, name in enumerate(items):
        row = "    ["
        for byte in name:
            item = f" 0x{byte:02X},"
            if len(row) + len(item) > 99:
                text += row + "\n"
                row = "     "
            row += item
        text += row.rstrip(",") + (" ]," if i + 1 < len(items) else " ]") + "\n"
    return text + "  ]\n"


def module(data):
    text = (
        "-- SPDX-License-Identifier: Apache-2.0\n"
        "-- A program that `rattle-native` of the kit 0.3.2 wrote from `hello.rt`: its header and load\n"
        "-- commands, and the two tables of its imports. macho/native.py makes this file.\n"
        "from Prim.Native.Nat use ℕ\nfrom std.List use List, [], ◌∷◌\n\n"
        f"abbrev pub file_size : ℕ\nfile_size = {len(data)}\n"
    )
    tables = parts(data)
    text += "".join("\n" + listed(name, part) for name, part in tables.items())
    return text + "".join(
        "\n" + named(label, tables[key])
        for label, key in (("bound_names", "bind"), ("lazy_names", "lazy_bind")))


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
