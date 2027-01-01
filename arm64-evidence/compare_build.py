#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Set build_reader.py's reading of a target beside what Bazel reads.

  python3 -B arm64-evidence/compare_build.py LABEL [--define NAME=VALUE]... [--workspace DIR]

Run on AArch64 Linux, where Bazel's default platform is the one that the reader assumes. For each
crate of the reader's graph: the dependencies, the sources, specs and proofs as declared, the logic
and the twin that stands for it must be Bazel's, after the selects. Exit 0: all the same. The AnTT
libraries under a logic are not compared.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

from build_reader import MAIN, ROOT, Reader, Refused, label


def ours(text, main):
    """Bazel's label as the reader writes it."""
    repository, _, rest = text.partition("//")
    if repository.strip("@") == "" and main:
        package, _, name = rest.partition(":")
        return f"//{MAIN}{'/' + package if package else ''}:{name}"
    return "//" + rest


def bazels(target, defines, workspace):
    """{label of a crate: its attributes} from Bazel's configured graph under `target`."""
    command = ["bazel", "cquery", f'kind("^(_library|_binary) rule", deps({target}))', "--output=jsonproto"]
    command += [f"--define={d}" for d in defines]
    done = subprocess.run(command, cwd=workspace or ROOT, capture_output=True, text=True)
    if done.returncode:
        sys.exit(f"bazel cquery failed:\n{done.stderr[-2000:]}")
    found = {}
    for result in json.loads(done.stdout)["results"]:
        rule = result["target"]["rule"]
        values = {}
        for it in rule["attribute"]:
            values[it["name"]] = it.get("stringListValue", it.get("stringValue", ""))
        name = re.sub(r"\.crate$", "", ours(rule["name"], workspace))
        if name in found and found[name] != values:
            sys.exit(f"Bazel configures {name} in two ways")
        found[name] = values
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("target")
    parser.add_argument("--define", action="append", default=[])
    parser.add_argument("--workspace")
    args = parser.parse_args()
    workspace = Path(args.workspace).resolve() if args.workspace else None
    reader = Reader(dict(d.split("=", 1) for d in args.define), workspace)
    target = label(args.target, MAIN) if workspace else args.target
    try:
        _, crates, names = reader.graph(target)
    except Refused as error:
        sys.exit(f"refused: {error}")
    theirs = bazels(args.target, args.define, workspace)

    differ, lists = [], 0
    twins = {before: after for before, after in names.items() if before != after}
    for name, crate in sorted(crates.items()):
        if name not in theirs:
            differ.append(f"{name}: Bazel has no such crate under the target")
            continue
        said = theirs[name]
        pairs = [("deps", crate.deps, [ours(d, workspace) for d in said.get("deps", [])])]
        pairs += [(key, crate.declared[key], [ours(f, workspace) for f in said.get(key, [])])
                  for key in ("srcs", "specs", "proofs")]
        pairs.append(("logic", [crate.logic], [ours(said.get("logic", ""), workspace)]))
        for key, read, told in pairs:
            lists += 1
            if set(read) != set(told):
                differ.append(f"{name} {key}: only the reader {sorted(set(read) - set(told))[:4]}, "
                              f"only Bazel {sorted(set(told) - set(read))[:4]}")
    for name, said in sorted(theirs.items()):
        if name in names and said.get("twin"):
            if twins.get(name) != ours(said["twin"], workspace):
                differ.append(f"{name} twin: the reader has {twins.get(name)}, Bazel {said['twin']}")
    for before in twins:
        if not theirs.get(before, {}).get("twin"):
            differ.append(f"{before} twin: the reader has {twins[before]}, Bazel none")
    print("\n".join(differ[:40]) if differ else
          f"the same: {len(crates)} crates, {lists} lists, {len(twins)} twins")
    sys.exit(1 if differ else 0)


if __name__ == "__main__":
    main()
