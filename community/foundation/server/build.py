#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build the Foundation server test harness from the root of its pinned checkout.

The dependency list follows stack/test.sh and stack/rattle.sh. Compiler protocol
and test ID extraction follow BackendCat's tools/linux-arm64-2/measure.py,
revision 94e913b2da9c1130c83fcadffdaeb7ad9977ce75 (Open Rattle contributors,
Apache-2.0). This builds unproved test executables.
"""
import argparse
import json
from pathlib import Path
import re
import shlex
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runtime

sys.path.insert(0, str(Path("rattle/bootstrap/macos").resolve()))
import build_rattle
import generate_sources

BOOTSTRAP = Path("rattle/build/stage1/bootstrap").resolve()
STAGED = Path("rattle/build/server-inputs")
MACHINES = {"x86_64-linux": 62, "aarch64-linux": 183}
STACK_DEPS = ("http", "http2", "runtime")
BASE = ("core", "alloc", "std")


def checked_elf(path, target):
    with path.open("rb") as stream:
        header = stream.read(64)
    if len(header) != 64 or header[:7] != b"\x7fELF\x02\x01\x01":
        raise ValueError(f"{path} lacks a little-endian ELF64 header")
    kind, machine, version, entry = struct.unpack_from("<HHIQ", header, 16)
    if kind not in (2, 3) or machine != MACHINES[target] or version != 1 or not entry:
        raise ValueError(f"{path} is not a {target} executable")
    path.chmod(0o755)


def compile_linux(target, out, work, thread_name=False):
    arm = target == "aarch64-linux"
    flags = ["--target", target]
    common = ["--library-crates", build_rattle.LIBRARY_CRATES]
    objects = []

    def invoke(*args):
        command = [BOOTSTRAP, *args]
        print(shlex.join(map(str, command)), flush=True)
        subprocess.run(command, check=True, stdin=subprocess.DEVNULL, timeout=600)

    def crate(name, source, deps, *, standard=False, test=False, program=False):
        args = [*common, "--crate-name", name]
        if not standard:
            args.extend(["--checks", name])
        if test:
            args.append("--tests")
        for dep in deps:
            args.extend(["--interface", work / f"{dep}.interface",
                         "--codegen-interface", work / f"{dep}.rtc"])
        if not program:
            invoke("interface", *flags, *args, "--output", work / f"{name}.interface",
                   "--codegen-output", work / f"{name}.rtc", source)
        # ARM64 takes MIR at link time. The x86 baseline takes objects.
        step = "mir" if arm else "object"
        path = work / f"{name}.{step}"
        invoke(step, *(flags if arm else ["--baseline"]), *args, "--output", path, source)
        objects.append(path)

    def link_program(name, source, deps, executable):
        crate(name, source, deps, program=True)
        invoke("arm64-link" if arm else "link", "--unproved", *(flags if arm else []),
               *common, "--crate-name", name, "--output", executable, *objects)
        checked_elf(executable, target)

    for unit in generate_sources.all_crates("library/std"):
        deps = [build_rattle.crate_name(dep) for dep in generate_sources.deps_of(unit)]
        crate(build_rattle.crate_name(unit), generate_sources.crate_root(unit), deps, standard=True)
    if thread_name:
        link_program("thread_name", Path(__file__).with_name("thread-name.rt"), BASE, out / "thread-name")
        return

    # Both targets must record the same file names in panic diagnostics.
    for name in STACK_DEPS:
        parent = STAGED if name == "runtime" else Path("stack")
        crate(name, parent / name / "src/lib.rs", BASE)
    crate("server", STAGED / "server/src/lib.rs", BASE + STACK_DEPS, test=True)

    # The bootstrap compiler lacks test-list. Exported test symbols carry their
    # ID in decimal, whereas the harness accepts 16 lowercase hex digits.
    interface = (work / "server.interface").read_bytes()
    ids = sorted({f"{int(number):016x}" for number in re.findall(rb"__test_([0-9]+)", interface)})
    if not ids or any(len(value) != 16 for value in ids):
        raise ValueError("no valid server test inventory in server.interface")

    executable = out / "server-tests"
    link_program("server_tests", "rattle/bazel/harness/plain.rt", BASE + ("server",), executable)
    (out / "exported.json").write_text(json.dumps(ids, indent=2) + "\n", encoding="ascii")
    print(f"{target}: {len(ids)} exported server tests in {executable}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=[*MACHINES, "stage"])
    parser.add_argument("out", type=Path, nargs="?")
    parser.add_argument("--thread-name", action="store_true", help="build only the Linux thread name check")
    options = parser.parse_args()
    if options.target == "stage":
        if options.out is not None:
            parser.error("stage takes no output path")
        runtime.prepare(STAGED / "runtime")
        runtime.prepare_server(STAGED / "server")
        sys.exit(0)
    if options.out is None:
        parser.error("missing output path")
    options.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir="rattle/build", prefix="server-") as directory:
        compile_linux(options.target, options.out.resolve(), Path(directory).resolve(), options.thread_name)
