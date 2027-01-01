#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a static library and optional dylib from a .crates project with no main, using this Mac kit."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
SHARE = HERE.parents[1]
PREFIX = SHARE.parents[1]
sys.path.insert(0, str(HERE))
from build import cross, library


def main():
    parser = argparse.ArgumentParser(prog="rattle-mac staticlib", description=__doc__, allow_abbrev=False)
    parser.add_argument("manifest", type=Path, help="a .crates file of library crates")
    parser.add_argument("-o", "--output", type=Path, required=True, help="a directory to create")
    parser.add_argument("--name", help="library name, required with --dylib")
    parser.add_argument("--dylib", action="store_true",
                        help="also emit a relocatable dylib. Call NAME_start before using either library")
    parser.add_argument("--unproved", action="store_true", required=True,
                        help="skip proof checking, required for archive output")
    args = parser.parse_args()
    if args.name is None:
        if args.dylib:
            parser.error("--dylib needs --name for its startup symbol")
        args.name = "rattle_exports"
    try:
        manifest = args.manifest.resolve(strict=True)
        if manifest.suffix != ".crates" or not manifest.is_file():
            raise ValueError("expected a .crates file")
        out = args.output.absolute()
        if out.exists() or out.is_symlink():
            raise ValueError(f"choose a new output directory, found {out}")
        native = argparse.Namespace(compiler=PREFIX / "bin/rattle-host", library=SHARE / "library",
                                    mode="--baseline", image=None)
        with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
            work = Path(tmp).resolve()
            command = cross.command(native, manifest, work)
            subprocess.run(command, cwd=work, check=True, stdin=subprocess.DEVNULL)
            built = work / "built"
            library(manifest, [], work / "image.s", args.name, built,
                    dylib=args.dylib, explicit_start=args.dylib)
            built.rename(out)
    except subprocess.CalledProcessError as error:
        parser.exit(1, f"staticlib: {error.cmd[0]} failed with status {error.returncode}\n")
    except (OSError, ValueError) as error:
        parser.exit(1, f"staticlib: {error}\n")


if __name__ == "__main__":
    main()
