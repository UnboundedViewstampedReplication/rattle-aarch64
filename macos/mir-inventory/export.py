#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Write the MIR of every compiler crate of one commit, with a manifest of digests. See README.md."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE.parent / "optimizer"))
import capture

LIBRARIES = "core,os,access,heap,global,alloc,std"
HASH = "build/compiler/cli/source-hash/src/lib.rt"
TAKEN = ("build/compiler/backend/aarch64/tables/listings/src/lib.rt",
         "build/compiler/proving/logic-hashes/src/lib.rt")


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def sources(tree, unit):
    """The files of a crate's source folder, by their path in the tree."""
    folder = (tree / unit["source"]).parent
    # A twin's folder links to folders of the crate it stands in for, and `rglob` doesn't go into those.
    found = (Path(at) / name for at, _, names in os.walk(folder, followlinks=True) for name in names)
    return {str(p.relative_to(tree)): digest(p) for p in sorted(found) if p.is_file()}


def hash_compiler(tree, units):
    """The compiler's ID as hash_compiler in bootstrap/steps.sh takes it: by `find -L` and bazel/hash_sources.sh."""
    folders = sorted({str(Path(u["source"]).parent) for u in units if u["name"] != "compiler_source"})
    found = subprocess.check_output(["find", "-L", *folders, "-name", "*.rt"], cwd=tree, text=True).splitlines()
    return subprocess.check_output(["bash", "bazel/hash_sources.sh", *found], cwd=tree, text=True)


def compiler_id(tree, units):
    """The ID to stamp, which has to be the one that the bootstrap takes of the same tree."""
    files = {}
    for unit in units:
        files.update(sources(tree, unit))
    identity, expected = capture.compiler_id(units, files), hash_compiler(tree, units)
    if identity != expected:
        raise SystemExit(f"refused: the compiler's ID {identity} isn't the bootstrap's {expected}")
    return identity


def listed(path):
    """The functions and declarations of a MIR file, as functions.mjs reads them."""
    out = subprocess.run(["node", str(HERE / "functions.mjs"), str(path)], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def items(path):
    """A digest of a MIR file's functions and declarations alone, which leaves out its first line and versions."""
    content = sorted(entry[:3] for entry in listed(path))
    return hashlib.sha256(json.dumps(content).encode()).hexdigest()


def plan(tree):
    return capture.plan(tree)


def checkout(commit, work):
    """rattle/ of the commit, unpacked under work."""
    archive = work / "source.tar"
    with archive.open("xb") as out:
        subprocess.run(["git", "-C", str(REPO), "archive", commit, "rattle"], stdout=out, check=True)
    with tarfile.open(archive) as tar:
        tar.extractall(work, filter="tar")
    return work / "rattle"


def prepare(commit, generated, work):
    """The full commit ID, and its rattle/ under work with the generated files and the compiler's ID."""
    commit = subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "--verify", commit + "^{commit}"],
                                     text=True).strip()
    tree = checkout(commit, work)
    for name in TAKEN:
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(generated / name, tree / name)
    (tree / HASH).parent.mkdir(parents=True, exist_ok=True)
    (tree / HASH).write_text("")
    units = plan(tree)
    identity = compiler_id(tree, units)
    (tree / HASH).write_text(f'#![dialect(Rust)]\npub const HASH: &[u8] = b"{identity}";\n')

    return commit, tree


def export(args, work):
    commit, tree = prepare(args.commit, args.generated, work)
    units = plan(tree)
    out = args.out
    (out / "mir").mkdir(parents=True)
    # Kept with the inventory, so that the other host compiles the same generated files.
    for name in TAKEN:
        (out / "generated" / name).parent.mkdir(parents=True)
        shutil.copyfile(tree / name, out / "generated" / name)
    build = work / "build"
    build.mkdir()
    crates = []
    for number, unit in enumerate(units, 1):
        name = unit["name"]
        below = []
        for dep in unit["deps"]:
            below += ["--interface", str(build / f"{dep}.interface"),
                      "--codegen-interface", str(build / f"{dep}.codegen-interface")]
        for step, output in (("interface", build / f"{name}.interface"),
                             ("codegen-interface", build / f"{name}.codegen-interface"),
                             ("mir", out / "mir" / f"{name}.mir")):
            done = subprocess.run([str(args.compiler), step, "--library-crates", LIBRARIES, "--target", args.target,
                                   "--crate-name", name, "--output", str(output), *below, unit["source"]],
                                  cwd=tree, capture_output=True, text=True, timeout=1800)
            if done.returncode != 0:
                sys.exit(f"{step} of {name} failed:\n{done.stdout[-2000:]}{done.stderr[-2000:]}")
        written = out / "mir" / f"{name}.mir"
        with written.open("rb") as file:
            header = file.readline(100).decode().strip()
        crates.append(dict(name=name, label=unit["label"], sources=sources(tree, unit), mir=digest(written),
                           items=items(written), header=header))
        if number % 20 == 0:
            print(f"{number} of {len(units)} crates", flush=True)
    manifest = dict(format=1, commit=commit, target=args.target, host=f"{platform.system()} {platform.machine()}",
                    compiler=digest(args.compiler), crates=crates)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
    size = sum(p.stat().st_size for p in (out / "mir").iterdir())
    print(f"{len(crates)} crates of {commit[:9]} for {args.target}, {size} bytes of MIR")
    print(f"pin {digest(out / 'manifest.json')}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True, type=Path,
                        help="the compiler that writes MIR: rattle-host of an installed Mac kit, or rattle on Linux")
    parser.add_argument("--generated", required=True, type=Path,
                        help="a tree with the generated listings and logic hashes under build/")
    parser.add_argument("--commit", required=True, help="the commit whose compiler crates are written")
    parser.add_argument("--target", default="aarch64-linux")
    parser.add_argument("--out", required=True, type=Path, help="a new folder for the inventory")
    parser.add_argument("--tree", type=Path, help="a new folder that keeps the unpacked sources, as rattle/")
    args = parser.parse_args()
    args.compiler = args.compiler.resolve(strict=True)
    args.generated = args.generated.resolve(strict=True)
    args.out = args.out.resolve()
    if args.out.exists():
        sys.exit(f"choose a new folder, found {args.out}")
    if args.tree:
        args.tree.mkdir()
        export(args, args.tree.resolve())
        return
    with tempfile.TemporaryDirectory(prefix="mir-inventory-") as work:
        export(args, Path(work).resolve())


if __name__ == "__main__":
    main()
