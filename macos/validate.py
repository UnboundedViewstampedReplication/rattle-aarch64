#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare selected guest functions between a Linux ARM64 ELF and its linked Mac image."""
import argparse
import mmap
from pathlib import Path
import struct

import macho


def _span(data, offset, length):
    if offset < 0 or length < 0 or length > len(data) - offset:
        raise ValueError(f"invalid file range {offset}+{length}")
    return data[offset:offset+length]


def _functions(data):
    header = _span(data, 0, 64)
    if header[:6] != b"\x7fELF\x02\x01" or struct.unpack_from("<HH", header, 16) != (3, 183):
        raise ValueError("expected an AArch64 little-endian PIE")
    offset, = struct.unpack_from("<Q", header, 40)
    stride, n = struct.unpack_from("<HH", header, 58)
    if stride != 64 or n == 0:
        raise ValueError("expected a section table")
    table = [struct.unpack("<IIQQQQIIQQ", _span(data, offset + i*stride, 64))
             for i in range(n)]
    for _, kind, _, _, start, size, strings, _, _, step in table:
        if kind != 2:  # SHT_SYMTAB
            continue
        if step != 24 or size % step or strings >= n or table[strings][1] != 3:
            raise ValueError("invalid symbol table")
        names = _span(data, *table[strings][4:6])
        for pos in range(start, start+size, step):
            name, info, _, index, va, length = struct.unpack("<IBBHQQ", _span(data, pos, step))
            if info & 15 != 2 or not index or not length:
                continue
            if index >= n or not name or name >= len(names):
                raise ValueError("invalid function symbol")
            end = names.find(b"\0", name)
            if end <= name:
                raise ValueError("invalid function name")
            label = names[name:end].decode()
            _, kind, flags, base, fileoff, limit = table[index][:6]
            if kind != 1 or flags & 6 != 6 or va < base or va+length > base+limit:
                raise ValueError(f"{label} lies outside executable code")
            at = fileoff + va - base
            if at + length > len(data):
                raise ValueError(f"{label} lies outside the file")
            yield label, va, length, at


def symbols(elf_path):
    with Path(elf_path).open("rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
        return [(name, va, size) for name, va, size, _ in _functions(data)]


def check(elf_path, macho_path, names):
    """Return file offsets only after every requested function matches exactly."""
    labels = set(names)
    if not labels or len(labels) != len(names):
        raise ValueError("select distinct function names")
    offsets = {}
    files = {}
    segments, sections = macho.layout(Path(macho_path), 2, file_ranges=files)
    key = ("__RTEXT", "__text")
    if "__RRO" not in segments or key not in sections or segments["__RTEXT"][2] != 5:
        raise ValueError("missing executable guest image")
    anchor = segments["__RRO"][0]
    text, capacity, _ = sections[key]
    vaddr, extent, _ = segments["__RTEXT"]
    fileoff, available = files["__RTEXT"]
    with Path(elf_path).open("rb") as src, Path(macho_path).open("rb") as dst, \
            mmap.mmap(src.fileno(), 0, access=mmap.ACCESS_READ) as linux:
        for name, address, size, at in _functions(linux):
            if name not in labels:
                continue
            if name in offsets:
                raise ValueError(f"ambiguous name {name}")
            pos = anchor + address
            if (size % 4 or pos % 4 or pos < text or pos + size > text + capacity
                    or pos < vaddr or pos + size > vaddr + min(extent, available)):
                raise ValueError(f"{name} outside guest text")
            offset = fileoff + pos - vaddr
            dst.seek(offset)
            for i in range(0, size, 65536):
                want = _span(linux, at+i, min(65536, size-i))
                got = dst.read(len(want))
                if len(got) != len(want):
                    raise ValueError(f"{name} truncated in Mac image")
                for j, (word,) in enumerate(struct.iter_unpack("<I", want)):
                    if word & 0xffe0001f == 0xd4000001:
                        raise ValueError(f"{name} has a rewritten system call, cannot compare verbatim")
                    if word != struct.unpack_from("<I", got, j*4)[0]:
                        raise ValueError(f"{name}+0x{i + j*4:x} differs in Mac image")
            offsets[name] = offset
    missing = labels - offsets.keys()
    if missing:
        raise ValueError("missing function: " + ", ".join(sorted(missing)))
    return offsets


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("elf", type=Path)
    parser.add_argument("image", nargs="?", type=Path)
    parser.add_argument("functions", nargs="*")
    args = parser.parse_args()
    try:
        if args.image is None:
            for name, addr, size in symbols(args.elf):
                print(f"{addr:#x} {size:6} {name}")
        else:
            for name, offset in check(args.elf, args.image, args.functions).items():
                print(f"PASS {name} at file offset {offset:#x}")
    except (OSError, ValueError) as error:
        parser.exit(1, f"validate: {error}\n")


if __name__ == "__main__":
    main()
