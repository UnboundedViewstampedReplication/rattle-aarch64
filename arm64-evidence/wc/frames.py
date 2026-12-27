#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Bind a proof's word list to a specific Mach-O section and offset."""
import argparse
import hashlib
from pathlib import Path
import re
import subprocess

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("profile", choices=["native", "hosted"])
parser.add_argument("image", type=Path)
args = parser.parse_args()
module, offset = {"native": ("NativeFrame", 32), "hosted": ("Frame", 0)}[args.profile]
source = Path(__file__).parent / "src" / (module + ".antt")
body = source.read_text().split("words = [", 1)[1].split("]", 1)[0]
expected = [int(x.strip(), 16) for x in body.split(",")]
output = subprocess.check_output(
    ["xcrun", "otool", "-s", "__RTEXT", "__text", str(args.image.resolve())], text=True)
words = {}
for row in output.splitlines():
    if re.fullmatch(r"[a-fA-F0-9]{16}(?:\s+[a-fA-F0-9]{8})+\s*", row):
        address, *values = row.split()
        for i, word in enumerate(values):
            words[int(address, 16) + i * 4] = int(word, 16)
if not words:
    raise SystemExit("missing __RTEXT,__text words")
start = min(words) + offset
actual = [words[start + 4*i] for i in range(len(expected))]
if actual != expected:
    raise SystemExit(f"{module} differs from Mach-O at section offset {offset}: {actual}")
print("sha256", hashlib.sha256(args.image.read_bytes()).hexdigest())
print("PASS", module, "__RTEXT,__text", hex(start), *(f"{w:08x}" for w in actual))
