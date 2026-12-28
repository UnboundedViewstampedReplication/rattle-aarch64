"""A module that is proved before it is built, and one that isn't built.

Needs RATTLE_PY_NATIVE, a Mac kit or bootstrap installation, and this checkout.
The first run proves the standard library too, which takes a while.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rattle_py
from rattle_py import runtime


class Contracts(unittest.TestCase):
    def test_unchecked_modes_refuse_contracts(self):
        for options in ({}, {"llvm": True}):
            with self.assertRaisesRegex(rattle_py.SignatureError, "checked=True"):
                rattle_py.load(HERE / "clamp.rt", **options)


@unittest.skipUnless(os.getenv("RATTLE_PY_NATIVE"), "set RATTLE_PY_NATIVE")
class Checked(unittest.TestCase):
    def test_the_proved_module_goes_into_a_wheel(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            made = rattle_py.wheel(HERE / "clamp.rt", tmp / "dist", checked=True)
            subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--no-index", "--no-deps",
                            "--target", str(tmp / "installed"), "--platform", made.name[:-4].split("-")[-1],
                            "--only-binary=:all:", str(made)], check=True)
            use = ("import clamp\n"
                   "assert clamp.__rattle_checked__ and 'requires 0 < limit' in clamp.below.__doc__\n"
                   "assert [clamp.below(3, 10), clamp.below(50, 10), clamp.below(2**32 - 1, 1)] == [3, 9, 0]\n"
                   "try:\n"
                   "    clamp.below(3, 0)\n"
                   "except clamp.runtime.PreconditionError as error:\n"
                   "    print(error)\n")
            said = subprocess.check_output([sys.executable, "-B", "-c", use], cwd=tmp / "installed", text=True)
            self.assertEqual(said, "below requires 0 < limit\n")
            # The program itself tests the precondition too.
            program = tmp / "installed/clamp/_program"
            self.assertEqual(subprocess.run([program, "below", "3", "0"]).returncode, 65)

    def test_then_a_false_implementation_makes_no_wheel(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            source = (HERE / "clamp.rt").read_text()
            wrong = source.replace("limit - 1", "limit")
            self.assertNotEqual(wrong, source)
            (tmp / "clamp.rt").write_text(wrong)
            with self.assertRaisesRegex(rattle_py.ProofError, "refused the module"):
                rattle_py.wheel(tmp / "clamp.rt", tmp / "dist", checked=True)
            self.assertEqual(list(tmp.rglob("*.whl")), [])
            with self.assertRaises(rattle_py.ProofError):
                rattle_py.load(tmp / "clamp.rt", checked=True)


if __name__ == "__main__":
    unittest.main()
