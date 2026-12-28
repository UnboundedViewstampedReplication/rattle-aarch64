"""Typed buffers and output records through the bridge, and what is refused.

Needs RATTLE_PY_NATIVE, a native bootstrap installation or the Mac kit.
"""
import array
import ctypes
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rattle_py
from rattle_py import runtime


@unittest.skipUnless(os.getenv("RATTLE_PY_NATIVE"), "set RATTLE_PY_NATIVE")
class Buffers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = rattle_py.load(HERE / "buffers.rt", timeout=30)

    def test_writes_in_place(self):
        m = self.m
        values = array.array("i", [5, -2, 9, 2**31 - 1])
        out = (ctypes.c_int32 * 4)()
        summary = m.Summary(0, 0.0, -(2**31))
        kept = summary
        self.assertIsNone(m.accumulate(values, out, summary))
        self.assertEqual(list(out), [5, 3, 12, -2147483637])
        self.assertIs(summary, kept)
        self.assertEqual(summary, m.Summary(4, 5.0 - 2 + 9 + 2**31 - 1, 2**31 - 1))
        floats = array.array("d", [1.5, -2.0, 0.25])
        m.scale(floats, 4.0)
        self.assertEqual(list(floats), [6.0, -8.0, 1.0])
        # Only the part that the slice views is written.
        whole = array.array("d", [1.0, 1.0, 1.0, 1.0])
        m.scale(memoryview(whole)[1:3], 3.0)
        self.assertEqual(list(whole), [1.0, 3.0, 3.0, 1.0])
        self.assertEqual(m.dot(array.array("I", [2, 3]), array.array("I", [5, 7])), 31)
        # Two read-only arguments may share memory.
        same = array.array("I", [3, 4])
        self.assertEqual(m.dot(same, same), 25)
        large = array.array("d", [1.0]) * 20000
        m.scale(large, 0.5)
        self.assertEqual(sum(large), 10000.0)

    def test_nothing_is_written_when_the_call_fails(self):
        values = bytearray(b"\x01\x02\x03")
        with self.assertRaises(rattle_py.RattlePanic):
            self.m.fail_after_writing(values)
        self.assertEqual(values, b"\x01\x02\x03")

    def test_refused_before_native_code(self):
        m = self.m
        ints, out = array.array("i", [1, 2]), array.array("i", [0, 0])
        summary = m.Summary(0, 0.0, 0)
        raw = bytearray(40)
        misaligned = memoryview(raw)[1:9].cast("i")
        four = array.array("i", [1, 2, 3, 4])
        refused = [
            ("read-only destination", TypeError, "read-only", lambda: m.scale(memoryview(bytes(16)).cast("d"), 1.0)),
            ("wrong format", TypeError, "expected a buffer of f64", lambda: m.scale(array.array("f", [1.0]), 1.0)),
            ("wrong signedness", TypeError, "expected a buffer of u32", lambda: m.dot(ints, ints)),
            ("a list", TypeError, "memoryview", lambda: m.scale([1.0], 1.0)),
            ("misaligned", ValueError, "aligned", lambda: m.accumulate(ints, misaligned, summary)),
            ("strided", ValueError, "strided", lambda: m.accumulate(ints, memoryview(four)[::2], summary)),
            ("two dimensions", TypeError, "one dimension", lambda: m.scale(memoryview(bytearray(32)).cast("d", (2, 2)), 1.0)),
            ("same buffer", ValueError, "overlaps", lambda: m.accumulate(ints, ints, summary)),
            ("partial overlap", ValueError, "overlaps",
             lambda: m.accumulate(memoryview(four)[0:2], memoryview(four)[1:3], summary)),
            ("record of another type", TypeError, "Summary", lambda: m.accumulate(ints, out, (0, 0.0, 0))),
        ]
        with patch.object(runtime, "execute", side_effect=AssertionError("native code was entered")):
            for what, error, message, attempt in refused:
                with self.subTest(what), self.assertRaisesRegex(error, message):
                    attempt()


if __name__ == "__main__":
    unittest.main()
