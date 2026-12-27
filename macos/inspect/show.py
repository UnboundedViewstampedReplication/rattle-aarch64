#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Show a top-level function in one source file, its decoded MIR and linked ARM64 code."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
MAC = HERE.parent
sys.path[:0] = [str(MAC / "bootstrap"), str(MAC / "trace"), str(MAC)]
import build
import compare
import handoff
import macho
import sources
import validate


def inputs(prefix):
    report = json.loads((prefix / "comparison.json").read_text())
    hashes = report["native_2"]
    if report["scope"] != "compiler/cli/bootstrap" or hashes != report["native_1"]:
        raise ValueError("expected matching native bootstrap stages")
    compiler = prefix / "bin/rattle-bootstrap"
    if handoff.digest(compiler) != hashes["bin/rattle-bootstrap"]:
        raise ValueError("changed compiler")
    folder = prefix / "objects"
    objects = sorted(folder.glob("*.object"))
    if len(objects) != report["crates"] or not (folder / "bootstrap.object").is_file():
        raise ValueError("expected the complete bootstrap object directory")
    for obj in objects:
        for kind in build.KINDS:
            path = obj.with_suffix("." + kind)
            if handoff.digest(path) != hashes.get(path.name):
                raise ValueError(f"unmatched compiler artifact {path.name}")
    return compiler, folder, [obj for obj in objects if obj.name != "bootstrap.object"]


def compile_one(compiler, folder, name, source, deps, work, emit_mir=False):
    flags = []
    for dep in deps:
        flags.extend(["--interface", folder / f"{dep}.interface",
                      "--codegen-interface", folder / f"{dep}.codegen-interface"])
    for step in (("object", "mir") if emit_mir else ("object",)):
        mode = ["--baseline"] if step == "object" else []
        build.run(compiler, step, "--library-crates", build.LIBS, "--crate-name", name,
                  "--output", work / f"{name}.{step}", *flags, *mode, source.name, cwd=source.parent)
    return work / f"{name}.object"


def link(compiler, objects, name, work, elf=False):
    target = [] if elf else ["--target", "aarch64-macos"]
    output = work / (name + (".elf" if elf else ".s"))
    build.run(compiler, "link", "--library-crates", build.LIBS, "--crate-name", name,
              "--output", output, "--unproved", *target, *objects, cwd=work)
    if elf:
        return output
    build.link(output, work / name)
    return work / name


def disassembly(elf, program, name):
    validate.check(elf, program, [name])
    _, addr, size = next(item for item in validate.symbols(elf) if item[0] == name)
    segments, _ = macho.layout(program, 2)
    start = segments["__RRO"][0] + addr
    command = ["xcrun", "llvm-objdump", "-d", f"--start-address={start}",
               f"--stop-address={start + size}", program]
    result = compare.run("disassemble", command, b"", 60)
    if result.status:
        raise ValueError(f"disassembler failed: {result.stderr[:512]!r}")
    rows = []
    for line in result.stdout.decode().splitlines():
        match = re.match(r"^\s*([0-9a-fA-F]+):\s+", line)
        if match:
            if int(match[1], 16) != start + 4 * len(rows):
                raise ValueError("unexpected instruction address")
            rows.append(line)
    if len(rows) * 4 != size:
        raise ValueError("incomplete function disassembly")
    return "\n".join(rows)


def read_mir(reader, path, symbol):
    result = compare.run("decode MIR", [reader, path, symbol], b"", 60)
    if result.status or result.stderr:
        raise ValueError(f"MIR reader returned {result.status}: {result.stderr[:512]!r}")
    text = result.stdout.decode()
    lines = text.splitlines()
    if len(lines) < 2 or lines[0] != "MIR " + symbol:
        raise ValueError("missing function or empty MIR")
    return text.rstrip()


def prepare(prefix, source, function, work, *, single_stage=None):
    build.require_mac()
    if source.suffix not in (".rt", ".rs") or not re.fullmatch(r"[a-zA-Z_]\w*", function):
        raise ValueError("expected a standalone .rt or .rs file and a function identifier")
    src = work / ("input" + source.suffix)
    shutil.copyfile(source, src)
    first, text = sources.excerpt(src, function)
    listing = "\n".join(f"{n:4}  {line}" for n, line in enumerate(text.splitlines(), first))
    if single_stage is None:
        compiler, folder, objects = inputs(prefix)
    else:
        import single
        compiler, folder, objects, _ = single.checked(prefix, *single_stage)
    build.run("/usr/bin/codesign", "--verify", "--strict", compiler)
    deps = ("core", "std", "base", "encoding", "limits", "mir", "mir_library",
            "codegen", "link_versions", "cli")
    helper = compile_one(compiler, folder, "viewer", HERE / "reader.rt", deps, work)
    reader = link(compiler, [*objects, helper], "viewer", work)
    app = compile_one(compiler, folder, "guest", src, ("core", "std"), work, emit_mir=True)
    library = [folder / f"{name}.object" for name in build.LIBS.split(",")]
    elf = link(compiler, [*library, app], "guest", work, elf=True)
    program = link(compiler, [*library, app], "guest", work)
    symbol = "guest::" + function
    mir = read_mir(reader, work / "guest.mir", symbol)
    assembly = disassembly(elf, program, symbol)
    if single_stage is not None:
        single.checked(prefix, *single_stage)
    return f"Source {source.name}\n{listing}\n\n{mir}\n\nARM64 {symbol}\n{assembly}\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="matched native rebuild or, with --single-stage, the initial bootstrap")
    parser.add_argument("source", type=Path)
    parser.add_argument("function")
    parser.add_argument("--single-stage", type=Path)
    parser.add_argument("--handoff", type=Path)
    parser.add_argument("--stage-sha256", help="trusted digest of the single-stage report")
    args = parser.parse_args()
    single_stage = None
    if args.single_stage or args.handoff or args.stage_sha256:
        if not (args.single_stage and args.handoff and args.stage_sha256):
            parser.error("single-stage inspection requires --single-stage, --handoff and --stage-sha256")
        single_stage = (args.handoff.resolve(), args.single_stage.resolve(), args.stage_sha256)
    try:
        with tempfile.TemporaryDirectory(prefix="rattle-inspect-") as tmp:
            text = prepare(args.prefix.resolve(strict=True), args.source.resolve(strict=True),
                           args.function, Path(tmp).resolve(), single_stage=single_stage)
        print(text, end="")
    except (KeyError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"show: {error}\n")


if __name__ == "__main__":
    main()
