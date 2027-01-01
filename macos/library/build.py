#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Make a static library for C and Rust of the crates of a manifest, none of which has a `main`.

Every `#[unsafe(no_mangle)] pub extern "C" fn` of the crates is exported. The output directory gets
`lib<name>.a`, `<name>.h` and `link-flags`, which the host's link needs, and with `--dylib` a
`lib<name>.dylib` that exports those functions alone.

With `--contain` the host gets `bool try_<function>(..., result *)` in place of each function, and
`const char *<name>_panic(void)`. A panic makes that call false and retires the library.

With `--explicit-start` the library starts when the host calls `void <name>_start(void)`, and not as
it loads. An earlier call of a function ends the host.
"""
import argparse
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "bootstrap"), str(HERE.parent)]
import cross
import macho

sys.path.append(str(HERE.parent / "package/dev/host"))

RUNTIME = HERE.parents[1] / "rattle/compiler/backend/aarch64/macos"
SCALARS = {"u8": "uint8_t", "u16": "uint16_t", "u32": "uint32_t", "u64": "uint64_t",
           "usize": "size_t", "i8": "int8_t", "i16": "int16_t", "i32": "int32_t",
           "i64": "int64_t", "isize": "ptrdiff_t", "bool": "bool", "f32": "float", "f64": "double",
           "char": "uint32_t",
           "u128": "unsigned __int128", "i128": "__int128"}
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


def value(spelled, records):
    """A C value of this type: its size, its alignment and the floats that it is made of, if only floats."""
    if spelled in records:
        fields = [value(t, records) for _, t in split(records[spelled])]
        size, align = 0, max((a for _, a, _ in fields), default=1)
        for one, a, _ in fields:
            size = -(-size // a) * a + one
        floats = [f for _, _, found in fields for f in found or [None]]
        same = len(floats) <= 4 and floats[:1] in (["f32"], ["f64"]) and len(set(floats)) == 1
        return -(-size // align) * align, align, floats if same else []
    size = {"u8": 1, "i8": 1, "bool": 1, "u16": 2, "i16": 2, "u32": 4, "i32": 4, "char": 4, "f32": 4,
            "u128": 16, "i128": 16}.get(spelled, 8)
    return size, size, [spelled] if spelled in ("f32", "f64") else []


def check_stack(name, parameters, records):
    """Refuse an export that would read its stack arguments from the wrong places, as one does whose code
    reads them as Linux lays them out, in multiples of 8 bytes, while a Mac caller packs each by its own
    size."""
    words, floats, mac, linux = 8, 8, 0, 0
    for label, spelled in parameters:
        if re.fullmatch(r"&\s*(mut\s+)?\[(\w+)\]", spelled):
            passed = [(8, 8, [])] * 2
        else:
            passed = [value(spelled, records)]
        for size, align, made in passed:
            if made:
                fits = len(made) <= floats
                floats = floats - len(made) if fits else 0
            else:
                if size > 16:
                    size, align = 8, 8
                count = -(-size // 8)
                if align == 16 and words % 2 and count <= words:
                    raise ValueError(f"the export {name} would misread `{label}`: a Mac caller starts it "
                                     "in an odd register")
                fits, words = count <= words, words - count if count <= words else 0
            if fits:
                continue
            mac = -(-mac // align) * align
            linux = -(-linux // max(align, 8)) * max(align, 8)
            if mac != linux:
                raise ValueError(f"the export {name} would misread `{label}`: it is on the stack behind an "
                                 "argument that a Mac caller packs into less than 8 bytes")
            mac, linux = mac + size, linux + -(-size // 8) * 8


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
             "    #[allow(improper_ctypes)]", '    unsafe extern "C" {',
             *raw, "    }", "}", *wrappers]
    return header, "\n".join(rust) + "\n", names


def check_stacks(sources):
    """`check_stack` on every export, for a compiler that doesn't write Mac libraries' adapters."""
    texts = read(sources)
    records = dict(found for text in texts for found in STRUCT.findall(text))
    for text in texts:
        for _, name, listed, _ in exports(text):
            check_stack(name, listed, records)


def contained(header, names, name):
    """The header's lines and the C source of a library whose panics end its own calls."""
    kept, tries, calls = [], [], []
    for line in header:
        found = re.fullmatch(r"(.*?)(\w+)\((.*)\);", line)
        if not found or found[2] not in names:
            kept.append(line)
            continue
        result, function, listed = found[1].strip(), found[2], found[3]
        parameters = [] if listed == "void" else listed.split(", ")
        labels = [re.search(r"\w+$", parameter)[0] for parameter in parameters]
        gives = result != "void"
        fields = parameters + [c_named(result, "rattle_result")] * gives
        call = f"{function}({', '.join('call->' + label for label in labels)})"
        tried = ", ".join(parameters + [c_named(c_named(result, "*").strip(), "rattle_result")] * gives)
        tries.append(f"bool try_{function}({tried or 'void'});")
        calls += [line, f"struct {function}_call {{ {' '.join(f + ';' for f in fields) or 'char none;'} }};",
                  f"static void {function}_run(void *box) {{",
                  f"    struct {function}_call *call = box;", "    (void)call;",
                  f"    {'call->rattle_result = ' * gives}{call};", "}",
                  f"bool try_{function}({tried or 'void'}) {{",
                  f"    struct {function}_call call = {{{', '.join(labels) or '0'}}};",
                  f"    if (!rat_contained({function}_run, &call)) return false;",
                  *["    *rattle_result = call.rattle_result;"] * gives, "    return true;", "}"]
    kept += [f"/* False if the library panicked, in this call or before. {name}_panic then has the message,",
             "   and is NULL until then. */", *tries, f"const char *{name}_panic(void);"]
    source = ["bool rat_contained(void (*call)(void *), void *box);", "const char *rat_last_words(void);",
              *calls, f"const char *{name}_panic(void) {{ return rat_last_words(); }}"]
    return kept, source, [f"try_{n}" for n in names] + [f"{name}_panic"]


def redirect(assembly, function, ours, output):
    """Have the runtime call `ours` in place of a libc function."""
    text, call = assembly.read_text(), f"\nb _{function}\n"
    if text.count(call) != 1:
        raise ValueError(f"the runtime doesn't call {function} as expected")
    output.write_text(text.replace(call, f"\nb _{ours}\n"))
    return output


def plain_text_section(path):
    """Clear the attributes of the Rattle code's section, so that the host's linker makes no unwind
    records for it: they can't reach code that is 16 MiB from the host's."""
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


def check_names(image, *others):
    """Refuse exports that would take the place of a function of the library's runtime, or of one that
    it calls. The linker says nothing of the second, nor of the first in a static library."""
    defined = {name for one in others for name in macho.names("-gUj", one)}
    if twice := sorted(defined & macho.names("-gUj", image)):
        raise ValueError("exports have names of the library's own functions: " + " ".join(twice))
    # host.o has the functions for the host, which call the exports.
    macho.check_imports([one for one in others if one.name != "host.o"], image)


def shared(archive, flags, names, output):
    """Link the archive as a dylib."""
    subprocess.run(["/usr/bin/xcrun", "clang", "-arch", "arm64", "-dynamiclib",
                    f"-Wl,-force_load,{archive}", *flags, "-install_name", f"@rpath/{output.name}",
                    *(f"-Wl,-exported_symbol,_{name}" for name in names), "-o", output], check=True)


def check(manifest, prefix, work):
    """Check the contracts, theorems and typing of the manifest's crates with an installed kit."""
    import proof
    from proof_cache import directory

    share = prefix / "share/rattle"
    units = cross.project(manifest)
    need = {d for _, _, deps in units for d in deps}
    for one in reversed(cross.LIBRARY):
        if one in need:
            need.update(cross.LIBRARY[one])
    crates = [(n, share / "library" / n / "src/lib.rt", deps)
              for n, deps in cross.LIBRARY.items() if n in need]
    crates += [(n, manifest.parent / root, deps) for n, root, deps in units]
    proof.verify(prefix / "bin/rattle-host", share, crates, work, cache=directory(), library=True)


def library(manifest, compile_command, assembly, name, output, dylib=False, contain=False,
            explicit_start=False, checker=None):
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
        raise ValueError("the library's name takes lower case letters, digits and _")
    if output.exists():
        raise ValueError(f"choose a new output directory, found {output}")
    units = cross.project(manifest)
    roots = [manifest.parent / root for _, root, _ in units]
    sources = sorted({path for root in roots for path in root.parent.rglob("*.rt")} | set(roots))
    header, bindings, names = declarations(sources)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        if checker is not None:
            # What is checked is what is compiled, whatever is edited meanwhile.
            shutil.copytree(manifest.parent, work / "sources")
            manifest = work / "sources" / manifest.name
            (work / "check").mkdir()
            check(manifest, checker, work / "check")
        if assembly is None:
            assembly = work / "image.s"
            subprocess.run([*compile_command, manifest, "-o", assembly], check=True)
        cross.check_image(assembly)
        link = next((line for line in assembly.read_text().splitlines()
                     if line.startswith("// link:")), None)
        if link is None:
            raise ValueError("this compiler doesn't write libraries")
        if "\n// stacks: darwin\n" not in assembly.read_text():
            check_stacks(sources)
        # Else clang takes this Mac's version, and an earlier macOS refuses the library.
        if int(platform.mac_ver()[0].split(".")[0]) >= 26:
            os.environ.setdefault("MACOSX_DEPLOYMENT_TARGET", "26.0")
        clang = ["/usr/bin/xcrun", "clang", "-arch", "arm64", "-O1", "-Wall", "-c"]
        # The image's code has the distances of its three parts in it. With each part as long as the
        # distance to the next, a linker that places them one after the other keeps these. Addresses
        # in the link's flags would do so too, but with them the linker of macOS 15's Xcode (ld-1167.5)
        # makes __PAGEZERO empty, and macOS kills such a program as it starts.
        (work / "parts.s").write_text(
            ".section __DATA,__const\n.p2align 3\n.globl _rat_parts\n_rat_parts:\n"
            ".quad {}, {}\n".format(*macho.distances(assembly)))
        flags = [flag for flag in link.split() if flag.startswith("-Wl,-segprot,")]
        shim, more, ours = ["-DRAT_LIBRARY"], [(work / "parts.s", [])], []
        if contain:
            header, ours, names = contained(header, names, name)
            assembly = redirect(assembly, "pthread_key_create", "rat_contain_key", work / "contained.s")
            shim.append("-DRAT_CONTAIN")
            more.append((RUNTIME / "contain.s", []))
        if explicit_start:
            if f"{name}_start" in names:
                raise ValueError(f"{name}_start is already exported, choose a different library name")
            header = [*header, "/* Call this before any other. Only the first call does anything. */",
                      f"void {name}_start(void);"]
            ours += ["void rat_start(void);", f"void {name}_start(void) {{ rat_start(); }}"]
            names = [*names, f"{name}_start"]
            bindings += (f'pub fn {name}_start() {{\n    unsafe extern "C" {{ fn {name}_start(); }}\n'
                         f"    unsafe {{ {name}_start() }}\n}}\n")
            shim.append("-DRAT_EXPLICIT_START")
        if ours:
            (work / "host.c").write_text("\n".join([f'#include "{name}.h"', *ours, ""]))
            more.append((work / "host.c", ["-I", work]))
        guard = f"RATTLE_{name.upper()}_H"
        declared = "\n".join(
            [f"#ifndef {guard}", f"#define {guard}", "#include <stdbool.h>", "#include <stddef.h>",
             "#include <stdint.h>", "#ifdef __cplusplus", 'extern "C" {', "#endif", *header,
             "#ifdef __cplusplus", "}", "#endif", "#endif", ""])
        (work / f"{name}.h").write_text(declared)
        objects = [macho.assemble(assembly, work, None, lambda source, output, _: subprocess.run(
            [*clang, "-Wa,-L", "-x", "assembler", source, "-o", output], check=True))]
        for source, extra in ((RUNTIME / "shim.c", shim), (RUNTIME / "gate.s", []),
                              (RUNTIME / "library.s", []), *more):
            objects.append(work / f"{source.stem}.o")
            subprocess.run([*clang, *extra, source, "-o", objects[-1]], check=True)
        check_names(*objects)
        plain_text_section(objects[0])
        output.mkdir()
        subprocess.run(["/usr/bin/xcrun", "ar", "rcs", output / f"lib{name}.a", *objects], check=True)
        (output / f"{name}.h").write_text(declared)
        if not contain:
            (output / f"{name}.rs").write_text(bindings)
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
    parser.add_argument("--contain", action="store_true",
                        help="let a panic fail the call and retire the library, and not end the host")
    parser.add_argument("--explicit-start", action="store_true",
                        help="start the library when the host asks, and not as it loads")
    parser.add_argument("--check-with", type=Path, metavar="PREFIX",
                        help="an installed kit, which checks the crates' proofs before they are compiled")
    args = parser.parse_args()
    checker = args.check_with and args.check_with.resolve()
    run(parser, args, lambda *made: library(*made, dylib=args.dylib, contain=args.contain,
                                            explicit_start=args.explicit_start, checker=checker))


if __name__ == "__main__":
    main()
