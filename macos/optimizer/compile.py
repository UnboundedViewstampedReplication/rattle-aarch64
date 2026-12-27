#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a .rt or .crates program using the native Rattle Quick or O3 object generator."""
import argparse
import json
import os
from pathlib import Path
import tempfile

from capture import build, handoff

LIBS = build.LIBS.split(",")
DRIVER = "bin/rattle-opt"
MODES = ("quick", "o3")


def run(driver, kind, output, *args, cwd):
    build.run(driver, kind, "--library-crates", build.LIBS, "--crate-name", output.stem,
              "--output", output, *args, cwd=cwd)
    return handoff.digest(output)


def interfaces(root, deps):
    return [arg for d in deps for arg in ("--interface", root / (d + ".interface"),
                                           "--codegen-interface", root / (d + ".codegen-interface"))]


def object_args(mode):
    if mode not in MODES:
        raise ValueError(f"unknown optimizer {mode}")
    # Upstream allows individual function declines. --notes reports these.
    return ("--notes",) if mode == "quick" else ("-O3", "--no-fallback", "--notes")


def transitive(name, graph):
    # Same dependency-first traversal as crates() and optimize_crate() in steps.sh.
    ordered = []
    seen = set()

    def visit(key):
        if key in seen:
            return
        seen.add(key)
        for dep in graph[key]:
            visit(dep)
        ordered.append(key)

    visit(name)
    return ordered[:-1]


def object_file(driver, mode, graph, sources, name, output):
    order = [name, *transitive(name, graph)]
    run(driver, "object", output, *object_args(mode),
        *(sources[key] / (key + ".bodies") for key in order), cwd=output.parent)


def inventory(root):
    paths = [root / DRIVER]
    for name in LIBS:
        for kind in ("interface", "codegen-interface", "bodies"):
            paths.append(root / "lib" / f"{name}.{kind}")
        for mode in MODES:
            paths.append(root / mode / f"{name}.object")
    return {str(p.relative_to(root)): handoff.digest(p) for p in paths}


def compile_app(root, source, output, mode):
    build.require_mac()
    if output.exists() or output.is_symlink():
        raise ValueError("choose a new output file")
    object_args(mode)
    report = json.loads((root / "optimizer.json").read_text())
    if inventory(root) != report["artifacts"]:
        raise ValueError("optimizer or library files changed")
    driver = root / DRIVER
    units = build.cross.project(source)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp).resolve()
        src = dict.fromkeys(LIBS, root / "lib")
        graph = dict(build.cross.LIBRARY)
        objects = [root / mode / (name + ".object") for name in LIBS]
        for name, file, deps in units:
            graph[name] = deps
            src[name] = work
            flags = [x for dep in deps for x in interfaces(src[dep], [dep])]
            for kind in ("interface", "codegen-interface", "bodies"):
                run(driver, kind, work / f"{name}.{kind}", *flags, file, cwd=source.parent)
            obj = work / (name + ".object")
            object_file(driver, mode, graph, src, name, obj)
            objects.append(obj)
        image = work / (units[-1][0] + ".s")
        run(driver, "link", image, "--unproved", "--target", "aarch64-macos",
            *objects, cwd=work)
        build.link(image, work / "program")
        if inventory(root) != report["artifacts"]:
            raise ValueError("optimizer or library changed during build")
        os.link(work / "program", output)
    return {"generator": mode, "compiler_id": report["compiler_id"], "proved": False,
            "mach_o_sha256": handoff.digest(output)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("--mode", choices=MODES, required=True)
    parser.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(compile_app(args.prefix.resolve(), args.source.resolve(strict=True),
                                 args.output.absolute(), args.mode)))
