#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a single native stage for inspection and the private Darwin profile."""
import argparse
import json
import os
import re
import subprocess
from pathlib import Path
import sys
import tempfile

MAC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MAC / "rebuild"))
import inputs
from inputs import build, handoff

COMPILER = "bin/rattle-bootstrap"


def seed(prefix, folder):
    build.require_mac()
    handoff.verify(folder)
    digest = handoff.digest(folder / "SHA256SUMS")
    if ((prefix / "bin").is_symlink() or (prefix / "lib").is_symlink()
            or handoff.digest(prefix / "handoff.sha256") != digest):
        raise ValueError("the bootstrap and source handoff differ")
    units = inputs.verify(folder / "rebuild", digest)
    compiler = prefix / COMPILER
    build.run("/usr/bin/codesign", "--verify", "--strict", compiler)
    recorded = [row.split()[0] for row in (folder / "inputs.txt").read_text().splitlines()
                if row.split()[1:] == ["rebuilt-macos-bootstrap"]]
    if recorded != [handoff.digest(compiler)]:
        raise ValueError("the Mac seed compiler differs from the native handoff")
    original = {}
    for name in build.LIB_FILES:
        original[name] = handoff.digest(folder / "lib" / name)
        if handoff.digest(prefix / "lib" / name) != original[name]:
            raise ValueError(f"bootstrap library differs from the handoff: {name}")
    generated = folder / "rebuild/sources/build/compiler/cli/source-hash/src/lib.rt"
    version = re.findall(rb'pub const HASH: &\[u8\] = b"([0-9a-f]{16})";', generated.read_bytes())
    if len(version) != 1:
        raise ValueError("missing compiler revision in generated sources")
    provenance = {"scope": "compiler/cli/bootstrap", "stages": 1,
                  "handoff_sha256": digest,
                  "inputs_sha256": handoff.digest(folder / "rebuild/manifest.json")}
    return units, original, version[0], provenance


def check_stage(stage, units, original, version, provenance, expected):
    report = stage / "report.json"
    if handoff.digest(report) != expected:
        raise ValueError("single-stage report digest differs")
    data = json.loads(report.read_text())
    if not isinstance(data, dict) or set(data) != set(provenance) | {"outputs"}:
        raise ValueError("unexpected single-stage report")
    hashes = data.pop("outputs")
    if data != provenance:
        raise ValueError("single-stage report and sources disagree")
    files = stage / "objects"
    names = {u["name"] + "." + kind for u in units for kind in build.KINDS}
    if (not isinstance(hashes, dict) or files.is_symlink() or (stage / "bin").is_symlink()
            or (stage / "lib").is_symlink() or set(hashes) != names | {COMPILER, "bootstrap.s"}
            or {p.name for p in files.iterdir()} != names):
        raise ValueError("unexpected single-stage inventory")
    for name, digest in hashes.items():
        path = (files if name in names else stage) / name
        if handoff.digest(path) != digest or original.get(name, digest) != digest:
            raise ValueError(f"single-stage output differs: {name}")
        if name in names:
            with path.open("rb") as f:
                if f.readline(1024).split() != [b"rattle", version, path.suffix[1:].encode()]:
                    raise ValueError(f"wrong single-stage compiler revision: {name}")
    for name in build.LIB_FILES:
        if handoff.digest(stage / "lib" / name) != original[name]:
            raise ValueError(f"single-stage library differs: {name}")
    if handoff.digest(report) != expected:
        raise ValueError("single-stage report changed")
    return files, sorted(p for p in files.glob("*.object") if p.name != "bootstrap.object")


def checked(prefix, folder, stage, expected):
    units, original, version, provenance = seed(prefix, folder)
    files, objects = check_stage(stage, units, original, version, provenance, expected)
    build.run("/usr/bin/codesign", "--verify", "--strict", stage / COMPILER)
    return stage / COMPILER, files, objects, units


def create(prefix, folder, output):
    import native
    if os.path.lexists(output):
        raise ValueError("choose a new single-stage directory")
    units, original, version, provenance = seed(prefix, folder)
    if any(root in output.resolve().parents for root in (prefix, folder)):
        raise ValueError("create the stage outside the bootstrap and handoff")
    output.parent.mkdir(parents=True, exist_ok=True)
    sources = folder / "rebuild/sources"
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp).resolve() / "stage"
        hashes = native.stage(prefix / COMPILER, sources, units, stage)
        report = stage / "report.json"
        report.write_text(json.dumps(dict(provenance, outputs=hashes), indent=2, sort_keys=True) + "\n")
        expected = handoff.digest(report)
        if seed(prefix, folder) != (units, original, version, provenance):
            raise ValueError("single-stage source inputs changed")
        check_stage(stage, units, original, version, provenance, expected)
        build.run("/usr/bin/codesign", "--verify", "--strict", stage / COMPILER)
        stage.rename(output)
    print("One native stage with a matched library. No two-stage comparison performed.")
    print("report.json SHA-256", expected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path)
    parser.add_argument("handoff", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        create(args.prefix.resolve(strict=True), args.handoff.resolve(strict=True), args.output.absolute())
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"single: {error}\n")
