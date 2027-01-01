# SPDX-License-Identifier: Apache-2.0
"""Export or compare the 35 archived AArch64 recordings as headerless TSV."""

import argparse
import runpy
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "rattle/compiler/backend/aarch64/model/tests/vectors/sample"
FIELDS = "id class inst asm word in memin out memout end".split()


def compare(rows, candidate):
    expected = {}
    for row in rows:
        fields = row.rstrip(b"\n").split(b"\t")
        expected[fields[0]] = fields
    seen = set()

    def reject(reason):
        sys.exit(f"Rejected after {len(seen)}/{len(expected)} matching rows. {reason}")

    for number, line in enumerate(candidate, 1):
        row = line[:-2] if line.endswith(b"\r\n") else line.rstrip(b"\n")
        fields = row.split(b"\t")
        key = fields[0]
        case = f"Line {number}, case {ascii(key.decode('ascii', 'backslashreplace'))}"
        if len(fields) != len(FIELDS):
            reject(f"{case}, malformed row. Expected 10 fields, got {len(fields)}.")
        if key not in expected:
            reject(f"{case}, unexpected id.")
        if key in seen:
            reject(f"{case}, duplicate id.")
        for name, want, got in zip(FIELDS, expected[key], fields):
            if want != got:
                reject(f"{case}, field {name}. Expected {want!r}, got {got!r}.")
        seen.add(key)

    for key in expected:
        if key not in seen:
            reject(f"Missing id {key.decode('ascii')}.")
    print(f"{len(seen)}/{len(expected)} recordings match. "
          "The comparator checks data only. It does not execute the recorded instructions.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--export", action="store_true", help="write reference TSV to stdout")
    mode.add_argument("file", nargs="?", type=Path, help="candidate TSV in any row order")
    args = parser.parse_args()
    recordings = runpy.run_path(str(ROOT / "arm64-evidence/replay35.py"))["recordings"]
    rows = list(recordings(SAMPLE))
    if args.export:
        sys.stdout.buffer.writelines(rows)
    else:
        with args.file.open("rb") as candidate:
            compare(rows, candidate)


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError) as error:
        sys.exit(f"Cannot compare recordings. {error}")
