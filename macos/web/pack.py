#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Package only published web assets plus the repository license and notices."""

import argparse
from pathlib import Path
import re
from zipfile import ZipFile, ZipInfo

WEB = Path(__file__).resolve().parent
ROOT = WEB.parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    files = [ROOT / "LICENSE", ROOT / "NOTICE"]
    for name in (WEB / "public.txt").read_text().splitlines():
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*\.[a-zA-Z0-9]+", name):
            parser.error(f"unexpected asset name {name!r}")
        if name not in {"sitemap.xml", "indexnow.txt"}:
            files.append(WEB / name)
    if len(set(files)) != len(files) or any(p.is_symlink() or not p.is_file() for p in files):
        parser.error("check for missing, linked or duplicate assets")
    # A stable date and uncompressed bytes keep the two CI jobs reproducible.
    with ZipFile(args.output, "x") as archive:
        for path in files:
            member = ZipInfo(f"Rattle-ARM64/{path.name}")
            member.create_system = 3
            member.external_attr = 0o100644 << 16
            archive.writestr(member, path.read_bytes())


if __name__ == "__main__":
    main()
