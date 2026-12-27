#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Install a private std::os::darwin profile or build a compatibility application."""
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
import driver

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


def capable(prefix, folder, single_stage=None):
    stage = folder / "rebuild"
    report = prefix / "comparison.json"
    manifest = stage / "manifest.json"
    if not manifest.is_file():
        raise ValueError("handoff lacks rebuild/manifest.json, run macos/rebuild/inputs.py on Linux")
    if single_stage is None and not report.is_file():
        raise ValueError("prefix lacks comparison.json, use the output of macos/rebuild/native.py")
    check_gate(build.cross.LINK.parent)
    if single_stage is not None:
        import single
        compiler, objects, libraries, units = single.checked(prefix, folder, *single_stage)
    else:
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
    check_namespace(std)
    for path in (std / "ffi/c_string.rt", std / "os/linux.rt"):
        if not path.is_file():
            raise ValueError(f"missing std module {path.name}")
    build.require_mac()
    build.run("/usr/bin/codesign", "--verify", "--strict", compiler)
    return compiler, objects, libraries, std, graph["std"]["deps"]


def check_namespace(std):
    os_module = (std / "os.rt").read_text()
    if not re.search(r"^pub mod linux;$", os_module, re.M):
        raise ValueError("expected std::os::linux in the handoff")
    if (re.search(r"\bmod\s+darwin\b", os_module)
            or any(os.path.lexists(std / name) for name in ("os/darwin.rt", "os/darwin"))):
        raise ValueError("std already declares darwin")


def stage_sources(std, work):
    # Only the private std copy may declare these named operations. The
    # compatibility crate reexports the same functions, with no second body.
    check_namespace(std)
    dest = work / "std"
    shutil.copytree(std, dest)
    with (dest / "os.rt").open("a") as out:
        out.write("\n// Modified for the private Apple Silicon profile.\npub mod darwin;\n")
    module = dest / "os/darwin.rt"
    module.parent.mkdir(exist_ok=True)
    identity = (HERE / "library/lib.rt").read_text()
    if identity.count("use std::os::linux;") != 1 or identity.count("#[unconfined]") != 6:
        raise ValueError("unexpected identity module")
    # std has #![total]. The underlying identity functions are partial.
    identity = identity.replace("use std::os::linux;", "use crate::os::linux;")
    identity = identity.replace("#[unconfined]", "#[partial]\n#[unconfined]")
    identity_dir = module.with_suffix("")
    identity_dir.mkdir()
    (identity_dir / "identity.rt").write_text(identity)
    names = "getpid, getppid, getuid, geteuid, getgid, getegid"
    with module.open("x") as out:
        out.write((HERE / "process.rt").read_text())
        out.write("\nmod identity;\npub use identity::{" + names + "};\n")
    library = work / "darwin"
    library.mkdir()
    (library / "lib.rt").write_text("pub use std::os::darwin::{" + names + ", run, Status};\n")


def install_profile(prefix, folder, dest, single_stage=None):
    if os.path.lexists(dest):
        raise ValueError(f"choose a new profile directory: {dest}")
    protected = (prefix, folder) if single_stage is None else (prefix, folder, single_stage[0])
    if any(p == dest.resolve() or p in dest.resolve().parents for p in protected):
        raise ValueError("install outside the rebuild prefix and handoff")
    compiler, objects, libraries, std, deps = capable(prefix, folder, single_stage)
    inputs_sha = handoff.digest(folder / "rebuild/manifest.json")
    handoff_sha = handoff.digest(folder / "SHA256SUMS")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        work = Path(tmp).resolve()
        root = work / "profile"
        workspace = root / "lib"
        workspace.mkdir(parents=True)
        (root / "bin").mkdir()
        print("Building the separate Darwin linker", flush=True)
        helper = show.compile_one(compiler, objects, "darwin_link", HERE / "link.rt", DEPS, work)
        linker = show.link(compiler, [*libraries, helper], "darwin_link", work)
        shutil.copy(compiler, root / driver.COMPILER)
        shutil.copy(linker, root / driver.LINKER)
        shutil.copy(HERE / "rattle-darwin", root / driver.LAUNCHER)
        for name in (driver.COMPILER, driver.LINKER, driver.LAUNCHER):
            (root / name).chmod(0o755)
        for name in driver.SUPPORT:
            target = root / "libexec" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(MAC.parent / name, target)
        stage_sources(std, work)
        for name in build.LIB_FILES:
            if not name.startswith("std."):
                shutil.copyfile(objects / name, workspace / name)
        print("Compiling private std::os::darwin and compatibility crate", flush=True)
        driver.compile_crate(compiler, workspace, "std", work / "std/lib.rt",
                             [workspace / dep for dep in deps])
        driver.compile_crate(compiler, workspace, "darwin", work / "darwin/lib.rt",
                             [workspace / "core", workspace / "std"])
        if (handoff.digest(folder / "rebuild/manifest.json") != inputs_sha or
                handoff.digest(folder / "SHA256SUMS") != handoff_sha or
                handoff.digest(root / driver.COMPILER) != handoff.digest(compiler)):
            raise ValueError("Darwin installation inputs changed")
        capable(prefix, folder, single_stage)
        report = {"scope": driver.SCOPE, "format": 1, "proved": False,
                  "inputs_sha256": inputs_sha, "handoff_sha256": handoff_sha,
                  "files_sha256": driver.inventory(root)}
        if single_stage is not None:
            report["single_stage_sha256"] = single_stage[1]
        (root / driver.MANIFEST).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        driver.verify(root)
        build.run(root / driver.LAUNCHER, "--check", cwd=work, stdout=subprocess.PIPE)
        driver.package.publish(root, dest)
    print(f"Installed {dest / driver.LAUNCHER}", flush=True)


def compile_program(prefix, folder, source, dest, single_stage=None):
    if source.suffix != ".rt" or not source.is_file():
        raise ValueError("expected a standalone Rattle .rt application")
    if os.path.lexists(dest):
        raise ValueError(f"choose a new output file: {dest}")
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        profile = Path(tmp).resolve() / "profile"
        install_profile(prefix, folder, profile, single_stage)
        driver.compile_program(profile, source, dest, legacy=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="matched native rebuild or, with --single-stage, the initial bootstrap")
    parser.add_argument("handoff", type=Path, help="matching source handoff including rebuild/")
    parser.add_argument("source", type=Path, nargs="?")
    parser.add_argument("-o", "--output", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="verify prerequisites only")
    mode.add_argument("--install", type=Path, help="install a reusable Darwin profile")
    parser.add_argument("--single-stage", type=Path)
    parser.add_argument("--stage-sha256", help="trusted digest of the single-stage report")
    args = parser.parse_args()
    if bool(args.single_stage) != bool(args.stage_sha256):
        parser.error("supply both --single-stage and --stage-sha256")
    single_stage = (args.single_stage.resolve(), args.stage_sha256) if args.single_stage else None
    try:
        prefix, folder = args.prefix.resolve(strict=True), args.handoff.resolve(strict=True)
        if args.install:
            if args.source or args.output:
                parser.error("--install takes only the prefix, handoff and a new directory")
            install_profile(prefix, folder, args.install.absolute(), single_stage)
        elif args.check:
            if args.source or args.output:
                parser.error("--check takes only the prefix and handoff")
            capable(prefix, folder, single_stage)
            print("Matched the compiler, rebuilt objects and standard library sources")
        else:
            if not args.source or not args.output:
                parser.error("supply SOURCE and -o OUTPUT or use --check")
            compile_program(prefix, folder, args.source.resolve(strict=True), args.output.absolute(), single_stage)
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"bind: {error}\n")


if __name__ == "__main__":
    main()
