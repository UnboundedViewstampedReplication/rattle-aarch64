#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Sweep the space between the code and the variables through both Mac writers.

A small guest writes a line and exits with 7. Its code ends a chosen number of
bytes before the writable segment, from none to more than its system call stubs
need. Each image goes through macos.rt, compiled by Rattle and linked by
link.sh, and through the native linker. Every program is verified and run.
"""
import argparse
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import unproved  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
PAGE = 0x4000
RX, RW = PAGE, 2 * PAGE
STUB = 40
SOURCE = ROOT / "rattle/compiler/cli/src/macos.rt"
RUNTIME = ROOT / "rattle/compiler/backend/aarch64/macos"
MESSAGE = b"ok\n"


def guest(gap, writes=1):
    """An image as `link` writes it, with `writes` calls of write and one of exit."""
    end = RW - gap
    code = [0xd2800020, None, 0xd2800062, 0xd2800808, 0xd4000001]
    code += [0xd2800020, None, 0xd2800002, 0xd4000001] * (writes - 1)
    code += [0xd28000e0, 0xd2800bc8, 0xd4000001]
    start = end - 4 * len(code)
    if start < RX:
        raise ValueError("code does not fit")
    message = 0x200
    for i, word in enumerate(code):
        if word is None:
            off = message - (start + 4 * i)
            code[i] = 0x10000001 | (off & 3) << 29 | (off >> 2 & 0x7ffff) << 5
    text = struct.pack("<I", 0xd503201f) * ((start - RX) // 4) + struct.pack(f"<{len(code)}I", *code)
    # The entry is the only function, a slide of nops into the calls.
    symbol = struct.pack("<IBBHQQ", 0, 0x12, 0, 1, RX, len(text))
    rw_off = RX + max(PAGE, (len(text) + 7) & -8)
    symbols = rw_off + 0x1000
    sections = symbols + len(symbol)
    head = struct.pack("<16sHHIQQQIHHHHHH", b"\x7fELF\2\1\1", 3, 183, 1, RX, 64,
                       sections, 0, 64, 56, 3, 64, 3, 0)
    loads = b"".join(struct.pack("<IIQQQQQQ", 1, flags, off, at, at, size, size, PAGE)
                     for flags, off, at, size in ((4, 0, 0, message + 16), (5, RX, RX, len(text)),
                                                  (6, rw_off, RW, 0x1000)))
    table = bytes(64)
    table += struct.pack("<IIQQQQIIQQ", 0, 1, 6, RX, RX, len(text), 0, 0, 4, 0)
    table += struct.pack("<IIQQQQIIQQ", 0, 2, 0, 0, symbols, len(symbol), 0, 0, 8, 24)
    image = bytearray(sections + len(table))
    for at, data in ((0, head + loads), (message, MESSAGE), (RX, text), (symbols, symbol),
                     (sections, table)):
        image[at:at + len(data)] = data
    return bytes(image)


def run(*command, **options):
    return subprocess.run([str(c) for c in command], capture_output=True, timeout=600, **options)


def must(*command, **options):
    result = run(*command, **options)
    if result.returncode:
        raise ValueError(f"{Path(str(command[0])).name} failed: {result.stderr.decode()[-2000:]}")
    return result


def tools(prefix, work, source):
    """The writer as a Rattle program, and the native linker, both from this checkout."""
    text, marker, _ = source.read_text().partition("/// Replaces the AArch64 Linux executable")
    if not marker:
        raise ValueError("unrecognized writer source")
    (work / "macos.rt").write_text(text)
    (work / "tool.rt").write_text((RUNTIME / "tool.rt").read_text())
    (work / "writer.crates").write_text("macwriter tool.rt std\n")
    must(prefix / "bin/rattle-mac", work / "writer.crates", "-o", work / "macwriter",
         *unproved.words(prefix), cwd=work)
    (work / "prefix/bin").mkdir(parents=True)
    (work / "prefix/bin/rattle-bootstrap").symlink_to(prefix / "bin/rattle-bootstrap")
    (work / "prefix/lib").symlink_to(prefix / "lib")
    must("/bin/sh", ROOT / "macos/native/build.sh", work / "prefix")
    return work / "macwriter", work / "prefix/bin/rattle-native"


def checked(program, separate, segment):
    must("/usr/bin/codesign", "--verify", "--strict", program)
    if (segment in must("/usr/bin/otool", "-l", program).stdout.decode()) != separate:
        raise ValueError(f"{program.name}: the stubs are not where the rule puts them")
    result = run(program)
    if (result.returncode, result.stdout) != (7, MESSAGE):
        raise ValueError(f"{program.name}: status {result.returncode}, output {result.stdout!r}")


def assemble(writer, image, output):
    result = run(writer, input=image)
    if result.returncode:
        return False
    asm = output.with_suffix(".s")
    asm.write_bytes(result.stdout)
    must("/bin/sh", RUNTIME / "link.sh", asm, output)
    asm.unlink()
    return True


def check(prefix, source):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        writer, linker = tools(prefix, work, source)
        # Two calls need 80 bytes. 501 calls need more than one page.
        cases = [(gap, 1) for gap in range(0, 2 * STUB + 17, 4)] + [(0, 500), (2 * STUB, 500)]
        refused, apart = [], 0
        for gap, writes in cases:
            image, name = guest(gap, writes), f"{writes}-{gap}"
            separate = gap < (writes + 1) * STUB
            apart += separate
            elf, mac, native = work / (name + ".elf"), work / (name + ".mac"), work / (name + ".native")
            elf.write_bytes(image)
            if assemble(writer, image, mac):
                checked(mac, separate, "__rat_stubs")
                mac.unlink()
            else:
                refused.append(name)
            must(linker, "--image", elf, "-o", native)
            checked(native, separate, "__RSTUBS")
            native.unlink()
        if refused:
            raise ValueError(f"the writer refused {len(refused)} of {len(cases)} layouts: {refused}")
        # Code that reaches into the variables is no layout at all.
        bad = work / "overlap.elf"
        image = bytearray(guest(0))
        struct.pack_into("<Q", image, 64 + 56 + 32, PAGE + 4)
        struct.pack_into("<Q", image, 64 + 56 + 40, PAGE + 4)
        section = struct.unpack_from("<Q", image, 40)[0] + 64
        struct.pack_into("<Q", image, section + 32, PAGE + 4)
        bad.write_bytes(image)
        if run(writer, input=bytes(image)).returncode != 1:
            raise ValueError("the writer accepted code inside the variables")
        result = run(linker, "--image", bad, "-o", work / "overlap")
        if not result.returncode or (work / "overlap").exists():
            raise ValueError("the native linker accepted code inside the variables")
        print(f"PASS {len(cases)} layouts through both writers, {apart} with separate stubs; "
              "overlapping code refused by both")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="an installed kit, for its compiler and library")
    parser.add_argument("--writer-source", type=Path, default=SOURCE,
                        help="another macos.rt, to see an older writer refuse")
    args = parser.parse_args()
    try:
        check(args.prefix.resolve(), args.writer_source.resolve())
    except (ValueError, OSError) as error:
        parser.exit(1, f"boundary: {error}\n")


if __name__ == "__main__":
    main()
