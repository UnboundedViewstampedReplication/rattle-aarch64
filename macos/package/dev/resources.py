#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Create the hosted compiler and matching launcher resources for a Homebrew tap."""
import argparse
import gzip
import lzma
from pathlib import Path
import shutil
import subprocess
import tempfile

import bundle
import driver_files


def driver(emitter, target):
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", emitter], check=True)
        shutil.copy(emitter, folder / "rattle-emit")
        checker = Path(emitter).parent / "rattle-mac-check"
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", checker], check=True)
        shutil.copy(checker, folder / "rattle-mac-check")
        driver_files.stage(bundle.REPO, folder)
        bundle.archive(folder, target)


def hosted(source, notices, target):
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "hosted"
        for name in ("bin/rattle-host", "bin/antt-core"):
            binary = source / name
            subprocess.run(["/usr/bin/codesign", "--verify", "--strict", binary], check=True)
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(binary, folder / name)
        for item in ("share/rattle/logic", "share/rattle/library"):
            shutil.copytree(source / item, folder / item, symlinks=True)
        shutil.copytree(notices, folder / "notices/antt/hosted", symlinks=True)
        interim = Path(tmp) / "compiler.tar.gz"
        bundle.archive(folder, interim)
        with gzip.open(interim, "rb") as src, lzma.open(target, "xb", preset=2) as dst:
            shutil.copyfileobj(src, dst, 1024 * 1024)
        print(bundle.pack.install.digest(target), target.name)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--assets", type=Path, help="host binaries and compiler inputs")
    mode.add_argument("--emitter", type=Path, help="native rattle-emit for the proof driver")
    cli.add_argument("--notices", type=Path, help="extra dependency notices for the host")
    args = cli.parse_args()
    if bool(args.assets) != bool(args.notices):
        cli.error("--assets and --notices must be supplied together")
    if args.assets:
        hosted(args.assets, args.notices, args.output)
    else:
        driver(args.emitter, args.output)
