#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the Apple Silicon runtime checks without a Linux bootstrap."""
import argparse
import os
from pathlib import Path
import platform
import re
import struct
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent


def run(*args, **kwargs):
    kwargs.setdefault("cwd", HERE)
    return subprocess.run(args, check=True, timeout=30, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="omit the socket suite")
    opts = parser.parse_args()
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise SystemExit("These checks require an Apple Silicon Mac.")
    with tempfile.TemporaryDirectory(prefix="rattle mac ") as tmp:
        exe = Path(tmp) / "guest"
        for name in ("fs", "io", "signals", "process", "memory", "net"):
            if name == "net" and opts.offline:
                print("SKIP N11 network suite disabled")
                continue
            run("xcrun", "clang", "-arch", "arm64", "-O2", "-std=gnu11",
                "-Wall", "-Wextra", "-Werror", f"test-{name}.c", "-o", exe)
            run(exe, cwd=tmp)
            if name == "memory":
                run("xcrun", "clang", "-arch", "arm64", "-O2", "-std=gnu11",
                    "-Wall", "-Wextra", "-Werror", "-DTEST_OLD_SDK",
                    "test-memory.c", "-o", exe)
                run(exe, cwd=tmp)
                print("PASS guest page discard and compatibility fallback")
            elif name == "fs":
                print("PASS N09 N14 filesystem, metadata and errors")
            elif name == "signals":
                print("PASS N12 pipes and signal delivery")
            elif name == "net":
                print("PASS N11 local socket suite")
        run("sh", "link.sh", "test-process.s", exe)
        run(exe)
        print("PASS N10 spawn and wait through the Darwin gate")
        run("sh", "link.sh", "test-system.s", exe)
        with subprocess.Popen([exe], stdout=subprocess.PIPE) as guest:
            try:
                payload, _ = guest.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                guest.kill()
                raise
            expected = (guest.pid, os.getpid(), os.getuid(), os.geteuid(), os.getgid(), os.getegid())
            if guest.returncode or payload != struct.pack("<6Q", *expected):
                raise SystemExit("libSystem identity results differ from the host")
        print("PASS N08 direct libSystem identity calls and preserved guest registers")
        # This tests the minos field. Execution is on this host's actual OS.
        host = int(platform.mac_ver()[0].split(".")[0])
        if host < 15:
            raise SystemExit("The runtime requires macOS 15 or newer")
        chosen = [("15.0", "15.0")] + ([("26.0", "26.0"), (None, "26.0")] if host >= 26 else [("15.1", "15.1")])
        for choice, target in chosen:
            env = {name: value for name, value in os.environ.items() if name != "MACOSX_DEPLOYMENT_TARGET"}
            if choice:
                env["MACOSX_DEPLOYMENT_TARGET"] = choice
            run("sh", "link.sh", "test-thread.s", exe, env=env)
            info = run("xcrun", "vtool", "-show-build", exe, stdout=subprocess.PIPE, text=True)
            if re.findall(r"\bminos\s+(\S+)", info.stdout) != [target]:
                raise SystemExit(f"unexpected deployment target: {info.stdout}")
            if host >= int(target.split(".")[0]):
                for _ in range(25):
                    run(exe)
        print("PASS D10 Mach-O minimum OS selection")
        print("PASS N13 thread creation, release/acquire and futex synchronization")


if __name__ == "__main__":
    main()
