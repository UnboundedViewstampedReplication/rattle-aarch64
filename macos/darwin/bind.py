#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a standalone .rt app with two experimental Darwin process operations."""
import argparse
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
MAC = HERE.parent
sys.path[:0] = [str(MAC / "rebuild"), str(MAC / "inspect")]
import inputs
import show
from inputs import build, handoff

DEPS = ("core", "std", "base", "encoding", "limits", "object", "pool", "a64_assembler",
        "runtime", "link_versions", "link_prune", "codegen", "cli")


def check_gate(runtime):
    header = (runtime / "process.h").read_text()
    shim = (runtime / "shim.c").read_text()
    linker = (HERE / "link.rt").read_text()
    for name, operation in (("spawn", "0xf001"), ("wait", "0xf002")):
        tag = "RAT_MAC_" + name.upper()
        if (not re.search(rf"\b{tag}\s*=\s*{operation}\b", header)
                or not re.search(rf"case\s+{tag}:\s*r\s*=\s*rat_mac_{name}\(", shim)
                or f'routine("darwin_{name}", {operation})' not in linker):
            raise ValueError(f"Mac shim and Darwin linker must both support {name} ({operation})")


def capable(prefix, folder):
    stage = folder / "rebuild"
    report = prefix / "comparison.json"
    manifest = stage / "manifest.json"
    if not manifest.is_file():
        raise ValueError("handoff lacks rebuild/manifest.json, run macos/rebuild/inputs.py on Linux")
    if not report.is_file():
        raise ValueError("prefix lacks comparison.json, use the output of macos/rebuild/native.py")
    check_gate(build.cross.LINK.parent)
    handoff.verify(folder)
    details = json.loads(report.read_text())
    sha = handoff.digest(folder / "SHA256SUMS")
    if (details["handoff_sha256"] != sha or handoff.digest(prefix / "handoff.sha256") != sha
            or details["inputs_sha256"] != handoff.digest(manifest)):
        raise ValueError("rebuild prefix and Linux handoff disagree")
    units = inputs.verify(stage, sha)
    compiler, objects, libraries = show.inputs(prefix)
    graph = {unit["name"]: unit for unit in units}
    absent = set(DEPS) - graph.keys()
    if absent or graph.keys() != {path.stem for path in libraries} | {"bootstrap"}:
        raise ValueError(f"bootstrap graph does not match required objects, missing {sorted(absent)}")
    if graph["std"]["source"] != "library/std/src/lib.rt":
        raise ValueError("unexpected std source location")
    if set(graph["std"]["deps"]) - set(build.LIBS.split(",")):
        raise ValueError("std requires dependencies missing from bootstrap libraries")
    for name, module in (("a64_assembler", "assembler"), ("runtime", "runtime")):
        if graph[name]["source"] != f"compiler/backend/aarch64/{module}/src/lib.rt":
            raise ValueError(f"expected AArch64 {name} in the Linux handoff")
    std = stage / "sources/library/std/src"
    if (std / "darwin_process.rt").exists() or "mod darwin_process" in (std / "lib.rt").read_text():
        raise ValueError("std already declares darwin_process")
    for path in (std / "ffi/c_string.rt", std / "os/linux.rt"):
        if not path.is_file():
            raise ValueError(f"missing std module {path.name}")
    build.require_mac()
    build.run("/usr/bin/codesign", "--verify", "--strict", compiler)
    return compiler, objects, libraries, std, graph["std"]["deps"]


def stage_sources(std, work):
    # A new crate cannot declare system calls. Build a private copy of std,
    # leaving its existing modules, the checkout and all input artifacts alone.
    dest = work / "std"
    shutil.copytree(std, dest)
    with (dest / "lib.rt").open("a") as out:
        out.write("\npub mod darwin_process;\n")
    shutil.copyfile(HERE / "process.rt", dest / "darwin_process.rt")
    library = work / "darwin"
    library.mkdir()
    with (library / "lib.rt").open("x") as out:
        out.write((HERE / "library/lib.rt").read_text())
        out.write("\npub use std::darwin_process::{run, Status};\n")


def compile_crate(compiler, workspace, name, source, deps):
    flags = []
    for dep in deps:
        flags.extend(["--interface", workspace / f"{dep}.interface",
                      "--codegen-interface", workspace / f"{dep}.codegen-interface"])
    for kind in build.KINDS:
        mode = ["--baseline"] if kind == "object" else []
        out = workspace / f"{name}.{kind}"
        build.run(compiler, kind, "--library-crates", build.LIBS, "--crate-name", name,
                  "--output", out, *flags, *mode, source.name, cwd=source.parent)
        handoff.digest(out)


def compile_program(prefix, folder, source, dest):
    if source.suffix != ".rt" or not source.is_file():
        raise ValueError("expected a standalone Rattle .rt application")
    if os.path.lexists(dest):
        raise ValueError(f"choose a new output file: {dest}")
    compiler, objects, libraries, std, deps = capable(prefix, folder)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        work = Path(tmp).resolve()
        print("Building the separate Darwin linker", flush=True)
        helper = show.compile_one(compiler, objects, "darwin_link", HERE / "link.rt", DEPS, work)
        linker = show.link(compiler, [*libraries, helper], "darwin_link", work)
        stage_sources(std, work)
        workspace = work / "library"
        workspace.mkdir()
        for name in build.LIB_FILES:
            if not name.startswith("std."):
                shutil.copyfile(objects / name, workspace / name)
        print("Compiling private std and Darwin APIs", flush=True)
        compile_crate(compiler, workspace, "std", work / "std/lib.rt", deps)
        compile_crate(compiler, workspace, "darwin", work / "darwin/lib.rt", ("core", "std"))
        app = work / "app"
        app.mkdir()
        shutil.copyfile(source, app / "main.rt")
        compile_crate(compiler, workspace, "app", app / "main.rt", ("core", "std", "darwin"))
        image = work / "app.s"
        objects = [workspace / f"{name}.object" for name in [*build.LIBS.split(","), "darwin", "app"]]
        build.run(linker, image, *objects, cwd=work)
        build.link(image, work / "program")
        os.link(work / "program", dest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="complete native rebuild prefix")
    parser.add_argument("handoff", type=Path, help="matching Linux handoff including rebuild/")
    parser.add_argument("source", type=Path, nargs="?")
    parser.add_argument("-o", "--output", type=Path)
    parser.add_argument("--check", action="store_true", help="verify prerequisites only")
    args = parser.parse_args()
    try:
        prefix, folder = args.prefix.resolve(strict=True), args.handoff.resolve(strict=True)
        if args.check:
            if args.source or args.output:
                parser.error("--check takes only the prefix and handoff")
            capable(prefix, folder)
            print("Matched the compiler, rebuilt objects and standard library sources")
        else:
            if not args.source or not args.output:
                parser.error("supply SOURCE and -o OUTPUT or use --check")
            compile_program(prefix, folder, args.source.resolve(strict=True), args.output.absolute())
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"bind: {error}\n")


if __name__ == "__main__":
    main()
