#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Assemble a trusted aarch64-macos image or link it with LLVM's Darwin LLD."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile

import cross

RUNTIME = cross.LINK.parent
PAGE = 16384
LIMIT = 1 << 31
# mach/shared_region.h reserves [6, 12) GiB on macOS 26 and [6, 63)
# GiB on 27 for the ARM64 shared region. mach/arm/vm_param.h also reserves
# [64, 448) GiB for the GPU. Keep the low 4 GiB guard and leave both
# ranges free. A guest of nearly 2 GiB cannot fit below 6 GiB alongside
# the host, linker metadata and PIE slide.
PAGEZERO = 4 << 30
LARGE_IMAGE = 1 << 30
LARGE_BASE = 512 << 30
PROTECTION = {"__RRO": 1, "__RTEXT": 5, "__RDATA": 3}


def ceil(value, alignment=PAGE):
    return (value + alignment - 1) & -alignment


def layout(image, kind, *, file_ranges=None):
    """Read just the load commands, even when the data segment spans gigabytes."""
    segments, sections = {}, {}
    with image.open("rb") as f:
        header = f.read(32)
        if len(header) != 32:
            raise ValueError("truncated Mach-O")
        magic, cpu, subtype, typ, count, size, _, _ = struct.unpack("<8I", header)
        if (magic, cpu, typ) != (0xfeedfacf, 0x100000c, kind) or subtype != 0:
            raise ValueError("expected an arm64 Mach-O file")
        if size > 1 << 24 or count > size // 8:
            raise ValueError("invalid load commands")
        data = f.read(size)
        at = 0
        for _ in range(count):
            if at + 8 > len(data):
                raise ValueError("missing load command")
            command, length = struct.unpack_from("<II", data, at)
            if length < 8 or at + length > len(data):
                raise ValueError("invalid command size")
            if command == 0x19:
                if length < 72:
                    raise ValueError("invalid segment")
                name, vm, span, offset, length_on_disk, _, prot, n, _ = struct.unpack_from("<16s4Q4I", data, at+8)
                if length != 72 + 80*n:
                    raise ValueError("invalid section count")
                segments[name.rstrip(b"\0").decode()] = (vm, span, prot)
                if file_ranges is not None:
                    file_ranges[name.rstrip(b"\0").decode()] = (offset, length_on_disk)
                for i in range(n):
                    sec, seg, addr, size, _, align = struct.unpack_from(
                        "<16s16sQQII", data, at + 72 + i*80)
                    if align > 31:
                        raise ValueError("invalid section alignment")
                    key = (seg.rstrip(b"\0").decode(), sec.rstrip(b"\0").decode())
                    if key in sections:
                        raise ValueError("duplicate section")
                    sections[key] = (addr, size, 1 << align)
            at += length
    return segments, sections


def distances(image):
    cross.check_image(image)
    with image.open() as f:
        line = next(s for s in f if s.startswith("// link:"))
    base, code, data = [int(s, 16) for s in re.findall("0x[0-9a-f]+", line)]
    if not base < code < data or any(n % PAGE for n in (base, code, data)):
        raise ValueError("expected ordered 16 KiB aligned segments")
    if data - base >= LIMIT:
        raise ValueError("image exceeds 2 GiB")
    return code - base, data - code


def extent(sections):
    spans = {name: 0 for name in PROTECTION}
    for (segment, _), (_, size, align) in sections.items():
        if segment in spans:
            spans[segment] = ceil(spans[segment], align) + size
    if not spans["__RRO"] or not spans["__RTEXT"]:
        raise ValueError("missing guest image or code")
    return [ceil(n) for n in spans.values()]


def check_size(ro, text, data):
    if ro + text + data > LIMIT:
        raise ValueError("guest image exceeds 2 GiB including static data")


def sdk():
    # Earlier versions of LLVM cannot parse some architectures in newer SDKs.
    # Compile and link against the same SDK, including its feature macros.
    if "SDKROOT" in os.environ:
        root = Path(os.environ["SDKROOT"])
    else:
        root = Path(subprocess.check_output(["xcrun", "--show-sdk-path"], text=True).strip())
        # Prefer an installed SDK readable by LLDs predating arm64e.x1.
        lib = root / "usr/lib/libSystem.tbd"
        if lib.exists() and "arm64e.x1-" in lib.read_text():
            clt = Path("/Library/Developer/CommandLineTools/SDKs/MacOSX26.sdk")
            if (clt / "usr/lib/libSystem.tbd").is_file():
                root = clt
    if not root.is_absolute() or not (root / "usr/lib/libSystem.tbd").is_file():
        raise ValueError("set SDKROOT to a macOS SDK directory")
    return root


def find_lld():
    if os.getenv("RATTLE_LLD"):
        return os.environ["RATTLE_LLD"]
    ld = shutil.which("ld64.lld")
    if ld:
        return ld
    if shutil.which("rustup"):
        tool = subprocess.run(["rustup", "which", "--toolchain", "stable", "rustc"],
                              capture_output=True, text=True)
        if not tool.returncode:
            root = Path(tool.stdout.strip()).parents[1]
            path = root / "lib/rustlib/aarch64-apple-darwin/bin/rust-lld"
            if path.is_file():
                return str(path)
    raise ValueError("set RATTLE_LLD to ld64.lld or rust-lld")


def minimum():
    # Keep baseline 0.1.1 reproducible. The developer package targets Tahoe.
    value = os.environ.get("RATTLE_MACOS_MIN", "15.0")
    if value not in ("15.0", "26.0"):
        raise ValueError("RATTLE_MACOS_MIN must be 15.0 or 26.0")
    return value


def compile_one(source, obj, sdk_path):
    # Preserve the return labels of the syscall stubs. Otherwise Apple's
    # assembler can encode L_backN as a section offset in a signed 24-bit
    # relocation addend. Text beyond 8 MiB then fails before link time.
    local_symbols = ["-Wa,-L"] if source.suffix == ".s" else []
    subprocess.run(["xcrun", "clang", "-c", "-arch", "arm64", "-O1", *local_symbols,
                    "-isysroot", sdk_path, "-mmacosx-version-min=" + minimum(),
                    source, "-o", obj], check=True)


def assemble(image, work, sdk_path, compile_one=compile_one):
    ro, text = distances(image)
    obj = work / "image.o"
    compile_one(image, obj, sdk_path)
    _, sections = layout(obj, 1)
    actual_ro, actual_text, data = extent(sections)
    check_size(ro, text, data)
    # LLD places our three segments consecutively, and so does Apple's linker
    # without -segaddr, which LLD currently ignores. Preserve the relative
    # virtual addresses the compiler used for PC-relative loads and branches.
    padding = []
    for (seg, name, attr), expected, actual in (
            (("__RRO", "__const", ""), ro, actual_ro),
            (("__RTEXT", "__text", ",regular,pure_instructions"), text, actual_text)):
        if actual > expected:
            raise ValueError(f"{seg} would overlap the next segment")
        if expected > actual:
            if expected - actual > 16 * 1024 * 1024:
                raise ValueError("excessive inter-segment padding")
            padding.append(f".section {seg},{name}{attr}\n.space {expected - actual}\n")
    if not data:
        padding.append(".section __RDATA,__data\n.byte 0\n")
    if padding:
        padded = work / "padded.s"
        with image.open("rb") as src, padded.open("wb") as dst:
            shutil.copyfileobj(src, dst)
            dst.write(("\n" + "".join(padding)).encode())
        compile_one(padded, obj, sdk_path)
    sizes = extent(layout(obj, 1)[1])
    check_size(*sizes)
    if sizes[:2] != [ro, text]:
        raise ValueError("guest object segment sizes differ from the input")
    return obj


def sign_large(target):
    """Leave a hole for system mappings before signing the final executable."""
    # Darwin LLD ignores -segaddr and -image_base. Use -pagezero_size to
    # position the image, then restore just that guard's vmsize. A guard
    # extending all the way to __TEXT can block the dyld shared cache too.
    # Require the exact leading, empty LC_SEGMENT_64 generated by LLD.
    segments, _ = layout(target, 2)
    if segments.get("__TEXT", (None,))[0] != LARGE_BASE:
        raise ValueError("unexpected large executable base")
    expected = struct.pack("<II16s4Q4I", 0x19, 72, b"__PAGEZERO",
                           0, LARGE_BASE, 0, 0, 0, 0, 0, 0)
    with target.open("r+b") as f:
        header = f.read(32)
        if not struct.unpack_from("<I", header, 24)[0] & 0x200000:  # MH_PIE
            raise ValueError("large executable must retain PIE")
        if f.read(len(expected)) != expected:
            raise ValueError("unexpected large executable guard")
        f.seek(32 + struct.calcsize("<II16sQ"))
        f.write(struct.pack("<Q", PAGEZERO))
    subprocess.run(["/usr/bin/codesign", "--sign", "-", target], check=True)


def names(flags, path):
    return set(subprocess.check_output(["xcrun", "nm", flags, path], text=True).split())


def clang_library():
    """What Clang adds to a link. Its test of the macOS version has imports of its own."""
    rt = subprocess.check_output(["xcrun", "clang", "--print-resource-dir"], text=True).strip()
    return Path(rt) / "lib/darwin/libclang_rt.osx.a"


def runtime_imports(runtime):
    """The names that the runtime's object files import, and the parts of Clang's library that they need."""
    with tempfile.TemporaryDirectory() as tmp:
        joined = Path(tmp) / "runtime.o"
        subprocess.run(["xcrun", "ld", "-r", "-arch", "arm64", *runtime, clang_library(), "-o", joined], check=True)
        return {name for obj in (*runtime, joined) for name in names("-uj", obj)}


def check_imports(runtime, image):
    """Refuse an image that defines a name which the runtime imports.

    The linker would give it the runtime's calls without a warning. Names that
    start with _rat_ are the runtime's and the image's own.
    """
    taken = sorted(name for name in runtime_imports(runtime) & names("-gUj", image)
                   if not name.startswith("_rat_"))
    if taken:
        raise ValueError("the image defines names that the runtime imports: " + " ".join(taken))


def link(obj, work, sdk_path):
    sizes = extent(layout(obj, 1)[1])
    check_size(*sizes)
    target = work / "program"
    shim = work / "shim.o"
    gate = work / "gate.o"
    compile_one(RUNTIME / "shim.c", shim, sdk_path)
    compile_one(RUNTIME / "gate.s", gate, sdk_path)
    check_imports((shim, gate), obj)
    driver = find_lld()
    command = [driver]
    if Path(driver).name in ("rust-lld", "lld"):
        command.extend(["-flavor", "darwin"])
    version = json.loads((sdk_path / "SDKSettings.json").read_text())["Version"]
    large = sum(sizes) >= LARGE_IMAGE
    if large:
        # Absolute chained rebase targets cannot encode this address.
        # Use classic dyld relocations and sign only after fixing the guard.
        command.extend(["-pagezero_size", hex(LARGE_BASE), "-no_fixup_chains",
                        "-no_adhoc_codesign"])
    else:
        command.append("-adhoc_codesign")
    subprocess.run([*command, "-arch", "arm64", "-platform_version", "macos", minimum(), version,
                    "-syslibroot", sdk_path, "-lSystem",
                    "-segprot", "__RRO", "r", "r", "-segprot", "__RTEXT", "rx", "rx",
                    "-segprot", "__RDATA", "rw", "rw", "-o", target, shim, gate, obj,
                    clang_library()], check=True)
    if large:
        sign_large(target)
    segments, _ = layout(target, 2)
    if large and (segments.get("__PAGEZERO") != (0, PAGEZERO, 0)
                  or any(start < LARGE_BASE for name, (start, _, _) in segments.items()
                         if name != "__PAGEZERO")):
        raise ValueError("unexpected large executable placement")
    if "__RRO" not in segments:
        raise ValueError("missing read-only image")
    addr = segments["__RRO"][0]
    for name, size in zip(PROTECTION, sizes):
        if segments.get(name) != (addr, size, PROTECTION[name]):
            raise ValueError(f"unexpected {name} address, size or permissions")
        addr += size
    subprocess.run(["codesign", "--verify", "--strict", target], check=True)
    return target


def build(source, output, obj_only=False):
    if output.exists() or output.is_symlink():
        raise ValueError("choose a new output file")
    root = sdk()
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp).resolve()
        if source.suffix == ".s":
            obj = assemble(source, work, root)
        elif source.suffix == ".o" and not obj_only:
            obj = source
        else:
            raise ValueError("expected .s assembly or a previously emitted .o object")
        artifact = obj if obj_only else link(obj, work, root)
        os.link(artifact, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("-o", "--output", required=True, type=Path)
    parser.add_argument("-c", "--object", action="store_true", help="emit a relocatable Mach-O")
    args = parser.parse_args()
    try:
        build(args.source.absolute(), args.output.absolute(), args.object)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f"macho: {error}\n")
