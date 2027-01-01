#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise the ABI through the gate. Default fixture is hand-written assembly."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from build import HERE, build, run


def test(args):
    with tempfile.TemporaryDirectory(prefix="rattle ffi ") as tmp:
        work = Path(tmp).resolve()
        lib = work / "bridge"
        if args.native:
            build(HERE / "guest/main.rt", lib, args.native)
            print("Testing guest/main.rt compiled by the native bootstrap", flush=True)
        elif args.assembly:
            build(args.assembly, lib)
            print("Testing supplied assembly", args.assembly, flush=True)
        else:
            build(HERE / "fixture.s", lib)
            print("Testing a hand-written assembly guest, no Rattle compiler", flush=True)
        guest = lib / "guest"
        cc = ["xcrun", "clang", "-O2", "-Wall", "-Wextra", "-Werror", "-I", lib]
        run(*cc, HERE / "examples/host.c", lib / "librattleffi.a", "-o", work / "c")
        run(work / "c", guest, timeout=20)
        run(*cc, "-DDYNAMIC", HERE / "examples/host.c", "-o", work / "dynamic")
        run(work / "dynamic", guest, lib / "librattleffi.dylib", timeout=20)
        run(*cc, HERE / "test-failures.c", lib / "librattleffi.a", "-o", work / "faults")
        run(work / "faults", "test", timeout=20)
        shutil.copytree(HERE / "examples", work / "examples")
        for mode in ("static", "dylib"):
            print(f"Rust {mode} linkage", flush=True)
            env = dict(os.environ, RATTLE_FFI=str(lib), RATTLE_LINK=mode,
                       CARGO_HOME=str(work / "cargo"), CARGO_TARGET_DIR=str(work / "target"),
                       CARGO_NET_OFFLINE="true")
            subprocess.run(["cargo", "build", "--quiet", "--offline"],
                           cwd=work / "examples/host", env=env, timeout=90, check=True)
            host = work / "target/debug/callback-host"
            linked = subprocess.check_output(["xcrun", "otool", "-L", host], timeout=30)
            if (b"@rpath/librattleffi.dylib" in linked) != (mode == "dylib"):
                raise RuntimeError(f"unexpected linkage for {mode}: {linked!r}")
            run(host, guest, timeout=20)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--native", type=Path, help="compile guest/main.rt with this bootstrap prefix")
    source.add_argument("--assembly", type=Path, help="guest/main.rt compiled to Mac assembly")
    test(parser.parse_args())
