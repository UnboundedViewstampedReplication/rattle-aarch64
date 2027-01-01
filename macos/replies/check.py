#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build program.rt with a hosted compiler and compare what it prints with program.txt.

  python3 -B macos/replies/check.py KIT/bin/rattle-host programs --library KIT/share/rattle/library

Each code generator builds it for the Mac and for ARM64 Linux, and compiles the
library again. This runs the Mac programs. Run the ones in programs/linux on
ARM64 Linux, each in an empty folder. No theorem covers any of them.
"""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import cross

MODES = {"baseline": "--baseline", "quick": "--quick", "o3": "-O3"}


def build(args, mode, target, output):
    with tempfile.TemporaryDirectory(dir=args.output) as tmp:
        work = Path(tmp)
        args.mode, image = MODES[mode], work / "image.s"
        command = [str(it) for it in cross.command(args, HERE / "program.rt", work)]
        if target == "linux":
            command[command.index("aarch64-macos")] = "aarch64-linux"
        subprocess.run(command, check=True, stdin=subprocess.DEVNULL, timeout=3600)
        if target == "macos":
            cross.check_image(image)
            subprocess.run(["/bin/sh", cross.LINK, image, output], check=True, stdin=subprocess.DEVNULL)
        else:
            image.rename(output)
            output.chmod(0o755)


def run(program):
    """What the program prints in an empty folder, where it can bind a path."""
    with tempfile.TemporaryDirectory(dir="/tmp") as folder:
        result = subprocess.run([program], cwd=folder, stdin=subprocess.DEVNULL, text=True,
                                capture_output=True, timeout=60)
    if result.returncode or result.stderr:
        raise ValueError(f"{program} returned {result.returncode}: {result.stderr[-2000:]}")
    return result.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("compiler", type=Path, help="trusted hosted Rattle compiler for this Mac")
    parser.add_argument("output", type=Path, help="new folder for the programs")
    parser.add_argument("--library", type=Path, help="matching library sources")
    args = parser.parse_args()
    failed = False
    try:
        args.compiler, args.image = str(args.compiler.resolve(strict=True)), None
        args.output = args.output.absolute()
        for target in ("macos", "linux"):
            (args.output / target).mkdir(parents=True)
        expected = (HERE / "program.txt").read_text()
        for mode in MODES:
            for target in ("macos", "linux"):
                build(args, mode, target, args.output / target / mode)
            printed = run(args.output / "macos" / mode)
            print(f"{mode}: {'as expected' if printed == expected else 'DIFFERENT'}", flush=True)
            if printed != expected:
                failed = True
                print(printed, end="", flush=True)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"replies: {error}\n")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
