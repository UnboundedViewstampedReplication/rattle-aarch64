# SPDX-License-Identifier: Apache-2.0
"""Offline integration tests. Only the gated native bootstrap test compiles Rattle."""
import importlib
import inspect
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

import rattle_py as bridge

ROOT = Path(__file__).resolve().parent
MAC = (platform.system(), platform.machine()) == ("Darwin", "arm64")
CC = shutil.which("clang") or shutil.which("cc")
RUSTC = shutil.which("rustc")
PREFIX = os.environ.get("RATTLE_PY_NATIVE") or os.environ.get("RATTLE_LIVE_NATIVE")
SAMPLE = ROOT / "scoreops.rt"

# Implements the wrapper's command protocol directly. Used to exercise
# failures without depending on the compiler or generating an unsafe .rt file.
NATIVE = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <signal.h>
#include <sys/resource.h>
#include <unistd.h>
int main(int argc, char **argv) {
    struct rlimit no_core = {0, 0};
    setrlimit(RLIMIT_CORE, &no_core);
    if (argc < 2) return 1;
    if (!strcmp(argv[1], "--rattle-api")) { puts(API_ID); return 0; }
    if (!strcmp(argv[1], "advance")) {
        printf("%lld\n", atoll(argv[2]) + atoll(argv[3]));
        return 0;
    }
    if (!strcmp(argv[1], "accepted")) {
        puts(atoll(argv[2]) >= 10 && !strcmp(argv[3], "true") ? "true" : "false");
        return 0;
    }
    if (!strcmp(argv[1], "require_nonzero")) {
        switch (atoi(argv[2])) {
            case 0: fprintf(stderr, "fixture assertion\n"); raise(SIGILL); break;
            case 1: raise(SIGTERM); break;
            case 2: sleep(6); break;
            case 3: puts("bad output"); return 0;
            case 4: while (1) putchar('x');
            case 5: return 27;
        }
        puts(argv[2]);
        return 0;
    }
    return 2;
}
"""


def pip_install(directory, target, artifact):
    cmd = [sys.executable, "-B", "-m", "pip", "--isolated", "--disable-pip-version-check",
           "--no-cache-dir", "install", "--no-compile", "--no-index", "--no-deps",
           "--no-build-isolation", "--target", str(target), str(artifact)]
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    proc = subprocess.run(cmd, cwd=directory, env=env, capture_output=True, timeout=90)
    if proc.returncode:
        raise AssertionError((proc.stdout + proc.stderr).decode(errors="replace"))


def standalone(directory, target, script):
    # No site-packages, PATH tools, caller PYTHONPATH, compiler or source checkout.
    subprocess.run([sys.executable, "-S", "-I", "-B", "-c",
                    "import sys; sys.path.insert(0, sys.argv[1])\n" + script, str(target)],
                   cwd=directory, env={"PATH": ""}, check=True, timeout=15)


class SignatureTests(unittest.TestCase):
    def test_scanner_ignores_nested_comments_and_strings(self):
        names = bridge._exports('/* pub fn fake() /* } */ */ fn helper() { let x = "pub fn bad"; }'
                                'pub fn real(v: u8, flag: bool,) -> i32 { 0 }')
        self.assertEqual(names, ({"real": ([("v", "u8"), ("flag", "bool")], "i32")}, {}, []))

    def test_refused_declarations(self):
        for text in ["fn hidden() {}", "pub fn f(x: String) -> i32 {0}",
                     "pub fn f(v:u8,v:i32)->i8 {0}", "pub fn f<T>(v:T)->T {v}",
                     "pub fn f()->i8 {0} pub fn f()->i8 {1}", "pub struct Foo;",
                     "pub fn f(x:i8)->i8 {", "pub fn class()->i8 {1}"]:
            with self.subTest(text=text), self.assertRaises(bridge.SignatureError):
                bridge._exports(text)

    def test_offline_pip_source_installation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pip_install(root, root / "installed", ROOT)
            standalone(root, root / "installed",
                       "import rattle_py; assert callable(rattle_py.load) and callable(rattle_py.wheel)")


@unittest.skipUnless(CC, "requires a C compiler")
class FixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.work = Path(temp.name)
        cls.program = cls.work / "native module"
        api = bridge._read(SAMPLE)[2]["id"]
        options = ["-mmacosx-version-min=15.0"] if MAC else []
        subprocess.run([CC, *options, f'-DAPI_ID="{api}"', "-x", "c", "-", "-o", str(cls.program)],
                       input=NATIVE, text=True, timeout=30, check=True)

    def test_scoped_import_and_types(self):
        self.assertNotIn("scoreops", sys.modules)
        self.addCleanup(sys.modules.pop, "scoreops", None)
        with bridge.imports(ROOT, executable=self.program):
            mod = importlib.import_module("scoreops")
        self.assertEqual(Path(mod.__file__), SAMPLE)
        self.assertEqual(str(inspect.signature(mod.advance)), "(total: int, points: int) -> int")
        self.assertEqual(mod.advance(points=4, total=-10), -6)
        self.assertTrue(mod.accepted(2**32-1, True))
        self.assertFalse(mod.accepted(42, False))
        for args in [(False, 1), (2, 1.0), (1,), ("3", 1)]:
            with self.assertRaises(TypeError):
                mod.advance(*args)
        with self.assertRaises(TypeError):
            mod.accepted(10, 1)
        with self.assertRaises(OverflowError):
            mod.accepted(-1, True)
        with self.assertRaises(OverflowError):
            mod.advance(2**63, 0)

    def test_crash_timeout_panic_and_recovery(self):
        mod = bridge.load(SAMPLE, executable=self.program, timeout=0.75)
        for arg, exc in enumerate((bridge.RattlePanic, bridge.RattleCrash, bridge.CallTimeout,
                                   bridge.ProtocolError, bridge.ProtocolError, bridge.RattleCrash)):
            with self.subTest(arg=arg), self.assertRaises(exc):
                mod.require_nonzero(arg)
            self.assertEqual(mod.require_nonzero(31), 31)

    def test_wrong_prelinked_program(self):
        bad = self.work / "different.rt"
        bad.write_text(SAMPLE.read_text().replace("i64", "i32"))
        with self.assertRaises(bridge.ProtocolError):
            bridge.load(bad, executable=self.program)

    @unittest.skipUnless(MAC, "requires Apple Silicon Mach-O")
    def test_prelinked_wheel_has_no_build_dependency(self):
        artifact = bridge.wheel(SAMPLE, self.work, executable=self.program)
        self.assertIn("py3-none-macosx_15_0_arm64", artifact.name)
        with zipfile.ZipFile(artifact) as wheel:
            self.assertIn("scoreops/_program", wheel.namelist())
            self.assertFalse(any(name.endswith(".rt") for name in wheel.namelist()))
        installed = self.work / "site"
        pip_install(self.work, installed, artifact)
        standalone(self.work, installed, "import scoreops\n"
                   "assert scoreops.advance(8, -9) == -1\n"
                   "assert scoreops.accepted(14, True)\n"
                   "assert 'rattle_py' not in sys.modules")


@unittest.skipUnless(RUSTC, "requires rustc")
class RustWrapper(unittest.TestCase):
    def test_generated_rust_dialect_logic(self):
        with tempfile.TemporaryDirectory() as folder:
            temp = Path(folder)
            root = bridge.wrapper(SAMPLE, temp / "input")
            for src in root.parent.glob("*.rt"):
                text = src.read_text().replace("#![dialect(Rust)]", "")
                if src == root:
                    text = text.replace("fn main()", "fn dispatch()")
                    text += "fn main() { std::process::exit(i32::from(dispatch())); }"
                src.with_suffix(".rs").write_text(text)
            program = temp / "rust"
            subprocess.run([RUSTC, "--edition=2021", str(root.with_suffix(".rs")),
                            "-o", str(program)], check=True, timeout=90)
            mod = bridge.load(SAMPLE, executable=program)
            self.assertEqual(mod.advance(-10, -15), -25)
            self.assertTrue(mod.accepted(17, True))
            self.assertFalse(mod.accepted(42, False))


@unittest.skipUnless(PREFIX and MAC, "set RATTLE_PY_NATIVE for actual Rattle compilation")
class NativeBootstrap(unittest.TestCase):
    def test_real_compiler_and_wheel(self):
        self.addCleanup(sys.modules.pop, "scoreops", None)
        with bridge.imports(ROOT, prefix=PREFIX):
            mod = importlib.import_module("scoreops")
        self.assertEqual(Path(mod.__file__), SAMPLE)
        self.assertEqual(mod.advance(-2, 5), 3)
        self.assertTrue(mod.accepted(10, True))
        with self.assertRaises(bridge.RattlePanic):
            mod.require_nonzero(0)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            wheel = bridge.wheel(SAMPLE, path, prefix=PREFIX)
            pip_install(path, path / "installed", wheel)
            standalone(path, path / "installed", "import scoreops; assert scoreops.advance(3, 5) == 8")


if __name__ == "__main__":
    unittest.main()
