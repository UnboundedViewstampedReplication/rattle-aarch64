#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The program of ../dynamic-glibc under musl's loader, on ARM64 Alpine.

  check.py --rattle PATH

Runs inside Alpine with gcc, musl-dev, binutils and python3: musl's gcc makes libhost.so and the image, and
PATH writes the program. Both levels have to name musl's loader and C library and behave as under glibc.
No proof is checked.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "dynamic-glibc"), str(HERE.parent)]
import check as dynamic  # noqa: E402
from common import Kit, fail  # noqa: E402

MUSL = ("program interpreter: /lib/ld-musl-aarch64.so.1]", "[libc.musl-aarch64.so.1]")


def main():
    kit = Kit(__doc__, cross=True)
    link = dynamic.check(kit, MUSL)
    # Negative control: the same program told to use glibc's loader.
    program = kit.build(dynamic.HERE / "hosted.rt", "O3", "elsewhere",
                        [*link, "-Wl,--dynamic-linker=/lib/ld-linux-aarch64.so.1"])
    wrong = dynamic.misshaped(kit, program, MUSL)
    if not wrong or "ld-musl" not in wrong:
        fail(f"the control was not refused for its loader: {wrong}")
    print("control refused, glibc's loader named:", wrong)
    print("PASS")


if __name__ == "__main__":
    main()
