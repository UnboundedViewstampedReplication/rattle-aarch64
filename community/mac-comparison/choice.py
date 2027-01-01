#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Try both installed Mac kits in the assigned order. Print a local result only."""
import argparse
import os
from pathlib import Path
import tempfile

from compare import trial
from freeze import CASES, HERE, verify
from import_project import snapshot


def run(first, arm64, mpe):
    drivers = {"arm64": arm64, "mpe": mpe}
    if not all(p.is_absolute() and p.is_file() and os.access(p, os.X_OK)
               for p in drivers.values()):
        raise ValueError("use absolute paths to both installed drivers")
    if arm64.samefile(mpe):
        raise ValueError("choose two different drivers")
    pins = verify(HERE)
    order = [first, "mpe" if first == "arm64" else "arm64"]
    for kit in order:
        port = "ours" if kit == "arm64" else kit
        print(kit, "target version", pins[port]["version"], flush=True)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in CASES["project"][0]:
                (folder / name).write_bytes((HERE / "fixtures" / name).read_bytes())
            for expected in ("10", "12"):
                if expected == "12":
                    caller = folder / "caller.rt"
                    caller.write_bytes(caller.read_bytes().replace(b"twice(5)", b"twice(6)"))
                row = trial(port, drivers[kit], folder / "app.crates", snapshot(folder), False)
                status = row["status"]
                if status == "ran":
                    status = "pass" if row["run"]["stdout"] == expected + "\n" else "wrong output"
                print("  expected", expected, "|", status, "|", row["proof"], flush=True)
    print("After your next build, optionally add the actual choice and help used. See choice.md.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--first", required=True, choices=["arm64", "mpe"])
    parser.add_argument("--arm64", required=True, type=Path)
    parser.add_argument("--mpe", required=True, type=Path)
    args = parser.parse_args()
    try:
        run(args.first, args.arm64, args.mpe)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
