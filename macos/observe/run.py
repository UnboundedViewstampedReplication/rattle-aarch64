#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""python3 -B macos/observe/run.py CHECK [--kit PREFIX]"""

import argparse
import importlib
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402

CHECKS = ("symbols", "syscalls", "overflow", "errors", "empty", "widths", "explain", "paths",
          "barriers", "image", "writer", "schedules", "silent", "methods", "calls", "gate", "epoll", "statics", "futures", "frames",
          "ordering")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("check", choices=CHECKS)
    parser.add_argument("--kit", help="installed Mac compiler prefix")
    parser.add_argument("--program", help="for `image` and `writer`: a built Mac program to check")
    parser.add_argument("--from", dest="source", help="for `writer`: the assembly or ELF image it was made from")
    arguments = parser.parse_args()
    print(common.host())
    try:
        importlib.import_module(arguments.check).check(arguments)
    except common.Failed as failure:
        sys.exit(f"FAIL {arguments.check}: {failure}")
    print(f"PASS {arguments.check}")


if __name__ == "__main__":
    main()
