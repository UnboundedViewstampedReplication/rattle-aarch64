#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Capture the actual Linux bootstrap dependency order and materialized inputs."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "bootstrap"))
import build
import handoff

# Use the same AArch64 overlays, dependency order, naming and generated roots
# as linux.sh. The larger command is listed for comparison only.
PLAN = r"""
set -euo pipefail
export RATTLE_BACKEND=aarch64
source bootstrap/steps.sh
crates compiler/cli/bootstrap | while read -r label; do
    rootfile=$(root "$label")
    test -f "$rootfile" || { echo "missing or ambiguous root for $label" >&2; exit 1; }
    printf '%s\t%s\t%s' "$label" "$(name "$label")" "$rootfile"
    for dep in $(dependencies "$label"); do printf '\t%s' "$(name "$dep")"; done
    printf '\n'
done
printf '%s\n' '--full--'
crates compiler/cli/rattle
"""


def plan(tree):
    text = subprocess.check_output(["bash", "-c", PLAN], cwd=tree, text=True, timeout=300)
    small, full = text.split("--full--\n")
    units = []
    for line in small.splitlines():
        label, name, source, *deps = line.split("\t")
        units.append(dict(label=label, name=name, source=source, deps=deps))
    return units, full.splitlines()


def validate(units, full):
    labels = set()
    seen = set()
    for unit in units:
        label, name, source, deps = (unit[key] for key in ("label", "name", "source", "deps"))
        folder = label.split(":")[0]
        if (not re.fullmatch(r"(?:library|compiler)(?:/[a-zA-Z0-9_-]+)+(?::[a-zA-Z0-9_]+)?", label)
                or re.split("[/:]", label)[-1] != name or not re.fullmatch("[a-zA-Z0-9_]+", name)
                or name in seen or len(set(deps)) != len(deps) or not set(deps) <= seen):
            raise ValueError(f"invalid name or dependency order for {label}")
        if source not in (folder + "/src/lib.rt", folder + "/src/main.rt",
                          "build/" + folder + "/src/lib.rt"):
            raise ValueError(f"unexpected source path {source}")
        seen.add(name)
        labels.add(label)
    if (not set(build.LIBS.split(",")) <= seen or units[-1]["label"] != "compiler/cli/bootstrap"
            or not full or full[-1] != "compiler/cli/rattle" or len(full) != len(set(full))):
        raise ValueError("incomplete bootstrap or full CLI list")
    return len(labels & set(full))


def files(root, directory, parents=(), *, allow_links=False):
    # Sources contain both file and directory symlinks. Materialize them for
    # transfer and retain logical paths such as the ARM64 linker's layout/.
    real = directory.resolve(strict=True)
    if (not real.is_relative_to(root) or real in parents
            or (not allow_links and directory.is_symlink())):
        raise ValueError(f"unexpected directory or cycle: {directory}")
    for path in sorted(directory.iterdir()):
        if path.name.startswith(".") or (not allow_links and path.is_symlink()):
            raise ValueError(f"unexpected hidden file or symlink: {path}")
        if path.is_dir():
            yield from files(root, path, (*parents, real), allow_links=allow_links)
        elif path.is_file() and path.resolve(strict=True).is_relative_to(root):
            yield path
        else:
            raise ValueError(f"unexpected file: {path}")


def verify(root, handoff_sha):
    src = root / "sources"
    manifest = root / "manifest.json"
    if root.is_symlink() or manifest.is_symlink() or src.is_symlink():
        raise ValueError("unexpected rebuild symlink")
    data = json.loads(manifest.read_text())
    if data["format"] != 1 or data["handoff_sha256"] != handoff_sha:
        raise ValueError("different handoff or manifest version")
    shared = validate(data["units"], data["full_cli"])
    actual = {p.relative_to(src).as_posix(): handoff.digest(p) for p in files(src, src)}
    if actual != data["files"] or any(u["source"] not in actual for u in data["units"]):
        raise ValueError("rebuild inputs differ from manifest")
    print(f"Inputs: {len(actual)} files, {len(data['units'])} bootstrap crates, "
          f"{len(data['full_cli'])} full CLI crates, {shared} shared labels", flush=True)
    return data["units"]


def capture(tree, dest, handoff_sha, *, graph=None):
    if dest.exists() or dest.is_symlink():
        raise ValueError(f"choose a new destination: {dest}")
    units, full = plan(tree) if graph is None else graph
    validate(units, full)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        out = Path(tmp) / "rebuild"
        hashes = {}
        for unit in units:
            for path in files(tree, (tree / unit["source"]).parent, allow_links=True):
                name = path.relative_to(tree).as_posix()
                target = out / "sources" / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with path.open("rb") as src, target.open("xb") as dst:
                    shutil.copyfileobj(src, dst)
                hashes[name] = handoff.digest(target)
        data = dict(format=1, units=units, full_cli=full, files=hashes, handoff_sha256=handoff_sha)
        manifest = out / "manifest.json"
        manifest.write_text(json.dumps(data, sort_keys=True, indent=2) + "\n")
        verify(out, handoff_sha)
        print(f"Rebuild manifest SHA-256 {handoff.digest(manifest)}")
        out.rename(dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("handoff", type=Path)
    folder = parser.parse_args().handoff.resolve(strict=True)
    handoff.verify(folder)
    capture(HERE.parents[1] / "rattle", folder / "rebuild", handoff.digest(folder / "SHA256SUMS"))
