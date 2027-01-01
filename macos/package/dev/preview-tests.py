#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Try the test command with an installed 0.4.1 kit. Writes only a new directory."""
import argparse
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import driver_files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path, help="directory containing bin/rattle-mac and lib")
    parser.add_argument("destination", type=Path, help="new directory for the preview")
    args = parser.parse_args()
    kit = args.kit.absolute()
    out = args.destination.absolute()
    for part in ("bin/rattle-mac", "bin/rattle-native", "bin/rattle-host", "bin/rattle-bootstrap",
                 "lib/std.object", "share/rattle/host/build.py", "share/rattle/macos/cross.py"):
        if not (kit / part).is_file():
            parser.error(f"kit lacks {part}")
    if out.resolve().is_relative_to(kit.resolve()):
        parser.error("choose a directory outside the installed kit")
    try:
        out.mkdir()
    except OSError as error:
        parser.error(str(error))
    host = out / "share/rattle/host"
    host.mkdir(parents=True)
    (out / "bin").mkdir()
    # Leave existing compilers, proof inputs and the user's PATH alone.
    for folder, exclude in (("bin", "rattle-mac"), ("share/rattle", "host"), ("share/rattle/host", "tests")):
        for path in (kit / folder).iterdir():
            if path.name != exclude:
                (out / folder / path.name).symlink_to(path)
    for folder in ("lib", "libexec", "tools"):
        if (kit / folder).exists():
            (out / folder).symlink_to(kit / folder)
    shutil.copy(HERE / "rattle-mac", out / "bin")
    for path, name in driver_files.SOURCES.items():
        if name.startswith("tests/"):
            (host / name).parent.mkdir(exist_ok=True)
            shutil.copyfile(HERE.parents[2] / path, host / name)
    print(out / "bin/rattle-mac")


if __name__ == "__main__":
    main()
