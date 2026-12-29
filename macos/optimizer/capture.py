#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Capture the extra ARM64 compiler sources after macos/rebuild/inputs.py on Linux."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile

HERE = Path(__file__).resolve().parent
MAC = HERE.parent
sys.path.insert(0, str(MAC / "rebuild"))
import inputs
from inputs import build, handoff

DIRECT = ("core", "std", "cli", "base", "codegen", "limits", "link_versions", "driver",
          "mir_library", "object", "pool", "backend", "objects", "profile", "o3_worker",
          "fallback")
# The reviewed source graphs, as the crates of the full command and how many of them the
# optimizer needs. The first is that of 770aa00d, whose inputs CI still checks. When the
# compiler gains or loses a crate, add its graph here.
GRAPHS = {214: 195, 218: 199, 219: 200, 220: 201, 221: 202, 222: 203, 223: 203}
# How many of them the bootstrap command has too, where it isn't 80.
SHARED = {219: 81, 220: 82, 221: 83, 222: 84, 223: 84}
GENERATED = ("table_listings", "compiler_source", "logic_hashes")
LABEL = re.compile(r"(?:library|compiler)(?:/[a-zA-Z0-9_-]+)+(?::[a-zA-Z0-9_]+)?")


def plan(tree, target="compiler/cli/rattle"):
    """Use steps.sh's exact label convention, then compare to its captured output."""
    twins = {}
    for line in (tree / "compiler/backend/aarch64/overlay").read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            folder, twin = line.split()
            if (tree / twin.partition(":")[0] / "BUILD.bazel").is_file():
                twins[folder] = twin
    units = {}

    def visit(label):
        label = twins.get(label.partition(":")[0], label)
        if not LABEL.fullmatch(label):
            raise ValueError(f"unexpected label {label}")
        name = re.split("[/:]", label)[-1]
        if label in units:
            return name
        folder = label.partition(":")[0]
        text = (tree / folder / "BUILD.bazel").read_text()
        children = re.findall(r'^ *(?:deps = \[)?"//([^"]*)', text, re.M)
        if label != "library/core":
            children.insert(0, "library/core")
        deps = [visit(c) for c in children]
        if name in GENERATED:
            source = f"build/{folder}/src/lib.rt"
        else:
            paths = [f"{folder}/src/{stem}.rt" for stem in ("lib", "main")]
            source, = [p for p in paths if (tree / p).is_file()]
        units[label] = dict(label=label, name=name, deps=deps, source=source)
        return name

    visit(target)
    return list(units.values())


def closure(units, roots):
    needed = set(roots)
    for unit in reversed(units):
        if unit["name"] in needed:
            needed.update(unit["deps"])
    if not needed <= {unit["name"] for unit in units}:
        raise ValueError("missing compiler dependency")
    return [unit for unit in units if unit["name"] in needed]


def validate(units, small, full):
    if [u["label"] for u in units] != full:
        raise ValueError("compiler graph differs from the release's captured labels")
    if len(units) not in GRAPHS:
        raise ValueError(f"unknown compiler graph of {len(units)} crates, review it and add it to GRAPHS")
    shared = {u["name"]: u for u in small if u["name"] != "bootstrap"}
    names = set()
    for u in units:
        label, name, deps, source = (u[k] for k in ("label", "name", "deps", "source"))
        root = label.partition(":")[0] + "/src/"
        valid = ([f"build/{root}lib.rt"] if name in GENERATED
                 else [root + "lib.rt", root + "main.rt"])
        if (not LABEL.fullmatch(label) or re.split("[/:]", label)[-1] != name
                or name in names or not re.fullmatch("[a-zA-Z0-9_]+", name)
                or len(deps) != len(set(deps)) or not set(deps) <= names
                or source not in valid or shared.get(name, u) != u):
            raise ValueError(f"invalid or changed compiler unit {name}")
        names.add(name)
    chosen = closure(units, DIRECT)
    covered = {u["name"] for u in chosen}
    if (len(shared) != SHARED.get(len(units), 80) or not set(shared) <= covered or len(covered) != GRAPHS[len(units)]
            or "antt" in covered or "prover" in covered or "rattle" in covered):
        raise ValueError("unexpected optimizer dependency graph")
    return chosen


def compiler_id(units, files):
    # hash_compiler in bootstrap/steps.sh and bazel/hash_sources.sh. Generated
    # paths are relative to build/. The compiler_source crate excludes itself.
    folders = {str(Path(u["source"]).parent) for u in units if u["name"] != "compiler_source"}
    entries = []
    for path, digest in files.items():
        if path.endswith(".rt") and any(str(parent) in folders for parent in Path(path).parents):
            name = path[6:] if path.startswith("build/") else path
            entries.append(f"{digest}  {name}\n".encode())
    return hashlib.sha256(b"".join(sorted(entries))).hexdigest()[:16]


def check(root, tree, small):
    previous = json.loads((tree / "manifest.json").read_text())
    data = json.loads((root / "manifest.json").read_text())
    if data["format"] != 1 or handoff.digest(tree / "manifest.json") != data["rebuild_sha256"]:
        raise ValueError("different rebuild manifest or format")
    chosen = validate(data["units"], small, previous["full_cli"])
    src = root / "sources"
    extra = {str(p.relative_to(src)): handoff.digest(p) for p in inputs.files(src, src)}
    if extra != data["files"] or set(extra) & set(previous["files"]):
        raise ValueError("unexpected or changed additional sources")
    files = {**previous["files"], **extra}
    units = data["units"]
    if any(u["source"] not in files for u in units):
        raise ValueError("missing compiler source")
    expected = compiler_id(units, files)
    source = next(u["source"] for u in units if u["name"] == "compiler_source")
    if (tree / "sources" / source).read_text() != (
            '#![dialect(Rust)]\npub const HASH: &[u8] = b"' + expected + '";\n'):
        raise ValueError("source tree differs from the bootstrap's own compiler identifier")
    return units, chosen, expected


def capture(folder, tree):
    handoff.verify(folder)
    stage, dest = folder / "rebuild", folder / "optimizer"
    if dest.exists() or dest.is_symlink():
        raise ValueError("choose a handoff without an existing optimizer directory")
    small = inputs.verify(stage, handoff.digest(folder / "SHA256SUMS"))
    previous = json.loads((stage / "manifest.json").read_text())
    units = plan(tree)
    validate(units, small, previous["full_cli"])
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        root = Path(tmp) / "extra"
        files = {}
        for u in units:
            if u in small:
                continue
            for path in inputs.files(tree, (tree / u["source"]).parent, allow_links=True):
                name = str(path.relative_to(tree))
                target = root / "sources" / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
                files[name] = handoff.digest(target)
        data = {"format": 1, "units": units, "files": files,
                "rebuild_sha256": handoff.digest(stage / "manifest.json")}
        (root / "manifest.json").write_text(json.dumps(data, sort_keys=True, indent=2) + "\n")
        _, selected, identity = check(root, stage, small)
        root.rename(dest)
    print(f"Compiler source ID {identity}, {len(selected)} optimizer dependencies")
    print("Optimizer manifest SHA256", handoff.digest(dest / "manifest.json"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("handoff", type=Path)
    parser.add_argument("--tree", type=Path, default=MAC.parent / "rattle")
    args = parser.parse_args()
    capture(args.handoff.resolve(strict=True), args.tree.resolve(strict=True))
