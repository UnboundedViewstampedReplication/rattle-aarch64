#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Split a release archive into parts and join the parts to the same bytes.

  python3 parts.py split ARCHIVE FOLDER
  python3 parts.py join FOLDER NAME OUTPUT

split writes NAME.a, NAME.b, ... (11 MiB each, the last one shorter), their SHA256SUMS and NAME.sha256, the whole
archive's. join takes the parts in the order of SHA256SUMS and writes OUTPUT only if every part and the whole match.
"""
import argparse
import hashlib
from pathlib import Path
import re
import string

SIZE = 11 * 1024 * 1024


def digest(data):
    return hashlib.sha256(data).hexdigest()


def split(archive, folder, size=SIZE):
    data = archive.read_bytes()
    parts = [data[at:at + size] for at in range(0, len(data), size)]
    if not 1 < len(parts) <= 26:
        raise ValueError(f"{archive.name}: {len(parts)} parts of {size} bytes; expected 2 to 26")
    folder.mkdir()
    sums = []
    for letter, part in zip(string.ascii_lowercase, parts):
        name = f"{archive.name}.{letter}"
        (folder / name).write_bytes(part)
        sums.append(f"{digest(part)}  {name}\n")
    (folder / "SHA256SUMS").write_text("".join(sums))
    (folder / f"{archive.name}.sha256").write_text(f"{digest(data)}  {archive.name}\n")


def join(folder, name, output, whole=None):
    """`whole` is the archive's SHA-256; without it NAME.sha256 says it."""
    whole = whole or (folder / f"{name}.sha256").read_text().split()[0]
    listed = [line.split("  ", 1) for line in (folder / "SHA256SUMS").read_text().splitlines()]
    parts = [(sha, part) for sha, part in listed if re.fullmatch(re.escape(name) + r"\.[a-z]", part)]
    if not parts:
        raise ValueError(f"SHA256SUMS lists no part of {name}")
    data = bytearray()
    for sha, part in parts:
        if not (folder / part).is_file():
            raise ValueError(f"{part} is missing")
        piece = (folder / part).read_bytes()
        if digest(piece) != sha:
            raise ValueError(f"{part} does not match SHA256SUMS")
        data += piece
    if digest(data) != whole:
        raise ValueError(f"the joined parts are not {name}: a part is left out or they are in the wrong order")
    with output.open("xb") as stream:
        stream.write(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    modes = parser.add_subparsers(dest="mode", required=True)
    one = modes.add_parser("split")
    one.add_argument("archive", type=Path)
    one.add_argument("folder", type=Path, help="a new folder")
    two = modes.add_parser("join")
    two.add_argument("folder", type=Path)
    two.add_argument("name", help="the archive's file name")
    two.add_argument("output", type=Path, help="a new file")
    args = parser.parse_args()
    try:
        if args.mode == "split":
            split(args.archive, args.folder)
        else:
            join(args.folder, args.name, args.output)
    except (OSError, ValueError) as error:
        raise SystemExit(f"refused: {error}")


if __name__ == "__main__":
    main()
