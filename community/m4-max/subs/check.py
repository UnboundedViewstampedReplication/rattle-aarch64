#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check row 30 and one more SUBS with signed overflow and unsigned borrow."""
import argparse
import hashlib
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
WC = HERE.parents[2] / "arm64-evidence" / "wc"
LOW, HIGH = (1 << 63) - 1, 1 << 63
EXTRA = ("subs", LOW, (1 << 64) - 1, 0b0110)


def row(path, number=None):
    return parse_row(path, path.read_bytes(), number)


def parse_row(path, data, number=None):
    rows = data.decode("ascii").splitlines()
    if number is None and len(rows) != 1:
        raise ValueError(f"{path} expected one row")
    parts = rows[(number or 1) - 1].split()
    if len(parts) != 15:
        raise ValueError(f"{path} expected instruction, word and 13 fields")
    name, word, *fields = parts
    if (name, int(word)) != ("subs", 0xeb020020):
        raise ValueError(f"{path} expected SUBS X0, X1, X2 and 13 fields")
    return list(map(int, fields))


def verified_row(folder, case, result, flags, number=None):
    before = row(folder / "before.txt", number)
    after = row(folder / "after.txt", number)
    if (before[2], before[3], before[8]) != case[1:]:
        raise ValueError(f"{folder} unexpected X1, X2 or NZCV")
    expected = before.copy()
    expected[0] += 4
    expected[1], expected[8] = result, flags
    if after != expected:
        raise ValueError(f"{folder} expected {expected}, got {after}")
    return expected


def check(folder, case, result, flags, number=None):
    verified_row(folder, case, result, flags, number)
    print(f"PASS {folder.name} X0={result:#018x} NZCV={case[3]:04b} -> {flags:04b}, PC+4")


def check_prediction(path):
    data = path.read_bytes()
    print(f"Prediction SHA-256 {hashlib.sha256(data).hexdigest()}", flush=True)
    predicted = parse_row(path, data)
    expected = verified_row(HERE, EXTRA, HIGH, 0b1001)
    names = ("PC", "X0", "X1", "X2", "X3", "X4", "X5", "X30", "NZCV",
             "mem[0]", "mem[8]", "mem[16]", "mem[24]")
    for name, want, got in zip(names, expected, predicted):
        if got != want:
            raise ValueError(f"{path} {name} expected {want}, got {got}")
    print("PASS prediction matches the published SUBS instruction and all 13 fields")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--native", type=Path, help="record in a new directory on Apple Silicon")
    mode.add_argument("--prediction", type=Path, metavar="PATH",
                      help="compare one predicted output row for the published before.txt")
    args = parser.parse_args()
    if args.prediction:
        try:
            check_prediction(args.prediction)
        except (OSError, ValueError) as error:
            parser.error(str(error))
        return
    output = args.native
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
