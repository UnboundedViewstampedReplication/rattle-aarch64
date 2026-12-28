#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Make a static library for C and Rust of the crates of a manifest, none of which has a `main`.

Every `#[unsafe(no_mangle)] pub extern "C" fn` of the crates is exported. The output directory gets
`lib<name>.a`, `<name>.h` and `link-flags`, which the host's link needs.
"""
import argparse
from pathlib import Path
import re
import shlex
import struct
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "bootstrap"), str(HERE.parent)]
import cross

RUNTIME = HERE.parents[1] / "rattle/compiler/backend/aarch64/macos"
SCALARS = {"u8": "uint8_t", "u16": "uint16_t", "u32": "uint32_t", "u64": "uint64_t",
           "usize": "size_t", "i8": "int8_t", "i16": "int16_t", "i32": "int32_t",
           "i64": "int64_t", "isize": "ptrdiff_t", "bool": "bool", "f32": "float", "f64": "double"}
EXPORT = re.compile(r'#\[(?:unsafe\()?no_mangle\)?\]\s*pub\s+(?:unsafe\s+)?extern\s+"C"\s+fn\s+(\w+)'
                    r'\s*\(([^)]*)\)\s*(?:->\s*([^{;]+?))?\s*(?:\{|\n\s*(?:requires|ensures))')


def c_type(spelled):
    spelled = spelled.strip()
    if spelled in SCALARS:
        return SCALARS[spelled] + " "
    if found := re.fullmatch(r"\*(const|mut) +(\w+)", spelled):
        return ("const " if found[1] == "const" else "") + SCALARS.get(found[2], "void") + " *"
    raise ValueError(f"no C declaration for the type {spelled!r}")


def declarations(sources):
    found = []
    for source in sources:
        text = re.sub(r"//[^\n]*", "", source.read_text(encoding="utf-8"))
        for name, listed, returned in EXPORT.findall(text):
            parameters = []
            for one in filter(str.strip, listed.split(",")):
                label, _, spelled = one.partition(":")
                label = label.strip().removeprefix("mut ")
                if slice_of := re.fullmatch(r"\s*&\s*(mut +)?\[(\w+)\]\s*", spelled):
                    element = c_type(slice_of[2])
                    parameters.append(("" if slice_of[1] else "const ") + f"{element}*{label}")
                    parameters.append(f"size_t {label}_length")
                else:
                    parameters.append(c_type(spelled) + label)
            result = c_type(returned) if returned else "void "
            found.append(f"{result}{name}({', '.join(parameters) or 'void'});")
    if not found:
        raise ValueError('the crates export no `#[unsafe(no_mangle)] pub extern "C" fn`')
    return found


def plain_text_section(path):
    """Clear the attributes of the Rattle code's section, so that the host's linker makes no unwind
    records for it: they can't reach code that is this far from the host's."""
    data = bytearray(path.read_bytes())
    offset, cleared = 32, False
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        command, size = struct.unpack_from("<II", data, offset)
        if command == 0x19:  # LC_SEGMENT_64
            for i in range(struct.unpack_from("<I", data, offset + 64)[0]):
                section = offset + 72 + i * 80
                if data[section + 16:section + 32].rstrip(b"\0") == b"__RTEXT":
                    struct.pack_into("<I", data, section + 64, 0)
                    cleared = True
        offset += size
    if not cleared:
        raise ValueError("the assembly has no Rattle code")
    path.write_bytes(data)


def library(manifest, compiler, assembly, name, output):
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
        raise ValueError("the library's name takes lower case letters, digits and _")
    if output.exists():
        raise ValueError(f"choose a new output directory, found {output}")
    units = cross.project(manifest)
    roots = [manifest.parent / root for _, root, _ in units]
    header = declarations(sorted({path for root in roots for path in root.parent.rglob("*.rt")}))
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        if assembly is None:
            assembly = work / "image.s"
            subprocess.run([sys.executable, "-B", HERE.parent / "cross.py", "--baseline", *compiler,
                            manifest,
                            "-o", assembly], check=True)
        cross.check_image(assembly)
        link = next((line for line in assembly.read_text().splitlines()
                     if line.startswith("// link:")), None)
        if link is None:
            raise ValueError("this compiler doesn't write libraries")
        clang = ["/usr/bin/xcrun", "clang", "-arch", "arm64", "-O1", "-Wall", "-c"]
        sources = ((assembly, ["-Wa,-L", "-x", "assembler"]), (RUNTIME / "shim.c", ["-DRAT_LIBRARY"]),
                   (RUNTIME / "gate.s", []), (RUNTIME / "library.s", []))
        objects = []
        for source, extra in sources:
            objects.append(work / f"{source.stem if objects else 'rattle'}.o")
            subprocess.run([*clang, *extra, source, "-o", objects[-1]], check=True)
        plain_text_section(objects[0])
        output.mkdir()
        subprocess.run(["/usr/bin/xcrun", "ar", "rcs", output / f"lib{name}.a", *objects], check=True)
        guard = f"RATTLE_{name.upper()}_H"
        (output / f"{name}.h").write_text("\n".join(
            [f"#ifndef {guard}", f"#define {guard}", "#include <stdbool.h>", "#include <stddef.h>",
             "#include <stdint.h>", *header, "#endif", ""]))
        (output / "link-flags").write_text("\n".join(link.removeprefix("// link:").split()) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("manifest", type=Path, help="a .crates file of library crates")
    made = parser.add_mutually_exclusive_group(required=True)
    made.add_argument("--compiler", help="a Linux ARM64 compiler, as `cross.py --compiler`")
    made.add_argument("--image", help="a local Docker image with one, as `cross.py --image`")
    made.add_argument("--assembly", type=Path, help="what such a compiler already wrote")
    parser.add_argument("-o", "--output", type=Path, required=True, help="a directory to create")
    parser.add_argument("--name", default="rattle_exports", help="the library's name")
    args = parser.parse_args()
    try:
        compiler = (["--compiler", args.compiler] if args.compiler
                    else ["--image", args.image] if args.image else [])
        assembly = args.assembly.resolve(strict=True) if args.assembly else None
        library(args.manifest.resolve(strict=True), compiler, assembly, args.name,
                args.output.absolute())
    except subprocess.CalledProcessError as error:
        words = [str(word) for word in error.cmd]
        step = Path(words[2] if words[0] == sys.executable else words[0]).name
        parser.exit(1, f"library: {step} failed with status {error.returncode}\n")
    except (OSError, ValueError) as error:
        parser.exit(1, f"library: {error}\n")


if __name__ == "__main__":
    main()
