# SPDX-License-Identifier: Apache-2.0
"""Each import of a built program leads to the service of its name, and requests arrive there."""

import os
import re
import struct
import subprocess

import common

IDENTITY = {172: "_getpid", 173: "_getppid", 174: "_getuid", 175: "_geteuid",
            176: "_getgid", 177: "_getegid"}


def stubs(program):
    """{address of the stub: name}, after reading each stub's three words and the loader's binding."""
    data, found = common.sections(program)
    text = next(s for s in found if s[:2] == ("__TEXT", "__stubs"))
    _, _, start, offset, length = text[:5]
    names, inside = {}, False
    for line in common.run("xcrun", "otool", "-Iv", program).splitlines():
        if line.startswith("Indirect symbols for"):
            inside = "__stubs)" in line
        elif inside and line.startswith("0x"):
            address, _, name = line.split()
            names[int(address, 16)] = name
    bound = {}
    for line in common.run("xcrun", "dyld_info", "-fixups", program).splitlines():
        hit = re.search(r"(0x[0-9A-Fa-f]+)\s+(?:lazy-)?bind\s+(\S+)/(\S+)", line)
        if hit:
            bound[int(hit[1], 16)] = hit[3]
    common.need(length == 12 * len(names), "__stubs isn't one three-word stub per name")
    slots = {}
    for address, name in names.items():
        page, load, jump = struct.unpack_from("<III", data, offset + address - start)
        common.need(page & 0x9F00001F == 0x90000010 and load & 0xFFC003FF == 0xF9400210
                    and jump == 0xD61F0200, f"{name}: the stub isn't adrp, ldr, br through x16")
        pages = ((page >> 5 & 0x7FFFF) << 2) | (page >> 29 & 3)
        pages -= (pages & 0x100000) << 1
        slot = (address & ~0xFFF) + pages * 0x1000 + (load >> 10 & 0xFFF) * 8
        common.need(bound.get(slot) == name,
                    f"{name}: the stub loads a slot that the loader binds to {bound.get(slot)}")
        common.need(slot not in slots, f"{name} and {slots.get(slot)} share a slot")
        slots[slot] = name
    return names


def gate(program):
    """The calls that the gate answers itself go to the function of their number."""
    code = common.run("xcrun", "otool", "-tV", "-p", "_rat_gate", program).splitlines()
    rows = [(int(p[0], 16), p[1], "\t".join(p[2:])) for p in
            (line.split("\t") for line in code) if len(p) >= 2 and re.fullmatch("[0-9a-f]+", p[0])]
    at = {address: i for i, (address, _, _) in enumerate(rows)}
    answered, number = {}, None
    for _, op, rest in rows:
        if op == "br":  # the gate's end
            break
        if op == "cmp" and rest.startswith("x8, #"):
            number = int(rest.split("#")[1].split()[0], 0)
        elif op == "b.eq":
            call = rows[at[int(rest.split()[0], 16)]]
            common.need(call[1] == "bl" and "symbol stub for:" in call[2],
                        f"call {number} doesn't go to an import")
            answered[number] = call[2].split("symbol stub for: ")[1].strip()
    common.need(answered == IDENTITY, f"the gate answers {answered}")


def requests(program, library, log):
    """Run the program and compare what libSystem was asked with what the source asks."""
    log.write_text("")
    done = subprocess.run([str(program)], capture_output=True, text=True, timeout=30,
                          env=dict(os.environ, DYLD_INSERT_LIBRARIES=str(library),
                                   RAT_RECORD=str(log)))
    common.need(done.returncode == 0 and done.stdout == "100000\n",
                f"the program gave {done.returncode} {done.stdout!r}")
    lines = log.read_text().splitlines()
    of = lambda kind: [line.split()[1:] for line in lines if line.split()[:1] == [kind]]
    common.need(of("write") == [["1", "7", "100000"]], f"write was asked {of('write')}")
    common.need(len(of("thread")) == 1, f"{len(of('thread'))} threads were asked for")
    common.need(["0", "50000000"] in of("sleep"), f"the sleep was asked as {of('sleep')}")
    waited = {w[0] for w in of("wait")}
    common.need(waited and waited & {w[0] for w in of("wake")},
                "no wait and wake on one address")
    # 100,000 numbers of 8 bytes: a private anonymous mapping that can be read and written.
    common.need(any(int(m[0]) >= 800000 and m[1:] == ["3", "4098", "-1"] for m in of("mmap")),
                f"no mapping for the numbers: {of('mmap')}")
    common.need(of("exit") == [["0"]], f"exit was asked {of('exit')}")


def patched(program, target, address, word):
    data, found = common.sections(program)
    text = next(s for s in found if s[0] == "__TEXT" and s[2] <= address < s[2] + s[4])
    data = bytearray(data)
    struct.pack_into("<I", data, text[3] + address - text[2], word)
    target.write_bytes(data)
    target.chmod(0o755)
    common.run("codesign", "-f", "-s", "-", target)
    return target


def refused(check, *arguments):
    try:
        check(*arguments)
    except common.Failed as failure:
        return str(failure)
    raise common.Failed(f"{check.__name__} accepted a planted fault")


def check(arguments):
    prefix = common.kit(arguments.kit)
    with common.scratch() as folder:
        program = common.build(prefix, common.ROOT / "macos/observe/paths.rt", folder / "paths")
        library, log = folder / "record.dylib", folder / "log"
        common.run("xcrun", "clang", "-arch", "arm64", "-O1", "-Wall", "-Werror", "-dynamiclib",
                   common.ROOT / "macos/observe/record.c", "-o", library)
        names = stubs(program)
        gate(program)
        requests(program, library, log)
        print(f"{len(names)} imports: each stub loads the slot bound to its own name")
        print("the gate's six identity calls go to their functions")
        print("write, mapping, thread, sleep, wait, wake and exit arrived with the program's values")

        # Controls: the stub of `write` made to load the next slot, and `getpid`'s branch moved.
        by_name = {name: address for address, name in names.items()}
        data, found = common.sections(program)
        section = next(s for s in found if s[:2] == ("__TEXT", "__stubs"))
        at = by_name["_write"] + 4
        load = struct.unpack_from("<I", data, section[3] + at - section[2])[0]
        print("control:", refused(stubs, patched(program, folder / "slot", at, load + (1 << 10))))
        listing = common.run("xcrun", "otool", "-tV", "-p", "_rat_gate", program)
        call = int(re.search(r"^([0-9a-f]+)\tbl\t.*stub for: _getpid", listing, re.M)[1], 16)
        word = 0x94000000 | ((by_name["_getppid"] - call) // 4 & 0x3FFFFFF)
        print("control:", refused(gate, patched(program, folder / "gate", call, word)))
