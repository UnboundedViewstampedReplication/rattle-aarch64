#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build the library's concurrent test programs and our seeded ones, for this Mac and for ARM64 Linux.

The library is compiled once for each code generator. No theorem covers the programs."""
import argparse
import contextlib
import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
MAC = HERE.parent
sys.path[:0] = [str(MAC / "smoke")]
import smoke  # adds the folders of the next ones
import mir_replay
from mixed import require
import writer

import programs

LEVELS = {"quick": "dev", "o3": "o3", "baseline": "baseline"}  # smoke.py calls the default generator "dev"
RUNTIME = MAC.parent / "rattle/compiler/backend/aarch64/macos"


def wanted(only=None):
    """Every program, with what a run has to give and the generators to build it with."""
    found = {name: {**said, "seeded": False, "alone": name in programs.ALONE, "levels": ["quick", "o3"]}
             for name, said in programs.select().items()}
    for name, root in programs.SEEDED.items():
        found[name] = {"root": root, "status": 0, "seeded": True, "alone": False, "levels": list(LEVELS)}
    return {name: said for name, said in found.items() if not only or any(text in name for text in only)}


def build(path, library, destination, only=None):
    require((platform.system(), platform.machine()) == ("Darwin", "arm64"), "use an Apple Silicon Mac")
    require(not destination.exists() and not destination.is_symlink(), "choose a new output folder")
    path, library = path.resolve(strict=True), library.resolve(strict=True)
    chosen = wanted(only)
    require(chosen, "no program has such a name")
    identity = mir_replay.digest(path)
    report = {"compiler_sha256": identity,
              "runtime_sha256": {it.name: mir_replay.digest(it) for it in
                                 [RUNTIME / "gate.s", RUNTIME / "shim.c", *sorted(RUNTIME.glob("*.h"))]}}
    made, refused = {"macos": {}, "linux": {}}, {}
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        work = Path(tmp).resolve()
        output = work / "output"
        for system in made:
            (output / system).mkdir(parents=True)
        with contextlib.chdir(work):
            writer.translator(mir_replay)
        rattle = smoke.Compiler(path, work)
        parts = work / "parts"
        parts.mkdir()
        rattle.library(library, parts)
        for name, said in chosen.items():
            root, levels = said.pop("root"), said.pop("levels")
            said["source_sha256"] = mir_replay.digest(root)
            folder = work / "app"
            folder.mkdir()
            try:
                rattle.run("bodies", "app", folder / "app.bodies", *rattle.interfaces("app", rattle.built), root)
                rattle.built["app"] = folder
                for level in levels:
                    label = f"{name.replace('/', '-')}.{level}"
                    own = rattle.compiled("app", root, LEVELS[level], folder / f"app.{level}")
                    library_objects = [rattle.objects[it, LEVELS[level]] for it in smoke.cross.LIBRARY]
                    program = rattle.link("app-" + level, [*library_objects, own])
                    for system, file in (("macos", program), ("linux", program.with_name(program.name + ".elf"))):
                        shutil.copy(file, output / system / label)
                        (output / system / label).chmod(0o755)
                        made[system][label] = {"name": name, **said}
                print("Built", name, flush=True)
            except (ValueError, subprocess.SubprocessError) as error:
                # One program that doesn't build must not hide the others. The report names it.
                refused[name] = str(error)
                print("REFUSED", name, error, flush=True)
            shutil.rmtree(folder)
            for file in work.glob("app-*"):
                file.unlink()
        require(identity == mir_replay.digest(path), "the compiler changed during the build")
        for system, found in made.items():
            (output / system / "programs.json").write_text(
                json.dumps({**report, "refused": refused, "programs": found}, indent=1, ensure_ascii=False) + "\n",
                encoding="utf-8")
        output.rename(destination)
    return made["macos"], refused


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiler", type=Path, help="trusted native hosted rattle executable")
    parser.add_argument("output", type=Path, help="new folder for the programs")
    parser.add_argument("--library", type=Path, default=MAC.parent / "rattle/library",
                        help="the library sources of the compiler (default: this checkout's)")
    parser.add_argument("--only", action="append", metavar="TEXT", help="the programs whose name contains this")
    args = parser.parse_args()
    try:
        made, refused = build(args.compiler, args.library, args.output.absolute(), args.only)
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"stress build: {error}\n")
    print(f"{len(made)} programs built, {len(refused)} sources refused")
    return 1 if refused else 0


if __name__ == "__main__":
    sys.exit(main())
