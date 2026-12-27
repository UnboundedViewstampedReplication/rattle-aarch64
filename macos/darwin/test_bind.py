# SPDX-License-Identifier: Apache-2.0
"""Darwin binding checks. Real Rattle tests require matching native build products."""
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile
import unittest

import bind
from bind import HERE, build

ARM = (platform.system(), platform.machine()) == ("Darwin", "arm64")
RUNTIME = build.cross.LINK.parent
BRIDGE = r"""
#include <stdint.h>
#include "process.h"
intptr_t raw_spawn(const uint8_t *path, const uint8_t *const *argv) {
    return rat_mac_spawn((const char *)path, (char *const *)argv);
}
intptr_t raw_wait(intptr_t pid) {
    return rat_mac_wait((uint64_t)pid);
}
"""


class Bindings(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="Darwin test ")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()

    def test_graph(self):
        self.assertEqual(build.cross.project(HERE / "identity.crates"),
                         [("darwin", Path("library/lib.rt"), ["core", "std"]),
                          ("app", Path("examples/identity.rt"), ["core", "std", "darwin"])])
        bind.check_gate(RUNTIME)
        self.assertEqual((HERE / "link.rt").read_text().count('routine("darwin_'), 2)
        gate = (RUNTIME / "gate.s").read_text()
        library = (HERE / "library/lib.rt").read_text()
        names = ("getpid", "getppid", "getuid", "geteuid", "getgid", "getegid")
        for number, name in enumerate(names, 172):
            branch = re.search(rf"cmp x8, #{number}\s+b.eq (L_\w+)", gate)
            self.assertIsNotNone(branch)
            self.assertRegex(gate, rf"{branch[1]}:\s+bl _{name}\b")
            self.assertIn(f"pub fn {name}() -> u32", library)
            self.assertIn(f"linux::{name}() as u32", library)

    def test_old_gate(self):
        for name in ("process.h", "shim.c"):
            shutil.copyfile(RUNTIME / name, self.work / name)
        header = self.work / "process.h"
        header.write_text(header.read_text().replace("0xf001", "0xf003"))
        with self.assertRaisesRegex(ValueError, "spawn"):
            bind.check_gate(self.work)
        shutil.copyfile(RUNTIME / "process.h", header)
        shim = self.work / "shim.c"
        shim.write_text(shim.read_text().replace("case RAT_MAC_WAIT:", ""))
        with self.assertRaisesRegex(ValueError, "wait"):
            bind.check_gate(self.work)

    def test_private_copy(self):
        original = self.work / "pristine"
        original.mkdir()
        shutil.copyfile(HERE / "library/lib.rt", original / "lib.rt")
        before = (original / "lib.rt").read_bytes()
        bind.stage_sources(original, self.work)
        self.assertEqual((original / "lib.rt").read_bytes(), before)
        self.assertEqual(len(list(original.iterdir())), 1)
        self.assertIn("pub mod darwin_process;", (self.work / "std/lib.rt").read_text())
        self.assertIn("pub use std::darwin_process", (self.work / "darwin/lib.rt").read_text())

    def test_capability_rejection(self):
        with self.assertRaisesRegex(ValueError, "inputs.py"):
            bind.capable(self.work, self.work)
        (self.work / "rebuild").mkdir()
        (self.work / "rebuild/manifest.json").touch()
        with self.assertRaisesRegex(ValueError, "native.py"):
            bind.capable(self.work, self.work)
        dest = self.work / "taken"
        dest.write_text("unchanged")
        with self.assertRaisesRegex(ValueError, "new output"):
            bind.compile_program(self.work, self.work, HERE / "examples/children.rt", dest)
        self.assertEqual(dest.read_text(), "unchanged")

    def exercise(self, program):
        signal = self.work / "signal child"
        subprocess.run(["xcrun", "clang", "-x", "c", "-", "-o", signal],
                       input=b"#include <signal.h>\nint main(void) { raise(SIGTERM); return 99; }\n",
                       check=True, timeout=60)
        result = subprocess.run([program, signal], capture_output=True, timeout=20)
        self.assertEqual((result.returncode, result.stderr), (0, b""), result)
        self.assertRegex(result.stdout, rb"^[1-9][0-9]* [1-9][0-9]*\n$")

    @unittest.skipUnless(ARM and shutil.which("rustc"), "requires Apple Silicon and Rust")
    def test_rust_c_control(self):
        # Exercise the actual argument construction against process.h. This
        # substitutes Rust + C for Rattle lowering and the assembly gate.
        source = (HERE / "process.rt").read_text()
        source = source.replace("use crate::ffi::CString;", "use std::ffi::CString;")
        source = source.replace("use crate::slice::ToVec;", "").replace("use crate::vec::Vec;", "")
        source = re.sub(r'#\[system_call = "darwin_\w+"\]\nunsafe fn (.*?);',
                        r'unsafe extern "C" { fn \1; }', source)
        source = source.replace("#[partial]", "").replace("#[unconfined]", "")
        sample = (HERE / "examples/children.rt").read_text().replace("#[unconfined]", "")
        sample = sample.replace("fn main()", "fn check()")
        probe = self.work / "control.rs"
        probe.write_text("mod darwin {\n" + source + "}\n" + sample +
                         "\nfn main() { std::process::exit(check() as i32); }\n")
        obj, program = self.work / "bridge.o", self.work / "control"
        subprocess.run(["xcrun", "clang", "-Wall", "-Wextra", "-Werror", "-I", RUNTIME,
                        "-c", "-x", "c", "-", "-o", obj], input=BRIDGE, text=True,
                       check=True, timeout=60)
        subprocess.run(["rustc", "--edition=2024", probe, "-C", f"link-arg={obj}", "-o", program],
                       check=True, timeout=90)
        self.exercise(program)

    @unittest.skipUnless(os.environ.get("RATTLE_NATIVE_PREFIX"), "requires native bootstrap")
    def test_rattle_identity(self):
        prefix = Path(os.environ["RATTLE_NATIVE_PREFIX"]).resolve(strict=True)
        program = self.work / "identity"
        build.build(prefix, HERE / "identity.crates", program)
        with subprocess.Popen([program], stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
            try:
                out, err = process.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                raise
            self.assertEqual((process.returncode, err), (0, b""))
            expected = (process.pid, os.getpid(), os.getuid(), os.geteuid(), os.getgid(), os.getegid())
            self.assertEqual(tuple(map(int, out.split())), expected)
        print("PASS Rattle Darwin library, six identity calls through the Mac gate")

    @unittest.skipUnless(os.environ.get("RATTLE_REBUILT_PREFIX") and os.environ.get("RATTLE_HANDOFF"),
                         "requires native two-pass rebuild and matching Linux source handoff")
    def test_rattle_children(self):
        prefix = Path(os.environ["RATTLE_REBUILT_PREFIX"]).resolve(strict=True)
        folder = Path(os.environ["RATTLE_HANDOFF"]).resolve(strict=True)
        program = self.work / "children"
        bind.compile_program(prefix, folder, HERE / "examples/children.rt", program)
        self.exercise(program)
        print("PASS Rattle Darwin child status, arguments, signal and negative controls")


if __name__ == "__main__":
    unittest.main()
