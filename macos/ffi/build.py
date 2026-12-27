#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a native worker and process-isolated callback libraries on Apple Silicon."""
import argparse
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import cross
from bindings import generate


def run(*args, timeout=90):
    subprocess.run(args, check=True, timeout=timeout, stdin=subprocess.DEVNULL)


def build(source, destination, native=None):
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise ValueError("requires Apple Silicon")
    if destination.exists() or destination.is_symlink():
        raise ValueError("choose a new output directory")
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        work = Path(tmp).resolve()
        output = work / "bridge"
        output.mkdir()
        image = work / "guest.s"
        if native:
            run(sys.executable, "-B", HERE.parent / "bootstrap/build.py", native, source,
                "--emit-asm", "-o", image, timeout=1800)
        elif source.suffix == ".s":
            shutil.copyfile(source, image)
        else:
            raise ValueError("provide --native PREFIX for Rattle sources or supply assembly")
        cross.check_image(image)
        run("/bin/sh", cross.LINK, image, output / "guest")
        generate(output)
        obj = work / "bridge.o"
        cc = ["xcrun", "clang", "-arch", "arm64", "-mmacosx-version-min=15.0"]
        run(*cc, "-O2", "-Wall", "-Wextra", "-Werror", "-I", output,
            "-c", HERE / "bridge.c", "-o", obj)
        run("xcrun", "ar", "rcs", output / "librattleffi.a", obj)
        dynamic = output / "librattleffi.dylib"
        run(*cc, "-dynamiclib", "-install_name", "@rpath/" + dynamic.name, obj, "-o", dynamic)
        run("/usr/bin/codesign", "--verify", "--strict", dynamic)
        output.rename(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="trusted .s or .rt/.crates with --native")
    parser.add_argument("--native", type=Path, help="native bootstrap prefix")
    parser.add_argument("-o", "--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        build(args.source, args.output, args.native)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f"build: {error}\n")
