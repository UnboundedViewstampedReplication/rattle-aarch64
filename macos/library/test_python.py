#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Call a library from Python in its own process, in place, and refuse what doesn't fit before it
is called. Takes the compiler as `build.py` does:

  python3 macos/library/test_python.py --image MY_IMAGE
"""
import array
import ctypes
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
CHOICE = []


class Native(Exception):
    """The library was called."""


class InProcess(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.work = Path(folder.name).resolve()
        made = subprocess.run([sys.executable, "-B", HERE / "python/package.py", *CHOICE, "--name",
                               "shapes", HERE / "python/shapes.crates", "-o", cls.work / "shapes"],
                              check=True, stderr=subprocess.PIPE, text=True)
        cls.notes = made.stderr
        sys.path.insert(0, str(cls.work))
        import shapes
        cls.m = shapes

    def test_values_and_records(self):
        m = self.m
        self.assertEqual([m.opposite(True), m.opposite(False)], [False, True])
        self.assertEqual(m.negated(-128, 127, -2**31, 2**62), 1 + 2**31 - 2**62)
        self.assertEqual((m.halved(3.0), m.halved(-0.0)), (1.5, -0.0))
        self.assertTrue(math.isnan(m.halved(math.nan)))
        self.assertEqual([m.next_letter(c) for c in "a\ud7ff\U0010ffff"], ["b", "\ud7ff", "\U0010ffff"])
        self.assertEqual(m.mirrored(m.Point(1.5, y=-2.0)), m.Point(-2.0, 1.5))
        one = m.Sample(7, 2**32 - 1, -2, m.Point(1.0, 2.0), True)
        self.assertEqual(m.moved(one, m.Point(0.5, 0.25)), m.Sample(7, 0, -2, m.Point(1.5, 2.25), True))
        self.assertEqual((m.width(None), m.width(m.Point(4.0, 0.0))), (-1.0, 4.0))
        self.assertIn("left out: peek", self.notes)
        self.assertFalse(hasattr(m, "peek"))

    def test_buffers_and_records_in_place(self):
        m = self.m
        numbers, report = array.array("d", [1.0, 2.5, -4.0]), m.Sample()
        m.doubled(numbers, report)
        self.assertEqual(list(numbers), [2.0, 5.0, -8.0])
        self.assertEqual(report, m.Sample(0, 3, 0, m.Point(-1.0, 0.0), True))
        m.doubled(memoryview(numbers)[1:2], report)
        self.assertEqual((list(numbers), report.count), ([2.0, 10.0, -8.0], 1))
        m.doubled(array.array("d"), report)
        self.assertEqual(report.count, 0)

        source, target = array.array("H", [1, 2, 65535]), bytearray(8)
        self.assertEqual(m.copied(memoryview(source).toreadonly(), memoryview(target).cast("H")), 3)
        self.assertEqual(target, source.tobytes() + b"\0\0")
        target += b"grown"  # the call gave the buffer back
        both = memoryview(array.array("H", [5, 6, 0, 0]))
        self.assertEqual((m.copied(both[:2], both[2:]), both.tolist()), (2, [5, 6, 5, 6]))

        samples = (m.Sample * 2)(m.Sample(0, 40, 0, m.Point(), True), m.Sample())
        total = ctypes.c_uint64(1)
        m.kept(samples, (ctypes.c_bool * 2)(True, False), total)
        self.assertEqual(total.value, 42)

    def test_refused_before_the_library(self):
        m = self.m
        numbers, report = array.array("d", [1.0, 2.0, 3.0, 4.0]), m.Sample()
        view, shorts = memoryview(numbers), array.array("H", [1, 2, 3, 4])
        total, raw = ctypes.c_uint64(0), bytearray(40)
        lie = m.Sample.from_buffer_copy(bytes([0] * 32) + bytes([2]) + bytes(7))

        class Point(ctypes.Structure):
            _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

        shared = (ctypes.c_double * 5)()
        record = m.Sample.from_buffer(shared)
        cases = [
            # Values.
            (TypeError, m.opposite, 1), (TypeError, m.negated, True, 0, 0, 0),
            (OverflowError, m.negated, 128, 0, 0, 0), (OverflowError, m.negated, 0, 0, 0, 2**63),
            (TypeError, m.halved, 1), (OverflowError, m.halved, 1e39), (TypeError, m.next_letter, "ab"),
            (ValueError, m.next_letter, "\ud800"), (TypeError, m.opposite),
            # Another record, also with the same fields.
            (TypeError, m.mirrored, Point(1.0, 2.0)), (TypeError, m.width, m.Sample()),
            (TypeError, m.mirrored, (1.0, 2.0)), (ValueError, m.moved, lie, m.Point()),
            # Buffers: read-only, another element, strided, two dimensions, misaligned.
            (TypeError, m.doubled, view.toreadonly(), report), (TypeError, m.doubled, bytes(8), report),
            (TypeError, m.doubled, array.array("f", [1.0]), report),
            (TypeError, m.doubled, array.array("q", [1]), report),
            (TypeError, m.doubled, [1.0], report), (TypeError, m.copied, array.array("h", [1]), shorts),
            (ValueError, m.doubled, view[::2], report), (ValueError, m.doubled, view[::-1], report),
            (ValueError, m.doubled, view.cast("B").cast("d", (2, 2)), report),
            (ValueError, m.copied, memoryview(raw)[1:3].cast("H"), shorts),
            # Overlaps with something mutable.
            (ValueError, m.copied, shorts, shorts),
            (ValueError, m.copied, memoryview(shorts)[:3], memoryview(shorts)[2:]),
            (ValueError, m.doubled, shared, record),
            # Records and flags whose bytes are no value, and the box of a number.
            (ValueError, m.kept, (m.Sample * 2)(m.Sample(), lie), b"", total),
            (ValueError, m.kept, (m.Sample * 0)(), memoryview(b"\0\2").cast("?"), total),
            (TypeError, m.kept, (Point * 1)(), memoryview(b"\0").cast("?"), total),
            (TypeError, m.kept, (m.Sample * 0)(), memoryview(b"\0").cast("?"), 0),
            (TypeError, m.kept, (m.Sample * 0)(), memoryview(b"\0").cast("?"), ctypes.c_uint32(0)),
        ]
        for error, function, *values in cases:
            at = function.__code__.co_freevars.index("native")
            cell, real = function.__closure__[at], function.__closure__[at].cell_contents

            def entered(*_):
                raise Native

            cell.cell_contents = entered
            try:
                with self.subTest(function=function.__name__, values=values), self.assertRaises(error):
                    function(*values)
            finally:
                cell.cell_contents = real
        with self.assertRaises(OverflowError):
            report.tag = 256
        with self.assertRaises(TypeError):
            report.kept = 1
        self.assertEqual(list(numbers), [1.0, 2.0, 3.0, 4.0])

    def test_another_library_is_refused(self):
        changed = self.work / "changed"
        changed.mkdir()
        for path in (self.work / "shapes").iterdir():
            if path.is_file():
                (changed / path.name).write_bytes(path.read_bytes())
        with (changed / "libshapes.dylib").open("ab") as library:
            library.write(b"\0")
        with self.assertRaisesRegex(ImportError, "not the library"):
            import changed as _


if __name__ == "__main__":
    CHOICE = sys.argv[1:]
    unittest.main(argv=sys.argv[:1])
