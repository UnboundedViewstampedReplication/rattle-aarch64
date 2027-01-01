# SPDX-License-Identifier: Apache-2.0
"""Check emitted words, including instruction adjacency and register identity."""
from pathlib import Path
import hashlib
import re
import sys

root = Path(sys.argv[1])


def audit(words):
    svc, cas = [], []
    for i, x in enumerate(words):
        if x is None:
            continue
        if x & 0xffe0001f == 0xd4000001:
            if i == 0 or i+1 == len(words) or words[i-1] != 0xd5033bbf or words[i+1] != 0xd5033bbf:
                raise ValueError(f"SVC without DMB ISH pair on line {i+1}")
            svc.append(i)
        if x & 0x3fe0fc00 == 0x08e0fc00:
            reg = (x >> 16) & 31
            if i == 0 or reg == 31 or words[i-1] != 0xb4000020 | reg:
                raise ValueError(f"CASAL without CBZ on X{reg} to next instruction on line {i+1}")
            cas.append(i)
    if not svc or not cas:
        raise ValueError("missing SVC or CASAL")
    return svc, cas


for profile in ("linux", "libc"):
    data = (root / profile / "all.s").read_bytes()
    words = [int(m[1], 16) if (m := re.match(r"\s*\.inst\s+0x([\da-fA-F]+)", line)) else None
             for line in data.decode().splitlines()]
    svc, cas = audit(words)
    for i, replacement in [(svc[0]-1, 0xd503201f), (cas[0]-1, words[cas[0]-1] ^ 1)]:
        bad = words.copy()
        bad[i] = replacement
        try:
            audit(bad)
        except ValueError:
            continue
        raise ValueError("negative control passed")
    print(profile, "svc", len(svc), "casal", len(cas), "mutants rejected 2", hashlib.sha256(data).hexdigest())

rows = (root / "words").read_text().splitlines()
if len(rows) != 8:
    raise ValueError("expected two probe rows per width")
for k in range(4):
    size = k << 30
    for j, (name, expected) in enumerate([
        ("virtual", [size|0x08dffc01, size|0x089ffc01, None, 0xb4000030, size|0x08f0fc02, None, None, None]),
        ("sync", [size|0x08dffc02, size|0x38e28002, size|0x38e20002, 0xb4000029, size|0x08e9fc02])
    ]):
        tag, *items = rows[2*k+j].split()
        if tag != name or len(items) != len(expected) or any(
                n is not None and int(v, 16) != n for n, v in zip(expected, items)):
            raise ValueError(f"unexpected {name} words for width {8<<k}")
print("PASS virtual and sync lowering across 8, 16, 32, 64 bits")
