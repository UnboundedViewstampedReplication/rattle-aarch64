#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare the release objects and two signed unproved Mac compilers across stages."""
import argparse
import json
import os
from pathlib import Path
import tempfile

import install
from capture import GRAPHS
from install import DRIVER, MODES, build, handoff, inventory
from native import COMPILER, compare


def verify_outputs(root, names):
    if len(set(names)) != len(names) or len(names) not in GRAPHS:
        raise ValueError(f"expected the distinct crates of a known full CLI, found {len(set(names))}")
    expected = {name + "." + kind for name in names for kind in build.KINDS}
    expected.update(("antt.shims", "rattle.imports"))
    stage = root / "full"
    if stage.is_symlink() or {p.name for p in stage.iterdir()} != expected:
        raise ValueError("incomplete or unexpected compiler output set")
    return {name: handoff.digest(stage / name) for name in sorted(expected)}


def verify_stage(prefix, root, names):
    report = json.loads((root / "optimizer.json").read_text())
    actual = verify_outputs(root, names)
    compare(actual, report["full_objects"])
    products = inventory(root)
    compare(products, report["artifacts"])
    if (report["hosted_cli"] or report["proved"] or report["dependencies"] != GRAPHS[len(names)]
            or set(report["executions"]) != set(MODES)):
        raise ValueError("expected an unproved Mac optimizer with both smoke tests")
    hashes = {"full/" + k: v for k, v in actual.items()}
    hashes.update(products)
    for mode in MODES:
        hashes["hello-" + mode] = report["executions"][mode]["mach_o_sha256"]
    hashes[COMPILER] = handoff.digest(prefix / COMPILER)
    if hashes[COMPILER] != report["inputs"]["bootstrap"]:
        raise ValueError("incorrect bootstrap compiler")
    for path in (prefix / COMPILER, root / DRIVER):
        build.run("/usr/bin/codesign", "--verify", "--strict", path)
    return hashes


def check(prefix, folder, dest, keep_first=False):
    build.require_mac()
    if os.path.lexists(dest):
        raise ValueError("choose a new destination")
    first = prefix / "first"
    if first.is_symlink() or os.path.samefile(first / COMPILER, prefix / COMPILER):
        raise ValueError("two separate bootstrap outputs required, use native.py --keep-first")
    a = install.verify(first, folder)
    b = install.verify(prefix, folder)
    if a[3:] != b[3:]:
        raise ValueError("the compiler input manifests differ")
    names = [unit["name"] for unit in a[3]]
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        base = Path(tmp).resolve()
        one, two = base / "stage1", base / "stage2"
        for root, output in ((first, one), (prefix, two)):
            print("Compiling", output.name, flush=True)
            install.install(root, folder, output, full=True)
        s1, s2 = verify_stage(first, one, names), verify_stage(prefix, two, names)
        compare(s1, s2)
        result = {"scope": "all release crate outputs, signed baseline and Quick/O3 compilers",
                  "hosted_cli": False, "proved": False, "names": names, "source_id": a[-1],
                  "kept_first": keep_first,
                  "bootstrap_report_sha256": handoff.digest(prefix / "comparison.json"),
                  "stage1": s1, "stage2": s2}
        (two / "stages.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
        if keep_first:
            one.rename(two / "first")
        two.rename(dest)
    print(f"PASS {len(names)} release crates, imports, shims and both signed Mac compiler variants "
          "matched across native stages. Hosted CLI not linked.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("rebuilt", type=Path)
    cli.add_argument("handoff", type=Path)
    cli.add_argument("destination", type=Path)
    cli.add_argument("--keep-first", action="store_true",
                     help="retain the independent first optimizer and full crate inputs in first/")
    opts = cli.parse_args()
    check(opts.rebuilt.resolve(strict=True), opts.handoff.resolve(strict=True),
          opts.destination.absolute(), opts.keep_first)
