#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Modified to check the u32 result range before loading the library.
"""Drive the Rattle C ABI Fibonacci library from Python.

The Rattle library exports `uint32_t fib(uint32_t n)` and performs no I/O.
This driver loads the prebuilt shared object with ctypes, calls `fib(n)`
for the requested argument, and prints the returned number to stdout.
"""

from __future__ import annotations

import argparse
import ctypes
from pathlib import Path

DEFAULT_LIBRARY = Path(__file__).resolve().parent / "build" / "libfib.so"


def load_library(path: str | Path) -> ctypes.CDLL:
    """Load the Rattle shared object and bind the C ABI signature."""
    library = ctypes.CDLL(str(path))
    library.fib.argtypes = [ctypes.c_uint32]
    library.fib.restype = ctypes.c_uint32
    return library


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Call the Rattle C ABI Fibonacci function and print the result."
    )
    parser.add_argument(
        "n",
        type=int,
        help="Fibonacci index (0 through 47)",
    )
    parser.add_argument(
        "--library",
        type=Path,
        default=DEFAULT_LIBRARY,
        help=f"path to the Rattle shared library (default: {DEFAULT_LIBRARY})",
    )
    arguments = parser.parse_args(argv)
    if not 0 <= arguments.n <= 47:
        parser.error("n must be in the range 0..47")

    library = load_library(arguments.library)
    print(library.fib(arguments.n))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
