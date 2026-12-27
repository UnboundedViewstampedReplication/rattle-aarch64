# SPDX-License-Identifier: Apache-2.0
"""Driver controls with substitute files. No compiler build is claimed here."""
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import native
import reproduce


class Controls(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.prefix = self.root / "bootstrap"
        self.objects = self.root / "optimizer"
        self.dest = self.root / "hosted"
        self.objects.mkdir()
        (self.objects / "stages.json").write_text("untouched")
        self.addCleanup(self.assert_inputs)

    def assert_inputs(self):
        self.assertEqual((self.objects / "stages.json").read_text(), "untouched")

    def check(self, second=b"one", fail=False, smoke=True):
        calls = []

        def substitute(prefix, objects, dest, method):
            calls.append((prefix, objects))
            if fail and len(calls) == 2:
                raise ValueError("smoke failed")
            dest.write_bytes(b"one" if len(calls) == 1 else second)
            return {"codesign_verified": True, "hello_ran": smoke,
                    "cli_sha256": native.handoff.digest(dest),
                    "compiler_id": "id", "bootstrap_sha256": "b", "linker": method,
                    "rust": "pin", "help_sha256": "h", "hello_assembly_sha256": "a",
                    "hello_mach_o_sha256": "m"}

        with patch.object(native.build, "require_mac"), patch.object(native, "run"), \
                patch.object(reproduce, "inputs", return_value={"id": "test"}), \
                patch.object(native, "assemble", side_effect=substitute), \
                contextlib.redirect_stdout(io.StringIO()):
            reproduce.reproduce(self.prefix, self.objects, self.dest, "apple")
        self.assertEqual(calls, [(self.prefix / "first", self.objects / "first"),
                                 (self.prefix, self.objects)])

    def report(self):
        return json.loads((self.dest / "hosted.json").read_text())

    def test_compare(self):
        self.check()
        self.assertEqual(self.report()["status"], "passed")
        with self.assertRaisesRegex(ValueError, "new hosted"):
            self.check()

    def test_changed_binary(self):
        with self.assertRaisesRegex(ValueError, "executables differ"):
            self.check(second=b"one\0")
        self.assertEqual(self.report()["status"], "failed")
        self.assertEqual(self.report()["step"], "comparison")
        self.assertEqual(len(self.report()["stages"]), 2)

    def test_missing_smoke(self):
        with self.assertRaisesRegex(ValueError, "missing smoke"):
            self.check(smoke=False)
        self.assertEqual(self.report()["status"], "failed")

    def test_stage_two_failure(self):
        with self.assertRaisesRegex(ValueError, "smoke failed"):
            self.check(fail=True)
        self.assertEqual(self.report()["status"], "failed")
        self.assertEqual(self.report()["step"], "stage2")
        self.assertEqual(set(self.report()["stages"]), {"stage1"})
        self.assertEqual((self.dest / "stage1/rattle").read_bytes(), b"one")

    def test_toolchain(self):
        antt = self.root / "antt"
        antt.mkdir()
        pin = antt / "rust-toolchain.toml"
        pin.write_text('[toolchain]\nchannel = "nightly"\n')
        with self.assertRaisesRegex(ValueError, "dated"):
            native.toolchain(self.root)
        channel = "nightly-2026-08-15"
        pin.write_text(f'[toolchain]\nchannel = "{channel}"\n')
        for folder in (antt, self.root):
            (folder / "Cargo.lock").write_text("package = []\n")
        with patch.object(native, "cargo_setup"), patch.object(native, "run") as runner, \
                patch.dict(os.environ, RUSTC="unexpected", CARGO_PROFILE_RELEASE_OVERFLOW_CHECKS="false"):
            native.archive(self.root, self.root / "shims", self.root)
        self.assertEqual(len(runner.call_args_list), 4)
        for args, kwargs in runner.call_args_list:
            self.assertEqual(args[:3], ("rustup", "run", channel))
            self.assertNotIn("--install", args)
            self.assertNotIn("RUSTC", kwargs["env"])
            self.assertNotIn("CARGO_PROFILE_RELEASE_OVERFLOW_CHECKS", kwargs["env"])
            if "build" in args:
                self.assertIn("--locked", args)
                self.assertIn("--offline", args)


if __name__ == "__main__":
    unittest.main()
