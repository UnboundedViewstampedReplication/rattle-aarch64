#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the hosted Apple Silicon CLI in Quick and O3 modes on trusted local sources."""
import argparse
import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

MAC = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(MAC / "llvm"), str(MAC / "optimizer"), str(MAC)]
import run as llvm
import mir_replay
import cross
import macho
import validate


def compile_one(compiler, roots, source, work, name, o3):
    mode = "o3" if o3 else "quick"
    flags = ["build", "--unproved", "--threads", "1", "--target", "aarch64-linux",
             "--library-crates", ",".join(cross.LIBRARY), "--crate-name", "app"]
    if o3:
        flags.extend(["-O3", "--no-fallback"])
    elf = work / (name + ".elf")
    # Use relative names for the app. The hosted compiler reads all seven
    # library crates from source, without bootstrap objects or cached MIR.
    cmd = [compiler, *flags, "--output", elf.name, *roots, "app=" + source.name + ",core,std"]
    print(f"Building {source.name} with hosted Rattle {mode}", flush=True)
    result = subprocess.run(cmd, check=False, capture_output=True, stdin=subprocess.DEVNULL,
                            cwd=work, timeout=3600)
    if result.returncode or result.stdout:
        raise ValueError(f"{mode} build exited {result.returncode}: "
                         f"{result.stderr[:2048]!r} {result.stdout[:512]!r}")
    notes = result.stderr.decode("utf-8").splitlines()
    output = mir_replay.link(work, elf, name)
    offsets = validate.check(elf, output, ["app::main"])
    return {"generator": mode, "proved": False, "flags": flags, "notes": notes,
            "source": source.name, "source_sha256": llvm.digest(source),
            "elf_sha256": llvm.digest(elf), "mach_o_sha256": llvm.digest(output),
            "matching_code_offsets": offsets}


def check(compiler, library, destination, extra=()):
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise ValueError("use an Apple Silicon Mac")
    if destination.exists() or destination.is_symlink():
        raise ValueError("choose a new output directory")
    if len(extra) > 128 or any(type(n) is not int or not 0 <= n < 2**32 for n in extra):
        raise ValueError("supply at most 128 additional u32 inputs")
    values = list(dict.fromkeys((*llvm.DEFAULTS, 319, 320, *extra)))
    compiler = compiler.resolve(strict=True)
    library = library.resolve(strict=True)
    macho.layout(compiler, 2)
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", compiler], check=True, timeout=60)
    identity = mir_replay.digest(compiler)
    roots = []
    hashes = {}
    for name, deps in cross.LIBRARY.items():
        path = library / name / "src/lib.rt"
        if "," in str(path):
            raise ValueError("a library path cannot contain a comma")
        roots.append(name + "=" + ",".join([str(path), *deps]))
        hashes[name] = llvm.digest(path)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        work = Path(tmp).resolve() / "outputs"
        work.mkdir()
        writer = mir_replay.translator(work)
        hello = work / "hello.rt"
        shutil.copyfile(MAC / "hello.rt", hello)
        first = compile_one(compiler, roots, hello, work, "hello-quick", False)
        result = subprocess.run([work / "hello-quick"], stdin=subprocess.DEVNULL,
                                check=True, capture_output=True, timeout=15)
        if result.stdout != b"Hello from ARM64\n" or result.stderr:
            raise ValueError("wrong Quick hello output")
        first["stdout"] = result.stdout.decode("ascii")
        print("PASS hosted Quick hello", flush=True)

        source = MAC / "llvm/example.rt"
        versions, _ = llvm.build(work, source, None)
        app = work / "native.rt"
        quick = compile_one(compiler, roots, app, work, "rattle-quick", False)
        optimized = compile_one(compiler, roots, app, work, "rattle-o3", True)
        if quick["source_sha256"] != optimized["source_sha256"]:
            raise ValueError("the two builds used different app sources")
        if quick["elf_sha256"] == optimized["elf_sha256"]:
            raise ValueError("the two modes unexpectedly emitted the same executable")
        names = ["rattle-quick", "rattle-o3", "llvm-o3", "reference"]
        rows = llvm.compare_all(work, names, values)
        if identity != mir_replay.digest(compiler) or llvm.digest(source) != llvm.digest(work / "input.rt"):
            raise ValueError("compiler or input changed during comparison")
        for name, digest in hashes.items():
            if digest != llvm.digest(library / name / "src/lib.rt"):
                raise ValueError(f"{name} library root changed during comparison")
        report = {"scope": "hosted unproved builds and a finite u32 comparison",
                  "macos": platform.mac_ver()[0], "compiler_sha256": identity,
                  "library_root_sha256": hashes, "writer_source_sha256": writer,
                  "hello": first, "native_rattle_quick": quick, "native_rattle_o3": optimized,
                  "tools": versions, "results": rows, "programs": names,
                  "files": {p.name: llvm.digest(p) for p in work.iterdir()}}
        (work / "results.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        work.rename(destination)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiler", type=Path, help="trusted native hosted rattle executable")
    parser.add_argument("--library", type=Path, default=cross.ROOT / "library",
                        help="matching Rattle source library, default rattle/library")
    parser.add_argument("--input", type=int, action="append", default=[], help="extra decimal u32")
    parser.add_argument("-o", "--output", type=Path, required=True, help="new directory")
    args = parser.parse_args()
    try:
        report = check(args.compiler, args.library, args.output.absolute(), args.input)
    except (ValueError, KeyError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"hosted comparison: {error}\n")
    print(f"PASS {len(report['results'])} inputs across {', '.join(report['programs'])}")


if __name__ == "__main__":
    main()
