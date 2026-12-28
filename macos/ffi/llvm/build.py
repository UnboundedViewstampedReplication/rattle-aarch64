#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a direct Apple Silicon dylib for the Rattle u32 and callback subset."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import re
import shlex
import subprocess
import sys
import tempfile

from foreign import Module

CLANG = "/usr/bin/clang"
RUST = ["rustc", "--edition=2021", "--target", "aarch64-apple-darwin",
        "-Copt-level=3", "-Cpanic=abort"]


def run(cmd, cwd):
    result = subprocess.run(cmd, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
                            timeout=120, encoding="utf-8")
    if result.returncode:
        raise ValueError(f"{cmd[0]} failed ({result.returncode})\n{result.stderr[-2000:]}")
    return result.stdout, result.stderr


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path, ext):
    if (path.suffix != ext or path.is_symlink() or not path.is_file()
            or path.stat().st_size > (32768 if ext == ".rt" else 1024 * 1024)):
        raise ValueError(f"expected a regular {ext} source")
    return path.read_bytes()


def rust(crate, work):
    run([*RUST, "--crate-name", crate, "--crate-type=rlib", "crate.rs",
         "-o", "libprovider.rlib"], work)
    _, notes = run([*RUST, "--crate-name", "rattle_adapters", "--crate-type=staticlib",
                    "--extern", f"{crate}=libprovider.rlib", "--print=native-static-libs",
                    "adapters.rs", "-o", "libadapters.a"], work)
    native = re.findall(r"^.*?native-static-libs: (.*)$", notes, re.M)
    if len(native) != 1:
        raise ValueError("rustc did not report native static library requirements")
    return shlex.split(native[0])


def check_std(lib, libs, work):
    """Refuse a Rust file that exports a name which Rust's std takes from the system.

    The linker gives such a function std's own calls without a warning. A library of
    nothing but std shows which names those are.
    """
    def names(flags, path):
        return set(run(["/usr/bin/nm", flags, path], work)[0].split())

    with tempfile.TemporaryDirectory() as tmp:
        root, archive, std = (Path(tmp).resolve() / n for n in ("std.rs", "std.a", "std.dylib"))
        root.touch()
        run([*RUST, "--crate-name", "rattle_std", "--crate-type=staticlib", root, "-o", archive], work)
        run([CLANG, "-arch", "arm64", "-dynamiclib", "-Wl,-all_load", archive, *libs, "-o", std], work)
        wanted = names("-uj", std)
    taken = sorted((wanted - names("-uj", lib)) & names("-Uj", lib))
    if taken:
        raise ValueError("the Rust file defines names that Rust's std takes from the system: "
                         + " ".join(taken))


def compile_inputs(source, c_source, rust_source, work):
    module = Module(source.decode("ascii"))
    if bool(module.c) != (c_source is not None) or bool(module.rust) != (rust_source is not None):
        raise ValueError("supply exactly the C and Rust sources declared by the .rt file")
    (work / "module.rt").write_bytes(source)
    (work / "module.ll").write_text(module.lower())
    (work / "rattle.h").write_text(module.header())
    (work / "rattle.rs").write_text(module.bindings())
    exports = sorted("_" + sig.name for sig in module.exports)
    (work / "exports.txt").write_text("\n".join(exports) + "\n")
    cc = [CLANG, "-arch", "arm64", "-O3"]
    run([*cc, "-S", "-x", "ir", "-Wno-override-module", "module.ll", "-o", "module.s"], work)
    run([*cc, "-c", "module.s", "-o", "module.o"], work)
    link = ["module.o"]
    if c_source is not None:
        (work / "imports.c").write_bytes(c_source)
        run([*cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-include", "rattle.h",
             "-c", "imports.c", "-o", "imports.o"], work)
        supplied, _ = run(["/usr/bin/nm", "-gUj", "imports.o"], work)
        if sorted(supplied.splitlines()) != sorted("_" + s.name for s in module.c):
            raise ValueError("the C file must define exactly the declared public functions")
        link += ["imports.o"]
    if rust_source is not None:
        (work / "crate.rs").write_bytes(rust_source)
        (work / "adapters.rs").write_text(module.shims())
        libs = rust(module.crate, work)
        link += ["libadapters.a", *libs]
    lib = "librattle.dylib"
    run([*cc, "-dynamiclib", "-Wl,-install_name,@rpath/" + lib,
         "-Wl,-exported_symbols_list,exports.txt", *link, "-o", lib], work)
    if rust_source is not None:
        check_std(lib, libs, work)
    run(["/usr/bin/codesign", "--force", "--sign", "-", lib], work)
    run(["/usr/bin/codesign", "--verify", "--strict", lib], work)
    run(["/usr/bin/lipo", lib, "-verify_arch", "arm64"], work)
    exported, _ = run(["/usr/bin/nm", "-gUj", lib], work)
    if sorted(exported.splitlines()) != exports:
        raise ValueError(f"unexpected Mach-O exports: {exported}")
    return {"architecture": "arm64", "frontend": "Rattle Rust dialect u32 subset to LLVM",
            "proved": False, "bootstrap": False, "exports": exports,
            "imports_c": [s.name for s in module.c],
            "imports_rust": [f"{module.crate}::{t}" for _, t in module.rust],
            "files_sha256": {p.name: digest(p) for p in work.iterdir()}}


def build(source, destination, c=None, crate=None):
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise ValueError("this builder requires Apple Silicon")
    if destination.exists() or destination.is_symlink():
        raise ValueError("choose a new output directory")
    sources = [p for p in (source, c, crate) if p is not None]
    data = [read(source, ".rt"), read(c, ".c") if c else None, read(crate, ".rs") if crate else None]
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        work = Path(tmp).resolve() / "products"
        work.mkdir()
        report = compile_inputs(*data, work)
        if [p.read_bytes() for p in sources] != [d for d in data if d is not None]:
            raise ValueError("input changed during compilation")
        (work / "build.json").write_text(json.dumps(report, sort_keys=True, indent=2) + "\n")
        work.rename(destination)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--c", type=Path, help="single trusted C file")
    parser.add_argument("--rust", type=Path, help="single trusted Rust crate")
    parser.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = build(args.source, args.output, args.c, args.rust)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"build: {error}\n")
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
