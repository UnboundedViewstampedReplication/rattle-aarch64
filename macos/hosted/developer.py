#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Prepare a fixed-path, local developer prefix for an existing signed hosted CLI."""
import argparse
import hashlib
import inspect
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from archive import MAC, handoff, macho, mir_replay, native, run

sys.path.insert(0, str(MAC / "rebuild"))
import inputs

build = native.build
TREE = MAC.parent / "rattle"
LIBS = build.LIBS.split(",")


def sha(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"expected regular file: {path}")
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def dispatch():
    # Embedded in the signed launcher. The cache may relocate its copy of
    # the launcher, while both tools stay in this particular prefix.
    cli, writer = map(Path, sys.argv[1:3])
    if [sha(cli), sha(writer)] != sys.argv[3:5]:
        raise ValueError("the hosted compiler or assembly writer changed")
    args = sys.argv[5:]
    if "--target" not in args or args[args.index("--target")+1:][:1] != ["aarch64-macos"]:
        os.execv(cli, [cli, *args])
    if (args[:1] != ["link"] or args.count("--target") != 1
            or args.count("--output") != 1 or "--unproved" not in args):
        raise ValueError("the adapter handles only link --unproved --target aarch64-macos")
    at = args.index("--target")
    del args[at:at+2]
    index = args.index("--output") + 1
    if index == len(args):
        raise ValueError("missing assembly output")
    dest = Path(args[index]).absolute()
    if os.path.lexists(dest):
        raise ValueError("choose a new assembly output")
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        elf = Path(tmp) / "program.elf"
        image = Path(tmp) / "program.s"
        args[index] = elf
        subprocess.run([cli, *args], check=True, timeout=1800)
        subprocess.run([writer, elf, image], check=True, timeout=300)
        if image.is_symlink() or not image.is_file() or not image.stat().st_size:
            raise ValueError("missing Mac assembly")
        os.link(image, dest)


def launcher(cli, writer, dest):
    # No shell interpolation or external Python module is used at launch.
    script = ("import hashlib, os, subprocess, sys, tempfile\nfrom pathlib import Path\n"
              + inspect.getsource(sha) + "\n" + inspect.getsource(dispatch) + "\ndispatch()\n")
    args = [sys.executable, "-I", "-B", "-c", script, str(cli), str(writer), sha(cli), sha(writer)]
    constants = ", ".join('"' + "".join(f"\\{b:03o}" for b in os.fsencode(arg)) + '"' for arg in args)
    code = """
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
int main(int argc, char **argv) {
    char *start[] = { ARGS };
    size_t n = sizeof start / sizeof start[0];
    char **cmd = calloc(n + (size_t)argc, sizeof *cmd);
    if (!cmd) return 1;
    for (size_t i = 0; i < n; i++) cmd[i] = start[i];
    for (int i = 1; i < argc; i++) cmd[n+i-1] = argv[i];
    execv(cmd[0], cmd);
    perror("launch adapter");
    return 1;
}
"""
    subprocess.run(["xcrun", "clang", "-arch", "arm64", "-O2", "-Wall", "-Wextra", "-Werror",
                    "-Wl,-adhoc_codesign", "-x", "c", "-", "-o", dest],
                   input=code.replace("ARGS", constants), text=True, check=True, timeout=120)


def signed(path):
    macho.layout(path, 2)
    run("/usr/bin/codesign", "--verify", "--strict", path)
    return sha(path)


def sources():
    for name in LIBS:
        root = TREE / "library" / name
        yield f"library/{name}/BUILD.bazel", root / "BUILD.bazel"
        for path in inputs.files(TREE, root / "src", allow_links=True):
            yield path.relative_to(TREE).as_posix(), path
    for name in ("hello.rt", "hello.crates"):
        yield name, MAC / name


def snapshot(folder):
    manifest = {}
    for filename, original in sources():
        path = folder / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as f:
            f.write(original.read_bytes())
        manifest[filename] = sha(path)
    return manifest


def revision(path, kind):
    with path.open("rb") as f:
        fields = f.readline(1024).split()
        size = f.read(8)
        if (len(fields) != 3 or fields[0] != b"rattle" or fields[2] != kind.encode()
                or len(size) != 8 or f.tell()+int.from_bytes(size, "little") >= path.stat().st_size):
            raise ValueError(f"invalid {kind} header")
    return fields[1].decode("ascii")


def library(cli, root, lib):
    # Match the order and dependencies in bootstrap/steps.sh, checking
    # the seven crate declarations against the shared build driver.
    version = None
    artifacts, graph = {}, {}
    for name in LIBS:
        folder = Path("library") / name
        text = (root / folder / "BUILD.bazel").read_text()
        labels = re.findall(r'^ *(?:deps = \[)?"//([^"]*)', text, re.M)
        deps = [] if name == "core" else ["core"]
        deps.extend(label.removeprefix("library/") for label in labels)
        if not set(deps) <= graph.keys() or tuple(deps) != build.cross.LIBRARY[name]:
            raise ValueError(f"unexpected dependencies of {name}")
        graph[name] = deps
        options = []
        for dep in deps:
            options += ["--interface", lib / f"{dep}.interface",
                        "--codegen-interface", lib / f"{dep}.codegen-interface"]
        for kind in build.KINDS:
            output = lib / f"{name}.{kind}"
            flags = ["--baseline"] if kind == "object" else []
            run(cli, kind, "--library-crates", build.LIBS, "--crate-name", name,
                "--output", output, *options, *flags, folder / "src/lib.rt", cwd=root)
            artifacts[output.name] = sha(output)
            actual = revision(output, kind)
            if version is not None and actual != version:
                raise ValueError("mixed compiler revisions in the library")
            version = actual
        print(f"Built {name} with the hosted CLI", flush=True)
    if set(artifacts) != set(build.LIB_FILES):
        raise ValueError("incomplete library")
    return version, artifacts, graph


def hello(prefix, source, work, version):
    cli, writer = prefix / "bin/rattle", prefix / "bin/elf-to-asm"
    elf, image, app = work / "hello.elf", work / "hello.s", work / "hello"
    build.compile_project(cli, prefix / "lib", source, work, elf, linux=True)
    for kind in build.KINDS:
        if revision(work / f"app.{kind}", kind) != version:
            raise ValueError("hello and library compiler revisions differ")
    run(writer, elf, image, timeout=180)
    build.link(image, app)
    signed(app)
    handoff.check_hello(app)
    cached = work / "cached.s"
    build.build(prefix, source, cached, emit_asm=True, cache_dir=work / "cache")
    if sha(cached) != sha(image):
        raise ValueError("cached adapter assembly differs from standalone writer")
    project = work / "manifest"
    build.build(prefix, source.with_suffix(".crates"), project)
    signed(project)
    handoff.check_hello(project)
    print("PASS signed single-file and manifest hello, cached assembly matched", flush=True)
    return {"assembly_sha256": sha(image), "single_sha256": sha(app), "manifest_sha256": sha(project)}


def prepare(compiler, expected, prefix, checks):
    build.require_mac()
    if os.path.lexists(prefix):
        raise ValueError("choose a new output directory")
    if not re.fullmatch("[0-9a-f]{64}", expected) or signed(compiler) != expected:
        raise ValueError("unexpected signed compiler digest")
    prefix = prefix.resolve()
    prefix.mkdir(mode=0o700)
    lib, tools = prefix / "lib", prefix / "bin"
    lib.mkdir()
    tools.mkdir()
    cli, writer, adapter = tools / "rattle", tools / "elf-to-asm", tools / "rattle-bootstrap"
    shutil.copy(compiler, cli)
    if signed(cli) != expected:
        raise ValueError("compiler changed during copy")
    with tempfile.TemporaryDirectory(dir=prefix.parent) as tmp:
        work = Path(tmp).resolve()
        source = work / "src"
        manifest = snapshot(source)
        usage = run(cli, "--help", stdout=subprocess.PIPE, timeout=60).stdout
        if not all(word in usage for word in (b"theorem ROOT", b"logic ", b"contracts ROOT")):
            raise ValueError("expected full CLI usage")
        module = TREE / "compiler/cli/src/macos.rt"
        module_digest = sha(module)
        if mir_replay.translator(work) != module_digest:
            raise ValueError("assembly writer source changed")
        generated = signed(work / "translator")
        shutil.copy(work / "translator", writer)
        if signed(writer) != generated:
            raise ValueError("assembly writer changed during copy")
        launcher(cli, writer, adapter)
        tools_hash = {p.name: signed(p) for p in (cli, writer, adapter)}
        version, artifacts, graph = library(cli, source, lib)
        sample = hello(prefix, source / "hello.rt", work, version)
        if checks:
            run(sys.executable, "-B", MAC / "checks/developer.py", prefix)
        if (manifest != {name: sha(path.resolve(strict=True)) for name, path in sources()}
                or manifest != {p.relative_to(source).as_posix(): sha(p) for p in inputs.files(source, source)}
                or module_digest != sha(module) or expected != signed(compiler)
                or tools_hash != {p.name: signed(p) for p in tools.iterdir()}
                or artifacts != {p.name: sha(p) for p in lib.iterdir()}):
            raise ValueError("developer prefix or source inputs changed")
        report = {"scope": "hosted CLI with a separate Mac assembly writer", "proved": False,
                  "tools_sha256": tools_hash, "writer_source_sha256": module_digest,
                  "revision": version, "dependencies": graph, "sources_sha256": manifest,
                  "library_sha256": artifacts, "hello": sample, "developer_checks": checks}
        summary = work / "result.json"
        summary.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        os.link(summary, prefix / "result.json")
    print("PASS local developer prefix", prefix)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiler", type=Path)
    parser.add_argument("prefix", type=Path)
    parser.add_argument("--cli-sha256", required=True)
    parser.add_argument("--checks", action="store_true", help="run the existing developer suite")
    args = parser.parse_args()
    try:
        prepare(args.compiler, args.cli_sha256, args.prefix, args.checks)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f"developer: {error}\n")
