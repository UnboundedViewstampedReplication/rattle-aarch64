#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Self-link whole-program and separately compiled O3 executables.

The four crates of the mixed object example and the library are compiled at O3,
once as one object and once crate by crate. The native linker makes each program
from the compiler's executable. Apple's linker makes a control of the same
executable from the assembly of macos.rt. All builds are unproved.
"""
import argparse
import contextlib
from pathlib import Path
import shutil
import sys
import tempfile

import boundary

sys.path.insert(0, str(boundary.ROOT / "macos/hosted"))
import mixed

cross = mixed.cross


def objects(compiler, library):
    """An O3 object of each crate, compiled by itself, and one of the whole program."""
    work = compiler.work
    roots = {}
    for name, filename in mixed.SOURCES.items():
        roots[name] = work / filename
        shutil.copyfile(mixed.EXAMPLE / filename, roots[name])
    for name in mixed.GRAPH:
        roots.setdefault(name, library / name / "src/lib.rt")
    parts, built, separate = work / "parts", {}, {}
    parts.mkdir()
    for name in mixed.GRAPH:
        print(f"Building {name}", flush=True)
        compiler.front(name, roots[name], built, parts)
        separate[name] = compiler.optimized(name, built, parts / (name + ".o3"))
    whole = compiler.run("object", "app", parts / "whole.o3", *mixed.O3, "--whole-program",
                         *compiler.bodies("app", built))
    return separate, whole


def check(prefix):
    host, library = prefix / "bin/rattle-host", prefix / "share/rattle/library"
    with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
        work = Path(tmp).resolve()
        for name in ("tools", "out", "rustc"):
            (work / name).mkdir()
        writer, linker = boundary.tools(prefix, work / "tools", boundary.SOURCE)
        compiler = mixed.Compiler(host, work / "out")
        separate, whole = objects(compiler, library)
        sources = {n: mixed.EXAMPLE / f for n, f in mixed.SOURCES.items()}
        expected = mixed.observe(mixed.reference(work / "rustc", sources, "original"), mixed.SEEDS)

        for name, chosen in (("whole-program", [whole]), ("separate", list(separate.values()))):
            elf = compiler.run("link", "app", work / (name + ".elf"), "--unproved", *chosen)
            own, control = work / name, work / (name + ".apple")
            boundary.must(linker, "--image", elf, "-o", own)
            if not boundary.assemble(writer, elf.read_bytes(), control):
                raise ValueError(f"macos.rt refused {name}")
            for program in (own, control):
                boundary.must("/usr/bin/codesign", "--verify", "--strict", program)
                if mixed.observe(program, mixed.SEEDS) != expected:
                    raise ValueError(f"{program.name} disagrees with rustc")
            print(f"PASS {name}: self-linked and Apple-linked agree with rustc", flush=True)

        # A crate of the runtime's library that the program calls, left out of the link.
        without = [o for n, o in separate.items() if n != "os"]
        refusal = compiler.refuse("`os`", "link", "app", work / "without-os", "--unproved", *without)
        print(f"Refused without os: {refusal.splitlines()[0]}")
        # The linker itself refuses an executable whose entry isn't one of its functions.
        data = bytearray((work / "separate.elf").read_bytes())
        data[24:32] = (int.from_bytes(data[24:32], "little") + 4).to_bytes(8, "little")
        (work / "no-entry.elf").write_bytes(data)
        result = boundary.run(linker, "--image", work / "no-entry.elf", "-o", work / "no-entry")
        if not result.returncode or b"missing guest entry function" not in result.stderr \
                or (work / "no-entry").exists():
            raise ValueError(f"an entry outside every function was accepted: {result.stderr.decode()}")
        print(f"PASS whole-program and separate O3 on {len(mixed.SEEDS)} inputs; "
              "a missing runtime object and a missing entry function refused")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="an installed kit with its hosted compiler")
    args = parser.parse_args()
    try:
        check(args.prefix.resolve())
    except (ValueError, OSError) as error:
        parser.exit(1, f"optimized: {error}\n")


if __name__ == "__main__":
    main()
