#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build the atomic programs on an Apple Silicon Mac, run them, and check their machine code.

    run.py OUT --host .../rattle-host        Quick and O3
    run.py OUT --prefix DIRECTORY            the baseline generator of DIRECTORY/bin/rattle-bootstrap
    run.py OUT --host ... --only pairs       one program

For each program and generator this writes a Mac program and the Linux file
with the same code. The Mac program has to print what the reference says.
Every function under test, and the library's atomic functions, have to have
the same bytes in both, and trace.py or threads.py reads the Linux file. OUT gets results.json and the reports.
"""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "macos"), str(ROOT / "macos/bootstrap")]
import build as bootstrap
import cross
import macho
import validate
import cells as C

PROGRAMS = (*C.FORMS, "pairs", "shared")
REPEATS = {"shared": 20}
FLAGS = {"quick": [], "o3": ["-O3", "--no-fallback"]}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compile_hosted(compiler, mode, source, output, target):
    library = ROOT / "rattle/library"
    roots = [",".join([f"{name}={library / name / 'src/lib.rt'}", *deps]) for name, deps in cross.LIBRARY.items()]
    subprocess.run([compiler, "build", "--unproved", "--threads", "1", "--library-crates", ",".join(cross.LIBRARY),
                    "--crate-name", "app", *FLAGS[mode], "--target", target, "--output", output,
                    *roots, f"app={source.name},core,std"], cwd=source.parent, check=True, timeout=3600)


def build(options, mode, source, elf, program):
    with tempfile.TemporaryDirectory(dir=elf.parent) as folder:
        work = Path(folder).resolve()
        if mode == "baseline":
            app = work / "app.rt"
            app.write_bytes(source.read_bytes())
            prefix = options.prefix.resolve()
            (work / "linux").mkdir()
            bootstrap.compile_project(prefix / "bin/rattle-bootstrap", prefix / "lib", app, work / "linux", elf, linux=True)
            bootstrap.build(prefix, app, program)
        else:
            compile_hosted(options.host.resolve(), mode, source, elf, "aarch64-linux")
            compile_hosted(options.host.resolve(), mode, source, work / "image.s", "aarch64-macos")
            macho.build(work / "image.s", program)


def check(options, mode, name):
    source, stem = options.out / "src" / f"{name}.rt", options.out / f"{name}-{mode}"
    wanted = source.with_suffix(".expected").read_bytes()
    elf, program = stem.with_suffix(".elf"), stem.with_suffix(".mac")
    for old in (elf, program):
        old.unlink(missing_ok=True)
    build(options, mode, source, elf, program)
    repeats = REPEATS.get(name, 1)
    right = sum(subprocess.run([program], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, timeout=300).stdout == wanted
                for _ in range(repeats))
    functions = {f"app::{line.split()[0]}" for line in wanted.decode().splitlines()}
    # The baseline generator calls the library's functions for the operations.
    names = Counter(symbol for symbol, _, _ in validate.symbols(elf))
    functions |= {symbol for symbol, count in names.items() if "tomic" in symbol and count == 1}
    same = len(validate.check(elf, program, sorted(functions)))
    checks = ([["threads.py", elf, "--seed", str(seed)] for seed in (1, 2)] if name == "shared"
              else [["trace.py", name, elf, "--altered"]])
    runs = [subprocess.run([sys.executable, "-B", HERE / script, *rest], stdout=subprocess.PIPE, text=True)
            for script, *rest in checks]
    report = "".join(run.stdout for run in runs)
    stem.with_suffix(".txt").write_text(report)
    is_right = right == repeats and all(run.returncode == 0 for run in runs)
    print(f"{'PASS' if is_right else 'FAIL'} {name} {mode}: {right} of {repeats} runs right, "
          f"{same} functions with the same code\n{report}", flush=True)
    return {"program": name, "generator": mode, "passed": is_right, "runs": repeats, "right": right,
            "same_code": same, "source": digest(source), "elf": digest(elf), "mac": digest(program),
            "report": report.splitlines()}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=Path)
    parser.add_argument("--host", type=Path)
    parser.add_argument("--prefix", type=Path)
    parser.add_argument("--only", nargs="+", choices=PROGRAMS, default=PROGRAMS)
    options = parser.parse_args()
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        parser.error("this needs an Apple Silicon Mac")
    if not options.host and not options.prefix:
        parser.error("give --host, --prefix or both")
    options.out = options.out.resolve()
    for script in ("matrix.py", "pairs.py", "shared.py"):
        subprocess.run([sys.executable, "-B", HERE / script, options.out / "src"], check=True)
    modes = (["quick", "o3"] if options.host else []) + (["baseline"] if options.prefix else [])
    compilers = {"rattle-host": options.host, "rattle-bootstrap": options.prefix and options.prefix / "bin/rattle-bootstrap"}
    results = {"machine": f"macOS {platform.mac_ver()[0]}, {platform.machine()}",
               "compilers": {name: digest(path) for name, path in compilers.items() if path}, "checks": []}
    for mode in modes:
        for name in options.only:
            results["checks"].append(check(options, mode, name))
            (options.out / "results.json").write_text(json.dumps(results, indent=1) + "\n")
    failed = [it for it in results["checks"] if not it["passed"]]
    print(f"{len(results['checks'])} programs built and checked, {len(failed)} fail")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
