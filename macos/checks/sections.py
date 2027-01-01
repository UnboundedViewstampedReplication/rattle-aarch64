#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check which section each symbol of a Mac program names, around zero-length statics.

  python3 -B macos/checks/sections.py KIT/bin/rattle-host

Builds sections.rs with each code generator, once for Linux and once for the
Mac, and links the Mac image with each linker. The link must print nothing.
Every symbol has to name a section that holds its address. The running program
gives the address of each static, which has to be in the section that the Linux
file has it in. rustc builds the same source for comparison. If the kit has
rattle-native, that builds it too. Every build compiles the library again.
"""
import argparse
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import cross
import macho as objects

SOURCE = HERE / "sections.rs"
HEADER = "__mh_execute_header"
# Where macos.rt puts each loaded section of the Linux file.
PLACES = {".rodata": ("__RRO", "__const"), ".text": ("__RTEXT", "__text"),
          ".data": ("__RDATA", "__data"), ".bss": ("__RDATA", "__bss")}
STATICS = {".rodata": ("FIRST", "NO_BYTES", "NO_WORDS", "NO_NAMES", "UNIT", "WIDE", "LAST"),
           ".data": ("STARTED",), ".bss": ("BEFORE", "NO_COUNTS", "AFTER")}
NAMED = ("FIRST", "LAST", "STARTED", "BEFORE", "AFTER")


class Section(NamedTuple):
    segment: str
    name: str
    address: int
    size: int

    def holds(self, address, size=0):
        # An empty item can be at the very end.
        return self.address <= address and address + size <= self.address + self.size


class Symbol(NamedTuple):
    name: str
    index: int
    address: int
    size: int = 0


def text(data):
    return data.split(b"\0", 1)[0].decode()


def macho(path):
    """The sections of a Mach-O file in order, and the symbols that name one of them."""
    data = path.read_bytes()
    magic, _, _, _, count, size = struct.unpack_from("<6I", data)
    if magic != 0xfeedfacf or 32 + size > len(data):
        raise ValueError("expected a 64-bit Mach-O file")
    sections, symbols, table, base = [], [], None, None
    at = 32
    for _ in range(count):
        command, length = struct.unpack_from("<II", data, at)
        if length < 8 or at + length > 32 + size:
            raise ValueError("invalid load command")
        if command == 0x19:  # LC_SEGMENT_64
            if text(data[at+8:at+24]) == "__TEXT":
                base, = struct.unpack_from("<Q", data, at + 24)
            for n in range(struct.unpack_from("<I", data, at + 64)[0]):
                name, segment, address, span = struct.unpack_from("<16s16sQQ", data, at + 72 + 80*n)
                sections.append(Section(text(segment), text(name), address, span))
        elif command == 2:  # LC_SYMTAB
            if table:
                raise ValueError("two symbol tables")
            table = struct.unpack_from("<4I", data, at + 8)
        at += length
    if not table or not table[1]:
        raise ValueError("no symbols")
    start, count, names, _ = table
    for n in range(count):
        name, kind, index, _, address = struct.unpack_from("<IBBHQ", data, start + 16*n)
        if kind & 0xe0:  # A debugger's entry.
            continue
        symbol = Symbol(text(data[names+name:data.index(b"\0", names + name) + 1]), index, address)
        if kind & 0xe != 0xe:  # Not N_SECT.
            if index:
                raise ValueError(f"{symbol.name} has no section but names {index}")
            continue
        if not 1 <= index <= len(sections):
            raise ValueError(f"{symbol.name} names section {index} of {len(sections)}")
        # The linker puts this one in the first section, which follows the header.
        if symbol.name == HEADER and address == base:
            continue
        if not sections[index-1].holds(address):
            raise ValueError(f"{symbol.name} at {address:#x} is outside of {sections[index-1]}")
        symbols.append(symbol)
    return sections, symbols


def elf(path):
    """The same for a Linux file that Rattle's linker wrote."""
    data = path.read_bytes()
    if data[:6] != b"\x7fELF\x02\x01":
        raise ValueError("expected an ELF file")
    start, = struct.unpack_from("<Q", data, 40)
    stride, count, names = struct.unpack_from("<3H", data, 58)
    headers = [struct.unpack_from("<IIQQQQII", data, start + stride*n) for n in range(count)]
    labels = headers[names][4]
    sections = [Section("", text(data[labels+h[0]:labels+h[0]+32]), h[3], h[5]) for h in headers]
    symbols = []
    for _, kind, _, _, offset, size, link, _ in headers:
        if kind != 2:  # SHT_SYMTAB
            continue
        for at in range(offset + 24, offset + size, 24):
            name, _, _, index, address, length = struct.unpack_from("<IBBHQQ", data, at)
            name += headers[link][4]
            symbol = Symbol(text(data[name:data.index(b"\0", name) + 1]), index, address, length)
            if not 1 <= index < count or not sections[index].holds(address, length):
                raise ValueError(f"{symbol} is outside of its section")
            symbols.append(symbol)
    if not symbols:
        raise ValueError("no symbols")
    return sections, symbols


def statics(output):
    """Split what sections.rs prints into its facts and the address of each static."""
    facts, places = [], {}
    for line in output.splitlines():
        words = line.split()
        if words[0] == "at":
            places[words[1]] = int(words[2], 16)
        else:
            facts.append(line)
    return facts, places


def run(command, **options):
    return subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          errors="replace", **options)


def quiet(command, **options):
    """Run a tool that has to succeed and print nothing."""
    result = run(command, **options)
    if result.returncode or result.stdout or result.stderr:
        raise ValueError(f"{command[0]} returned {result.returncode} and printed\n"
                         f"{result.stdout[-2000:]}{result.stderr[-4000:]}")


def linkers():
    # See link.sh for why macOS 15 has no Apple case.
    apple = int(platform.mac_ver()[0].split(".")[0]) > 15
    return ("lld", "apple") if apple else ("lld",)


def check(label, program, linux, expected):
    """The symbols of a linked program, and the statics of one run of it."""
    quiet(["codesign", "--verify", "--strict", program])
    sections, symbols = macho(program)
    result = run([program], timeout=60)
    if result.returncode or result.stderr:
        raise ValueError(f"{label} returned {result.returncode}: {result.stderr[-2000:]}")
    facts, places = statics(result.stdout)
    if facts != expected:
        raise ValueError(f"{label} printed {facts}, rustc's program {expected}")

    # The named statics give how far the program moved from the Linux file's addresses.
    kinds, names = elf(linux)
    listed = {it.name.rsplit("::", 1)[-1]: it.address for it in names if it.name.startswith("app::")}
    slides = {places[name] - listed[name] for name in NAMED}
    if len(slides) != 1:
        raise ValueError(f"{label} moved its statics apart")
    slide, = slides
    base, = [it.address for it in sections if it[:2] == ("__RRO", "__const")]
    sizes = {name: int(size) for name, size, *_ in map(str.split, facts[:len(places)])}
    for section, members in STATICS.items():
        for name in members:
            at, size = places[name] - slide, sizes[name]
            old = [it.name for it in kinds if it.name in PLACES and it.holds(at, size)]
            new = [it[:2] for it in sections if it.segment.startswith("__R") and it.holds(base + at, size)]
            # One of no bytes can also be at the end of the section before its own.
            if (section not in old or PLACES[section] not in new
                    or size and (len(old) != 1 or len(new) != 1)):
                raise ValueError(f"{label} has {name} at {at:#x} in {old} and {new}")
    empty = [it for it in sections if not it.size]
    print(f"{label}: {len(symbols)} symbols in {len(sections)} sections, {len(empty)} of them empty.",
          f"{sum(map(len, STATICS.values()))} statics in place", flush=True)


def build(command, output):
    result = run(command)
    if result.returncode or not output.is_file():
        raise ValueError(f"the compiler returned {result.returncode}: {result.stderr[-4000:]}")


def generators(args, source, work, expected):
    for mode in ("--baseline", "--quick", "-O3"):
        args.mode = mode
        image, linux = work / "image.s", work / "image.elf"
        command = [str(it) for it in cross.command(args, source, work)]
        build(command, image)
        command[command.index("aarch64-macos")] = "aarch64-linux"
        command[command.index(str(image))] = str(linux)
        build(command, linux)
        obj = work / "image.o"
        objects.build(image, obj, True)
        macho(obj)
        for linker in linkers():
            program = work / f"{linker}{mode}"
            quiet(["/bin/sh", cross.LINK, image, program],
                  env={**os.environ, "RATTLE_LINKER": linker})
            check(f"{mode} with {linker}", program, linux, expected)
        for path in (image, linux, obj):
            path.unlink()


def native(kit, source, work, expected):
    """rattle-native, whose linker resizes the sections of a program made in advance."""
    folder = work / "native"
    folder.mkdir()
    # The same steps as in native/main.c, to keep the Linux file that it reads.
    main = folder / "main.rt"
    shutil.copyfile(source, main)
    names = "core,os,access,heap,global,alloc,std"
    common = ["--crate-name", "app", "--library-crates", names]
    inputs = []
    for name in ("core", "std"):
        for kind in ("interface", "codegen-interface"):
            inputs += ["--" + kind, kit / f"lib/{name}.{kind}"]
    compiler = kit / "bin/rattle-bootstrap"
    obj, linux, program = folder / "app.object", folder / "app.elf", folder / "program"
    for command, output in (
            ([compiler, "object", *common, "--output", obj, "--baseline", *inputs, main], obj),
            ([compiler, "link", *common, "--output", linux, "--unproved",
              *(kit / f"lib/{name}.object" for name in names.split(",")), obj], linux)):
        build(command, output)
    quiet([kit / "bin/rattle-native", main, "-o", program])
    check("rattle-native", program, linux, expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("compiler", type=Path, help="hosted Rattle compiler for this Mac")
    parser.add_argument("--library", type=Path, help="matching library sources")
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    args.compiler, args.image = str(compiler), None
    with tempfile.TemporaryDirectory(prefix="rattle sections ") as tmp:
        work = Path(tmp).resolve()
        try:
            rust = work / "rust"
            quiet(["rustc", "--edition", "2024", "-C", "panic=abort", SOURCE, "-o", rust])
            expected, _ = statics(run([rust], check=True).stdout)
            source = work / "main.rt"
            source.write_text("#![dialect(Rust)]\n" + SOURCE.read_text())
            generators(args, source, work, expected)
            if (compiler.parent / "rattle-native").is_file():
                native(compiler.parent.parent, source, work, expected)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            parser.exit(1, f"sections: {error}\n")


if __name__ == "__main__":
    main()
