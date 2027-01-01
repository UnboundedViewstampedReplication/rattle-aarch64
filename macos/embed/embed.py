#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Make a static library for C of a Rattle program of one file, with an installed kit.

usage: embed.py PROGRAM.rt --kit PREFIX --name NAME -o DIRECTORY

PROGRAM.rt is an ordinary program: it has `fn main()` or `fn main() -> u8`. The host calls
`bool try_NAME_run(uint8_t *status)`, which is false if the program panicked, and `NAME_panic()` then has the
message. The directory gets NAME.h, libNAME.a and link-flags, as ../library/build.py writes them. """
import argparse
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path[:0] = [str(HERE.parent / "library"), str(HERE.parent)]
import build
import cross

MAIN = re.compile(r"^(pub\s+)?fn\s+main\s*\(\s*\)\s*(->\s*u8\s*)?\{", re.M)


def as_library(text, name):
    """The program as a library crate: `main` under another name, and an exported function that calls it."""
    found = MAIN.findall(text)
    if len(found) != 1:
        raise ValueError("the program needs one `fn main()` or `fn main() -> u8` at the start of a line")
    status = "program_main()" if found[0][1] else "program_main();\n    0"
    text = MAIN.sub(lambda m: f"fn program_main() {m[2] or ''}{{", text)
    if "#[global_allocator]" not in text:
        text += "\n#[global_allocator]\nstatic PROGRAM_HEAP: std::alloc::Heap = std::alloc::Heap;\n"
    return text + f'\n#[unsafe(no_mangle)]\npub extern "C" fn {name}_run() -> u8 {{\n    {status}\n}}\n'


def compile_with(kit, manifest, _, assembly):
    """What build.py calls in place of a compiler on Linux: the kit's, on the kit's library."""
    args = SimpleNamespace(compiler=str(Path(kit) / "bin/rattle-host"), image=None, mode="--baseline",
                           library=Path(kit) / "share/rattle/library")
    command = cross.command(args, Path(manifest), Path(assembly).parent)
    command[command.index("--output") + 1] = assembly
    sys.exit(subprocess.run(command).returncode)


def main(argv):
    if argv[:1] == ["--compile"]:
        compile_with(*argv[1:])
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("program", type=Path)
    parser.add_argument("--kit", type=Path, required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        kit = args.kit.resolve(strict=True)
        text = as_library(args.program.read_text(encoding="utf-8"), args.name)
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder).resolve()
            (work / "program.rt").write_text(text, encoding="utf-8")
            (work / "program.crates").write_text("program program.rt std\n")
            command = [sys.executable, "-B", str(HERE / "embed.py"), "--compile", str(kit)]
            build.library(work / "program.crates", command, None, args.name, args.output.absolute(),
                          contain=True)
    except subprocess.CalledProcessError as error:
        sys.exit(f"embed: {Path(str(error.cmd[0])).name} failed with status {error.returncode}")
    except (OSError, ValueError) as error:
        sys.exit(f"embed: {error}")


if __name__ == "__main__":
    main(sys.argv[1:])
