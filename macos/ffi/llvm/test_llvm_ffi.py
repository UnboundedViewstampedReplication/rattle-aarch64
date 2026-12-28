#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise both directions of the u32 ABI with real C and Cargo hosts."""
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

import build
from foreign import Module

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "mix.rt"
C = HERE / "apply.c"
CRATE = HERE / "mixlib.rs"
EXAMPLE = SOURCE.read_text()
MASK = (1 << 32) - 1
# A Rattle export that returns the sum of its argument and std's process number.
PROCESS = """#![dialect(Rust)]
#[rust_path = "process"]
extern "Rust" {
    #[rust_name = "number"]
    fn rust_number(x: u32) -> u32;
}
#[unsafe(no_mangle)]
pub extern "C" fn rat_number(x: u32) -> u32 { rust_number(x) }
"""
NUMBER = "pub fn number(x: u32) -> u32 { std::process::id().wrapping_add(x) }\n"
CASES = [0, 1, 19, 127, 0x80000001, 0x7fffffff, MASK]


def expected(increment=3):
    def adjust(x):
        return (3 * x & MASK) ^ 9
    lines = []
    for x in CASES:
        twist = (((x << 5) | (x >> 27)) + 7) & MASK
        received = adjust(twist + 11) ^ 0x5a5a5a5a
        back = ((received + 23) & MASK) ^ 0x80000000
        lines.append(f"{x} {adjust(x)} {received} {(back + increment) & MASK}\n")
    return "".join(lines).encode()


class Language(unittest.TestCase):
    def test_ir(self):
        module = Module(EXAMPLE)
        self.assertIn("declare i32 @c_apply(i32, ptr)", module.lower())
        self.assertIn("call i32 @rust_twist(i32 %a0)", module.lower())
        self.assertIn("call i32 @c_apply(i32 %v0, ptr @rat_adjust)", module.lower())
        self.assertIn("call i32 %a1(i32 %v1)", module.lower())
        self.assertIn("::mixlib::twist", module.shims())
        self.assertIn("rat_mix(uint32_t, rat_callback)", module.header())
        self.assertIn('callback: extern "C" fn(u32) -> u32', module.bindings())

    def test_type_errors(self):
        mutations = [
            ("safe fn", "fn"), ("rust_twist(x);", "rust_twist(x, x);"),
            ("rust_twist(x);", "rust_twist(callback);"),
            ("c_apply(a, rat_adjust)", "c_apply(a, x)"),
            ("c_apply(a, rat_adjust)", "c_apply(a, rat_mix)"),
            ("callback(b);", "x(b);"), ("callback(b);", "missing(b);"),
            ("callback(b);", "callback(a, b);"),
            ("rat_adjust(x: u32)", "rat_adjust(x: u32, y: u32)"),
            ("rat_adjust(x: u32)", "rat_adjust(x: u32, x: u32)"),
            ("fn(u32) -> u32", "fn(u64) -> u32"), ("u32", "i32"),
            ("rust_path", "link_name"), ("mixlib", "bad::crate"),
            ("unsafe(no_mangle)", "no_mangle"), ("let a", "let x"),
            ("let c", "let a"), ("rust_twist(x);", "rat_mix(x, callback);"),
            ("3u32", "4294967296u32"), ("x.wrapping_mul(3u32)", "x << 32u32"),
            ("#![dialect(Rust)]", ""), ("Rust)]", "Rust)]\r"),
        ]
        for before, after in mutations:
            with self.subTest(before=before, after=after), self.assertRaises(ValueError):
                Module(EXAMPLE.replace(before, after))
        # A name with another prefix could be one that the system's libraries have.
        for name in ("rat_adjust", "c_apply", "rust_twist"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "expected a distinct"):
                Module(EXAMPLE.replace(name, "getpid"))
        for extra in ["\nfn main() {}", "\n@", EXAMPLE, "\n//" + "x" * 32768]:
            with self.assertRaises(ValueError):
                Module(EXAMPLE + extra)


@unittest.skipUnless((platform.system(), platform.machine()) == ("Darwin", "arm64"),
                     "requires Apple Silicon")
class Native(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp = Path(directory.name).resolve()
        self.lib = self.tmp / "mixed library"

    def hosts(self, increment=3):
        build.run([build.CLANG, "-arch", "arm64", "-std=c11", "-Wall", "-Wextra", "-Werror",
                   HERE / "host.c", "-I", self.lib, "-L", self.lib, "-lrattle",
                   "-Wl,-rpath,@loader_path", "-o", "c-host"], self.lib)
        host = self.tmp / "host"
        shutil.copytree(HERE / "host", host, ignore=shutil.ignore_patterns("target"))
        result = subprocess.run(["cargo", "build", "--offline", "--quiet",
                                 "--target-dir", host / "target"],
                                cwd=host, env=dict(os.environ, RATTLE_LIBRARY=str(self.lib)),
                                capture_output=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        for binary in [self.lib / "c-host", host / "target/debug/rattle-llvm-host"]:
            deps, _ = build.run(["/usr/bin/otool", "-L", binary], self.tmp)
            self.assertIn("@rpath/librattle.dylib", deps)
            result = subprocess.run([binary], stdin=subprocess.DEVNULL,
                                    capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, b"")
            self.assertEqual(result.stdout, expected(increment))

    def test_mixed_project(self):
        report = build.build(SOURCE, self.lib, C, CRATE)
        self.assertFalse(report["bootstrap"])
        self.assertEqual(report["imports_rust"], ["mixlib::twist"])
        self.assertEqual(report["exports"], ["_rat_adjust", "_rat_mix"])
        self.assertEqual((self.lib / "module.rt").read_bytes(), SOURCE.read_bytes())
        self.assertTrue((self.lib / "libadapters.a").is_file())
        unresolved, _ = build.run(["/usr/bin/nm", "-uj", "module.o"], self.lib)
        self.assertIn("_rust_twist", unresolved.splitlines())
        self.assertIn("_c_apply", unresolved.splitlines())
        self.hosts()
        with self.assertRaises(ValueError):
            build.build(SOURCE, self.lib, C, CRATE)
        self.assertEqual(report["files_sha256"]["librattle.dylib"],
                         build.digest(self.lib / "librattle.dylib"))

    def test_rt_changes_both_hosts(self):
        changed = self.tmp / "modified.rt"
        changed.write_text(EXAMPLE.replace("c.wrapping_add(3u32)", "c.wrapping_add(11u32)"))
        build.build(changed, self.lib, C, CRATE)
        self.assertNotEqual(expected(), expected(11))
        self.hosts(11)

    def test_no_rust_provider(self):
        # With no extern Rust block, build the dylib even when rustc is off PATH.
        source = self.tmp / "one.rt"
        source.write_text('#![dialect(Rust)]\n#[unsafe(no_mangle)]\n'
                          'pub extern "C" fn rat_square(x: u32) -> u32 { x.wrapping_mul(x) }\n')
        with unittest.mock.patch.dict(os.environ, PATH="/usr/bin:/bin"):
            report = build.build(source, self.lib)
        self.assertEqual(report["imports_rust"], [])
        self.assertEqual(report["imports_c"], [])
        self.assertEqual(report["exports"], ["_rat_square"])
        self.assertFalse((self.lib / "adapters.rs").exists())

    def number(self):
        """What the Rattle export gives for 5 in a new process, and what it should."""
        code = "import ctypes, sys; print(ctypes.CDLL(sys.argv[1]).rat_number(5))"
        with subprocess.Popen([sys.executable, "-c", code, self.lib / "librattle.dylib"],
                              stdout=subprocess.PIPE, text=True) as process:
            return int(process.communicate(timeout=60)[0]), process.pid + 5

    def test_system_names(self):
        source, crate = self.tmp / "process.rt", self.tmp / "process.rs"
        source.write_text(PROCESS)
        other = '#[unsafe(no_mangle)]\npub extern "C" fn unrelated(x: u32) -> u32 { x }\n'
        crate.write_text(NUMBER + other)
        build.build(source, self.lib, crate=crate)
        self.assertEqual(*self.number())
        wanted, _ = build.run(["/usr/bin/nm", "-uj", "librattle.dylib"], self.lib)
        self.assertLessEqual({"_getpid", "_write"}, set(wanted.split()))
        for name in wanted.split():
            if name.startswith("_") and name[1:2].islower() and name.isidentifier():
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, "expected a distinct|invalid"):
                    Module(PROCESS.replace("rat_number", name[1:]))

        shutil.rmtree(self.lib)
        crate.write_text(NUMBER + other + """
#[unsafe(no_mangle)]
pub extern "C" fn getpid() -> i32 { 77 }
#[unsafe(export_name = "write")]
pub extern "C" fn output(_: i32, _: *const core::ffi::c_void, size: usize) -> isize { size as isize }
""")
        with self.assertRaisesRegex(ValueError, "Rust's std takes from the system: _getpid _write$"):
            build.build(source, self.lib, crate=crate)
        self.assertFalse(self.lib.exists())
        # Without the check the library is built, and std calls the crate's function.
        with unittest.mock.patch.object(build, "check_std"):
            build.build(source, self.lib, crate=crate)
        self.assertEqual(self.number()[0], 77 + 5)

    def test_system_names_in_c(self):
        for definition in ("int getpid(void) { return 77; }",
                           '__attribute__((visibility("hidden"))) int getpid(void) { return 77; }',
                           "__attribute__((weak)) int getpid(void) { return 77; }"):
            source = self.tmp / "names.c"
            source.write_text(C.read_text() + definition + "\n")
            with self.subTest(definition=definition), self.assertRaisesRegex(ValueError, "exactly the declared"):
                build.build(SOURCE, self.lib, source, CRATE)
            self.assertFalse(self.lib.exists())

    def test_provider_errors(self):
        wrong_c = self.tmp / "wrong.c"
        wrong_c.write_text(C.read_text().replace("uint32_t c_apply", "uint64_t c_apply"))
        wrong_rust = self.tmp / "wrong.rs"
        wrong_rust.write_text("pub fn twist(x: u64) -> u64 { x }\n")
        for c, crate, message in [(None, CRATE, "supply exactly"),
                                  (C, None, "supply exactly"),
                                  (wrong_c, CRATE, "conflicting types"),
                                  (C, wrong_rust, "mismatched types")]:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                build.build(SOURCE, self.lib, c, crate)
            self.assertFalse(self.lib.exists())


if __name__ == "__main__":
    unittest.main()
