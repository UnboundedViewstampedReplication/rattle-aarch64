# SPDX-License-Identifier: Apache-2.0
"""Real LLVM-backed imports and wheel installation, without a bootstrap prefix."""
import importlib
import inspect
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
import zipfile

import rattle_py as bridge
from test_python import MAC, ROOT, pip_install, standalone

SAMPLE = ROOT / "bitops.rt"


class Modes(unittest.TestCase):
    def test_explicit_and_exclusive(self):
        for other in ("prefix", "driver", "executable"):
            with self.subTest(other=other), self.assertRaisesRegex(ValueError, "LLVM mode"):
                bridge.load(SAMPLE, llvm=True, **{other: "unused"})
        self.assertNotEqual(bridge._read(SAMPLE)[2]["id"], bridge._read(SAMPLE, llvm=True)[2]["id"])
        with self.assertRaises(TypeError):
            bridge.load(SAMPLE, llvm="yes")

    def test_refused_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "operations.rt"
            for body in ("pub fn f(x: i32) -> u32 { 0u32 }",
                         "pub fn f(x: u32) -> bool { true }",
                         "pub fn f(x: u32, y: u32) -> u32 { x }",
                         "pub fn f(x: u32) -> u32 { x + 1u32 }",
                         "pub fn f(x: u32) -> u32 { x >> 32u32 }",
                         "pub fn f(x: u32) -> u32 { panic!() }",
                         'pub fn f(x: u32) -> u32 { if x == 1u32 { panic!("bad"); } x }',
                         'pub fn f(x: u32) -> u32 { if y == 0u32 { panic!("bad"); } x }',
                         'pub fn f(x: u32) -> u32 { if x == 0u32 { panic!("{}", x); } x }',
                         'pub fn f(x: u32) -> u32 { if x == 0u32 { panic!("bad"); } }',
                         "pub fn f(value: u32) -> u32 { x }",
                         "pub fn f(x: u32) -> u32 { x } fn hidden() {}",
                         "pub fn f(x: u32) -> u32 { x } pub fn g(x: u32) -> u32 { f(x) }"):
                src.write_text("#![dialect(Rust)]\n" + body)
                with self.subTest(body=body), self.assertRaises(bridge.SignatureError):
                    bridge.load(src, llvm=True)
            src.write_text("pub fn f(x: u32) -> u32 { x }")
            with self.assertRaisesRegex(bridge.SignatureError, "dialect"):
                bridge.load(src, llvm=True)


    def test_only_exact_guard_reports_panic(self):
        record = b"expected guard frame"
        status = bridge.runtime.PANIC_STATUS
        for code, out, err, binding in (
            (-signal.SIGILL, b"", record, True), (-signal.SIGTERM, b"", record, True),
            (1, b"", record, True), (status, b"", b"", True),
            (status, b"", b"different guard", True), (status, b"0", record, True),
            (status, b"", record, False),
        ):
            with self.subTest(code=code, err=err), self.assertRaises(bridge.RattleCrash):
                signal_data = (record, "failure") if binding else None
                bridge.runtime._failed(code, out, err, rattle=False, panic=signal_data)


@unittest.skipUnless(MAC, "requires Apple Silicon and command line tools")
class LLVM(unittest.TestCase):
    def test_typed_import(self):
        self.addCleanup(sys.modules.pop, "bitops", None)
        with bridge.imports(ROOT, llvm=True):
            mod = importlib.import_module("bitops")
        self.assertEqual(mod.__rattle_backend__, "llvm-u32")
        self.assertEqual(mod.__all__, ["advance", "fold", "distance", "require_nonzero"])
        self.assertEqual(str(inspect.signature(mod.advance)), "(total: int) -> int")
        for value in (0, 1, 99, 100, 101, 65535, 65536, 1 << 31, 2**32 - 1):
            self.assertEqual(mod.advance(total=value), (value + 1) & 0xFFFFFFFF)
            self.assertEqual(mod.fold(value), (value & 65535) ^ (value >> 16))
            self.assertEqual(mod.distance(value), abs(100 - value))
        with self.assertRaisesRegex(bridge.RattlePanic, "^expected nonzero$"):
            mod.require_nonzero(0)
        self.assertEqual(mod.require_nonzero(31), 31)
        for value in (True, None, 1.0, "1"):
            with self.assertRaises(TypeError):
                mod.advance(value)
        for value in (-1, 2**32):
            with self.assertRaises(OverflowError):
                mod.advance(value)
        with self.assertRaises(TypeError):
            mod.fold(other=7)
        with self.assertRaises(TypeError):
            mod.fold(1, 2)

    def test_guard_status_and_raw_protocol(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, raw, api = bridge._read(SAMPLE, llvm=True)
            program = bridge._build(raw, api, Path(tmp), None, None)
            for value, expected in (("0", bridge.runtime.PANIC_STATUS), ("-1", 64),
                                    ("1", 0), ("4294967296", 64)):
                result = subprocess.run([program, "require_nonzero", value],
                                        capture_output=True, timeout=5)
                self.assertEqual(result.returncode, expected)
                if value == "0":
                    self.assertFalse(result.stdout)
                    self.assertEqual(result.stderr, bridge.runtime.panic_record(api, "require_nonzero"))
                else:
                    self.assertFalse(result.stderr)
                    if value == "1":
                        self.assertEqual(result.stdout, b"1\n")

    def test_installed_tooling_and_independent_wheel(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            tooling, installed = work / "tools", work / "site"
            pip_install(work, tooling, ROOT)
            self.assertEqual((tooling / "rattle_py/_llvm_lower.py").read_bytes(),
                             (ROOT.parent / "llvm/lower.py").read_bytes())
            source = work / SAMPLE.name
            shutil.copyfile(SAMPLE, source)

            def cli(*args):
                script = ("import sys, runpy; sys.path.insert(0,sys.argv.pop(1)); "
                          "runpy.run_module('rattle_py',run_name='__main__')")
                env = dict(os.environ, RATTLE_PY_DRIVER="absent", RATTLE_PY_NATIVE="absent")
                return subprocess.check_output(
                    [sys.executable, "-I", "-S", "-B", "-c", script, tooling, *args],
                    cwd=work, text=True, timeout=90, env=env).strip()

            info = json.loads(cli("check", source, "--llvm"))
            self.assertEqual(info["mode"], "llvm-u32")
            self.assertIn("pub fn advance(total: u32) -> u32", info["exports"])
            artifact = Path(cli("wheel", source, "--llvm", "-o", work / "dist"))
            self.assertIn("macosx_15_0_arm64", artifact.name)
            with zipfile.ZipFile(artifact) as wheel:
                payload = {n for n in wheel.namelist() if n.startswith("bitops/")}
                self.assertEqual(payload, {"bitops/_program", "bitops/runtime.py", "bitops/__init__.py"})
            source.unlink()
            shutil.rmtree(tooling)
            pip_install(work, installed, artifact)
            artifact.unlink()
            standalone(work, installed, """
import bitops
assert bitops.__rattle_backend__ == 'llvm-u32'
assert bitops.advance(total=4294967295) == 0
assert bitops.fold(value=65538) == 3
assert bitops.distance(0) == 100
from bitops.runtime import RattlePanic
try:
    bitops.require_nonzero(0)
except RattlePanic as exc:
    assert str(exc) == 'expected nonzero'
else:
    raise AssertionError('missing child panic')
assert bitops.require_nonzero(37) == 37
assert 'rattle_py' not in sys.modules
try:
    bitops.advance(False)
except TypeError:
    pass
else:
    raise AssertionError('bool is not u32')
""")


if __name__ == "__main__":
    unittest.main()
