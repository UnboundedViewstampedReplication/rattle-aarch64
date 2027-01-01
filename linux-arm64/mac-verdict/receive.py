#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""receive.py FOLDER, on ARM64 Linux: run the program of FOLDER's receipt.json only if its files are the receipt's.

FOLDER has receipt.json, program.mir and program. The receipt isn't signed: this finds a file that changed
on the way, not one that was replaced together with its receipt.
"""
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys


def main():
    folder = Path(sys.argv[1])
    receipt = json.loads((folder / "receipt.json").read_text())
    for name, wanted in receipt["files"].items():
        found = hashlib.sha256((folder / name).read_bytes()).hexdigest()
        if found != wanted:
            sys.exit(f"refused: {name} isn't the receipt's")
    program = folder / "program"
    program.chmod(0o755)
    done = subprocess.run([program.resolve()], capture_output=True, timeout=60)
    if done.returncode != receipt["status"] or done.stdout.decode() != receipt["stdout"]:
        sys.exit(f"failed: status {done.returncode} and {done.stdout!r}")
    print(f"accepted: {', '.join(receipt['files'])} match the receipt; status {done.returncode}, "
          f"printed {done.stdout.decode().strip()!r}")
    print(f"host: {platform.machine()}, kernel {platform.release()}, {os.sysconf('SC_PAGE_SIZE')}-byte pages")


if __name__ == "__main__":
    main()
