#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""On ARM64 Linux, with no runner: build a bundle, run a copy of it, and see that a copy whose program says 43 is refused.

usage: native.py ANTT TREE    TREE is the folder that ../contract/tree.sh prepares"""
from pathlib import Path
import os
import platform
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from refuse import PLACES, SOURCE, TEXT, patched, the_move


def main(antt, tree):
    if platform.machine() not in {"aarch64", "arm64"}: raise SystemExit("FAIL this step needs an ARM64 machine")
    env = dict(os.environ, ANTT=str(antt), BUNDLE_TREE=str(tree))

    def tool(wanted, said, *arguments):
        done = subprocess.run([sys.executable, "-IB", HERE / "bundle.py", *map(str, arguments)], env=env, capture_output=True,
                              text=True, timeout=1800)
        if done.returncode != wanted or not done.stdout.startswith(said) or done.stderr:
            raise SystemExit(f"FAIL {arguments[0]}: {done.returncode}\n{done.stdout}{done.stderr}")
        return done.stdout.strip()

    with tempfile.TemporaryDirectory(prefix="native-", dir=tree) as name:
        here = Path(name)
        (here / "source.rt").write_text(SOURCE)
        tool(0, "PASS built built, status 42", "build", here / "source.rt", "-o", here / "built")
        shutil.copytree(here / "built", here / "copy")
        ran = tool(0, "PASS ran copy, status 42", "run", here / "copy", "--source", here / "source.rt")
        print(f"PASS on this processor: {ran[5:].split(',')[0]}, {ran.split(',')[1].strip()}")
        shutil.copytree(here / "built", here / "altered")
        program = (here / "altered/program").read_bytes()
        move = the_move(program)
        more = struct.pack("<I", struct.unpack("<I", move)[0] + (1 << 5))
        (here / "altered/program").write_bytes(patched(program, program.index(move, TEXT), more))
        refused = tool(1, f"REFUSED {PLACES}", "run", here / "altered")
        print(f"PASS refused on this processor, mov 42 made 43, nothing started: {refused[8:]}")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
