#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a native, unproved ARM64 object generator from the checked bootstrap rebuild."""
import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile

import capture
from capture import HERE, MAC, build, handoff, inputs
from compile import DRIVER, LIBS, MODES, compile_app, interfaces, inventory, object_file, run

sys.path.insert(0, str(MAC / "inspect"))
import show


def verify(prefix, folder):
    handoff.verify(folder)
    stage, extra = folder / "rebuild", folder / "optimizer"
    report = json.loads((prefix / "comparison.json").read_text())
    sha = handoff.digest(folder / "SHA256SUMS")
    if (report["handoff_sha256"] != sha or handoff.digest(prefix / "handoff.sha256") != sha
            or report["inputs_sha256"] != handoff.digest(stage / "manifest.json")):
        raise ValueError("the Mac rebuild and Linux handoff disagree")
    small = inputs.verify(stage, sha)
    units, chosen, identity = capture.check(extra, stage, small)
    compiler, objects, libraries = show.inputs(prefix)
    if {u["name"] for u in small} != {p.stem for p in libraries} | {"bootstrap"}:
        raise ValueError("incomplete bootstrap object set")
    return compiler, objects, libraries, units, chosen, identity


def driver_source(src, out):
    # The sole reference to the verdict writer is an error formatter.
    cli = src / "compiler/cli/rattle/src"
    out.mkdir()
    for module in ("notes.rt", "config.rt"):
        shutil.copyfile(cli / module, out / module)
    text = (cli / "bodies.rt").read_text()
    use = "use crate::proved::worded;"
    if text.count(use) != 1:
        raise ValueError("unsupported optimizer driver revision")
    text = text.replace(use, "// Mac object driver uses its own error formatter.\nuse crate::worded;")
    (out / "bodies.rt").write_text(text)
    shutil.copyfile(HERE / "driver.rt", out / "main.rt")


def baseline(compiler, out, cwd, name, source, deps):
    flags = interfaces(out, deps)
    for kind in build.KINDS:
        options = ["--baseline"] if kind == "object" else []
        run(compiler, kind, out / f"{name}.{kind}", *flags, *options, source, cwd=cwd)


def full_objects(compiler, src, files, units):
    # Stop at the boundary where upstream bootstrap/steps.sh would invoke
    # Cargo to make the musl image. This is deliberately separate from linking.
    antt = next(u for u in units if u["name"] == "antt")
    run(compiler, "shims", files / "antt.shims", *interfaces(files, antt["deps"]),
        antt["source"], cwd=src)
    objects = sorted(files / (u["name"] + ".object") for u in units)
    run(compiler, "imports", files / "rattle.imports", *objects, cwd=src)
    expected = {u["name"] + "." + kind for u in units for kind in build.KINDS}
    expected.update(("antt.shims", "rattle.imports"))
    if expected != {f.name for f in files.iterdir()}:
        raise ValueError("unexpected full compiler artifact set")
    return {name: handoff.digest(files / name) for name in sorted(expected)}


def libraries(driver, folder, files, out, chosen):
    src = folder / "rebuild/sources"
    lib = out / "lib"
    lib.mkdir()
    graph = {}
    for u in chosen:
        name = u["name"]
        if name not in LIBS:
            continue
        graph[name] = u["deps"]
        if tuple(graph[name]) != build.cross.LIBRARY[name]:
            raise ValueError(f"library dependencies for {name} changed")
        for kind in ("interface", "codegen-interface"):
            path = files / f"{name}.{kind}"
            shutil.copyfile(path, lib / path.name)
        run(driver, "bodies", lib / (name + ".bodies"), *interfaces(files, graph[name]),
            u["source"], cwd=src)
    for mode in MODES:
        (out / mode).mkdir()
        for name in graph:
            print(f"Building {mode} library {name}", flush=True)
            object_file(driver, mode, graph, dict.fromkeys(LIBS, lib), name,
                        out / mode / (name + ".object"))


def install(prefix, folder, destination, full=False, objects_only=False):
    full = full or objects_only
    build.require_mac()
    if destination.exists() or destination.is_symlink():
        raise ValueError("choose a new destination")
    state = verify(prefix, folder)
    compiler, objects, shared, units, chosen, identity = state
    manifest = folder / "optimizer/manifest.json"
    hashes = {"manifest": handoff.digest(manifest), "driver": handoff.digest(HERE / "driver.rt"),
              "bootstrap": handoff.digest(compiler)}
    src = folder / "optimizer/sources"
    destination.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        work = Path(tmp).resolve()
        out = work / "install"
        (out / "bin").mkdir(parents=True)
        files = work / "objects"
        files.mkdir()
        for obj in shared:
            for kind in build.KINDS:
                source = obj.with_suffix("." + kind)
                shutil.copyfile(source, files / source.name)
        present = {p.stem for p in shared}
        extra = [u for u in (units if full else chosen) if u["name"] not in present]
        for i, unit in enumerate(extra, 1):
            print(f"Compiling {i}/{len(extra)} {unit['label']}", flush=True)
            baseline(compiler, files, src, unit["name"], unit["source"], unit["deps"])
        report = {"compiler_id": identity, "inputs": hashes, "shared": len(shared),
                  "dependencies": len(units if objects_only else chosen), "proved": False, "hosted_cli": False}
        record = out / "optimizer.json"

        def publish():
            if (verify(prefix, folder) != state
                    or handoff.digest(manifest) != hashes["manifest"]
                    or handoff.digest(compiler) != hashes["bootstrap"]
                    or handoff.digest(HERE / "driver.rt") != hashes["driver"]):
                raise ValueError("inputs changed during optimizer build")
            record.write_text(json.dumps(report, sort_keys=True, indent=2) + "\n")
            out.rename(destination)

        if full:
            report["full_objects"] = full_objects(compiler, src, files, units)
        if objects_only:
            report["scope"] = f"{len(units)} baseline crates plus shims and imports only"
            files.rename(out / "full")
            publish()
            print(f"Built all {len(units)} object sets. Hosted CLI linking remains separate.")
            return
        report["scope"] = "native unproved Quick and O3 object driver"
        driver_source(src, work / "driver")
        baseline(compiler, files, work / "driver", "rat_opt", "main.rt", capture.DIRECT)
        image = work / "rat_opt.s"
        selected = sorted([files / (u["name"] + ".object") for u in chosen]
                          + [files / "rat_opt.object"])
        run(compiler, "link", image, "--unproved", "--target", "aarch64-macos",
            *selected, cwd=work)
        build.link(image, out / DRIVER)
        libraries(out / DRIVER, folder, files, out, chosen)
        report["artifacts"] = inventory(out)
        record.write_text(json.dumps(report, sort_keys=True, indent=2) + "\n")
        smoke = {}
        for mode in MODES:
            program = work / mode
            smoke[mode] = compile_app(out, MAC / "hello.rt", program, mode)
            handoff.check_hello(program)
            print(f"PASS native Rattle {mode} hello", flush=True)
        report["executions"] = smoke
        if full:
            for kind in build.KINDS:
                (files / ("rat_opt." + kind)).unlink()
            files.rename(out / "full")
        publish()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="output of rebuild/native.py")
    parser.add_argument("handoff", type=Path, help="Linux handoff including optimizer capture")
    parser.add_argument("destination", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--objects-only", action="store_true",
                      help="save just the baseline object sets, antt.shims and rattle.imports")
    mode.add_argument("--full-objects", action="store_true",
                        help="also save the baseline object sets, antt.shims and rattle.imports")
    args = parser.parse_args()
    install(args.prefix.resolve(strict=True), args.handoff.resolve(strict=True),
            args.destination.absolute(), args.full_objects, args.objects_only)
