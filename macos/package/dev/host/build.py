#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a trusted Rattle project with the installed Apple Silicon compiler."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
SHARE = HERE.parent
PREFIX = SHARE.parents[1]
sys.path[:0] = [str(HERE), str(SHARE / "macos")]
import cross

COMPILER = PREFIX / "bin/rattle-host"
LIBRARY = SHARE / "library"


def roots(source):
    units = cross.project(source)
    need = {d for _, _, deps in units for d in deps}
    for name in reversed(cross.LIBRARY):
        if name in need:
            need.update(cross.LIBRARY[name])
    crates = [(n, LIBRARY / n / "src/lib.rt", ds)
              for n, ds in cross.LIBRARY.items() if n in need]
    crates.extend((n, source.parent / path, ds) for n, path, ds in units)
    for _, path, _ in crates:
        if "," in str(path) or not path.is_file():
            raise ValueError(f"invalid or missing crate root {path}")
    return crates


def inputs(source, crates):
    # The compiler tracks proof inputs internally. Also catch edits to the
    # manifest or crate roots across the two separate compiler invocations.
    return {f: hashlib.sha256(f.read_bytes()).digest() for f in
            [source] + [path for _, path, _ in crates]}


def build(source, output, prove):
    compile_graph(source, output, roots(source), prove)


def compile_graph(source, output, crates, prove, *, fixture=False):
    if output.exists() or output.is_symlink():
        raise ValueError("choose a new output file")
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp).resolve()
        image, program = work / "image.s", work / "program"
        checked = inputs(source, crates)
        if prove:
            from proof import verify
            verify(COMPILER, SHARE, crates, work, fixture=fixture)
            if checked != inputs(source, crates):
                raise ValueError("source changed during proof check")
            print("Program MIR checked. The Mac executable and runtime remain unproved.",
                  file=sys.stderr, flush=True)
        args = [COMPILER, "build", "--unproved", "--threads", "4", "--target",
                "aarch64-macos", "--library-crates", ",".join(n for n, _, _ in crates if n in cross.LIBRARY),
                "--crate-name", crates[-1][0], "--output", image]
        for name, path, deps in crates:
            args.append(name + "=" + ",".join([str(path), *deps]))
        subprocess.run(args, cwd=work, stdin=subprocess.DEVNULL, check=True)
        cross.check_image(image)
        subprocess.run(["/bin/sh", cross.LINK, image, program], cwd=work, check=True,
                       stdin=subprocess.DEVNULL)
        if checked != inputs(source, crates):
            raise ValueError("source changed during compilation")
        os.link(program, output)


def main(argv):
    parser = argparse.ArgumentParser(prog="rattle-mac", description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("--quick", action="store_true", help="use hosted Quick code generation")
    parser.add_argument("--prove", action="store_true", help="require a Rattle MIR verdict first")
    parser.add_argument("--run", action="store_true", help="run the result with arguments after --")
    at = argv.index("--") if "--" in argv else len(argv)
    args = parser.parse_args(argv[:at])
    if not (args.quick or args.prove) or (at < len(argv) and not args.run):
        parser.error("select --quick or --prove, and use --run before program arguments")
    try:
        output = args.output.absolute()
        build(args.source.resolve(strict=True), output, args.prove)
        if args.run:
            os.execv(output, [str(output), *argv[at + 1:]])
    except subprocess.CalledProcessError as error:
        parser.exit(1, f"rattle-mac: {error.cmd[1]} failed with status {error.returncode}\n")
    except (ValueError, OSError) as error:
        parser.exit(1, f"rattle-mac: {error}\n")


if __name__ == "__main__":
    main(sys.argv[1:])
