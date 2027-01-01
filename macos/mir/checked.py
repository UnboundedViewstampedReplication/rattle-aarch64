#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Proves a project, then builds the verdict's own MIR with LLVM at -O3.

usage: checked.py PROJECT.crates -o OUTPUT [--ir FILE]

The MIR that the proof checker accepted is passed on as bytes: no source is
read again. Without a verdict nothing is passed to LLVM. The theorem is about
the MIR; this back end, LLVM, clang and runtime.c are outside it.
"""
import argparse
import os
import pathlib
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
KIT = pathlib.Path(os.environ.get("RATTLE_KIT", pathlib.Path.home() / ".local/share/rattle/current")).resolve()
SHARE = KIT / "share/rattle"
sys.dont_write_bytecode = True
sys.path[:0] = [str(HERE.parent / "package/dev/host"), str(HERE.parent)]
import cross
from proof import project_files, verify
from proof_cache import directory


def roots(source):
    """The crates to prove: the library's that the project needs, then its own."""
    units = cross.project(source)
    need = {dep for _, _, deps in units for dep in deps}
    for name in reversed(cross.LIBRARY):
        if name in need:
            need.update(cross.LIBRARY[name])
    library = [(name, SHARE / "library" / name / "src/lib.rt", deps)
               for name, deps in cross.LIBRARY.items() if name in need]
    return library + [(name, source.parent / path, deps) for name, path, deps in units]


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", type=pathlib.Path)
    parser.add_argument("-o", "--output", type=pathlib.Path, required=True)
    parser.add_argument("--ir", type=pathlib.Path)
    args = parser.parse_args()
    source = args.source.resolve(strict=True)
    try:
        crates = roots(source)
        with tempfile.TemporaryDirectory(prefix="rattle-checked-") as work:
            mir = verify(KIT / "bin/rattle-host", SHARE, crates, pathlib.Path(work).resolve(),
                         projects=project_files(crates), cache=directory())
    except (subprocess.CalledProcessError, ValueError, OSError) as error:
        step = f"{error.cmd[1]} {error.cmd[3]} failed" if isinstance(error, subprocess.CalledProcessError) else error
        print(f"no verdict, so nothing was passed to LLVM: {step}", file=sys.stderr)
        return 1
    print("Program MIR checked. LLVM and the executable are outside the theorem.", file=sys.stderr, flush=True)
    command = ["node", str(HERE / "rattle-llvm.mjs"), "--mir", crates[-1][0], "-O", "3", "-o", str(args.output)]
    if args.ir:
        command += ["--ir", str(args.ir)]
    return subprocess.run(command, input=mir).returncode


if __name__ == "__main__":
    sys.exit(main())
