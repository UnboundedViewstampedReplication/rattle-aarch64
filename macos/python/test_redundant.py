"""Redundant calls, with faults put into one copy.

Needs RATTLE_PY_NATIVE, a native bootstrap installation or the Mac kit.
"""
import array
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rattle_py
from rattle_py import runtime

REAL = runtime.execute


def faults(*copies):
    """`execute` whose copies, in order, are good, corrupt, crashed or late."""
    plan, ran = list(copies), []

    def execute(program, words, timeout, **options):
        fault = plan.pop(0) if plan else "good"
        ran.append(fault)
        if fault == "crash":
            # A real process that exits with a failure.
            return REAL(program, ["no such function"], timeout, **{**options, "data": b""})
        if fault == "late":
            return REAL(program, words, 1e-6, **options)
        reply = REAL(program, words, timeout, **options)
        if fault == "corrupt":
            # One bit of the last digit, as a well formed wrong reply.
            return reply[:-2] + bytes([reply[-2] ^ 1]) + reply[-1:]
        return reply

    return patch.object(runtime, "execute", execute), ran


@unittest.skipUnless(os.getenv("RATTLE_PY_NATIVE"), "set RATTLE_PY_NATIVE")
class Voted(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = rattle_py.load(HERE / "buffers.rt", timeout=30)

    def dot(self, **options):
        return rattle_py.Redundant(self.m.dot, repeatable=True, **options)

    def pair(self):
        return array.array("I", [2, 3]), array.array("I", [5, 7])

    def test_two_good_copies_agree(self):
        dot = self.dot()
        injected, ran = faults()
        with injected:
            self.assertEqual(dot(*self.pair()), 31)
        self.assertEqual((ran, dot.disagreements), (["good", "good"], 0))

    def test_two_copies_detect_and_the_third_resolves(self):
        for fault, kind in [("corrupt", "reply"), ("crash", "failure"), ("late", "failure")]:
            for copies in ((fault, "good"), ("good", fault)):
                with self.subTest(copies=copies):
                    detect = self.dot()
                    injected, ran = faults(*copies)
                    with injected, self.assertRaisesRegex(rattle_py.Disagreement, "two copies differ"):
                        detect(*self.pair())
                    self.assertEqual(len(ran), 2)
                    resolve = self.dot(corrections=1)
                    injected, ran = faults(*copies)
                    with injected:
                        self.assertEqual(resolve(*self.pair()), 31)
                    self.assertEqual((len(ran), resolve.corrected), (3, 1))
                    bad = resolve.last[copies.index(fault)]
                    self.assertEqual(bad[0], kind)
                    self.assertIsInstance(bad[1], {"corrupt": bytes, "crash": runtime.RattleCrash,
                                                   "late": runtime.CallTimeout}[fault])

    def test_a_copy_that_ends_as_its_time_runs_out(self):
        ended = patch.object(runtime.os, "killpg", side_effect=PermissionError(1, "its processes have ended"))
        with ended as kill, self.assertRaises(rattle_py.CallTimeout):
            REAL("/usr/bin/true", [], 1e-9)
        kill.assert_called_once()

    def test_no_two_agree(self):
        dot = self.dot(corrections=1)
        injected, _ = faults("corrupt", "crash", "good")
        with injected, self.assertRaisesRegex(rattle_py.Disagreement, "no two of three"):
            dot(*self.pair())
        # Two failures of the same kind aren't an agreement.
        dot = self.dot(corrections=1)
        injected, _ = faults("crash", "crash", "crash")
        with injected, self.assertRaisesRegex(rattle_py.Disagreement, "no two of three"):
            dot(*self.pair())

    def test_correction_limit(self):
        dot = self.dot(corrections=2)
        for _ in range(2):
            injected, _ran = faults("corrupt")
            with injected:
                self.assertEqual(dot(*self.pair()), 31)
        injected, ran = faults("corrupt")
        with injected, self.assertRaisesRegex(rattle_py.Disagreement, "2 of 2"):
            dot(*self.pair())
        self.assertEqual((len(ran), dot.corrected, dot.disagreements), (2, 2, 3))

    def test_outputs_are_written_only_on_agreement(self):
        scale = rattle_py.Redundant(self.m.scale, repeatable=True)
        values = array.array("d", [1.0, 2.0])
        for copies in (("corrupt", "good"), ("good", "crash"), ("late", "good")):
            injected, _ = faults(*copies)
            with injected, self.assertRaises(rattle_py.Disagreement):
                scale(values, 3.0)
            self.assertEqual(list(values), [1.0, 2.0])
        scale(values, 3.0)
        self.assertEqual(list(values), [3.0, 6.0])

    def test_a_panic_in_both_copies_is_a_panic(self):
        fail = rattle_py.Redundant(self.m.fail_after_writing, repeatable=True)
        with self.assertRaises(rattle_py.RattlePanic):
            fail(bytearray(b"\x01"))
        self.assertEqual(fail.disagreements, 0)

    def test_only_opted_in_repeatable_calls(self):
        with self.assertRaisesRegex(ValueError, "repeatable=True"):
            rattle_py.Redundant(self.m.dot)
        with self.assertRaisesRegex(TypeError, "expected a module's function"):
            rattle_py.Redundant(len, repeatable=True)
        handles = rattle_py.load(HERE / "handles.rt", timeout=30)
        with self.assertRaisesRegex(TypeError, "handles can't be repeated"):
            rattle_py.Redundant(handles.total, repeatable=True)


if __name__ == "__main__":
    unittest.main()
