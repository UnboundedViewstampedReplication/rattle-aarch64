#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a full unproved Mac compiler generation or compare consecutive generations."""
import argparse
import concurrent.futures as futures
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

import archive
import cache
import writer
from archive import MAC, handoff, layout, macho, mir_replay, native, run
import install
from install import capture
import seed

SYSTEM = "/usr/lib/libSystem.B.dylib"
DEPENDENCIES = {SYSTEM, "/usr/lib/libiconv.2.dylib",
                "/System/Library/Frameworks/Security.framework/Versions/A/Security",
                "/System/Library/Frameworks/CoreFoundation.framework/Versions/A/CoreFoundation"}
REPORT = "generation.json"
SHIMS = "antt.shims"


def save(path, data):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
        json.dump(data, out, sort_keys=True, indent=2)
        out.write("\n")
    os.replace(out.name, path)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def checksum(path):
    require(path.is_file() and not path.is_symlink(), f"expected regular file {path}")
    return handoff.digest(path)


def tree(root):
    files = {}
    for path in root.rglob("*"):
        require(not path.is_symlink(), f"unexpected symlink {path}")
        if not path.is_dir():
            files[path.relative_to(root).as_posix()] = checksum(path)
    return files


def text(*cmd):
    return run(*cmd, stdout=subprocess.PIPE, text=True, timeout=120).stdout.strip()


def executable(path, expected):
    checksum(path)
    run("/usr/bin/codesign", "--verify", "--strict", "--all-architectures", path)
    macho.layout(path, 2)
    raw = text("xcrun", "otool", "-L", path).splitlines()[1:]
    names = [entry.strip().split(" (", 1)[0] for entry in raw]
    require(len(names) == len(expected) and set(names) == expected, "unexpected linked libraries")
    return sorted(entry.strip() for entry in raw)


def toolchain():
    linker = Path(shutil.which(str(macho.find_lld()))).resolve(strict=True)
    sdk = macho.sdk()
    return {"os": platform.mac_ver()[0], "arch": platform.machine(),
            "python": platform.python_version(),
            "clang": text("xcrun", "clang", "--version").splitlines()[0],
            "sdk_sha256": checksum(sdk / "SDKSettings.json"),
            "lld_sha256": checksum(linker), "writer_rustc": text("rustc", "-vV")}


class Checkpoints(cache.Cache):
    """The crates that earlier builds finished, each in one file named after all that it was made from.

    That is the seed compiler, these scripts, the files in the crate's folder and the same for each
    dependency. A file appears only when its crate is complete. Trust the folder as the compiler.
    """

    def __init__(self, directory, root, units, files, compiler, scripts):
        self.directory = cache.location(directory, MAC, root)
        folders = {Path(unit["source"]).parent: [] for unit in units}
        for name, digest in sorted(files.items()):
            for folder in Path(name).parents:
                if folder in folders:
                    folders[folder].append((name, digest))
        self.keys = {}
        for unit in units:
            name, source, deps = unit["name"], unit["source"], unit["deps"]
            require(set(deps) <= self.keys.keys(), "unordered compiler graph")
            self.keys[name] = cache.identity(["generation-v1", compiler, sorted(scripts.items()), name, source,
                                              folders[Path(source).parent], [(d, self.keys[d]) for d in deps]])


def compile_crate(compiler, source, unit, objects, kept):
    """Compile one crate, or take it from the checkpoints. Return whether it was there."""
    name = unit["name"]
    outputs = [objects / f"{name}.{kind}" for kind in native.build.KINDS]
    if kept and kept.restore(kept.keys[name], outputs):
        return True
    install.baseline(compiler, objects, source, name, unit["source"], unit["deps"])
    if kept:
        kept.publish(kept.keys[name], outputs)
    return False


def compile_all(compiler, source, units, objects, workers, kept=None):
    objects.mkdir()
    pending = {unit["name"]: unit for unit in units}
    jobs, done, reused = {}, set(), set()
    with futures.ThreadPoolExecutor(workers) as pool:
        while pending or jobs:
            for name, unit in list(pending.items()):
                if len(jobs) == workers:
                    break
                if set(unit["deps"]) <= done:
                    del pending[name]
                    jobs[pool.submit(compile_crate, compiler, source, unit, objects, kept)] = name
            require(jobs, "cyclic compiler graph")
            for job in futures.wait(jobs, return_when=futures.FIRST_COMPLETED).done:
                name = jobs.pop(job)
                if job.result():
                    reused.add(name)
                done.add(name)
            print(f"{len(done)}/{len(units)} crates, {len(reused)} from checkpoints", flush=True)
    return install.full_objects(compiler, source, objects, units), sorted(reused)


def rust_library(args, work, shims, functions):
    if args.library:
        library = archive.snapshot(args.library, args.library_sha256, work / "host.a")
        original = archive.snapshot(args.shims, args.shims_sha256, work / "supplied.shims")
        supplied = original.read_bytes()
        generated = shims.read_bytes()
        # The independent renderer uses this one different leading comment.
        prefix = b"// Independently rendered with compiler/backend/abi/ffi/foreign/src/shims.rt\n"
        identical = supplied == generated
        require(identical or (supplied.startswith(prefix) and
                generated == b"// Generated by `rattle shims`.\n" + supplied[len(prefix):]),
                "generated shims differ from the supplied binding source")
        details = {"mode": "supplied", "shims_sha256": args.shims_sha256,
                   "same_comment": identical, "rustc": "unknown for supplied archive"}
    else:
        directory = work / "rust"
        directory.mkdir()
        library, details = native.archive(MAC.parent, shims, directory)
        details["mode"] = "cargo"
    archive.check_library(library, functions)
    return library, {**details, "sha256": checksum(library)}


def link(args, root, work, compiler, source):
    objects = root / "objects"
    shims = objects / SHIMS
    functions = layout.abi(shims.read_text())
    table, jumps = layout.imports((objects / "rattle.imports").read_bytes())
    require(len(functions) == 141 and set(jumps) == set(functions) | layout.LIBC,
            "unexpected hosted import surface")
    library, rust = rust_library(args, work, shims, functions)
    image, joined = work / "descriptor", work / "joined"
    image.write_bytes(layout.descriptor(table))
    run(compiler, "link", "--library-crates", native.build.LIBS, "--crate-name", "rattle",
        "--output", joined, "--unproved", "--image", image, *sorted(objects.glob("*.object")),
        cwd=work)
    fixed, program = layout.unpack(joined.read_bytes(), table)
    elf, assembly = work / "program.elf", work / "program.s"
    elf.write_bytes(program)
    del program
    # Relative Rust filenames keep host workspace paths out of the translator.
    previous = Path.cwd()
    os.chdir(work)
    try:
        module = writer.translator(mir_replay)
    finally:
        os.chdir(previous)
    require(module == checksum(source / "compiler/cli/src/macos.rt"), "writer source mismatch")
    run(work / "translator", elf, assembly, cwd=work)
    macho.cross.check_image(assembly)
    bridge = layout.bridge(fixed, jumps, functions)
    cli = native.link(work, assembly, bridge, library, "lld")
    require(checksum(library) == rust["sha256"], "library changed during link")
    checks = writer.verify(archive, elf.read_bytes(), fixed, jumps, cli)
    cli.rename(root / "rattle")
    return {"verified": checks, "rust": rust, "writer_source": module, "imports": len(jumps),
            "link": {name: checksum(work / name) for name in
                     ("descriptor", "joined", "program.elf", "program.s", "translator",
                      "gate.o", "shim.o", "table.o", "image.o")}}


def smoke(root, work):
    cli = root / "rattle"
    deps = executable(cli, DEPENDENCIES)
    help_text = run(cli, "--help", stdout=subprocess.PIPE, cwd=work, timeout=60).stdout
    require(all(word in help_text for word in (b"theorem ROOT", b"logic ", b"contracts ROOT",
                                                b"aarch64-macos")), "missing full CLI usage")
    (root / "help").write_bytes(help_text)
    # A legacy seed's libraries have its own header. Compile a fresh library in
    # one invocation so that even the first compiler tests compatible inputs.
    library = work / "sources/library"
    args = [cli, "build", "--unproved", "--threads", "1", "--target", "aarch64-macos",
            "--library-crates", native.build.LIBS, "--crate-name", "app",
            "--output", root / "hello.s"]
    for name, needs in macho.cross.LIBRARY.items():
        args.append(name + "=" + ",".join([str(library / name / "src/lib.rt"), *needs]))
    args.append("app=" + str(handoff.HELLO) + ",core,std")
    run(*args, cwd=work)
    macho.cross.check_image(root / "hello.s")
    macho.build(root / "hello.s", root / "hello")
    hello_deps = executable(root / "hello", {SYSTEM})
    handoff.check_hello(root / "hello")
    return {"cli": deps, "hello": hello_deps}


def host_sources():
    paths = [native.HERE / "hosted.c", handoff.HELLO, macho.RUNTIME / "shim.c",
             macho.RUNTIME / "gate.s", *macho.RUNTIME.glob("*.h")]
    paths.extend(Path(m.__file__).resolve() for m in list(sys.modules.values())
                 if getattr(m, "__file__", None) and str(m.__file__).endswith(".py")
                 and Path(m.__file__).resolve().is_relative_to(MAC))
    return {str(p.relative_to(MAC.parent)): checksum(p) for p in paths}


def build(args):
    native.build.require_mac()
    root = args.output.resolve()
    require(not os.path.lexists(args.output), "choose a new generation directory")
    bundle = args.bundle.resolve(strict=True)
    revision = seed.verify_bundle(bundle, args.manifest_sha256)
    root.mkdir(parents=True)
    report = {"format": 1, "status": "incomplete", "proved": False,
              "generated_from": revision, "manifest_sha256": args.manifest_sha256,
              "compiler_id": args.source_id, "seed_sha256": args.cli_sha256,
              "host": host_sources(), "tools": toolchain()}
    save(root / REPORT, report)
    with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
        work = Path(tmp).resolve()
        source = work / "sources"
        compiler = archive.snapshot(args.compiler, args.cli_sha256, work / "seed")
        compiler.chmod(0o700)
        report["seed_libraries"] = executable(compiler, DEPENDENCIES)
        _, _, identity = seed.materialize(bundle, source, args.refresh_source_id)
        require(identity == args.source_id, f"unexpected compiler ID {identity}")
        units = capture.plan(source)
        require(len(units) in capture.GRAPHS, f"unknown compiler graph of {len(units)} crates")
        files = tree(source)
        require(capture.compiler_id(units, files) == identity, "inconsistent source ID")
        report.update(sources=files, units=units, crates=len(units))
        save(root / REPORT, report)
        objects = root / "objects"
        kept = None
        if args.checkpoints:
            scripts = {name: digest for name, digest in report["host"].items() if name.endswith(".py")}
            kept = Checkpoints(args.checkpoints, root, units, files, args.cli_sha256, scripts)
            require(kept.directory.stat().st_dev == root.stat().st_dev,
                    "keep the checkpoints on the generation's volume")
        outputs, report["reused"] = compile_all(compiler, source, units, objects, args.jobs, kept)
        require(len(outputs) == artifacts(units) and tree(objects) == outputs, "unexpected artifact set")
        report.update(link(args, root, work, compiler, source))
        report["libraries"] = smoke(root, work)
        require(checksum(compiler) == args.cli_sha256 and tree(source) == files
                and tree(objects) == outputs and seed.verify_bundle(bundle, args.manifest_sha256) == revision
                and host_sources() == report["host"] and toolchain() == report["tools"],
                "changed generation inputs")
    report.update(status="complete", outputs=inventory(root, units))
    save(root / REPORT, report)
    print("Signed CLI SHA-256", report["outputs"]["rattle"])


def artifacts(units):
    # Three files for each crate, antt.shims and rattle.imports.
    return len(native.build.KINDS) * len(units) + 2


def inventory(root, units):
    require(not root.is_symlink() and (root / "objects").is_dir()
            and not (root / "objects").is_symlink(), "invalid generation directory")
    files = tree(root)
    files.pop(REPORT, None)
    names = {Path(p).stem for p in files if p.startswith("objects/") and p.endswith(".object")}
    expected = {"objects/" + name + "." + kind for name in names for kind in native.build.KINDS}
    expected.update(("objects/antt.shims", "objects/rattle.imports", "rattle", "help", "hello.s", "hello"))
    require(names == {unit["name"] for unit in units} and len(names) == len(units)
            and {"rattle", "antt", "cli"} <= names and files.keys() == expected,
            "incomplete generation")
    return files


def read(root):
    report = json.loads((root / REPORT).read_text())
    require(report["format"] == 1 and report["status"] == "complete" and report["proved"] is False
            and report["crates"] == len(report["units"])
            and inventory(root, report["units"]) == report["outputs"],
            "incomplete or altered generation")
    for name, libraries in (("rattle", DEPENDENCIES), ("hello", {SYSTEM})):
        key = "cli" if name == "rattle" else "hello"
        require(executable(root / name, libraries) == report["libraries"][key],
                "changed dynamic dependencies")
    return report


def compare(first, second, same_seed=False):
    left, right = read(first), read(second)
    if same_seed:
        require(right["seed_sha256"] == left["seed_sha256"], "the generations have different seeds")
    else:
        require(right["seed_sha256"] == left["outputs"]["rattle"],
                "the first compiler must be the second generation's seed")
    for key in ("compiler_id", "generated_from", "manifest_sha256", "sources", "units", "tools",
                "host", "writer_source", "imports", "libraries", "verified"):
        require(left[key] == right[key], f"generation mismatch in {key}")
    for info in (left, right):
        require(info["imports"] == 141 + len(layout.LIBC), "unexpected import count")
    for data in (left, right):
        data["rust"] = dict(data["rust"])
        if data["rust"]["mode"] == "cargo":
            # Ignore archive metadata that may never reach the linked program.
            data["rust"].pop("sha256")
    require(left["rust"] == right["rust"], "different Rust bridge inputs")
    require(left["outputs"].keys() == right["outputs"].keys(), "different file sets")
    for name in sorted(left["outputs"]):
        a, b = first / name, second / name
        require(not a.samefile(b), f"shared output {name}")
        with a.open("rb") as x, b.open("rb") as y:
            while True:
                block = x.read(1 << 20)
                require(block == y.read(1 << 20), f"different bytes in {name}")
                if not block:
                    break
    require(left["outputs"] == right["outputs"] and left["link"] == right["link"],
            "different recorded output or intermediate digests")
    return {"status": "passed", "proved": False, "crates": len(left["units"]),
            "object_files": artifacts(left["units"]),
            "files": len(left["outputs"]), "compiler_id": left["compiler_id"],
            "seed_sha256": left["seed_sha256"], "signed_sha256": left["outputs"]["rattle"],
            "first_report": checksum(first / REPORT), "second_report": checksum(second / REPORT)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    make = sub.add_parser("build", help="compile and sign one new generation")
    make.add_argument("compiler", type=Path)
    make.add_argument("bundle", type=Path)
    make.add_argument("output", type=Path)
    make.add_argument("--cli-sha256", required=True)
    make.add_argument("--manifest-sha256", required=True)
    make.add_argument("--source-id", required=True, help="reviewed 16-hex compiler source ID")
    make.add_argument("--refresh-source-id", action="store_true")
    make.add_argument("--jobs", type=int, default=2, choices=range(1, 9))
    make.add_argument("--checkpoints", type=Path,
                      help="trusted private folder that keeps each finished crate for the next attempt")
    make.add_argument("--library", type=Path, help="use a prebuilt Darwin AnTT static archive")
    make.add_argument("--library-sha256")
    make.add_argument("--shims", type=Path, help="exact source used to compile --library")
    make.add_argument("--shims-sha256")
    check = sub.add_parser("compare", help="verify two successive builds and compare every output byte")
    check.add_argument("first", type=Path)
    check.add_argument("second", type=Path)
    check.add_argument("--same-seed", action="store_true",
                       help="compare two builds by one seed, not a compiler with its successor")
    args = parser.parse_args()
    if args.action == "build":
        supplied = (args.library, args.library_sha256, args.shims, args.shims_sha256)
        if any(supplied) and not all(supplied):
            parser.error("supply --library, --shims and both SHA-256 pins together")
        build(args)
    else:
        print(json.dumps(compare(args.first, args.second, args.same_seed), sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
