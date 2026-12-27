#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build one Rust-dialect program with Rattle and with rustc, and compare what they do.

Exit status 0 means the same standard output and exit status, 1 that they
differ, 2 that rustc refused the source, so that there is nothing to compare,
3 that Rattle refused it and rustc didn't, and 4 any other failure.

The directory of the crate root is copied for each compiler, and each program
runs in an empty directory of its own. Standard error isn't compared. Both
programs run with your permissions, so only use trusted source.
"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import compare

SAME, DIFFERENT, RUSTC_REFUSED, RATTLE_REFUSED, FAILED = range(5)


def differential(opts, work):
    source = opts.source.resolve(strict=True)
    for name in ("rustc", "rattle"):
        shutil.copytree(source.parent, work / name / "source", symlinks=True)
        (work / name / "run").mkdir()
    program = work / "rustc/program"
    command = [opts.rustc, "--edition", "2024", "--crate-name", "app",
               "-C", "overflow-checks=yes", "-C", "panic=abort", source.name, "-o", program]
    os.chdir(work / "rustc/source")
    built = compare.run("rustc", command, b"", opts.build_timeout)
    if built.status:
        sys.stderr.buffer.write(built.stderr[:4096])
        print("differential: rustc refused the source, nothing was compared", file=sys.stderr)
        return RUSTC_REFUSED
    manifest = work / "rattle/source/differential.crates"
    with manifest.open("x", encoding="utf-8") as stream:
        stream.write(f'app "{source.name}" std\n')
    command = [sys.executable, "-B", HERE.parent / "bootstrap/build.py", opts.prefix, manifest,
               "-o", work / "rattle/program"]
    built = compare.run("Rattle", command, b"", opts.build_timeout)
    if built.status:
        sys.stderr.buffer.write(built.stderr[-4096:])
        print("differential: Rattle refused a source that rustc accepts", file=sys.stderr)
        return RATTLE_REFUSED
    data = sys.stdin.buffer.read(compare.LIMIT + 1) if not sys.stdin.isatty() else b""
    if len(data) > compare.LIMIT:
        raise RuntimeError("input exceeds 8 MiB")
    results = []
    for name in ("rustc", "rattle"):
        os.chdir(work / name / "run")
        results.append(compare.run(name, ["program", *opts.args], data, opts.timeout,
                                   work / name / "program"))
    reference, result = results
    same = (reference.status, reference.stdout) == (result.status, result.stdout)
    if not same:
        both = [item._replace(stderr=b"") for item in results]
        print(f"differential: mismatch, rustc vs Rattle: {compare.difference(*both)}",
              file=sys.stderr)
        return DIFFERENT
    sys.stdout.buffer.write(result.stdout)
    print(f"differential: same {len(result.stdout)} bytes of output and status {result.status}",
          file=sys.stderr)
    return SAME


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("prefix", type=Path, help="an installed native kit")
    parser.add_argument("source", type=Path, help="the .rs crate root, in a directory of its own")
    parser.add_argument("args", nargs="*", help="arguments for both programs, after --")
    parser.add_argument("--rustc", default="rustc")
    parser.add_argument("--timeout", type=float, default=30, help="seconds for each program")
    parser.add_argument("--build-timeout", type=float, default=1800)
    opts = parser.parse_args()
    opts.prefix = opts.prefix.resolve()
    here = os.getcwd()
    try:
        if opts.source.suffix != ".rs":
            raise ValueError("expected a .rs crate root")
        with tempfile.TemporaryDirectory(prefix="rattle-differential-") as tmp:
            try:
                return differential(opts, Path(tmp).resolve())
            finally:
                os.chdir(here)
    except (OSError, ValueError, RuntimeError, shutil.Error) as error:
        print(f"differential: {error}", file=sys.stderr)
        return FAILED


if __name__ == "__main__":
    sys.exit(main())
