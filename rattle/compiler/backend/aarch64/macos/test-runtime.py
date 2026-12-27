#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the Apple Silicon runtime checks without a Linux bootstrap."""
import argparse
import os
from pathlib import Path
import platform
import re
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
        for name in ("fs", "io", "signals", "net"):
            if name == "net" and opts.offline:
                print("SKIP N11 network suite disabled")
                continue
            run("xcrun", "clang", "-arch", "arm64", "-O2", "-std=gnu11",
                "-Wall", "-Wextra", "-Werror", f"test-{name}.c", "-o", exe)
            output = run(exe, cwd=tmp, stdout=subprocess.PIPE, text=True)
            print(output.stdout, end="")
            if "SKIP" in output.stdout:
                raise SystemExit("Required tests skipped")
            if name == "fs":
                print("PASS N09 N14 filesystem, metadata and errors")
            elif name == "signals":
                print("PASS N12 pipes and signal delivery")
            elif name == "net":
                print("PASS N11 local socket suite")
        # This tests the minos field. Execution is on this host's actual OS.
        host = int(platform.mac_ver()[0].split(".")[0])
        if host < 15:
            raise SystemExit("The runtime requires macOS 15 or newer")
        for target in ("15.0", "26.0" if host >= 26 else "15.1"):
            run("sh", "link.sh", "test-thread.s", exe,
                env=dict(os.environ, MACOSX_DEPLOYMENT_TARGET=target))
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
