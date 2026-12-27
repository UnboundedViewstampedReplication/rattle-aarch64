#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""On Linux, build a fresh proof handoff for the release's conditional ARM64 cat theorem."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from install import ROOT, digest

A64 = Path("rattle/compiler/backend/aarch64")
PROOF = A64 / "proofs/cat"
INSTANCE = PROOF / "instance.core.antt"
PIN = "a9e4718431eacae6d8bb79ff286b876be7e2b32c30a02cab39d982a3e02a3bbd"
MANIFEST = "manifest.json"


def files(directory):
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError(f"expected a real directory at {directory}")
    for path in directory.iterdir():
        if path.is_symlink():
            raise ValueError(f"unexpected symlink {path}")
        if path.is_dir():
            yield from files(path)
        elif path.is_file():
            yield path
        else:
            raise ValueError(f"unexpected special file {path}")


def sources(root):
    if digest(root / INSTANCE) != PIN:
        raise ValueError("this tool supports only the release's pinned instance.core.antt")
    data = [root / "antt/Cargo.lock", root / A64 / "macos/tool.rt",
            root / "rattle/compiler/cli/src/macos.rt"]
    for folder in (PROOF, Path("rattle/tests/programs/cat")):
        data.extend(f for f in files(root / folder)
                    if f.suffix in (".rt", ".antt", ".sh", ".py", ".bazel"))
    return {str(p.relative_to(root)): digest(p) for p in data}


def order(driver):
    # Reproduce check.sh's choice of the driver view for the two compiler libraries.
    base = ["bazel/checked_linux_logic", "compiler/backend_logic", "compiler/front_logic"]
    for name in "core os access global alloc heap std".split():
        for phase in ("contracts", "theorem"):
            base.append(f"library/{name}/{name}.{phase}.cache")
    base += [f"tests/programs/cat/cat.baseline.{kind}.cache" for kind in ("theorem", "verdict")]
    result = [("drv/" if c.startswith("compiler/") else "cat/") + c for c in base]
    for entry in driver:
        if (not re.fullmatch(r"[a-zA-Z0-9_+./-]+(?:\.cache|_logic)", entry)
                or any(x in ("", ".", "..") for x in entry.split("/"))):
            raise ValueError("invalid driver cache name")
        if entry not in base:
            result.append("drv/" + entry)
    if len(result) == len(base) or len(result) != len(set(result)):
        raise ValueError("missing or duplicate driver caches")
    return result


def caches(bundle, driver):
    return [bundle / f"cache/{i:04d}" for i, _ in enumerate(order(driver))]


def manifest(bundle, root):
    inventory = {str(f.relative_to(bundle)): digest(f)
                 for f in files(bundle) if f != bundle / MANIFEST}
    driver = (bundle / "drv.order").read_text().splitlines()
    for path in caches(bundle, driver):
        if not path.is_dir():
            raise ValueError(f"missing proof cache {path.name}")
    with (bundle / "cat.elf").open("rb") as f:
        header = f.read(20)
    if header[:6] != b"\x7fELF\x02\x01" or header[18:20] != b"\xb7\x00":
        raise ValueError("expected an AArch64 Linux executable")
    return {"schema": 1, "sources": sources(root), "order": order(driver), "files": inventory}


def verify(bundle, root, expected):
    path = bundle / MANIFEST
    if path.is_symlink() or digest(path) != expected:
        raise ValueError("handoff identifier mismatch")
    data = json.loads(path.read_bytes())
    if data != manifest(bundle, root):
        raise ValueError("handoff or local proof inputs changed")
    return caches(bundle, (bundle / "drv.order").read_text().splitlines())


def build(root, destination):
    if destination.exists() or destination.is_symlink():
        raise ValueError("choose a new handoff directory")
    initial = sources(root)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        work = Path(tmp).resolve()
        bundle, checked = work / "bundle", work / "check"
        bundle.mkdir(mode=0o700)
        for script, args in [("check.sh", [checked]), ("verify.sh", ["write", bundle / "cat.elf"])]:
            subprocess.run(["/bin/bash", root / PROOF / script, *args], cwd=root / "rattle",
                           check=True)
        if digest(checked / "instance.core.antt") != PIN:
            raise ValueError("Linux check used a different theorem")
        shutil.copyfile(checked / "drv.order", bundle / "drv.order")
        driver = (bundle / "drv.order").read_text().splitlines()
        for name, output in zip(order(driver), caches(bundle, driver)):
            src = checked / name
            if src.resolve(strict=True) != src:
                raise ValueError(f"unexpected symlink at {name}")
            for _ in files(src):
                pass
            output.parent.mkdir(exist_ok=True)
            src.rename(output)
        data = manifest(bundle, root)
        if data["sources"] != initial:
            raise ValueError("source changed during the Linux check")
        (bundle / MANIFEST).write_text(json.dumps(data, sort_keys=True) + "\n")
        bundle.rename(destination)
    print("handoff SHA256", digest(destination / MANIFEST))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    try:
        build(args.root.resolve(), args.destination.absolute())
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"handoff: {error}")
