#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Turn a recorded launch into the data that Check.antt speaks of.

    emit.py LAUNCH.json PROGRAM OUT.antt

Memory that is the program's own is compared here with the program, byte for byte. Everything else goes to
OUT.antt as it was recorded, right or wrong: whether it fits the model is for AnTT to say.
"""
import hashlib
import json
import struct
import sys

PAGE = 4096
HEADERS = 456  # The ELF header and seven program headers, all that the model's parser reads.


def refuse(why):
    raise SystemExit("REFUSED " + why)


def words(data):
    if len(data) % 8:
        refuse("a region that is not whole words")
    return [x for x, in struct.iter_unpack("<Q", data)]


def numbers(items, indent=4):
    lines, line = [], " " * indent + "["
    for i, item in enumerate(items):
        piece = " " + str(item) + ("," if i + 1 < len(items) else "")
        if len(line) + len(piece) > 108:
            lines.append(line)
            line = " " * indent + " "
        line += piece
    return "\n".join(lines + [line + " ]"]) if items else " " * indent + "[]"


def main():
    record, program, out = sys.argv[1:]
    seen = json.load(open(record, encoding="ascii"))
    binary = open(program, "rb").read()
    if seen["threads"] != 1:
        refuse("%d threads" % seen["threads"])
    if seen["personality"] != 0:
        refuse("a personality that is not Linux's own")
    if seen["seccomp"] != 0:
        refuse("a filter on system calls, which the launch would have to name")
    if seen["pstate"] & 0xF:
        refuse("a program that does not start at EL0 in AArch64 state")

    # ---- The program in memory
    maps = seen["maps"]
    memory = lambda page: bytes.fromhex(seen["memory"]["%x" % page["low"]])
    named = lambda name: [p for p in maps if p["name"] == name]
    (stack,), (code,) = named("[stack]"), named("[vdso]")
    data = [p for p in maps if p["name"].startswith("[vvar")]
    own = [p for p in maps if p not in data + [stack, code]]
    if any(p["high"] != q["low"] for part in (own, data + [code]) for p, q in zip(part, part[1:])):
        refuse("a gap in the program or the vDSO")
    if any(p["name"] and p["offset"] != p["low"] - own[0]["low"] for p in own):
        refuse("a page of the file at another place")
    image = b"".join(map(memory, own))
    if image[:len(binary)] != binary:
        at = next(i for i, (x, y) in enumerate(zip(image, binary)) if x != y)
        refuse("initial memory: byte %#x of the image is not the file's" % at)
    if any(image[len(binary):]):
        refuse("initial memory: a byte past the file is not zero")
    if len(binary) % PAGE:
        refuse("a file that is not whole pages")

    # ---- The stack
    sp, bottom = seen["sp"], memory(stack)
    if not stack["low"] <= sp < stack["high"] or sp % 8:
        refuse("a stack pointer outside the stack")
    if any(bottom[:sp - stack["low"]]):
        refuse("initial memory: a byte below the stack pointer is not zero")
    auxv = list(struct.iter_unpack("<QQ", bytes.fromhex(seen["auxv"])))
    if auxv.pop() != (0, 0):
        refuse("an auxiliary vector with no end")

    # ---- What is mapped. The model grants no access to the clock's data and only reads of the vDSO.
    # Frames are numbered in one order, wherever Linux put the pages: the program, the vDSO, the stack.
    ranges, frame, order = [], 0, own + data + [code, stack]
    for page in order:
        rights = [c in page["rights"] for c in "rwx"]
        if "p" not in page["rights"]:
            refuse("a shared page")
        if page in data:
            rights = [False, False, False]
        elif page is code:
            rights = [True, False, False]
        count = (page["high"] - page["low"]) // PAGE
        ranges.append((page["low"] // PAGE, count, frame, *rights))
        frame += count
    frames = {p["low"]: r[2] for p, r in zip(order, ranges)}

    text = lambda items: "\n".join("    %s%s" % ("∷ " if i else "", numbers(list(bytes.fromhex(x)), 0).replace("\n", "\n    "))
                                   for i, x in enumerate(items)) + "\n    ∷ []"
    boolean = lambda b: "true" if b else "false"
    segments = []
    phoff, = struct.unpack_from("<Q", binary, 32)
    count, = struct.unpack_from("<H", binary, 56)
    if phoff + count * 56 != HEADERS:
        refuse("program headers at another place")
    for i in range(count):
        kind, flags, offset, addr, _, filesz, memsz, _ = struct.unpack_from("<IIQQQQQQ", binary, phoff + 56 * i)
        if kind == 1:
            segments.append((addr, memsz, offset, filesz, bool(flags & 6), bool(flags & 2), bool(flags & 1)))
    parts = [
        "-- SPDX-License-Identifier: Apache-2.0",
        "-- Written by emit.py from one launch on Linux %s. Program: sha256" % seen["kernel"],
        "-- %s." % hashlib.sha256(binary).hexdigest(),
        "use X86.Init.{Bool, List, Nat, [], false, true, ◌∷◌}",
        "",
        "-- First page, pages, first frame, and whether it may be read, written and executed.",
        "abbrev pub Range : Type 0",
        "Range = Nat × Nat × Nat × Bool × Bool × Bool",
        "",
        "-- Address, size, offset, bytes of the file, and the same three rights.",
        "abbrev pub Load : Type 0",
        "Load = Nat × Nat × Nat × Nat × Bool × Bool × Bool",
    ]

    def define(name, kind, value, why=None):
        parts.append("")
        if why:
            parts.append("-- " + why)
        apart = "\n" + value if "\n" in value or len(value) > 80 else " " + value.strip()
        parts.extend(["unfoldable pub %s : %s" % (name, kind), "%s =%s" % (name, apart)])

    define("path", "List Nat", numbers(list(bytes.fromhex(seen["path"]))))
    define("args", "List (List Nat)", text(seen["args"]))
    define("env", "List (List Nat)", text(seen["env"]))
    define("auxv", "List (Nat × Nat)", numbers(["(%d, %d)" % x for x in auxv]))
    define("general", "List Nat", numbers(seen["x"]), "x0 to x30")
    define("vectors", "List Nat", numbers(seen["v"]), "v0 to v31")
    for name in "sp", "pc", "tpidr", "fpcr", "fpsr", "brk", "pid":
        define(name, "Nat", str(seen[name]))
    define("nzcv", "Nat", str(seen["pstate"] >> 28))
    define("stackLimit", "Nat", str(seen["stack_limit"]))
    define("blocked", "Nat", str(seen["blocked"]))
    define("ignored", "Nat", str(seen["ignored"]))
    define("descriptors", "List Nat", numbers(seen["descriptors"]))
    define("ranges", "List Range", numbers(["(%d, %d, %d, %s, %s, %s)" % (*r[:3], *map(boolean, r[3:])) for r in ranges]))
    define("frames", "Nat", str(frame))
    define("base", "Nat", str(own[0]["low"]), "where the image starts")
    define("stackLow", "Nat", str(stack["low"] // PAGE), "the stack's lowest page")
    define("stackTop", "Nat", str(stack["high"]))
    define("stackFrame", "Nat", str(frames[stack["low"]]))
    define("vdsoData", "Nat", str(data[0]["low"] // PAGE), "the pages of the vDSO's data, then of its code")
    define("vdsoDataFrame", "Nat", str(frames[data[0]["low"]]))
    define("vdsoCode", "Nat", str(code["low"] // PAGE))
    define("vdsoStop", "Nat", str(code["high"] // PAGE))
    define("vdsoFrame", "Nat", str(frames[code["low"]]))
    define("fileSize", "Nat", str(len(binary)))
    define("headers", "List Nat", numbers(words(binary[:HEADERS])), "the first %d bytes of the file, as words" % HEADERS)
    define("segments", "List Load", numbers(["(%d, %d, %d, %d, %s, %s, %s)" % (*s[:4], *map(boolean, s[4:])) for s in segments]))
    define("stack", "List Nat", numbers(words(bottom[sp - stack["low"]:])), "the words from `sp` to the stack's top")
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(parts) + "\n")


main()
