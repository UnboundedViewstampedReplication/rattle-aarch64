"""Objects that stay in the program, owned by Python handles.

Needs RATTLE_PY_NATIVE, a native bootstrap installation or the Mac kit.
"""
import array
import copy
import gc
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
class Handles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = rattle_py.load(HERE / "handles.rt", timeout=30)
        cls.other = rattle_py.load(HERE / "handles.rt", timeout=30)

    def released(self, label):
        """How often the program ran the object's `Drop`."""
        return self.m.__rattle_library__.reports().count(f"released {label}\n".encode())

    def test_state_stays_and_is_released_once(self):
        m = self.m
        with m.new_counter(1) as counter:
            self.assertIsInstance(counter, m.Counter)
            m.add(counter, 40)
            m.add(counter, 2)
            m.add_all(counter, array.array("I", [100, 1000]))
            self.assertEqual(m.total(counter), 1142)
            self.assertEqual(self.released(1), 0)
        self.assertTrue(counter.closed)
        self.assertEqual(self.released(1), 1)
        counter.close()
        del counter
        gc.collect()
        self.assertEqual(self.released(1), 1)

    def test_collection_releases_once(self):
        counter = self.m.new_counter(2)
        self.m.add(counter, 5)
        del counter
        gc.collect()
        self.assertEqual(self.released(2), 1)

    def test_move_consumes(self):
        m = self.m
        left, right = m.new_counter(3), m.new_counter(4)
        m.add(left, 1)
        m.add(right, 2)
        m.absorb(left, right)
        self.assertEqual((m.total(left), right.closed, self.released(4)), (3, True, 1))
        with self.assertRaisesRegex(runtime.HandleError, "moved"):
            m.total(right)
        right.close()
        left.close()
        self.assertEqual((self.released(3), self.released(4)), (1, 1))

    def test_refused_before_native_code(self):
        m, other = self.m, self.other
        closed = m.new_counter(5)
        closed.close()
        mine, foreign, gate = m.new_counter(6), other.new_counter(7), m.new_gate()
        self.assertFalse(m.is_open(gate))
        with patch.object(runtime.Library, "request", side_effect=AssertionError("native code was entered")):
            for error, message, attempt in [
                (runtime.HandleError, "closed", lambda: m.total(closed)),
                (runtime.HandleError, "closed", lambda: closed.__enter__()),
                (runtime.HandleError, "another library", lambda: m.total(foreign)),
                (runtime.HandleError, "another library", lambda: m.absorb(mine, foreign)),
                (TypeError, "expected the module's Counter", lambda: m.total(gate)),
                (TypeError, "expected the module's Counter", lambda: m.total(0)),
                (ValueError, "twice", lambda: m.absorb(mine, mine)),
                (TypeError, "can't be copied", lambda: copy.copy(mine)),
            ]:
                with self.subTest(message=message), self.assertRaisesRegex(error, message):
                    attempt()
        self.assertEqual(m.total(mine), 0)

    def test_a_panic_ends_the_objects(self):
        m = rattle_py.load(HERE / "handles.rt", timeout=30)
        counter = m.new_counter(8)
        m.add(counter, 9)
        with self.assertRaises(rattle_py.RattlePanic):
            m.check(counter, 1)
        with self.assertRaisesRegex(runtime.HandleError, "ended"):
            m.total(counter)
        counter.close()


if __name__ == "__main__":
    unittest.main()
