#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check row 30 and one more SUBS with signed overflow and unsigned borrow."""
import argparse
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
WC = HERE.parents[2] / "arm64-evidence" / "wc"
LOW, HIGH = (1 << 63) - 1, 1 << 63
EXTRA = ("subs", LOW, (1 << 64) - 1, 0b0110)


def row(path, number=None):
    rows = path.read_text().splitlines()
    if number is None and len(rows) != 1:
        raise ValueError(f"{path} expected one row")
    name, word, *fields = rows[(number or 1) - 1].split()
    if (name, int(word), len(fields)) != ("subs", 0xeb020020, 13):
        raise ValueError(f"{path} expected SUBS X0, X1, X2 and 13 fields")
    return list(map(int, fields))


def check(folder, case, result, flags, number=None):
    before = row(folder / "before.txt", number)
    after = row(folder / "after.txt", number)
    if (before[2], before[3], before[8]) != case[1:]:
        raise ValueError(f"{folder} unexpected X1, X2 or NZCV")
    expected = before.copy()
    expected[0] += 4
    expected[1], expected[8] = result, flags
    if after != expected:
        raise ValueError(f"{folder} expected {expected}, got {after}")
    print(f"PASS {folder.name} X0={result:#018x} NZCV={before[8]:04b} -> {flags:04b}, PC+4")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", type=Path, help="record in a new directory on Apple Silicon")
    output = parser.parse_args().native
    check(WC / "records", ("subs", HIGH, 1, 0), LOW, 0b0011, 30)
    if output:
        sys.path.insert(0, str(WC / "oracle"))
        import hardware
        output.mkdir()
        hardware.CASES = [EXTRA]
        sys.argv = ["hardware.py", str(WC / "records" / "encoded.txt"), str(output)]
        hardware.main()
    check(output or HERE, EXTRA, HIGH, 0b1001)


if __name__ == "__main__":
    main()
