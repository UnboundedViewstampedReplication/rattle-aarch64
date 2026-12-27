#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a signed development CLI from a trusted local hosted Linux ARM64 build."""
import argparse
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile

import layout
import native
from native import MAC, handoff, macho, run

sys.path.insert(0, str(MAC / "optimizer"))
import mir_replay
import validate


@dataclass(frozen=True)
class Guest:
    image: bytes
    fixed: bytes
    jumps: dict
    program: int
    table: int
    loads: tuple
    text_size: int
    calls: tuple


def sections(data, header):
    if header[11] != layout.SECTION.size or header[13] >= header[12]:
        raise ValueError("invalid ELF section headers")
    return list(layout.SECTION.iter_unpack(
        layout.span(data, header[6], header[12] * header[11])))


def loads(data, header):
    raw = layout.span(data, header[5], header[10] * header[9])
    return tuple(seg for seg in layout.SEGMENT.iter_unpack(raw) if seg[0] == 1)


def jump(code):
    # table.rt emits ADRP/LDR/BR. Static linkers can relax this to
    # ADRP/ADD/BR or NOP/ADR/BR. The scratch register is always x16.
    a, b, c = struct.unpack("<III", code)
    if c != 0xd61f0200 or not (
            (a == 0xd503201f and b & 0x9f00001f == 0x10000010) or
            (a & 0x9f00001f == 0x90000010 and b & 0xffc003ff in (0x91000210, 0xf9400210))):
        raise ValueError("unrecognized import jump")


def slots(fixed):
    if fixed[:24] != layout.MAIN[:24] or len(fixed) > layout.PAGE:
        raise ValueError("expected the executable import table")
    at, jumps = len(layout.MAIN), {}
    while at < len(fixed):
        if fixed[at] != 0xf4:
            raise ValueError("unexpected export or malformed import")
        end = fixed.index(0, at)
        name = fixed[at+1:end].decode("ascii")
        start = (end + 8) & -8
        if (name in jumps or any(fixed[end:start])
                or (name not in layout.LIBC and not re.fullmatch(layout.NAME, name))):
            raise ValueError("unknown or repeated hosted import")
        jump(layout.span(fixed, start, 12))
        jumps[name] = start
        at = start + 12
    if not layout.LIBC < jumps.keys():
        raise ValueError("missing runtime or AnTT slots")
    return jumps


def check_stub(code, address, distance):
    # hosted/src/routines.rt::stub loads the guest origin, subtracts a
    # constant in x17 and jumps to a particular import below the guest.
    if len(code) != 24:
        raise ValueError("unexpected guest stub size")
    adrp, add, lo, hi, sub, br = struct.unpack("<6I", code)
    pages = ((adrp >> 29) & 3) | (((adrp >> 5) & 0x7ffff) << 2)
    pages = (pages ^ 0x100000) - 0x100000
    delta = ((lo >> 5) & 65535) | (((hi >> 5) & 65535) << 16)
    if (adrp & 0x9f00001f != 0x90000010 or (address & -4096) + pages*4096 != 0
            or add != 0x91000210 or lo & 0xffe0001f != 0xd2800011
            or hi & 0xffe0001f != 0xf2a00011 or sub != 0xcb110210
            or br != 0xd61f0200 or distance != delta):
        raise ValueError("guest stub does not reach the recorded slot")


def code_sites(image, text, entry, jumps, distance):
    # Skip in-section recipe data, exactly as compiler/cli/src/macos.rt does.
    seen, calls = set(), []
    last = text[3]
    has_entry = False
    for name, addr, size, offset in validate._functions(image):
        if (size % 4 or addr % 4 or addr < last or addr + size > text[3] + text[5]
                or offset != text[4] + addr - text[3]):
            raise ValueError("invalid guest function range")
        last = addr + size
        has_entry |= addr == entry
        code = memoryview(image)[offset:offset+size]
        if name in jumps:
            if name in seen:
                raise ValueError("duplicate guest import stub")
            check_stub(code, addr, distance - jumps[name])
            seen.add(name)
        for i, (word,) in enumerate(struct.iter_unpack("<I", code)):
            if word & 0xffe0001f == 0xd4000001:
                calls.append(addr - text[3] + i*4)
    if seen != jumps.keys() or not has_entry or not calls:
        raise ValueError("incomplete guest symbols or system calls")
    return tuple(calls)


def extract(data):
    h = layout.header(data, 2)
    rows = sections(data, h)
    names = layout.span(data, *rows[h[13]][4:6])
    table, = [r for r in rows if names.startswith(b".rattle.imports\0", r[0])]
    outer = loads(data, h)
    if (table[1:3] != (1, 6) or table[3] % 8 or not any(
            s[1] == 5 and 0 <= table[4]-s[2] == table[3]-s[3] <= s[5]-table[5]
            for s in outer[:-3])):
        raise ValueError("invalid hosted table placement")
    fixed = layout.span(data, *table[4:6])
    jumps = slots(fixed)
    ro, rx, rw = outer[-3:]
    offset, base = ro[2:4]
    inner = layout.header(memoryview(data)[offset:], 3)
    image = layout.span(data, offset, inner[6] + inner[11]*inner[12])
    segments = loads(image, inner)
    if ([s[1] for s in segments] != [4, 5, 6] or segments[0][3] != 0
            or any(s[3] != s[2] or s[5] > s[6] or s[2]+s[5] > len(image)
                   for s in segments)):
        raise ValueError("unexpected inner ELF segment layout")
    for s, linked in zip(segments, (ro, rx, rw)):
        if (s[1] != linked[1] or s[2]+offset != linked[2]
                or s[3]+base != linked[3] or s[5:] != linked[5:]):
            raise ValueError("host and guest segment addresses differ")
    text, = [r for r in sections(image, inner) if r[1:3] == (1, 6)]
    if (text[3:5] != (rx[3]-base, rx[2]-offset) or text[5] > rx[5]
            or text[5] % 4 or not text[3] <= inner[4] < text[3]+text[5]):
        raise ValueError("invalid guest text")
    if table[3]+24+struct.unpack_from("<Q", fixed, 24)[0] != base+inner[4]:
        raise ValueError("hosted main does not reach the guest entry")
    # Keep only the original table-to-program displacement. The unused
    # prefix gives layout.bridge room for its five-instruction argv setup.
    origin = (table[3] - 20) & -layout.PAGE
    start, program = table[3]-origin, base-origin
    if (program % layout.PAGE or start+len(fixed) > program
            or program > 128*1024*1024 or rw[3]-base+rw[6] > macho.LIMIT):
        raise ValueError("unsupported guest geometry")
    calls = code_sites(image, text, inner[4], jumps, program-start)
    if text[5]+len(calls)*40 > rx[5]:
        raise ValueError("no room for the system call stubs")
    return Guest(image, fixed, jumps, program, start, segments, text[5], calls)


def verify_linked(guest, output):
    files = {}
    segments, _ = macho.layout(output, 2, file_ranges=files)
    origin, span, prot = segments["__RIMPORT"]
    if (span, prot) != (guest.program, 5):
        raise ValueError("import capacity differs")
    with output.open("rb") as f:
        def read(name, at, n):
            offset, available = files[name]
            if at + n > available:
                raise ValueError("missing bytes in segment")
            f.seek(offset + at)
            data = f.read(n)
            if len(data) != n:
                raise ValueError("truncated Mach-O")
            return data

        for name, s, rights in zip(("__RRO", "__RTEXT", "__RDATA"), guest.loads, (1, 5, 3)):
            addr, capacity, prot = segments[name]
            if addr != origin+guest.program+s[3] or capacity < s[6] or prot != rights:
                raise ValueError(f"{name} placement or permissions changed")
            if name != "__RTEXT" and read(name, 0, s[5]) != guest.image[s[2]:s[2]+s[5]]:
                raise ValueError(f"{name} differs from the original guest")
        if read("__RIMPORT", guest.table, 32) != guest.fixed[:32]:
            raise ValueError("hosted main changed")
        for start in guest.jumps.values():
            jump(read("__RIMPORT", guest.table + start, 12))
        start = guest.loads[1][2]
        expected = bytearray(guest.image[start:start+guest.text_size])
        for i, offset in enumerate(guest.calls):
            delta = guest.text_size + i*40 - offset
            if not 0 < delta < 1 << 27:
                raise ValueError("system call stub out of branch range")
            struct.pack_into("<I", expected, offset, 0x14000000 | (delta >> 2))
        if read("__RTEXT", 0, guest.text_size) != expected:
            raise ValueError("guest text or system call branch differs")


@contextmanager
def geometry(guest):
    # The existing link driver reads both values from layout. Scope this
    # override to one link in this single-process command.
    previous = layout.PROGRAM, layout.TABLE
    layout.PROGRAM, layout.TABLE = guest.program, guest.table
    try:
        yield
    finally:
        layout.PROGRAM, layout.TABLE = previous


def snapshot(path, expected, target):
    if not re.fullmatch("[0-9a-f]{64}", expected) or path.is_symlink() or not path.is_file():
        raise ValueError("expected regular file and lowercase SHA-256")
    with path.open("rb") as source, target.open("xb") as dest:
        shutil.copyfileobj(source, dest)
    if handoff.digest(target) != expected:
        raise ValueError(f"untrusted input digest for {target.name}")
    return target


def check_library(library, functions):
    with library.open("rb") as f:
        if f.read(8) != b"!<arch>\n":
            raise ValueError("expected a standalone static archive")
    # Inspect the actual Darwin object symbols. Rust's embedded bitcode
    # can require a newer LLVM reader than the system nm.
    symbols = run("xcrun", "nm", "--no-llvm-bc", "-arch", "arm64", "-gUj", library,
                  stdout=subprocess.PIPE, text=True, timeout=120).stdout
    actual = Counter(s[1:] for s in symbols.splitlines() if s.startswith("_rattle_shim_"))
    if actual != Counter(functions.keys()):
        raise ValueError("static library shim symbols differ from the source")


def smoke(cli, work):
    usage = run(cli, "--help", cwd=work, stdout=subprocess.PIPE, timeout=60).stdout
    if not all(word in usage for word in (b"theorem ROOT", b"logic ", b"contracts ROOT")):
        raise ValueError("missing full CLI usage")
    interface = work / "core.interface"
    source = MAC.parent / "rattle/library/core/src/lib.rt"
    run(cli, "interface", "--crate-name", "core", "--library-crates", native.build.LIBS,
        "--output", interface, source, cwd=work, timeout=300)
    if not interface.is_file() or interface.is_symlink():
        raise ValueError("no core interface")
    with interface.open("rb") as f:
        header = f.readline(1024).split()
        size = f.read(8)
        if (len(header) != 3 or header[0] != b"rattle" or header[2] != b"interface"
                or len(size) != 8 or f.tell()+int.from_bytes(size, "little") >= interface.stat().st_size):
            raise ValueError("invalid core interface")
    return handoff.digest(interface)


def assemble(args):
    native.build.require_mac()
    output = args.output.absolute()
    if os.path.lexists(output):
        raise ValueError("choose a new output file")
    if bool(args.staticlib) != bool(args.staticlib_sha256):
        raise ValueError("supply both --staticlib and --staticlib-sha256")
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp).resolve()
        source = snapshot(args.cli, args.cli_sha256, work / "linux.elf")
        shims = snapshot(args.shims, args.shims_sha256, work / "antt.shims")
        guest = extract(source.read_bytes())
        functions = layout.abi(shims.read_text())
        if set(functions) != guest.jumps.keys() - layout.LIBC:
            raise ValueError("shim source and hosted imports differ")
        if args.staticlib:
            library = snapshot(args.staticlib, args.staticlib_sha256, work / "host.a")
            rust = {"source": "supplied"}
        else:
            cargo = work / "rust"
            cargo.mkdir()
            library, rust = native.archive(MAC.parent, shims, cargo)
        check_library(library, functions)
        writer = mir_replay.translator(work)
        inner = work / "inner.elf"
        inner.write_bytes(guest.image)
        assembly = work / "inner.s"
        run(work / "translator", inner, assembly, cwd=work, timeout=180)
        with geometry(guest):
            imports = layout.bridge(guest.fixed, guest.jumps, functions)
            cli = native.link(work, assembly, imports, library, args.linker)
        verify_linked(guest, cli)
        digest = handoff.digest(cli)
        core = smoke(cli, work)
        run("/usr/bin/codesign", "--verify", "--strict", cli)
        if cli.is_symlink() or handoff.digest(cli) != digest:
            raise ValueError("compiler changed during smoke checks")
        report = {"cli_sha256": digest, "linux_sha256": args.cli_sha256,
                  "shims_sha256": args.shims_sha256, "staticlib_sha256": handoff.digest(library),
                  "guest_sha256": hashlib.sha256(guest.image).hexdigest(),
                  "writer_source_sha256": writer, "core_interface_sha256": core, "rust": rust,
                  "linker": args.linker, "imports": len(guest.jumps), "syscalls": len(guest.calls)}
        os.link(cli, output)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cli", type=Path)
    parser.add_argument("shims", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cli-sha256", required=True)
    parser.add_argument("--shims-sha256", required=True)
    parser.add_argument("--staticlib", type=Path)
    parser.add_argument("--staticlib-sha256")
    parser.add_argument("--linker", choices=("lld", "apple"), default="lld")
    try:
        print(json.dumps(assemble(parser.parse_args()), indent=2, sort_keys=True))
    except (ValueError, KeyError, IndexError, OSError, struct.error,
            subprocess.SubprocessError) as error:
        parser.exit(1, f"archive: {error}\n")


if __name__ == "__main__":
    main()
