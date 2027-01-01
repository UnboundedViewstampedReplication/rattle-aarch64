#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a static library and optional dylib from a .crates project with no main, using this Mac kit."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
SHARE = HERE.parents[1]
PREFIX = SHARE.parents[1]
sys.path.insert(0, str(HERE))
from build import cross, exports, library, read


def check_contracts(manifest, directory):
    # Compile exactly the same private source tree that passed the check.
    # No links to other source trees or open-ended input paths.
    if directory.is_relative_to(manifest.parent):
        raise ValueError("use an output directory outside the library source tree")
    root = directory / "sources"
    shutil.copytree(manifest.parent, root, symlinks=True)
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"{path.relative_to(root)}: linked source in a checked library")
    copy = root / manifest.name
    units = cross.project(copy)
    roots = [root / path for _, path, _ in units]
    allowed = {"u8", "u16", "u32", "u64", "i8", "i16", "i32", "i64", "bool", "f32", "f64"}
    sources = sorted({p for r in roots for p in r.parent.rglob("*.rt")} | set(roots))
    for path, text in zip(sources, read(sources)):
        for assumes, name, args, result in exports(text):
            if assumes or any(t not in allowed for _, t in args) or result.strip() not in allowed | {""}:
                raise ValueError(f"{path.relative_to(root)}: {name}: checked bindings require "
                                 "scalar parameters, a scalar or unit result and no caller obligations")
    checked = subprocess.run([PREFIX / "bin/rattle-mac", copy, "--prove", "--library"],
                             stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    sys.stderr.write(checked.stderr.replace(str(root), str(manifest.parent)))
    confirmation = f"Checked {units[-1][0]} and the crates below it. No program or verdict."
    if checked.returncode or confirmation not in checked.stderr.splitlines():
        # Some proof goals only name the generated AnTT module. Include
        # the caller's real source path even after the snapshot is gone.
        for name, path, _ in units:
            print(f"{manifest.parent / path}: source of crate {name}", file=sys.stderr)
        raise ValueError(f"{manifest}: library contract check failed")
    return copy


def main():
    parser = argparse.ArgumentParser(prog="rattle-mac staticlib", description=__doc__, allow_abbrev=False)
    parser.add_argument("manifest", type=Path, help="a .crates file of library crates")
    parser.add_argument("-o", "--output", type=Path, required=True, help="a directory to create")
    parser.add_argument("--name", help="library name, required with --dylib")
    parser.add_argument("--dylib", action="store_true",
                        help="also emit a relocatable dylib. Call NAME_start before using either library")
    parser.add_argument("--unproved", action="store_true", required=True,
                        help="required for archive output, which has no machine-code proof")
    parser.add_argument("--check-contracts", action="store_true",
                        help="require library source proofs before emitting the unproved archive")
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
            if args.check_contracts:
                manifest = check_contracts(manifest, work)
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
