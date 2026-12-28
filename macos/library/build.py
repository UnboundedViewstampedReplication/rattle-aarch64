#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Make a static library for C and Rust of the crates of a manifest, none of which has a `main`.

Every `#[unsafe(no_mangle)] pub extern "C" fn` of the crates is exported. The output directory gets
`lib<name>.a`, `<name>.h` and `link-flags`, which the host's link needs, and with `--dylib` a
`lib<name>.dylib` that exports those functions alone.
"""
import argparse
import os
from pathlib import Path
import platform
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
           "i64": "int64_t", "isize": "ptrdiff_t", "bool": "bool", "f32": "float", "f64": "double",
           "char": "uint32_t"}
FUNCTION = re.compile(
    r'#\[(?:unsafe\()?no_mangle\)?\]\s*pub\s+(unsafe\s+)?extern\s+"C"\s+fn\s+(\w+)'
    r'\s*\(([^)]*)\)\s*(?:->\s*([^{]+?))?\s*(?:\{|\b(?:requires|ensures|panics_only_if|total_if)\b)')
STRUCT = re.compile(r"#\[repr\(C\)\]\s*(?:#\[derive\([^)]*\)\]\s*)?pub\s+struct\s+(\w+)\s*\{([^}]*)\}")
CONSTANT = re.compile(r"\bpub\s+const\s+(\w+)\s*:\s*(\w+)\s*=\s*(-?\d[\d_]*|0x[\da-fA-F_]+|true|false)\s*;")


def c_type(spelled, structs):
    """The C spelling of one Rattle type that is passed as one value."""
    spelled = spelled.strip()
    if spelled in SCALARS:
        return SCALARS[spelled]
    if spelled in structs:
        return spelled
    if found := re.fullmatch(r"Option\s*<\s*(&.+)>", spelled):
        spelled = found[1].strip()
    if found := re.fullmatch(r"(\*const|\*mut|&mut|&)\s*(\w+)", spelled):
        constness = "const " if found[1] in ("*const", "&") else ""
        return f"{constness}{c_type(found[2], structs)} *"
    raise ValueError(f"no declaration for the type {spelled!r}")


def c_named(spelled, name):
    return spelled + ("" if spelled.endswith("*") else " ") + name


def split(listed):
    for one in filter(str.strip, listed.split(",")):
        label, colon, spelled = one.partition(":")
        if not colon:
            raise ValueError(f"expected a name and a type, found {one.strip()!r}")
        yield label.strip().removeprefix("pub ").removeprefix("mut ").strip(), spelled.strip()


def read(sources):
    return [re.sub(r"//[^\n]*", "", path.read_text(encoding="utf-8")) for path in sources]


def exports(text):
    """Of each exported function: whether its caller has to meet what it assumes, which no host can
    check, then its name, its parameters and what it returns."""
    for found in FUNCTION.finditer(text):
        unsafe, name, listed, returned = found.groups()
        # Its contract and body, up to the next function.
        rest = re.split(r"\bfn\b", text[found.start(2):], maxsplit=1)[0]
        yield bool(unsafe) or bool(re.search(r"\brequires\b", rest)), name, list(split(listed)), returned or ""


def declarations(sources):
    """The C header's lines and the Rust bindings of the public constants, `#[repr(C)]` structs and
    exported functions of the sources, and the names of those functions."""
    texts = read(sources)
    records = [found for text in texts for found in STRUCT.findall(text)]
    structs = {name for name, _ in records}
    header, rust, raw, wrappers, names = [], [], [], [], []
    for text in texts:
        for name, kind, value in CONSTANT.findall(text):
            if kind in SCALARS:
                header.append(f"#define {name} (({SCALARS[kind]}){value.replace('_', '')})")
                rust.append(f"pub const {name}: {kind} = {value};")
    for name, fields in records:
        listed = list(split(fields))
        header.append("typedef struct { "
                      + " ".join(c_named(c_type(t, structs), f) + ";" for f, t in listed)
                      + f" }} {name};")
        rust.append("#[repr(C)]\n#[derive(Clone, Copy, Debug)]\n"
                    f"pub struct {name} {{ " + " ".join(f"pub {f}: {t}," for f, t in listed) + " }")
    for text in texts:
        for assumes, name, listed, returned in exports(text):
            c_parameters, raw_parameters, parameters, arguments = [], [], [], []
            for label, spelled in listed:
                if found := re.fullmatch(r"&\s*(mut\s+)?\[(\w+)\]", spelled):
                    mutable = "mut " if found[1] else ""
                    pointer = f"*{mutable or 'const '}{found[2]}"
                    c_parameters += [c_named(c_type(pointer, structs), label),
                                     f"size_t {label}_length"]
                    raw_parameters += [f"{label}: {pointer}", f"{label}_length: usize"]
                    parameters.append(f"{label}: &{mutable}[{found[2]}]")
                    arguments += [f"{label}.as_{'mut_' if mutable else ''}ptr()", f"{label}.len()"]
                else:
                    assumes |= spelled.startswith("*")
                    c_parameters.append(c_named(c_type(spelled, structs), label))
                    raw_parameters.append(f"{label}: {spelled}")
                    parameters.append(f"{label}: {spelled}")
                    arguments.append(label)
            names.append(name)
            returned = returned.strip()
            result = c_type(returned, structs) if returned else "void"
            arrow = f" -> {returned}" if returned else ""
            header.append(c_named(result, name) + f"({', '.join(c_parameters) or 'void'});")
            raw.append(f"        pub fn {name}({', '.join(raw_parameters)}){arrow};")
            wrappers.append(f"pub {'unsafe ' if assumes else ''}fn {name}({', '.join(parameters)})"
                            f"{arrow} {{\n    unsafe {{ raw::{name}({', '.join(arguments)}) }}\n}}")
    if not raw:
        raise ValueError('the crates export no `#[unsafe(no_mangle)] pub extern "C" fn`')
    rust += ["mod raw {", "    #[allow(unused_imports)]", "    use super::*;",
             "    #[allow(improper_ctypes)]", '    extern "C" {',
             *raw, "    }", "}", *wrappers]
    return header, "\n".join(rust) + "\n", names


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


def shared(archive, flags, names, output):
    """Link the archive as a dylib. Its parts keep their distances, from the address 0 on."""
    flags = [re.sub("0x[0-9a-f]+", lambda at: hex(int(at[0], 16) - (1 << 32)), flag) for flag in flags]
    subprocess.run(["/usr/bin/xcrun", "clang", "-arch", "arm64", "-dynamiclib",
                    f"-Wl,-force_load,{archive}", *flags, "-install_name", f"@rpath/{output.name}",
                    *(f"-Wl,-exported_symbol,_{name}" for name in names), "-o", output], check=True)


def library(manifest, compile_command, assembly, name, output, dylib=False):
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
        raise ValueError("the library's name takes lower case letters, digits and _")
    if output.exists():
        raise ValueError(f"choose a new output directory, found {output}")
    units = cross.project(manifest)
    roots = [manifest.parent / root for _, root, _ in units]
    header, bindings, names = declarations(
        sorted({path for root in roots for path in root.parent.rglob("*.rt")}))
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        if assembly is None:
            assembly = work / "image.s"
            subprocess.run([*compile_command, manifest, "-o", assembly], check=True)
        cross.check_image(assembly)
        link = next((line for line in assembly.read_text().splitlines()
                     if line.startswith("// link:")), None)
        if link is None:
            raise ValueError("this compiler doesn't write libraries")
        # Else clang takes this Mac's version, and an earlier macOS refuses the library.
        if int(platform.mac_ver()[0].split(".")[0]) >= 26:
            os.environ.setdefault("MACOSX_DEPLOYMENT_TARGET", "26.0")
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
        (output / f"{name}.rs").write_text(bindings)
        flags = link.removeprefix("// link:").split()
        (output / "link-flags").write_text("\n".join(flags) + "\n")
        if dylib:
            shared(output / f"lib{name}.a", flags, names, output / f"lib{name}.dylib")


def options(description):
    """A parser of what every library needs to be built."""
    parser = argparse.ArgumentParser(description=description,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("manifest", type=Path, help="a .crates file of library crates")
    made = parser.add_mutually_exclusive_group(required=True)
    made.add_argument("--compiler", help="a Linux ARM64 compiler, as `cross.py --compiler`")
    made.add_argument("--image", help="a local Docker image with one, as `cross.py --image`")
    made.add_argument("--compile-with",
                      help="a command that takes `MANIFEST -o FILE` in place of such a compiler")
    made.add_argument("--assembly", type=Path, help="what such a compiler already wrote")
    parser.add_argument("-o", "--output", type=Path, required=True, help="a directory to create")
    parser.add_argument("--name", default="rattle_exports", help="the library's name")
    return parser


def run(parser, args, make):
    """Call `make` with the manifest, the compiler's command and the assembly that `args` choose."""
    try:
        cross_py = [sys.executable, "-B", str(HERE.parent / "cross.py"), "--baseline"]
        command = (shlex.split(args.compile_with) if args.compile_with
                   else [*cross_py, "--compiler", args.compiler] if args.compiler
                   else [*cross_py, "--image", args.image] if args.image else [])
        assembly = args.assembly.resolve(strict=True) if args.assembly else None
        make(args.manifest.resolve(strict=True), command, assembly, args.name, args.output.absolute())
    except subprocess.CalledProcessError as error:
        words = [str(word) for word in error.cmd]
        step = shlex.join(words[:4])
        parser.exit(1, f"library: {step} failed with status {error.returncode}\n")
    except (OSError, ValueError) as error:
        parser.exit(1, f"library: {error}\n")


def main():
    parser = options(__doc__)
    parser.add_argument("--dylib", action="store_true", help="write a dynamic library too")
    args = parser.parse_args()
    run(parser, args, lambda *made: library(*made, dylib=args.dylib))


if __name__ == "__main__":
    main()
