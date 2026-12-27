#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Summarize the acceptance checklist and evidence explicitly recorded in this tree."""
import csv
from pathlib import Path

HERE = Path(__file__).resolve().parent


def read(name):
    with (HERE / name).open(encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def main():
    rows = read("coverage.tsv")
    expected = {key + str(i + 1).zfill(2) for key, n in zip("DNPILO", (11, 15, 13, 16, 20, 5))
                for i in range(n)}
    if len(rows) != 80 or {r["id"] for r in rows} != expected:
        raise SystemExit("Invalid coverage matrix")
    evidence = {}
    for row in read("evidence.tsv"):
        key = row["id"]
        if (key in evidence or key not in expected or not row["check"] or
                row["provider"] != "port" or not row["scope"]):
            raise SystemExit(f"Invalid evidence for {key}")
        evidence[key] = row
    print(f'{len(evidence)}/80 recorded passes')
    for area in dict.fromkeys(r["area"] for r in rows):
        checks = [r["id"] for r in rows if r["area"] == area]
        done = [c for c in checks if c in evidence]
        print(f'{area} {len(done)}/{len(checks)}', *done)


if __name__ == "__main__":
    main()
