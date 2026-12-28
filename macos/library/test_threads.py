#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Call one library from many threads of a Rust host. Takes `build.py`'s choice of compiler:

  python3 macos/library/test_threads.py --image MY_IMAGE
"""
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
OUTPUT = ("640 concurrent callers, locals dropped 640\nmain thread 1019000\n"
          "2000 buffers of 1 MiB went back to the heap\n")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        out = work / "out"
        subprocess.run([sys.executable, "-B", HERE / "build.py", *sys.argv[1:], "--name", "shared",
                        HERE / "threads/shared.crates", "-o", out], check=True)
        subprocess.run(["rustc", "--edition=2021", "-O", HERE / "threads/host.rs", f"-L{out}",
                        *(f"-Clink-arg={flag}" for flag in (out / "link-flags").read_text().split()),
                        "-o", work / "host"], check=True)
        result = subprocess.run([work / "host"], capture_output=True, text=True, timeout=600)
        if result.returncode != 0 or result.stdout != OUTPUT:
            sys.exit(f"FAIL: status {result.returncode}\n{result.stdout}{result.stderr}")
        print("PASS startup, small stacks, nested threads, teardown and the heap")
        leaked = subprocess.run([work / "host", "leak"], capture_output=True, text=True, timeout=600)
        if leaked.returncode == 0 or "the heap grew by" not in leaked.stderr:
            sys.exit(f"FAIL: kept buffers went unnoticed, status {leaked.returncode}")
        print("PASS a host that keeps the buffers is caught")


if __name__ == "__main__":
    main()
