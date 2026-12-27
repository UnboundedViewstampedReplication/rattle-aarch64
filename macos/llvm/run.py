#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a narrow .rt function via direct LLVM O3 and compare against rustc and native Rattle O3."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile

import lower

HERE = Path(__file__).resolve().parent
MAC = HERE.parent
sys.path.insert(0, str(MAC))
import compare

DEFAULTS = (0, 1, 2, 31, 255, 256, 333, 1024, 65535, 65536,
            2147483647, 2147483648, 4294967288, 4294967294, 4294967295)
MAIN = """
fn main() {
    let x: u32 = std::env::args().nth(1).unwrap().parse().unwrap();
    println!("{}", evaluate(x));
}
"""


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def command(label, args, timeout=120, data=b""):
    result = compare.run(label, args, data, timeout)
    if result.status:
        reason = result.stderr[:2048].decode("utf-8", "replace")
        raise ValueError(f"{label} exited with {result.status}\n{reason}")
    if result.stderr:
        sys.stderr.buffer.write(result.stderr)
    return result.stdout.decode().strip()


def build(work, source, optimizer):
    text = source.read_bytes().decode("ascii")
    ir = lower.Lower(text).lower()
    (work / "evaluate.ll").write_text(ir)
    (work / "input.rt").write_text(text)
    (work / "native.rt").write_text(text + "\n#[unconfined]" + MAIN)
    (work / "reference.rs").write_text(lower.body(text) + "\n" + MAIN)
    shutil.copyfile(HERE / "main.c", work / "main.c")

    clang = "/usr/bin/clang" if sys.platform == "darwin" else "clang"
    versions = {"clang": command("clang", [clang, "--version"]),
                "rustc": command("rustc", ["rustc", "-vV"])}
    # The input module has no target triple. Use the host and optimize the
    # actual computation before compiling the separate command-line adapter.
    opt = [clang, "-O3", "-Wno-override-module", "-x", "ir"]
    command("LLVM optimization", [*opt, "-S", "-emit-llvm", "-",
                                  "-o", work / "optimized.ll"], data=ir.encode("ascii"))
    output = (work / "optimized.ll").read_text()
    if not re.search(r"^define .*i32 @rat_eval\(", output, re.M):
        raise ValueError("LLVM O3 output lost the evaluation function")
    command("LLVM code generation", [*opt, "-c", work / "optimized.ll",
                                     "-o", work / "evaluate.o"])
    command("link", [clang, "-O3", "-std=c11", work / "main.c", work / "evaluate.o",
                     "-o", work / "llvm-o3"])
    command("rustc reference", ["rustc", "--edition=2021", "-Copt-level=3",
                                "-Coverflow-checks=yes", "-Cpanic=abort", "--remap-path-prefix", f"{work}=.",
                                work / "reference.rs", "-o", work / "reference"])
    native = None
    if optimizer is not None:
        log = command("native Rattle O3", [sys.executable, "-B", MAC / "optimizer/compile.py",
                                         optimizer, work / "native.rt", "--mode", "o3",
                                         "-o", work / "rattle-o3"], timeout=3600)
        if not log:
            raise ValueError("missing native Rattle build record")
        native = json.loads(log.splitlines()[-1])
        if (native["generator"] != "o3" or native["proved"] is not False
                or native["mach_o_sha256"] != digest(work / "rattle-o3")):
            raise ValueError("unexpected native Rattle build record")
    return versions, native


def observe(program, value):
    result = compare.run(program.name, [program, str(value)], b"", 10)
    if (result.status or result.stderr or not re.fullmatch(rb"(0|[1-9][0-9]{0,9})\n", result.stdout)
            or int(result.stdout) > lower.MAX):
        raise ValueError(f"{program.name} failed at {value}, status {result.status}, "
                         f"stdout {result.stdout[:80]!r}, stderr {result.stderr[:80]!r}")
    return int(result.stdout)


def compare_all(work, names, values):
    rows = []
    for value in values:
        row = {name: observe(work / name, value) for name in names}
        if len(set(row.values())) != 1:
            raise ValueError(f"mismatch at x={value}: {row}")
        rows.append({"x": value, **row})
    return rows


def check(source, optimizer, destination, extra=()):
    if destination.exists() or destination.is_symlink():
        raise ValueError("choose a new output directory")
    if optimizer is not None and not (optimizer / "optimizer.json").is_file():
        raise ValueError("expected an installed native Rattle optimizer")
    if source.suffix != ".rt" or source.stat().st_size > 32768:
        raise ValueError("expected a .rt file no larger than 32 KiB")
    if len(extra) > 128 or any(type(n) is not int or not 0 <= n <= lower.MAX for n in extra):
        raise ValueError("supply at most 128 additional u32 inputs")
    values = list(dict.fromkeys((*DEFAULTS, *extra)))
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        work = Path(tmp).resolve() / "outputs"
        work.mkdir()
        original = digest(source)
        versions, native = build(work, source, optimizer)
        names = ["reference", "llvm-o3"] + (["rattle-o3"] if native else [])
        rows = compare_all(work, names, values)
        if original != digest(source) or original != digest(work / "input.rt"):
            raise ValueError("source changed during comparison")
        report = {"scope": "finite u32 sample", "native_rattle_o3": native,
                  "tools": versions, "results": rows, "programs": names,
                  "files": {p.name: digest(p) for p in work.iterdir()}}
        (work / "results.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        work.rename(destination)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("-o", "--output", type=Path, required=True, help="new directory")
    parser.add_argument("--input", type=int, action="append", default=[], help="extra decimal u32")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--optimizer", type=Path, help="prefix installed by macos/optimizer/install.py")
    mode.add_argument("--llvm-only", action="store_true", help="compare LLVM with rustc only")
    args = parser.parse_args()
    try:
        report = check(args.source, args.optimizer, args.output.absolute(), args.input)
    except (ValueError, KeyError, OSError, RuntimeError) as error:
        sys.exit(f"comparison: {error}")
    print(f"Matched {len(report['results'])} inputs across {', '.join(report['programs'])}")
    if args.llvm_only:
        print("Native Rattle O3 was not run.")


if __name__ == "__main__":
    main()
