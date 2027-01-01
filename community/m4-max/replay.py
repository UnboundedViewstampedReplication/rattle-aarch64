#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare a second Apple Silicon recording with the M2 Max reference."""
import argparse
import hashlib
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
WC = HERE.parents[1] / "arm64-evidence" / "wc"
REFERENCE = WC / "records"
sys.path.insert(0, str(WC / "oracle"))
from compare import FIELDS, read  # noqa: E402

# Published by cmdaniel in issue 83, comment 8215042702.
DIGESTS = {
    "before.txt": "333f33a0b64d1d6726a2b7982d0da8e126cc9672e0d22e9e580d16810896af3f",
    "after.txt": "d1d16a90095459cf204ff50c82bda8918c04da7656b5740e3b86427d046e1177",
}


def replay(folder):
    if folder.resolve() == HERE:
        for name, digest in DIGESTS.items():
            if hashlib.sha256((folder / name).read_bytes()).hexdigest() != digest:
                raise ValueError(f"{name} differs from the M4 Max submission")
        print("PASS both M4 Max file digests")

    # Infer the two address shifts once, before looking at any output.
    old = read(REFERENCE / "before.txt")
    new = read(folder / "before.txt")
    shifts = {f: b - a for f, a, b in zip(FIELDS, old[0][2], new[0][2])}
    code, data = shifts["pc"], shifts["x4"]
    if code % 4096:
        raise ValueError("the code layouts differ within a 4 KiB page")
    print(f"Address shifts in bytes, code {code:+d}, data {data:+d}")
    offsets = {"pc": code, "x5": code, "x30": code, "x4": data}
    for phase in ("before", "after"):
        if phase == "after":
            old, new = read(REFERENCE / "after.txt"), read(folder / "after.txt")
        for i, ((op, word, a), (name, enc, b)) in enumerate(zip(old, new), 1):
            if (op, word) != (name, enc):
                raise ValueError(f"{phase} row {i} instruction differs")
            for field, x, y in zip(FIELDS, a, b):
                delta = offsets.get(field, 0)
                if phase == "after" and op == "adrp" and field == "x0":
                    delta = code
                if x + delta != y:
                    raise ValueError(f"{phase} row {i} {op} {field} expected {x+delta}, got {y}")
        words = len({row[1] for row in old})
        print(f"PASS {phase}, {words} words, {len(old)} steps, {len(old) * len(FIELDS)} fields")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE,
                        help="recording directory (default: submitted M4 Max files)")
    replay(parser.parse_args().folder)
