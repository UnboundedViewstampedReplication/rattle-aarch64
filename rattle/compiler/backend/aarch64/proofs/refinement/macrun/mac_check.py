#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
"""mac_check.py PROGRAM.elf PROGRAM.s: on a Mac, compare with what `specs/Trusted.antt` asks.

PROGRAM.elf is the linked file and PROGRAM.s what `--target aarch64-macos` wrote of the same program.
First the Mach-O that `link.sh` makes of PROGRAM.s against the linked file. Then the launch: the same
`shim.c` and `gate.s` run `mac_probe.s`, which writes out what it finds."""
import argparse
import hashlib
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[5]
LINK = ROOT / "compiler/backend/aarch64/macos/link.sh"
sys.path[:0] = [str(ROOT.parent / "macos/smoke")]
import smoke  # noqa: E402  (it puts `macos/` on the path too)
import macho  # noqa: E402


def require(test, what):
    if not test:
        sys.exit(f"mac_check: {what}")


def loads(elf):
    """The linked file's three loaded segments: place in the file, address, bytes there, bytes mapped."""
    data = elf.read_bytes()
    table, = struct.unpack_from("<Q", data, 32)
    size, count = struct.unpack_from("<HH", data, 54)
    rows = [struct.unpack_from("<IIQQQQQQ", data, table + size * i) for i in range(count)]
    return data, [(row[2], row[3], row[5], row[6]) for row in rows if row[0] == 1]


def word(data, at):
    return struct.unpack_from("<I", data, at)[0]


def signed(value, bits):
    return value - (value >> bits - 1 << bits)


def place(program, address):
    """The place in the Mach-O file of what it maps at `address`."""
    files = {}
    segments, _ = macho.layout(program, 2, file_ranges=files)
    for name, (base, size, _) in segments.items():
        if base <= address < base + size and name != "__PAGEZERO":
            return files[name][0] + address - base
    require(False, f"nothing is at {address:#x}")


def stubs_return(program, image, address, site):
    """The stub at `address` sends the gate back to the word after `site`."""
    at = place(program, address)
    for i in range(4, 12):
        first, second = word(image, at + 4 * i), word(image, at + 4 * i + 4)
        if first & 0x9F00001F == 0x90000011 and second & 0xFFC003FF == 0x91000231:
            pages = signed((first >> 5 & 0x7FFFF) << 2 | first >> 29 & 3, 21)
            here = address + 4 * i
            return (here & ~4095) + (pages << 12) + (second >> 10 & 0xFFF) == site + 4
    return False


def image_is_linked(elf, program):
    data, segments = loads(elf)
    image = program.read_bytes()
    files = {}
    ranges, _ = macho.layout(program, 2, file_ranges=files)
    base = ranges["__RRO"][0]
    for name, (at, address, held, _) in zip(("__RRO", "__RTEXT", "__RDATA"), segments):
        require(ranges[name][0] == base + address, f"{name} is at another address")
        ours, theirs = data[at:at + held], image[files[name][0]:files[name][0] + held]
        require(len(theirs) == held, f"{name} is cut short")
        rest = image[files[name][0] + held:files[name][0] + files[name][1]]
        require(name == "__RTEXT" or not any(rest), f"{name} has more than the linked file")
        if name != "__RTEXT":
            require(ours == theirs, f"{name} differs from the linked file")
    calls = smoke.rewritten(elf, program)  # the code: only an `svc` differs, by a branch
    text = segments[1]
    start, size, at = smoke.text_section(elf)
    require((start, at) == (text[1], text[0]), "the code section doesn't start its segment")
    # After the code the linked file has zeros. The Mach-O has the stubs there.
    require(not any(data[at + size:at + text[2]]), "the linked file has something after its code")
    _, sections = macho.layout(program, 2)
    held_there = sections.get(("__TEXT", "__rat_stubs"), (0, 0, 0))
    shim = range(held_there[0], held_there[0] + held_there[1])  # where stubs that don't fit go
    seen = 0
    for i in range(size // 4):
        old, new = word(data, text[0] + 4 * i), word(image, files["__RTEXT"][0] + 4 * i)
        if old != new:
            site = base + text[1] + 4 * i
            target = site + 4 * signed(new & 0x3FFFFFF, 26)
            require(target >= base + start + size and target < base + text[1] + text[2] or target in shim,
                    f"the branch at {site:#x} doesn't go to a stub's place")
            require(stubs_return(program, image, target, site), f"the stub of the call at {site:#x} goes elsewhere")
            seen += 1
    require(seen == calls, "the two counts of calls differ")
    smoke.reserved(elf, program)  # no instruction names x18
    return calls


def launch(flags, work, expected_env, broken):
    source = work / "probe.s"
    source.write_text(flags + (HERE / "mac_probe.s").read_text())
    probe = work / "probe"
    subprocess.run(["sh", str(LINK), str(source), str(probe)], check=True, timeout=120)
    arguments, env = [str(probe), "one", "two words"], {"A": "1", "B": "two"}
    out = subprocess.run(arguments, env=env, capture_output=True, check=True, timeout=10).stdout
    require(len(out) == 32 + 8192, "the probe wrote too little")
    pc, sp, base, probed = struct.unpack_from("<4Q", out)
    block = out[32:]

    def at(address):
        require(sp <= address < sp + len(block), "a pointer leaves the block")
        return address - sp

    def string(address):
        return block[at(address):block.index(0, at(address))].decode()

    def quad(i):
        return struct.unpack_from("<Q", block, 8 * i)[0]

    env_wanted = [f"{k}={v}" for k, v in (expected_env or env).items()]
    argc = quad(0)
    pointers = [quad(1 + i) for i in range(argc)]
    envp, i = [], argc + 2
    while quad(i):
        envp.append(quad(i))
        i += 1
    words = i + 3
    strings, end = [], pointers[0]
    for pointer in pointers + envp:
        require(pointer == end, "the strings aren't one after another")
        strings.append(string(pointer))
        end = pointer + len(strings[-1].encode()) + 1
    path = string(end)
    end += len(path.encode()) + 1
    top = (end // 4096 + 1) * 4096
    link = dict(zip(("__RRO", "__RTEXT"), [int(f.split(",")[-1], 16) for f in flags.split() if "segaddr" in f]))
    checks = {
        "sp": sp % 16 == 0,
        "argc": argc == len(arguments) + broken,
        "argv": strings[:argc] == arguments,
        "argv end": quad(argc + 1) == 0,
        "envp": sorted(strings[argc:]) == sorted(env_wanted),
        "auxv": quad(i + 1) == 0 and quad(i + 2) == 0,
        "path": path == arguments[0],
        "block below strings": sp + 8 * words <= pointers[0],
        "strings near the top": end < top <= end + 9216,
        "pc": pc - base == entry_offset(probe, link["__RRO"]),  # dyld may move the image
        "base": base % 16384 == 0 and 4096 <= base < 2**47,
        "addresses": 2**32 < sp < top < 2**47,
        "stack": probed == sp,
    }
    failed = [name for name, held in checks.items() if not held]
    require(not failed, f"the launch differs: {', '.join(failed)}")
    return len(checks)


def entry_offset(probe, linked_at):
    """How far after `_rat_image` the start routine is, as `_rat_entry` says it in the file."""
    _, sections = macho.layout(probe, 2)
    held, = struct.unpack_from("<Q", probe.read_bytes(), place(probe, next(
        v[0] for k, v in sections.items() if k in (("__DATA", "__const"), ("__DATA_CONST", "__const")))))
    held &= (1 << 36) - 1  # a rebase that dyld still has to make
    return held - linked_at if held >= linked_at else held - (linked_at - 2**32)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("elf", type=Path)
    parser.add_argument("assembly", type=Path)
    parser.add_argument("--plant", choices=("word", "field"), help="change one thing: the check has to fail")
    args = parser.parse_args()
    flags = "".join(line + "\n" for line in args.assembly.read_text().split("\n")[:2])
    require("// link:" in flags, "no link line in the assembly")
    work = Path(tempfile.mkdtemp(prefix="mac_check."))
    elf = args.elf.resolve()
    if args.plant == "word":
        data, segments = loads(elf)
        place = segments[1][0]
        while word(data, place) == 0xD4000001:
            place += 4
        elf = work / "planted.elf"
        elf.write_bytes(data[:place] + struct.pack("<I", word(data, place) ^ 1) + data[place + 4:])
    program = work / "program"
    subprocess.run(["sh", str(LINK), str(args.assembly.resolve()), str(program)], check=True, timeout=300)
    calls = image_is_linked(elf, program)
    fields = launch(flags, work, None, 1 if args.plant == "field" else 0)
    for name, path in (("elf", args.elf), ("assembly", args.assembly)):
        print(name, hashlib.sha256(path.read_bytes()).hexdigest())
    print(f"mac_check: the image is the linked words but {calls} calls; the launch passes {fields} checks")


if __name__ == "__main__":
    main()
