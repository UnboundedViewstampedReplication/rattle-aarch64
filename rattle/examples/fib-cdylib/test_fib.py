#!/usr/bin/env python3
"""Unit tests for the Rattle C ABI Fibonacci shared library.

Run on the AArch64 Linux host that built the library:

    python3 test_fib.py

Set FIB_LIB to override the path of the shared library (default: ./build/libfib.so).
"""

from __future__ import annotations

import ctypes
import os
import unittest
from pathlib import Path

DEFAULT_LIBRARY = Path(__file__).resolve().parent / "build" / "libfib.so"


def reference_fib(n: int) -> int:
    """Iterative reference implementation for the tests."""
    a, b = 0, 1
    for _ in range(n):
        a, b = b, a + b
    return a


def load_library() -> ctypes.CDLL:
    path = Path(os.environ.get("FIB_LIB", DEFAULT_LIBRARY))
    if not path.is_file():
        raise FileNotFoundError(f"Rattle Fibonacci library not found: {path}")
    library = ctypes.CDLL(str(path))
    library.fib.argtypes = [ctypes.c_uint32]
    library.fib.restype = ctypes.c_uint32
    return library


class FibonacciCTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.library = load_library()

    def test_known_values(self) -> None:
        for n, expected in [(0, 0), (1, 1), (2, 1), (3, 2), (5, 5), (10, 55), (20, 6765)]:
            with self.subTest(n=n):
                self.assertEqual(self.library.fib(n), expected)

    def test_all_values_that_fit_u32(self) -> None:
        for n in range(48):
            expected = reference_fib(n)
            self.assertLessEqual(expected, 0xFFFFFFFF)
            with self.subTest(n=n):
                self.assertEqual(self.library.fib(n), expected)

    def test_repeated_calls_are_pure(self) -> None:
        for _ in range(5):
            for n in (10, 20, 30, 47):
                with self.subTest(n=n):
                    self.assertEqual(self.library.fib(n), reference_fib(n))


if __name__ == "__main__":
    unittest.main()
