#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the actual emitted service entry points for an adjacent DMB ISH pair."""
import argparse
import csv
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
DMB = 0xD5033BBF
SVC = 0xD4000001
TAG = {"openat": 257, "pipe2": 293, "fcntl_getfl": 72}


def check(directory):
    services = HERE.parents[1]
    with (services / "coverage.tsv").open() as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    names = [r["service"] for r in rows]
    if names != (services / "peer-names.txt").read_text().splitlines() or len(set(names)) != 93:
        raise ValueError("unexpected service inventory")
    missing_before, missing_after, fenced = 0, 0, 0
    for row in rows:
        name = row["service"]
        blob = (directory / f"_{name}.bin").read_bytes()
        words = struct.unpack(f"<{len(blob) // 4}I", blob)
        traps = [i for i, w in enumerate(words) if w & 0xFFE0001F == SVC]
        if len(traps) != 1 or words[traps[0]] != SVC + 32 * TAG.get(name, 0):
            raise ValueError(f"{name} missing, duplicate or mislabeled trap")
        i = traps[0]
        before = i > 0 and words[i - 1] == DMB
        after = i + 1 < len(words) and words[i + 1] == DMB
        start, end = i - 1 - int(before), i + 1 + int(after)
        if (start < 0 or end >= len(words) or words[start] != 0xD2800008 + 32 * int(row["nr"])
                or words[end] != 0xAA0003E9):
            raise ValueError(f"{name} unexpected syscall number or return move")
        missing_before += not before
        missing_after += not after
        fenced += before and after
    print(f"wrappers={len(rows)} bracketed={fenced} missing_pre={missing_before} missing_post={missing_after}")
    return int(fenced != len(rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="production generator out/linux directory")
    try:
        sys.exit(check(parser.parse_args().directory))
    except (OSError, ValueError, KeyError, struct.error) as error:
        print(f"invalid input: {error}", file=sys.stderr)
        sys.exit(2)
