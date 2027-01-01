#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
"""Count the runs in the code of some functions of an AArch64 Linux executable.

    count_runs.py EXECUTABLE RUN CALLER=COUNT...

RUN is a function, and then its direct calls are counted, or `mul`, for runs that were copied into
their caller and have one 64-bit multiplication each. A name is the end of a function's symbol. It
fails unless each caller has exactly that many, so a compiler that merged two runs is noticed.
"""
import struct
import sys


def functions(data):
    """Each function's name, address and code, from the symbol table."""
    if data[:4] != b"\x7fELF" or struct.unpack_from("<H", data, 18)[0] != 183:
        sys.exit("error: not an AArch64 ELF file")
    headers, = struct.unpack_from("<Q", data, 40)
    size, count = struct.unpack_from("<HH", data, 58)
    sections = [struct.unpack_from("<IIQQQQIIQQ", data, headers + size * i) for i in range(count)]
    found = []
    for section in sections:
        if section[1] != 2:
            continue
        names = sections[section[6]][4]
        for at in range(section[4], section[4] + section[5], 24):
            name, info, _, index, value, length = struct.unpack_from("<IBBHQQ", data, at)
            if info & 15 != 2 or not length or not 0 < index < count:
                continue
            text = data[names + name:data.index(b"\0", names + name)].decode()
            start = sections[index][4] + value - sections[index][3]
            found.append((text, value, data[start:start + length]))
    return found


def main():
    path, run, *wanted = sys.argv[1:]
    with open(path, "rb") as f:
        found = functions(f.read())

    def the(name):
        hits = [x for x in found if x[0].endswith(name)]
        if len(hits) != 1:
            sys.exit(f"error: {len(hits)} functions are named like {name}")
        return hits[0]

    target = None if run == "mul" else the(run)[1]
    failed = False
    for item in wanted:
        caller, count = item.rsplit("=", 1)
        _, address, code = the(caller)
        runs = 0
        for at in range(0, len(code), 4):
            word, = struct.unpack_from("<I", code, at)
            if target is None:
                runs += word & 0xFFE0FC00 == 0x9B007C00
            elif word >> 26 == 0x25:
                distance = (word & 0x3FFFFFF) - ((word & 0x2000000) << 1)
                runs += address + at + 4 * distance == target
        print(f"{caller}: {runs} runs of {run}, expected {count}")
        failed |= runs != int(count)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
