#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Seed an ARM64 Linux compiler from the saved MIR of another host. See README.md."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from export import LIBRARIES, TAKEN, digest, plan, prepare


class Refused(Exception):
    pass


def below(crates):
    """The crates below each crate, in the order in which bootstrap/steps.sh names them."""
    deps = {c["name"]: c["deps"] for c in crates}

    def visit(name, seen):
        for dep in deps[name]:
            if dep not in seen:
                visit(dep, seen)
                seen.append(dep)
        return seen

    return {name: visit(name, []) for name in deps}


def run(compiler, step, name, output, arguments, target, cwd):
    command = [str(compiler), step, "--library-crates", LIBRARIES, *target, "--crate-name", name,
               "--output", str(output), *map(str, arguments)]
    done = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=3600)
    if done.returncode != 0:
        raise Refused(f"{step} of {name} failed:\n{done.stdout[-2000:]}{done.stderr[-2000:]}")


def first_difference(expected, manifest):
    """The first file, or other fact, in which `manifest` differs from the expected one."""
    for name, value in expected["generated"].items():
        if manifest["generated"].get(name) != value:
            return f"the generated file {name}"
    for key in ("format", "commit", "compiler"):
        if key in manifest and manifest[key] != expected[key]:
            return f"the {key}"
    for theirs, ours in zip(expected["crates"], manifest.get("crates", [])):
        if theirs != ours:
            return f"{theirs['name']}.rtb" if theirs["name"] == ours["name"] else f"the order, at {theirs['name']}"
    if "crates" in manifest and len(manifest["crates"]) != len(expected["crates"]):
        return "the number of crates"
    return None


def export(args, work):
    expected = json.loads(args.expect.read_text()) if args.expect else None
    generated = {name: digest(args.generated / name) for name in TAKEN}
    if expected and (differs := first_difference(expected, dict(generated=generated))):
        raise Refused(f"not what the expected manifest was made from: {differs} differs")
    commit, tree = prepare(args.commit, args.generated, work)
    out = args.out
    (out / "mir").mkdir(parents=True)
    build = work / "build"
    build.mkdir()
    target = ["--target", "aarch64-linux"]
    crates = []
    units = plan(tree)
    for number, unit in enumerate(units, 1):
        name = unit["name"]
        options = []
        for dep in unit["deps"]:
            options += ["--interface", build / f"{dep}.interface",
                        "--codegen-interface", build / f"{dep}.codegen-interface"]
        for step in ("interface", "codegen-interface"):
            run(args.compiler, step, name, build / f"{name}.{step}", [*options, unit["source"]], target, tree)
        run(args.compiler, "bodies", name, out / "mir" / f"{name}.rtb", [*options, unit["source"]], target, tree)
        crates.append(dict(name=name, deps=unit["deps"], rtb=digest(out / "mir" / f"{name}.rtb")))
        if number % 20 == 0:
            print(f"{number} of {len(units)} crates", flush=True)
    manifest = dict(format=1, commit=commit, compiler=digest(args.compiler), generated=generated,
                    crates=crates)
    (out / "seed.json").write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
    size = sum(p.stat().st_size for p in (out / "mir").iterdir())
    print(f"{len(crates)} crates of {commit[:9]}, {size} bytes of saved MIR")
    print(f"pin {digest(out / 'seed.json')}")
    if expected and (differs := first_difference(expected, manifest)):
        raise Refused(f"not the expected seed: {differs} is the first that differs")


def load(seed, pin):
    """The manifest of a seed whose every file is the pinned one."""
    if digest(seed / "seed.json") != pin:
        raise Refused("the manifest isn't the pinned one")
    manifest = json.loads((seed / "seed.json").read_text())
    for crate in manifest["crates"]:
        path = seed / "mir" / f"{crate['name']}.rtb"
        if not path.is_file() or path.is_symlink():
            raise Refused(f"missing file: {path.name}")
        if digest(path) != crate["rtb"]:
            raise Refused(f"changed file: {path.name}")
    return manifest


def first_differing(crates, first, second, kind):
    """The names, in build order, whose files of `kind` in two folders differ."""
    return [c["name"] for c in crates
            if digest(first / f"{c['name']}.{kind}") != digest(second / f"{c['name']}.{kind}")]


def refusal(args, manifest):
    """A copy of the seed with one byte of one .rtb changed has to be refused."""
    with tempfile.TemporaryDirectory() as work:
        copy = Path(work) / "seed"
        shutil.copytree(args.seed, copy)
        path = copy / "mir" / f"{manifest['crates'][-1]['name']}.rtb"
        data = bytearray(path.read_bytes())
        data[len(data) // 2] ^= 1
        path.write_bytes(data)
        try:
            load(copy, args.pin)
        except Refused as why:
            print(f"control: a changed copy is refused: {why}")
            return
    raise Refused("a changed .rtb was accepted")


def build(args):
    """Only `object`, `imports`'s image and `link` run here: nothing reads a source file."""
    manifest = load(args.seed, args.pin)
    refusal(args, manifest)
    crates = manifest["crates"]
    lower = below(crates)
    out = args.out
    (out / "objects").mkdir(parents=True)
    mir = args.seed.resolve() / "mir"
    target = ["--target", "aarch64-linux"] if args.cross else []

    def object_of(name):
        inputs = [mir / f"{name}.rtb", *(mir / f"{dep}.rtb" for dep in lower[name])]
        run(args.compiler, "object", name, out / "objects" / f"{name}.object", inputs, target, out)

    with ThreadPoolExecutor(args.jobs) as pool:
        list(pool.map(object_of, [c["name"] for c in crates]))
    print(f"{len(crates)} objects written from the saved MIR of {manifest['commit'][:9]}")
    if not args.native:
        return
    native = args.native.resolve()
    differing = first_differing(crates, mir, native / "bodies", "rtb")
    print(f"saved MIR against this host's own: {len(crates) - len(differing)} of {len(crates)} equal"
          + (f", first other: {differing[0]}" if differing else ""))
    objects = first_differing(crates, out / "objects", native / "objects", "object")
    print(f"objects against the native ones: {len(crates) - len(objects)} of {len(crates)} equal"
          + (f", first other: {objects[0]}" if objects else ""))
    files = sorted(out / "objects" / f"{c['name']}.object" for c in crates)
    run(args.compiler, "link", "rattle", out / "rattle",
        ["--unproved", "--image", native / "image", *files], target, out)
    seeded, own = digest(out / "rattle"), digest(native / "rattle")
    print(f"seeded compiler {seeded}\nnative compiler {own}")
    if seeded != own:
        raise Refused("the seeded compiler differs from the native one")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    first = commands.add_parser("export", help="write and pin the saved MIR of one commit's compiler")
    first.add_argument("--compiler", required=True, type=Path)
    first.add_argument("--generated", required=True, type=Path)
    first.add_argument("--commit", required=True)
    first.add_argument("--out", required=True, type=Path)
    first.add_argument("--expect", type=Path, help="a manifest that this one has to equal")
    second = commands.add_parser("build", help="write objects and the compiler from a pinned seed")
    second.add_argument("seed", type=Path)
    second.add_argument("--pin", required=True)
    second.add_argument("--compiler", required=True, type=Path, help="runs `object` and `link`")
    second.add_argument("--native", type=Path, help="a native build's folder, with bodies/, objects/, image "
                        "and rattle; without it only the objects are written")
    second.add_argument("--cross", action="store_true", help="on a Mac, write Linux objects")
    second.add_argument("--jobs", type=int, default=os.cpu_count())
    second.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    args.compiler = args.compiler.resolve(strict=True)
    args.out = args.out.resolve()
    if args.out.exists():
        sys.exit(f"choose a new folder, found {args.out}")
    try:
        if args.command == "export":
            args.generated = args.generated.resolve(strict=True)
            with tempfile.TemporaryDirectory(prefix="mir-seed-") as work:
                export(args, Path(work).resolve())
        else:
            args.seed = args.seed.resolve(strict=True)
            build(args)
    except Refused as why:
        sys.exit(f"refused: {why}")


if __name__ == "__main__":
    main()
