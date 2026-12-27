#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run a program with 4096 and with 8192 bytes of thread locals through both Mac writers.

Each thread adds to its own copy and reads it back. The program exits with 7 only
if a new thread starts from the initial value and the main thread keeps its own.
"""
import argparse
from pathlib import Path
import struct
import tempfile

import boundary

SOURCE = boundary.ROOT / "macos/native/tls.rt"
SIZES = (4096, 8192)
LIBRARY = "core,os,access,heap,global,alloc,std"


def variables(elf):
    """The bytes that the image's writable segment takes in memory."""
    table, = struct.unpack_from("<Q", elf, 32)
    for i in range(struct.unpack_from("<H", elf, 56)[0]):
        kind, flags, _, _, _, _, memory, _ = struct.unpack_from("<IIQQQQQQ", elf, table + 56 * i)
        if kind == 1 and flags == 6:
            return memory
    raise ValueError("no writable segment")


def image(prefix, work, name, source):
    """What `rattle-mac` gives its linker: the compiler's own AArch64 executable."""
    (work / "main.rt").write_text(source)
    compiler, lib = prefix / "bin/rattle-bootstrap", prefix / "lib"
    common = ("--library-crates", LIBRARY, "--crate-name", "app")
    boundary.must(compiler, "object", *common, "--output", name + ".object", "--baseline",
                  "--interface", lib / "core.interface",
                  "--codegen-interface", lib / "core.codegen-interface",
                  "--interface", lib / "std.interface",
                  "--codegen-interface", lib / "std.codegen-interface", "main.rt", cwd=work)
    boundary.must(compiler, "link", *common, "--output", name + ".elf", "--unproved",
                  *(lib / (crate + ".object") for crate in LIBRARY.split(",")),
                  name + ".object", cwd=work)
    return work / (name + ".elf")


def exits(program, status):
    boundary.must("/usr/bin/codesign", "--verify", "--strict", program)
    result = boundary.run(program)
    if result.returncode != status:
        raise ValueError(f"{program.name} exited {result.returncode}, not {status}: "
                         f"{result.stderr.decode()[-500:]}")


def check(prefix):
    template = SOURCE.read_text()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        writer, linker = boundary.tools(prefix, work, boundary.SOURCE)
        sizes = {}
        for size in SIZES:
            elf = image(prefix, work, f"t{size}", template.replace("SIZE", str(size)))
            sizes[size] = variables(elf.read_bytes())
            mac, native = work / f"t{size}.mac", work / f"t{size}.native"
            if not boundary.assemble(writer, elf.read_bytes(), mac):
                raise ValueError(f"macos.rt refused the program with {size} bytes")
            boundary.must(linker, "--image", elf, "-o", native)
            exits(mac, 7)
            exits(native, 7)
            print(f"{size} bytes: status 7 from macos.rt and from the native linker, no fallback")
        if sizes[SIZES[1]] - sizes[SIZES[0]] < SIZES[1] - SIZES[0]:
            raise ValueError(f"the thread locals aren't in the image: {sizes}")
        # A main thread that got a fresh copy on its second use would give 7 here.
        wrong = template.replace("SIZE", str(SIZES[0])).replace("third == 5", "third == 7")
        elf = image(prefix, work, "control", wrong)
        boundary.must(linker, "--image", elf, "-o", work / "control")
        exits(work / "control", 1)
        print("PASS both sizes; control: expecting a fresh copy on the second use exits 1")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="an installed kit, for its compiler and library")
    args = parser.parse_args()
    try:
        check(args.prefix.resolve())
    except (ValueError, OSError) as error:
        parser.exit(1, f"thread locals: {error}\n")


if __name__ == "__main__":
    main()
