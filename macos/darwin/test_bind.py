# SPDX-License-Identifier: Apache-2.0
"""Darwin binding checks. Real Rattle tests require matching native build products."""
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

import bind
from bind import HERE, build, driver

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
        (original / "os.rt").write_text("pub mod linux;\n")
        before = {p.name: p.read_bytes() for p in original.iterdir()}
        bind.stage_sources(original, self.work)
        self.assertEqual({p.name: p.read_bytes() for p in original.iterdir()}, before)
        self.assertEqual((self.work / "std/lib.rt").read_bytes(), before["lib.rt"])
        self.assertIn("pub mod darwin;", (self.work / "std/os.rt").read_text())
        module = (self.work / "std/os/darwin.rt").read_text()
        self.assertIn("pub fn run(", module)
        self.assertIn("pub use identity::{getpid,", module)
        identities = (self.work / "std/os/darwin/identity.rt").read_text()
        self.assertIn("use crate::os::linux;", identities)
        self.assertEqual(identities.count("#[partial]"), 6)
        self.assertIn("pub use std::os::darwin", (self.work / "darwin/lib.rt").read_text())
        with self.assertRaisesRegex(ValueError, "already declares"):
            bind.check_namespace(self.work / "std")

    def test_profile_inventory(self):
        # Exercise only file selection and invalidation. The native integration
        # test below must obtain real code and signatures from the rebuild.
        root = self.work / "profile"
        for name in driver.FILES:
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"fixture")
        info = {"format": 1, "scope": driver.SCOPE, "proved": False,
                "files_sha256": driver.inventory(root)}
        (root / driver.MANIFEST).write_text(json.dumps(info))
        for name in (driver.COMPILER, driver.LINKER, "lib/std.object", "lib/std.interface"):
            target = root / name
            target.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "damaged"):
                driver.verify(root)
            target.write_bytes(b"fixture")
        (root / "extra").symlink_to(root / driver.LINKER)
        with self.assertRaisesRegex(ValueError, "unexpected link"):
            driver.inventory(root)
        (root / "extra").unlink()
        (root / driver.LINKER).unlink()
        with self.assertRaisesRegex(ValueError, "missing profile file"):
            driver.inventory(root)

    def test_standalone_launcher(self):
        root = self.work / "relocated profile"
        (root / "bin").mkdir(parents=True)
        for name in driver.SUPPORT:
            target = root / "libexec" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(HERE.parents[1] / name, target)
        launcher = root / driver.LAUNCHER
        shutil.copyfile(HERE / "rattle-darwin", launcher)
        launcher.chmod(0o755)
        env = dict(os.environ, PYTHONPATH="")
        help_text = subprocess.check_output([launcher, "--help"], cwd=self.work, env=env, timeout=30)
        self.assertIn(b"--check", help_text)
        refusal = subprocess.run([launcher, "--check"], cwd=self.work, env=env,
                                 capture_output=True, timeout=30)
        self.assertEqual(refusal.returncode, 1)
        self.assertIn(b"darwin.json", refusal.stderr)
        self.assertFalse(list(root.rglob("__pycache__")))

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
        with self.assertRaisesRegex(ValueError, "new profile"):
            bind.install_profile(self.work, self.work, dest)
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
        self.check_identity(program)
        print("PASS Rattle Darwin library, six identity calls through the Mac gate")

    def check_identity(self, program, *, child=False):
        with subprocess.Popen([program], stdout=subprocess.PIPE, stderr=subprocess.PIPE) as app:
            try:
                out, err = app.communicate(timeout=20)
            except subprocess.TimeoutExpired:
                app.kill()
                app.wait()
                raise
            self.assertEqual((app.returncode, err), (0, b""))
            fields = tuple(map(int, out.split()))
            self.assertEqual(len(fields), 7 if child else 6)
            expected = (app.pid, os.getpid(), os.getuid(), os.geteuid(), os.getgid(), os.getegid())
            self.assertEqual(fields[:6], expected)
            if child:
                self.assertGreater(fields[-1], 0)
                self.assertNotEqual(fields[-1], app.pid)

    @classmethod
    def profile(cls):
        if not hasattr(cls, "_installed"):
            temp = tempfile.TemporaryDirectory(prefix="Darwin profile ")
            cls.addClassCleanup(temp.cleanup)
            work = Path(temp.name).resolve()
            original = work / "original"
            target = work / "relocated"
            options = []
            if os.environ.get("RATTLE_SINGLE_STAGE"):
                if os.environ.get("RATTLE_REBUILT_PREFIX"):
                    raise ValueError("choose a single stage or a two-pass rebuild")
                prefix = os.environ["RATTLE_NATIVE_PREFIX"]
                options = ["--single-stage", os.environ["RATTLE_SINGLE_STAGE"],
                           "--stage-sha256", os.environ["RATTLE_STAGE_SHA256"]]
            else:
                prefix = os.environ["RATTLE_REBUILT_PREFIX"]
            subprocess.run([sys.executable, "-B", HERE / "bind.py", prefix,
                            os.environ["RATTLE_HANDOFF"], *options, "--install", original],
                           cwd=work, check=True, timeout=3600)
            original.rename(target)
            cls._installed = target
        return cls._installed

    @unittest.skipUnless((os.environ.get("RATTLE_REBUILT_PREFIX") or os.environ.get("RATTLE_SINGLE_STAGE"))
                         and os.environ.get("RATTLE_HANDOFF"), "requires a stage and matching handoff")
    def test_rattle_children(self):
        program = self.work / "children"
        driver.compile_program(self.profile(), HERE / "examples/children.rt", program, legacy=True)
        self.exercise(program)
        print("PASS Rattle Darwin child status, arguments, signal and negative controls")

    @unittest.skipUnless((os.environ.get("RATTLE_REBUILT_PREFIX") or os.environ.get("RATTLE_SINGLE_STAGE"))
                         and os.environ.get("RATTLE_HANDOFF"), "requires a stage and matching handoff")
    def test_installed_profile(self):
        root = self.profile()
        launcher = root / driver.LAUNCHER
        info = json.loads(subprocess.check_output([launcher, "--check"], cwd=self.work, timeout=60))
        self.assertEqual(info["scope"], "std::os::darwin")
        self.assertFalse(info["proved"])
        if os.environ.get("RATTLE_SINGLE_STAGE"):
            self.assertEqual(info["single_stage_sha256"], os.environ["RATTLE_STAGE_SHA256"])
        else:
            self.assertNotIn("single_stage_sha256", info)
        before = {path: path.stat().st_mtime_ns for path in (root / "lib").iterdir()}
        # No compatibility crate is imported by either installed build.
        for name in ("who", "profile"):
            program = self.work / name
            source = self.work / (name + ".rt")
            shutil.copyfile(HERE / "examples" / source.name, source)
            subprocess.run([launcher, source, "-o", program], check=True,
                           cwd=self.work, timeout=1800)
            self.check_identity(program, child=name == "profile")
        self.assertEqual(before, {path: path.stat().st_mtime_ns for path in (root / "lib").iterdir()})
        self.assertEqual(driver.verify(root), info)
        print("PASS N07 relocated std::os::darwin reused with two native applications")


if __name__ == "__main__":
    unittest.main()
