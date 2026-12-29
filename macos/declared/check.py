#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""python3 -B macos/declared/check.py --kit PREFIX: build main.rt with its declared C functions, run it,
see one branch to each, and see that what the Mac build doesn't take is refused. A test, not a proof."""

import argparse
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

import words

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "bootstrap"))
import build as cached  # noqa: E402
BUILD = HERE.parent / "bootstrap/build.py"
# What main.rt prints after its process group.
EXPECTED = ["1004000000197", "true false false false", "12345678"]
NAMES = ["getpgid", "declared_widths", "declared_both", "declared_eight"]
POINTER = """unsafe extern "C" {
    pub safe fn getpgid(pid: i32) -> i32;
}

fn main() {
    let found: extern "C" fn(i32) -> i32 = getpgid;
    std::hint::black_box(found);
}
"""
# The same address called through: an indirect call to C, which this build doesn't take.
CALLED = POINTER.replace("std::hint::black_box(found)", "found(0)")
WRAPPED = """unsafe extern "C" {
    pub safe fn munmap(address: usize, length: usize) -> i32;
}

fn main() {
    munmap(0, 0);
}
"""
# Only libSystem's function, so no object is given.
SYSTEM = """unsafe extern "C" {
    pub safe fn getpgid(pid: i32) -> i32;
}

fn main() {
    println!("{}", getpgid(0));
}
"""
RESERVED = """unsafe extern "C" {
    pub safe fn rat_gate();
}

fn main() {
    rat_gate();
}
"""
THREAD = """unsafe extern "C" {
    pub safe fn getpgid(pid: i32) -> i32;
}

fn main() {
    let other = std::thread::spawn(|| getpgid(0));
    println!("{}", other.join());
}
"""
# One C name declared twice, in two modules: with the same types it builds, with others it doesn't.
TWICE = """mod first {{
    unsafe extern "C" {{
        pub safe fn getpgid(pid: i32) -> i32;
    }}
}}

mod second {{
    unsafe extern "C" {{
        pub safe fn getpgid(pid: {0}) -> {0};
    }}
}}

fn main() {{
    println!("{{}} {{}}", first::getpgid(0), second::getpgid(0));
}}
"""
ASSUMED = "assumed C functions, whose contracts nothing checks: "
# Declarations that are refused, each with its call.
UNSUPPORTED = {
    "a float": ("pub safe fn declared_float(x: f64) -> u64;", "declared_float(1.5)"),
    "nine arguments": ("pub safe fn declared_nine(" + ", ".join(f"x{i}: u64" for i in range(9)) + ") -> u64;",
                       "declared_nine(0, 0, 0, 0, 0, 0, 0, 0, 0)"),
}


def build(kit, source, output, objects):
    return subprocess.run([sys.executable, "-B", BUILD, kit, source, "-o", output], capture_output=True, text=True,
                          env={**os.environ, "RATTLE_OBJECTS": str(objects or "")}, timeout=1800)


def route(said):
    """Which linker made the program, as the build says it."""
    if cached.C_FUNCTIONS in said:
        return "Apple's tools, for its C functions"
    return "Apple's tools, as the prefix has no linker" if cached.FALLBACK in said else "the kit's linker"


def plain(kit, folder):
    """The same prefix without the kit's linker."""
    (folder / "bin").mkdir(parents=True)
    (folder / "bin/rattle-bootstrap").symlink_to(kit / "bin/rattle-bootstrap")
    (folder / "lib").symlink_to(kit / "lib")
    return folder


def refused(kit, source, output, objects, wanted):
    done = build(kit, source, output, objects)
    if not done.returncode or wanted not in done.stderr or output.exists():
        sys.exit(f"FAIL: {source.name} was not refused with {wanted!r}:\n{done.stderr}")
    print(f"control: refused: {wanted}")


def unchanged(base, kit, folder, callee):
    """A program without C functions is the same file from a compiler without this feature."""
    built = []
    for number, prefix in enumerate((base, kit)):
        (folder / str(number)).mkdir()
        done = build(prefix, HERE.parent / "hello.rt", folder / str(number) / "hello", None)
        if done.returncode:
            sys.exit(f"FAIL: hello with {prefix}:\n{done.stderr}")
        built.append((folder / str(number) / "hello").read_bytes())
        print(f"hello, compiler {number + 1}: linked by {route(done.stderr)}")
        if (prefix / "bin/rattle-native").is_file() and route(done.stderr) != "the kit's linker":
            sys.exit("FAIL: a program without C functions didn't take the kit's linker")
    if built[0] != built[1]:
        sys.exit("FAIL: a program without C functions differs")
    print(f"control: hello has the same {len(built[0])} bytes from the compiler without C functions")


def check(kit, base, has_linker):
    with tempfile.TemporaryDirectory(prefix="rattle-declared-") as folder:
        folder = Path(folder)
        callee = folder / "callee.o"
        subprocess.run(["xcrun", "clang", "-arch", "arm64", "-mmacosx-version-min=26.0", "-O1", "-Wall", "-Werror",
                        "-c", HERE / "callee.c", "-o", callee], check=True)
        done = build(kit, HERE / "main.rt", folder / "program", callee)
        if done.returncode:
            sys.exit(f"FAIL: the build:\n{done.stderr}")
        print(f"main: linked by {route(done.stderr)}")
        if cached.C_FUNCTIONS not in done.stderr and has_linker:
            sys.exit("FAIL: the build didn't say that Apple's tools link it")
        # A group of its own, so that the answer can only be this process's.
        child = subprocess.Popen([folder / "program"], stdout=subprocess.PIPE, text=True, process_group=0)
        system = str(os.getpgid(child.pid))
        said = child.communicate(timeout=60)[0].splitlines()
        if (child.returncode, said) != (0, [system, *EXPECTED]) or system != str(child.pid):
            sys.exit(f"FAIL: status {child.returncode}, printed {said}; the system's group is {system}")
        assumed = [line[len(ASSUMED):] for line in done.stderr.splitlines() if line.startswith(ASSUMED)]
        if len(assumed) != 1 or sorted(assumed[0].split(", ")) != sorted(NAMES):
            sys.exit(f"FAIL: the build didn't name what it assumes: {assumed}")
        print(ASSUMED + assumed[0])
        if base:
            unchanged(base, kit, folder, callee)
        print(f"getpgid: {said[0]}, as the system says; mixed widths, Booleans and eight arguments in order")
        try:
            words.adapters(folder / "program")  # one call of each name, through one adapter
        except ValueError as error:
            sys.exit(f"FAIL: the calls of the C functions: {error}")
        print("each declared name is reached by one call")
        (folder / "system.rt").write_text(SYSTEM)
        done = build(kit, folder / "system.rt", folder / "system", None)
        if done.returncode:
            sys.exit(f"FAIL: the build with no object:\n{done.stderr}")
        child = subprocess.Popen([folder / "system"], stdout=subprocess.PIPE, text=True, process_group=0)
        said = child.communicate(timeout=60)[0]
        if (child.returncode, said) != (0, f"{child.pid}\n"):
            sys.exit(f"FAIL: with no object: status {child.returncode}, printed {said!r}")
        print(f"a program that calls only libSystem builds with no object, linked by {route(done.stderr)}")
        (folder / "same.rt").write_text(TWICE.format("i32"))
        done = build(kit, folder / "same.rt", folder / "same", None)
        if done.returncode:
            sys.exit(f"FAIL: two equal declarations of one C name:\n{done.stderr}")
        child = subprocess.Popen([folder / "same"], stdout=subprocess.PIPE, text=True, process_group=0)
        said = child.communicate(timeout=60)[0]
        if (child.returncode, said) != (0, f"{child.pid} {child.pid}\n"):
            sys.exit(f"FAIL: two equal declarations: status {child.returncode}, printed {said!r}")
        print("control: two equal declarations of one C name build and answer alike")
        (folder / "differing.rt").write_text(TWICE.format("u64"))
        refused(kit, folder / "differing.rt", folder / "differing", None,
                "has two declarations whose arguments or result differ")
        for name, text in (("pointer", POINTER), ("reserved", RESERVED), ("thread", THREAD), ("wrapped", WRAPPED), ("called", CALLED)):
            (folder / f"{name}.rt").write_text(text)
        refused(kit, folder / "pointer.rt", folder / "pointer", callee, "takes the address of the C function")
        refused(kit, folder / "called.rt", folder / "called", callee, "unsupported C signature")
        refused(kit, folder / "reserved.rt", folder / "reserved", callee, "is a name of the Mac runtime's")
        refused(kit, folder / "wrapped.rt", folder / "wrapped", callee, "`munmap` is a name of the Mac runtime's")
        refused(kit, folder / "thread.rt", folder / "thread", callee, "can't start a second thread")
        refused(kit, HERE / "main.rt", folder / "unbound", "", "has the C function declared_widths")
        (folder / "collision.c").write_text("void *calloc(unsigned long a, unsigned long b) { return 0; }\n")
        subprocess.run(["xcrun", "clang", "-arch", "arm64", "-mmacosx-version-min=26.0", "-c", folder / "collision.c",
                        "-o", folder / "collision.o"], check=True)
        refused(kit, HERE / "main.rt", folder / "collision", f"{callee} {folder / 'collision.o'}",
                "names that the runtime imports")
        for what, (declaration, call) in UNSUPPORTED.items():
            project = folder / what.replace(" ", "-")
            project.mkdir()
            (project / "main.rt").write_text(
                f'unsafe extern "C" {{\n    {declaration}\n}}\n\nfn main() {{\n    println!("{{}}", {call});\n}}\n')
            done = build(kit, project / "main.rt", project / "program", callee)
            wanted = "unsupported C signature"
            if not done.returncode or wanted not in done.stderr or (project / "program").exists():
                sys.exit(f"FAIL: {what} was not refused for its signature:\n{done.stderr}")
            print(f"control: {what} is refused: unsupported C signature")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kit", required=True, type=Path, help="Mac compiler prefix built from this checkout")
    parser.add_argument("--base", type=Path, help="a compiler prefix without this feature, to compare hello")
    arguments = parser.parse_args()
    kit, base = arguments.kit.resolve(), arguments.base and arguments.base.resolve()
    print(f"macOS {platform.mac_ver()[0]}, {platform.machine()}")
    if not (kit / "bin/rattle-native").is_file() or (base and not (base / "bin/rattle-native").is_file()):
        sys.exit("FAIL: give prefixes with the kit's linker (bin/rattle-native); the check makes the other kind itself")
    with tempfile.TemporaryDirectory(prefix="rattle-declared-kinds-") as kinds:
        for number, has_linker in enumerate((True, False)):
            print(f"-- a prefix {'with' if has_linker else 'without'} the kit's linker")
            check(*(p and (p if has_linker else plain(p, Path(kinds) / f"{number}-{name}"))
                    for name, p in (("kit", kit), ("base", base))), has_linker)
    print("PASS")


if __name__ == "__main__":
    main()
