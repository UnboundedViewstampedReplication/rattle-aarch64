#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check a pinned MIR inventory, or compare two. See README.md."""
import argparse
import json
from pathlib import Path
import sys

from export import TAKEN, digest, listed, sources

HERE = Path(__file__).resolve().parent


class Refused(Exception):
    pass


def load(folder, pin, commit):
    """The manifest of an inventory whose every byte is as pinned."""
    manifest = folder / "manifest.json"
    if digest(manifest) != pin:
        raise Refused(f"{folder.name}: the manifest isn't the pinned one")
    manifest = json.loads(manifest.read_text())
    if commit and not manifest["commit"].startswith(commit):
        raise Refused(f"{folder.name}: of commit {manifest['commit'][:9]}, not {commit[:9]}")
    wanted = {f"{c['name']}.mir": c["mir"] for c in manifest["crates"]}
    found = {p.name for p in (folder / "mir").iterdir()}
    for name in sorted(wanted.keys() - found):
        raise Refused(f"{folder.name}: missing file: {name}")
    for name in sorted(found - wanted.keys()):
        raise Refused(f"{folder.name}: a file that the manifest doesn't list: {name}")
    for name, expected in wanted.items():
        if digest(folder / "mir" / name) != expected:
            raise Refused(f"{folder.name}: changed file: {name}")
    listed_sources = {path: value for c in manifest["crates"] for path, value in c["sources"].items()}
    for name in TAKEN:
        if digest(folder / "generated" / name) != listed_sources.get(name):
            raise Refused(f"{folder.name}: changed generated file: {name}")
    return manifest


def inputs(manifest, tree):
    """Fails on a source file of `tree` that isn't the one the inventory was made from."""
    for crate in manifest["crates"]:
        unit = dict(source=next(p for p in crate["sources"] if p.endswith(("/src/lib.rt", "/src/main.rt"))))
        now = sources(tree, unit)
        for path in sorted(now.keys() | crate["sources"].keys()):
            if now.get(path) != crate["sources"].get(path):
                raise Refused(f"changed input of crate {crate['name']}: {path}")


def first_difference(a, b):
    left, right = listed(a), listed(b)
    there = {(kind, name): value for kind, name, value, *_ in right}
    for kind, name, value, *_ in left:
        if there.get((kind, name)) != value:
            return f"{kind} {name}" + ("" if (kind, name) in there else " (only in the first)")
    here = {(kind, name) for kind, name, *_ in left}
    for kind, name, *_ in right:
        if (kind, name) not in here:
            return f"{kind} {name} (only in the second)"
    return "no function or declaration: the header, the tables' order or the checksum"


def against(manifest, pin, other, other_pin):
    """An inventory against another's manifest alone, where the other's MIR files aren't at hand."""
    if digest(manifest) != pin:
        raise Refused(f"{manifest.name} isn't the pinned one")
    first, second = json.loads(manifest.read_text()), load(other, other_pin, None)
    if first["commit"] != second["commit"]:
        raise Refused(f"inventories of two commits: {first['commit'][:9]} and {second['commit'][:9]}")
    one, two = ({c["name"]: c for c in m["crates"]} for m in (first, second))
    for name in sorted(one.keys() ^ two.keys()):
        print(f"{name}: only in the {'first' if name in one else 'second'}")
    shared = [name for name in one if name in two]
    count = dict(raw=0, items=0, inputs=0)
    for name in shared:
        a, b = one[name], two[name]
        count["raw"] += a["mir"] == b["mir"]
        count["items"] += a["items"] == b["items"]
        if a["sources"] != b["sources"]:
            count["inputs"] += 1
            changed = sorted(p for p in a["sources"].keys() | b["sources"].keys()
                             if a["sources"].get(p) != b["sources"].get(p))
            print(f"{name}: made from other sources: {changed[0]}")
        if a["mir"] != b["mir"]:
            what = "functions and declarations equal" if a["items"] == b["items"] else "functions or declarations differ"
            print(f"{name}: raw bytes differ, {what}; headers `{a['header']}` and `{b['header']}`")
    print(f"{len(shared)} shared crates of {first['commit'][:9]}: {count['raw']} equal byte for byte, "
          f"{count['items']} with equal functions and declarations, {count['inputs']} from other sources; "
          f"{first['host']} {first['target']} and {second['host']} {second['target']}")
    return 0 if count["raw"] == len(one) == len(two) and not count["inputs"] else 1


def compare(a, b, pin_a, pin_b):
    first, second = load(a, pin_a, None), load(b, pin_b, None)
    if first["commit"] != second["commit"]:
        raise Refused(f"inventories of two commits: {first['commit'][:9]} and {second['commit'][:9]}")
    one, two = ({c["name"]: c for c in m["crates"]} for m in (first, second))
    for name in sorted(one.keys() ^ two.keys()):
        print(f"{name}: only in the {'first' if name in one else 'second'}")
    cause = "host" if first["target"] == second["target"] else f"target ({first['target']}, {second['target']})"
    differ = len(one.keys() ^ two.keys())
    shared = [name for name in one if name in two]
    for name in shared:
        if one[name]["sources"] != two[name]["sources"]:
            raise Refused(f"changed input of crate {name}: the two were made from other sources")
        if one[name]["mir"] != two[name]["mir"]:
            differ += 1
            where = first_difference(a / "mir" / f"{name}.mir", b / "mir" / f"{name}.mir")
            print(f"{name}: differs, {cause}; first: {where}")
    print(f"{len(shared)} shared crates of {first['commit'][:9]}, {differ} differences; "
          f"{first['host']} {first['target']} and {second['host']} {second['target']}")
    return 1 if differ else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("verify", help="the inventory is the pinned one, and complete")
    one.add_argument("inventory", type=Path)
    one.add_argument("--pin", required=True)
    one.add_argument("--commit")
    one.add_argument("--tree", type=Path, help="also: these sources are the ones it was made from")
    two = commands.add_parser("compare", help="two pinned inventories, crate by crate")
    two.add_argument("first", type=Path)
    two.add_argument("second", type=Path)
    two.add_argument("--pin-first", required=True)
    two.add_argument("--pin-second", required=True)
    third = commands.add_parser("against", help="a pinned inventory against another's manifest alone")
    third.add_argument("manifest", type=Path)
    third.add_argument("inventory", type=Path)
    third.add_argument("--pin-manifest", required=True)
    third.add_argument("--pin", required=True)
    fourth = commands.add_parser("inputs", help="these sources are the ones that a manifest was made from")
    fourth.add_argument("manifest", type=Path)
    fourth.add_argument("tree", type=Path)
    fourth.add_argument("--pin-manifest", required=True)
    args = parser.parse_args()
    try:
        if args.command == "compare":
            sys.exit(compare(args.first, args.second, args.pin_first, args.pin_second))
        if args.command == "against":
            sys.exit(against(args.manifest, args.pin_manifest, args.inventory, args.pin))
        if args.command == "inputs":
            if digest(args.manifest) != args.pin_manifest:
                raise Refused(f"{args.manifest.name} isn't the pinned one")
            manifest = json.loads(args.manifest.read_text())
            inputs(manifest, args.tree.resolve())
            print(f"the sources of {len(manifest['crates'])} crates are as pinned")
            return
        manifest = load(args.inventory, args.pin, args.commit)
        if args.tree:
            inputs(manifest, args.tree.resolve())
        print(f"verified {len(manifest['crates'])} crates of {manifest['commit'][:9]}")
    except Refused as error:
        sys.exit(f"refused: {error}")


if __name__ == "__main__":
    main()
