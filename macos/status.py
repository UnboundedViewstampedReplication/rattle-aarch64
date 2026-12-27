#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Read the Mac acceptance ledger. A recorded pass is not a new test run."""
import argparse
import csv
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIZES = {"D": ("Distribution", 11), "N": ("Native", 15),
         "P": ("Development", 13), "I": ("Integration", 16),
         "L": ("Live", 20), "O": ("Other", 5), "S": ("One install", 7)}
FIELDS = {"coverage.tsv": ["id", "area", "acceptance"],
          "evidence.tsv": ["id", "provider", "check", "scope"]}


def read(name, directory=HERE):
    with (directory / name).open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        if reader.fieldnames != FIELDS[name]:
            raise ValueError(f"{name}: invalid header")
        rows = list(reader)
    for n, row in enumerate(rows, 2):
        if None in row or not all(v and v.strip() == v for v in row.values()):
            raise ValueError(f"{name}:{n}: invalid field")
    return rows


def report(directory=HERE):
    rows = read("coverage.tsv", directory)
    expected = {key + str(i + 1).zfill(2): area for key, (area, n) in SIZES.items()
                for i in range(n)}
    if (len(rows) != 87 or {r["id"]: r["area"] for r in rows} != expected
            or len(set(r["acceptance"] for r in rows)) != len(rows)):
        raise ValueError("invalid coverage matrix")
    evidence = {}
    for row in read("evidence.tsv", directory):
        key = row["id"]
        if key in evidence or key not in expected or row["provider"] != "port":
            raise ValueError(f"invalid evidence for {key}")
        evidence[key] = {k: v for k, v in row.items() if k != "id"}
    installed = sum(key.startswith("S") for key in evidence)
    return {"recorded": len(evidence), "total": len(rows),
            "original": len(evidence) - installed, "one_install": installed,
            "open": [r["id"] for r in rows if r["id"] not in evidence],
            "checks": [dict(row, evidence=evidence.get(row["id"])) for row in rows]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    fmt = parser.add_mutually_exclusive_group()
    fmt.add_argument("--json", action="store_true", help="include all evidence and open IDs")
    fmt.add_argument("--open", action="store_true", help="list every outstanding criterion")
    parser.add_argument("--require-complete", action="store_true", help="exit 1 for an incomplete ledger")
    args = parser.parse_args()
    try:
        result = report()
    except (OSError, ValueError, csv.Error) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(f'{result["recorded"]}/{result["total"]} recorded passes')
        print(f'Original {result["original"]}/80 | One install {result["one_install"]}/7')
        if args.open:
            for row in result["checks"]:
                if row["evidence"] is None:
                    print(row["id"], row["acceptance"])
        else:
            for area, total in SIZES.values():
                done = [c["id"] for c in result["checks"] if c["area"] == area and c["evidence"]]
                print(f"{area} {len(done)}/{total}", *done)
    return int(args.require_complete and bool(result["open"]))


if __name__ == "__main__":
    raise SystemExit(main())
