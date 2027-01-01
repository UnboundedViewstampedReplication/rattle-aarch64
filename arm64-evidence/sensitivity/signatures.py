#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Ask codesign about copies of the four Mac programs with one altered bit, on a Mac.

    signatures.py OUT.json

link.sh ends with the same question. No altered copy runs, and each is deleted
before the next.
"""

import json
import lzma
from pathlib import Path
import platform
import random
import struct
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
SEED, ANYWHERE, IN_SIGNATURE = 2718, 100, 50


def signature(data):
    """Where the program's own signature is in the file."""
    at = 32
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        command, length, offset, size = struct.unpack_from("<4I", data, at)
        if command == 0x1d:
            return offset, size
        at += length
    raise ValueError("no signature")


def accepted(program):
    return subprocess.run(["/usr/bin/codesign", "--verify", "--strict", program], capture_output=True).returncode == 0


def main():
    if len(sys.argv) != 2 or platform.system() != "Darwin":
        raise SystemExit(__doc__)
    results = {"macos": platform.mac_ver()[0], "seed": SEED, "pairs": {}}
    with tempfile.TemporaryDirectory() as folder:
        program = Path(folder) / "program"
        for packed in sorted((HERE / "pairs").glob("*.mac.xz")):
            name, data = packed.name.partition(".")[0], lzma.decompress(packed.read_bytes())
            offset, size = signature(data)
            program.write_bytes(data)
            if not accepted(program):
                raise SystemExit(f"{name}: the unaltered program is refused")
            rng, about = random.Random(f"{SEED} {name}"), {}
            for where, bits in (("anywhere", rng.sample(range(8 * len(data)), ANYWHERE)),
                                ("in the signature", rng.sample(range(8 * offset, 8 * (offset + size)), IN_SIGNATURE))):
                passed = []
                for bit in bits:
                    altered = bytearray(data)
                    altered[bit // 8] ^= 1 << bit % 8
                    program.unlink()  # A new file each time, since macOS remembers what it knows of one.
                    program.write_bytes(altered)
                    if accepted(program):
                        passed.append([bit // 8, bit % 8])
                about[where] = {"altered": len(bits), "refused": len(bits) - len(passed), "passed": passed}
            results["pairs"][name] = {"bytes": len(data), "signature": [offset, size], **about}
            print(name, {where: it["refused"] for where, it in about.items()}, flush=True)
    Path(sys.argv[1]).write_text(json.dumps(results, indent=1) + "\n")


if __name__ == "__main__":
    main()
