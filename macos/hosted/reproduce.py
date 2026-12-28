#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Link, smoke-test and compare two signed Darwin hosted compiler builds."""
import argparse
import json
import os
from pathlib import Path
import platform
import tempfile

import native
from native import handoff

COMPILER = "bin/rattle-bootstrap"


def inputs(prefix, objects):
    path = objects / "stages.json"
    baseline = prefix / "comparison.json"
    stages = json.loads(path.read_text())
    if not stages.get("kept_first"):
        raise ValueError("use optimizer/stages.py --keep-first")
    if (stages["stage1"] != stages["stage2"] or stages["hosted_cli"] or stages["proved"]
            or stages["bootstrap_report_sha256"] != handoff.digest(baseline)
            or len(stages["names"]) not in native.GRAPHS
            or len(set(stages["names"])) != len(stages["names"])):
        raise ValueError("different stages or mismatched native bootstrap")
    expected = stages["stage1"]
    for folder in (prefix / "first", objects / "first"):
        if folder.is_symlink() or not folder.is_dir():
            raise ValueError("expected separate first-stage directories")
    for p, o in ((prefix / "first", objects / "first"), (prefix, objects)):
        _, _, _, names, report = native.verify(p, o)
        if (set(stages["names"]) != {f.stem for f in names}
                or report["compiler_id"] != stages["source_id"]
                or report["inputs"]["bootstrap"] != expected[COMPILER]
                or {"full/" + k: v for k, v in report["full_objects"].items()} !=
                {k: v for k, v in expected.items() if k.startswith("full/")}):
            raise ValueError("native objects differ from the stage comparison")
    for root, relative in ((prefix, [COMPILER]),
                           (objects, [p for p in expected if p.startswith("full/")])):
        for item in relative:
            if os.path.samefile(root / "first" / item, root / item):
                raise ValueError(f"shared file between native stages: {item}")
    return {"stages_sha256": handoff.digest(path),
            "bootstrap_report_sha256": stages["bootstrap_report_sha256"],
            "compiler_id": stages["source_id"]}


def compare(first, second, results):
    if os.path.samefile(first, second):
        raise ValueError("expected independent executable files")
    a, b = results["stage1"], results["stage2"]
    for binary, evidence in ((first, a), (second, b)):
        if not (evidence["codesign_verified"] and evidence["hello_ran"]
                and evidence["cli_sha256"] == handoff.digest(binary)):
            raise ValueError("missing smoke evidence or changed signed binary")
        native.run("/usr/bin/codesign", "--verify", "--strict", binary)
    # Compare complete files, including Mach-O UUIDs and signatures.
    with first.open("rb") as left, second.open("rb") as right:
        while True:
            chunk = left.read(1 << 20)
            if chunk != right.read(1 << 20):
                raise ValueError("signed hosted CLI executables differ")
            if not chunk:
                break
    # The static archives may carry metadata that was never linked. Record
    # both digests but make no reproducibility claim about either archive.
    for key in ("compiler_id", "bootstrap_sha256", "linker", "rust", "cli_sha256",
                "help_sha256", "hello_assembly_sha256", "hello_mach_o_sha256"):
        if a[key] != b[key]:
            raise ValueError("hosted stage mismatch: " + key)


def reproduce(prefix, objects, dest, method):
    native.build.require_mac()
    if os.path.lexists(dest):
        raise ValueError("choose a new hosted output directory")
    initial = inputs(prefix, objects)
    dest.mkdir(parents=True)
    records = {}
    report = {"scope": "signed Darwin hosted CLI from two native object sets",
              "inputs": initial, "stages": records, "status": "incomplete", "proved": False}

    def save():
        with tempfile.NamedTemporaryFile(mode="w", dir=dest, delete=False) as out:
            json.dump(report, out, sort_keys=True, indent=2)
            out.write("\n")
        os.replace(out.name, dest / "hosted.json")

    try:
        for name, p, o in (("stage1", prefix / "first", objects / "first"),
                           ("stage2", prefix, objects)):
            report["step"] = name
            save()
            (dest / name).mkdir()
            records[name] = native.assemble(p, o, dest / name / "rattle", method)
            save()
        report["step"] = "comparison"
        save()
        if initial != inputs(prefix, objects):
            raise ValueError("stage inputs changed during hosted builds")
        compare(dest / "stage1/rattle", dest / "stage2/rattle", records)
    except Exception as error:
        report.update(status="failed", error=str(error))
        save()
        raise
    report["status"] = "passed"
    save()
    print("PASS signed hosted CLIs matched byte for byte and both ran hello.",
          "SHA256", records["stage1"]["cli_sha256"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("rebuilt", type=Path)
    cli.add_argument("objects", type=Path)
    cli.add_argument("destination", type=Path)
    method = "lld" if platform.mac_ver()[0].startswith("15.") else "apple"
    cli.add_argument("--linker", choices=("apple", "lld"), default=method)
    args = cli.parse_args()
    reproduce(args.rebuilt.resolve(strict=True), args.objects.resolve(strict=True),
              args.destination.absolute(), args.linker)
