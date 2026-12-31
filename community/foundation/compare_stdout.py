# SPDX-License-Identifier: Apache-2.0
"""Compare the recorded stdout of utf8_scan, lease and checkpoint for #794.

For each successful run, save NAME.stdout as raw bytes and NAME.commit as
the 40 lowercase hex digits of the source commit, including vendored code.
This checks the supplied files only. It cannot verify their provenance.
"""

import argparse
import re
import sys
from itertools import zip_longest
from pathlib import Path


def read(path):
    if not path.is_file():
        raise ValueError(f"{path} is missing or not a regular file")
    data = path.read_bytes()
    if not data:
        raise ValueError(f"{path} needs a nonempty file")
    return data


def revision(path):
    data = read(path)
    if not re.fullmatch(rb"[0-9a-f]{40}\n?", data) or data.startswith(b"0" * 40):
        raise ValueError(f"{path} needs one full lowercase Git commit ID")
    return data[:40].decode("ascii")


def compare(linux, mac):
    results = []
    for name in ("utf8_scan", "lease", "checkpoint"):
        left, right = (revision(folder / f"{name}.commit") for folder in (linux, mac))
        if left != right:
            raise ValueError(f"{name} commits differ, Linux {left}, Mac {right}")
        a, b = (folder / f"{name}.stdout" for folder in (linux, mac))
        x, y = read(a), read(b)
        if a.samefile(b):
            raise ValueError(f"{name} needs two separate stdout files")
        if x != y:
            offset = next(i for i, (u, v) in enumerate(zip_longest(x, y)) if u != v)
            raise ValueError(f"{name} stdout differs at offset {offset}, "
                             f"Linux {x[offset:offset+1]!r}, Mac {y[offset:offset+1]!r}")
        results.append(f"{name} {left} stdout matches ({len(x)} bytes)")
    return "\n".join(results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("linux", type=Path)
    parser.add_argument("mac", type=Path)
    args = parser.parse_args()
    try:
        print(compare(args.linux, args.mac))
    except (OSError, ValueError) as error:
        sys.exit(str(error))
