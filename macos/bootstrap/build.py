#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a .rt program or a .crates project using the native bootstrap CLI."""
import argparse
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import cross

LIBS = "core,os,access,heap,global,alloc,std"
KINDS = ("interface", "codegen-interface", "object")
LIB_FILES = tuple(f"{name}.{kind}" for name in LIBS.split(",") for kind in KINDS)


def run(*args, **kwargs):
    return subprocess.run(args, check=True, stdin=subprocess.DEVNULL, timeout=1800, **kwargs)


def compile_project(compiler, library, source, work, image, *, linux=False):
    """Use the exact library objects belonging to this compiler generation."""
    units = cross.project(source)
    files = {name: library / name for name in LIBS.split(",")}
    common = ("--library-crates", LIBS)
    for name, root, deps in units:
        prefix = work / name
        inputs = []
        for dep in deps:
            inputs += ["--interface", files[dep].with_suffix(".interface"),
                       "--codegen-interface", files[dep].with_suffix(".codegen-interface")]
        for kind in KINDS:
            output = prefix.with_suffix("." + kind)
            options = ["--baseline"] if kind == "object" else []
            run(compiler, kind, *common, "--crate-name", name, "--output", output,
                *options, *inputs, root, cwd=source.parent)
            if not output.is_file() or output.stat().st_size == 0:
                raise ValueError(f"{kind} did not write {output}")
        files[name] = prefix
    target = [] if linux else ["--target", "aarch64-macos"]
    run(compiler, "link", *common, "--crate-name", units[-1][0], "--output", image,
        "--unproved", *target, *(p.with_suffix(".object") for p in files.values()),
        cwd=source.parent)


def link(image, output):
    cross.check_image(image)
    run("/bin/sh", cross.LINK, image, output)


def require_mac():
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise ValueError("the native bootstrap requires Apple Silicon")


def build(prefix, source, output, emit_asm=False):
    require_mac()
    if output.exists() or output.is_symlink():
        raise ValueError(f"choose a new output file, found {output}")
    if source.suffix not in (".rt", ".crates"):
        raise ValueError("expected a .rt or .crates source")
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp).resolve()
        image = work / "image.s"
        compile_project(prefix / "bin/rattle-bootstrap", prefix / "lib", source, work, image)
        if emit_asm:
            cross.check_image(image)
            artifact = image
        else:
            artifact = work / "program"
            link(image, artifact)
        os.link(artifact, output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="directory created by mac.py")
    parser.add_argument("source", type=Path)
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("--emit-asm", action="store_true", help="stop before the Apple linker")
    parser.add_argument("--run", action="store_true", help="execute a trusted program after linking")
    args = parser.parse_args()
    if args.run and args.emit_asm:
        parser.error("--run requires an executable")
    try:
        output = args.output.absolute()
        build(args.prefix.resolve(strict=True), args.source.resolve(strict=True), output, args.emit_asm)
        if args.run:
            return subprocess.run([output]).returncode
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"build: {error}\n")


if __name__ == "__main__":
    sys.exit(main())
