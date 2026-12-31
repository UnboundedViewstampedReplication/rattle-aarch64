#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check that a Foundation checkout still contains the recorded server test names and IDs."""
import argparse
from pathlib import Path

from compare import load
from inventory import item_id, locations


def recorded():
    results = Path(__file__).resolve().parent / "results"
    x86 = load(results / "x86_64-linux.json")
    arm = load(results / "aarch64-linux.json")
    if x86.keys() != arm.keys():
        raise ValueError("the two recordings have different test names")
    for name in x86:
        if not (x86[name]["id"] == arm[name]["id"] == item_id(name)):
            raise ValueError(f"inconsistent recorded ID for {name}")
    return x86.keys()


def declarations(checkout):
    found, ids = {}, set()
    root = checkout / "stack/server/src"
    if not root.is_dir():
        raise ValueError(f"missing server source directory {root}")
    for name, lines, start in locations(root):
        key = item_id(name)
        if name in found or key in ids:
            raise ValueError(f"duplicate server test name or ID: {name} {key}")
        # Compare source text from #[test] through the closing brace. Both
        # revisions use a brace on its own line at the test's indentation.
        close = lines[start].split("#")[0] + "}"
        if not lines[start + 1].rstrip().endswith("{"):
            raise ValueError(f"unrecognized test declaration for {name}")
        try:
            end = lines.index(close, start + 2)
        except ValueError:
            raise ValueError(f"unrecognized test ending for {name}") from None
        if any(line.strip() == "#[test]" for line in lines[start + 1:end]):
            raise ValueError(f"ambiguous test ending for {name}")
        found[name] = lines[start:end + 1]
        ids.add(key)
    return found


def check(baseline, checkout, original=None):
    source = declarations(checkout)
    found = source.keys()
    retained = found & baseline
    added, missing = found - baseline, baseline - found
    print(f"{len(found)} source tests, {len(retained)}/{len(baseline)} recorded tests retained, "
          f"{len(added)} added, {len(missing)} missing")
    if original is not None:
        before = declarations(original)
        if before.keys() != baseline:
            raise ValueError("the original checkout does not match the recorded inventory")
        changed = sorted(name for name in retained if source[name] != before[name])
        print(f"{len(changed)} of {len(retained)} retained test declarations changed")
        for name in changed:
            print("changed", name, item_id(name))
    for label, group in (("added", added), ("missing", missing)):
        for name in sorted(group):
            print(label, name, item_id(name))
    return not missing


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("checkout", type=Path, help="root of the Foundation checkout")
    cli.add_argument("--original", type=Path, help="compare declarations against the pinned source")
    args = cli.parse_args()
    try:
        if not check(recorded(), args.checkout, args.original):
            raise SystemExit(1)
    except (OSError, ValueError) as error:
        cli.error(str(error))
