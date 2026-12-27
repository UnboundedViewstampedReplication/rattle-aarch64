#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Rebuild the small baseline compiler twice entirely on Apple Silicon."""
import argparse
import json
import os
from pathlib import Path
import shutil
import tempfile

import inputs
from inputs import build, handoff

COMPILER = "bin/rattle-bootstrap"


def stage(compiler, sources, units, out, *, legacy_writer=None):
    """Match bootstrap/steps.sh source_step and its C-locale object order."""
    (out / "bin").mkdir(parents=True)
    (out / "lib").mkdir()
    common = ("--library-crates", build.LIBS)
    files = out / "objects"
    files.mkdir()
    hashes = {}
    objects = []
    for index, unit in enumerate(units, 1):
        name = unit["name"]
        print(f"{out.name} {index}/{len(units)} {name}", flush=True)
        deps = []
        for dep in unit["deps"]:
            deps.extend(("--interface", files / f"{dep}.interface",
                         "--codegen-interface", files / f"{dep}.codegen-interface"))
        for kind in build.KINDS:
            output = files / f"{name}.{kind}"
            options = ["--baseline"] if kind == "object" else []
            build.run(compiler, kind, *common, "--crate-name", name, "--output", output,
                      *deps, *options, unit["source"], cwd=sources)
            hashes[output.name] = handoff.digest(output)
            if kind == "object":
                objects.append(output)
    image = out / "bootstrap.s"
    if legacy_writer is None:
        build.run(compiler, "link", *common, "--crate-name", "bootstrap", "--output", image,
                  "--unproved", "--target", "aarch64-macos", *sorted(objects), cwd=sources)
    else:
        # A previous native host may predate the Mac target. Use its ARM64
        # link as data, and compile the new assembly writer separately.
        elf = out / "bootstrap.elf"
        build.run(compiler, "link", *common, "--crate-name", "bootstrap", "--output", elf,
                  "--unproved", *sorted(objects), cwd=sources)
        build.run(legacy_writer, elf, image)
    hashes[image.name] = handoff.digest(image)
    build.link(image, out / COMPILER)
    hashes[COMPILER] = handoff.digest(out / COMPILER)
    for name in build.LIB_FILES:
        os.link(files / name, out / "lib" / name)
    return hashes


def compare(actual, previous):
    if actual != previous:
        changed = sorted(name for name in set(actual) | set(previous)
                         if actual.get(name) != previous.get(name))
        first = changed[0]
        raise ValueError(f"{len(changed)} output(s) differ, first {first}: "
                         f"{previous.get(first)} -> {actual.get(first)}")


def rebuild(prefix, folder, dest, keep_first=False):
    build.require_mac()
    if dest.exists() or dest.is_symlink():
        raise ValueError(f"choose a new destination: {dest}")
    handoff.verify(folder)
    root = folder / "rebuild"
    inputs_sha = handoff.digest(root / "manifest.json")
    handoff_sha = handoff.digest(folder / "SHA256SUMS")
    if handoff.digest(prefix / "handoff.sha256") != handoff_sha:
        raise ValueError("the installed bootstrap came from another handoff")
    units = inputs.verify(root, handoff_sha)
    compiler = prefix / COMPILER
    build.run("/usr/bin/codesign", "--verify", "--strict", compiler)
    original = {COMPILER: handoff.digest(compiler),
                "bootstrap.s": handoff.digest(folder / "bootstrap.s")}
    for name in build.LIB_FILES:
        original[name] = handoff.digest(folder / "lib" / name)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        first = Path(tmp).resolve() / "native-1"
        second = first.with_name("native-2")
        a = stage(compiler, root / "sources", units, first)
        compare({name: a[name] for name in original}, original)
        print("PASS first Mac rebuild matched Linux assembly, all 21 library files "
              "and initial signed Mac compiler", flush=True)
        b = stage(first / COMPILER, root / "sources", units, second)
        compare(b, a)
        if handoff.digest(root / "manifest.json") != inputs_sha:
            raise ValueError("rebuild manifest changed during build")
        inputs.verify(root, handoff_sha)
        # Run the second compiler with the newly compiled library and compare
        # the same control that bootstrap/mac.py checked with the seed.
        build.build(second, folder / "hello.rt", second / "hello.s", emit_asm=True)
        compare({"hello.s": handoff.digest(second / "hello.s")},
                {"hello.s": handoff.digest(folder / "hello.s")})
        build.link(second / "hello.s", second / "hello")
        handoff.check_hello(second / "hello")
        shutil.copyfile(folder / "SHA256SUMS", second / "handoff.sha256")
        report = {"scope": "compiler/cli/bootstrap", "crates": len(units),
                  "inputs_sha256": inputs_sha, "handoff_sha256": handoff_sha,
                  "native_1": a, "native_2": b}
        (second / "comparison.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        if keep_first:
            for name in ("handoff.sha256", "comparison.json"):
                shutil.copyfile(second / name, first / name)
            first.rename(second / "first")
        second.rename(dest)
    print(f"PASS N03 baseline bootstrap only: {len(units)} crates, "
          f"{len(b) - 2} matching intermediate files, assembly and signed compiler. "
          f"Rebuilt compiler ran hello. SHA-256 {b[COMPILER]}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="output of bootstrap/mac.py")
    parser.add_argument("handoff", type=Path, help="matching handoff including rebuild/manifest.json")
    parser.add_argument("destination", type=Path, help="new directory for the second build")
    parser.add_argument("--keep-first", action="store_true",
                        help="also save the separately compiled first stage under first/")
    args = parser.parse_args()
    rebuild(args.prefix.resolve(strict=True), args.handoff.resolve(strict=True),
            args.destination.absolute(), args.keep_first)
