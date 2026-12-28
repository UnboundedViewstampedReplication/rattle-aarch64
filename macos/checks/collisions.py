#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run Rattle programs that export every name which the Mac runtime imports.

  python3 -B macos/checks/collisions.py KIT/bin/rattle-host

Adds one export for each name to collisions.rs, builds that with each code
generator and links the image with each linker. The program calls its exports
and has the runtime make files, a thread and output. The runtime's imports have
to be the same as in a program without exports. If the kit has rattle-native,
that builds the source too. Every build compiles the library again.
"""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import cross
import macho
import sections

SOURCE = HERE / "collisions.rs"


def link(image, program, linker):
    sections.quiet(["/bin/sh", cross.LINK, image, program], env={**os.environ, "RATTLE_LINKER": linker})


def imports(program):
    return macho.names("-uj", program) - {"dyld_stub_binder"}


def exports(names):
    """A function for each C name. The one at place n returns n."""
    lines = ["mod names {"]
    for n, name in enumerate(names, 1):
        lines += ["    #[unsafe(no_mangle)]", f'    pub extern "C" fn {name}() -> u32 {{ {n} }}']
    calls = "".join(f"        sum += {name}();\n" for name in names)
    return "\n".join([*lines, "    pub fn call_all() -> u32 {", "        let mut sum = 0;",
                      calls + "        sum", "    }", "}", ""])


def check(label, program, names, expected):
    left = imports(program)
    if left != expected:
        raise ValueError(f"{label} has other imports: {sorted(left ^ expected)}")
    with subprocess.Popen([program, program.with_suffix(".txt")], stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
        out, err = process.communicate(timeout=60)
    total = len(names) * (len(names) + 1) // 2
    if (process.returncode, out, err) != (0, f"{process.pid} written 499500 {total} {11*3 ^ 9}\n", ""):
        raise ValueError(f"{label} returned {process.returncode} and printed {out!r} {err[-2000:]!r}")
    print(f"{label}: {len(names)} exports with the runtime's names, {len(left)} imports left to libSystem",
          flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("compiler", type=Path, help="hosted Rattle compiler for this Mac")
    parser.add_argument("--library", type=Path, help="matching library sources")
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    args.compiler, args.image = str(compiler), None
    with tempfile.TemporaryDirectory(prefix="rattle collisions ") as tmp:
        work = Path(tmp).resolve()
        try:
            plain = {}
            for linker in sections.linkers():
                program = work / f"plain-{linker}"
                link(HERE.parent / "probe.s", program, linker)
                plain[linker] = imports(program)
            names = sorted(name[1:] for name in set().union(*plain.values()))
            source = work / "main.rt"
            source.write_text("#![dialect(Rust)]\n" + SOURCE.read_text() + exports(names))
            for mode in ("--baseline", "--quick", "-O3"):
                args.mode = mode
                image = work / f"image{mode}.s"
                command = [str(it) for it in cross.command(args, source, work)]
                command[command.index(str(work / "image.s"))] = str(image)
                sections.build(command, image)
                for linker in sections.linkers():
                    program = work / f"{linker}{mode}"
                    link(image, program, linker)
                    check(f"{mode} with {linker}", program, names, plain[linker])
            native = compiler.parent / "rattle-native"
            if native.is_file():
                hello, program = work / "hello", work / "native"
                sections.quiet([native, HERE.parent / "hello.rt", "-o", hello])
                sections.quiet([native, source, "-o", program])
                check("rattle-native", program, names, imports(hello))
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            parser.exit(1, f"collisions: {error}\n")


if __name__ == "__main__":
    main()
