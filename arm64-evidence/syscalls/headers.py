#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Write headers.tsv, the system call numbers of the pinned kernel headers.

usage: headers.py DIR [--check]

DIR has the two packages of PACKAGES, which README.md says how to download. Each must have the
SHA-256 given here. With --check, compare headers.tsv with them and write nothing. Needs dpkg-deb.
"""
import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

RECORD = Path(__file__).resolve().parent / "headers.tsv"
# For each machine, a package of https://archive.ubuntu.com/ubuntu/pool/main/c/cross-toolchain-base/,
# its SHA-256 and the header in it.
PACKAGES = {
    "x86-64": ("linux-libc-dev-amd64-cross_7.0.0-13.13cross1_all.deb",
               "4271b9de775fcc1c9ba50293dac31ffdf84af137cc7f109c4bd12d87dce526af",
               "usr/x86_64-linux-gnu/include/asm/unistd_64.h"),
    "arm64": ("linux-libc-dev-arm64-cross_7.0.0-13.13cross1_all.deb",
              "3752af8900d16be48d042b232b0dac75e47411305ecb486b544ac77eb8759ac4",
              "usr/aarch64-linux-gnu/include/asm/unistd_64.h"),
}


def numbers(header):
    """name -> number, from a header that defines each call by a literal number."""
    lines = re.findall(r"^#define __NR_(.*)$", header, re.M)
    calls = dict(line.split() for line in lines)
    if len(calls) != len(lines) or len(set(calls.values())) != len(calls):
        sys.exit("a name or a number is twice in a header")
    return {name: int(number) for name, number in calls.items()}


def record(packages):
    lines, columns = ["# Written by headers.py. The numbers of Linux 7.0, or - where a machine lacks the call."], []
    for machine, (package, digest, header) in PACKAGES.items():
        found = hashlib.sha256((packages / package).read_bytes()).hexdigest()
        if found != digest:
            sys.exit(f"{package} has the SHA-256 {found}, not {digest}")
        with TemporaryDirectory() as out:
            subprocess.run(["dpkg-deb", "-x", packages / package, out], check=True)
            columns.append(numbers((Path(out) / header).read_text()))
        lines.append(f"# {machine}: {header} of {package}, SHA-256 {digest}")
    lines.append("call\t" + "\t".join(PACKAGES))
    for call in sorted(set().union(*columns)):
        lines.append("\t".join([call, *(str(column.get(call, "-")) for column in columns)]))
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("packages", type=Path, metavar="DIR")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    text = record(args.packages)
    if not args.check:
        RECORD.write_text(text)
    elif RECORD.read_text() != text:
        sys.exit("headers.tsv differs from the packages")
    print(f"headers.tsv has {len(text.splitlines()) - len(PACKAGES) - 2} calls, as the packages do")


if __name__ == "__main__":
    main()
