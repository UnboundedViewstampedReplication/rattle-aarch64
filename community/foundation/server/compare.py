#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare raw per-test recordings. Keep exit 50, signal death and the rustc control separate."""
import argparse
from base64 import b64decode
from collections import Counter
import json
from pathlib import Path
import signal


def load(path):
    rows = json.loads(path.read_text())
    if (Counter(r["kind"] for r in rows) != {"ordinary": 150, "abort": 6, "unwind": 1}
            or len({r["name"] for r in rows}) != 157 or len({r["id"] for r in rows}) != 157):
        raise ValueError(f"{path} lacks the full inventory")
    for row in rows:
        for field in ("stdout", "stderr"):
            row[field] = b64decode(row[field], validate=True)
    return {r["name"]: r for r in rows}


def compare(left, right):
    if left.keys() != right.keys():
        raise ValueError("the two test lists differ")
    counts = Counter()
    unexpected = []
    for name in sorted(left):
        x, arm = left[name], right[name]
        kind = x["kind"]
        engine = "rustc" if kind == "unwind" else "rattle"
        if (x["id"] != arm["id"] or kind != arm["kind"]
                or any(row["engine"] != engine for row in (x, arm))):
            raise ValueError(f"{name} has inconsistent metadata")
        differences = [k for k in ("status", "stdout", "stderr") if x[k] != arm[k]]
        expected = {"ordinary": 50, "abort": -signal.SIGILL, "unwind": 0}[kind]
        complete = all(not (r["timeout"] or r["missing"]) and r["status"] == expected for r in (x, arm))
        if not differences and all(r["status"] is not None for r in (x, arm)):
            counts[kind + "_equal"] += 1
        if complete:
            counts[kind] += 1
        # The Rust harness includes elapsed time. Report every raw difference
        # but use the selected test's result for that one reference only.
        if not complete or (differences and kind != "unwind"):
            unexpected.append(name)
        if differences or not complete:
            print(f"{name} ({engine}) status {x['status']}/{arm['status']}, differences: {differences}")
            for field in ("stdout", "stderr"):
                if field in differences:
                    print(f"  {field} x86={x[field][:280]!r} arm={arm[field][:280]!r}")
    for kind, total in (("ordinary", 150), ("abort", 6), ("unwind", 1)):
        print(f"{kind}: {counts[kind]}/{total} expected results on both, "
              f"{counts[kind + '_equal']}/{total} identical status, stdout and stderr")
    return unexpected


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("x86", type=Path)
    cli.add_argument("arm", type=Path)
    args = cli.parse_args()
    failed = compare(load(args.x86), load(args.arm))
    if failed:
        raise SystemExit(f"{len(failed)} comparison failures")
