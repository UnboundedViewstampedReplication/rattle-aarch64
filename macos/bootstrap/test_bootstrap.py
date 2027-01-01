#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Unit tests for bootstrap orchestration. A full build also needs Linux ARM64."""
import contextlib
import io
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import build
import handoff
import mac

IMAGE = "// link:" + "".join(
    f" -Wl,-segaddr,{name},{addr} -Wl,-segprot,{name},{mode},{mode}"
    for name, addr, mode in (("__RRO", "0x101000000", "r"), ("__RTEXT", "0x101010000", "rx"),
                             ("__RDATA", "0x101020000", "rw"))) + "\n"


class Bootstrap(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="bootstrap check ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.stage = self.root / "stage"
        self.stage.mkdir()
        (self.stage / "bootstrap").write_bytes(b"compiler fixture")
        (self.stage / "bootstrap.link").write_text(IMAGE)
        for name in build.LIB_FILES:
            (self.stage / name).write_text(name)
        self.payload = self.root / "payload"
        self.prefix = self.root / "native"
        self.calls = []

    def step(self, *args, **kwargs):
        self.calls.append(args)
        out = args[args.index("--output") + 1]
        if args[1] == "link":
            out.write_text(IMAGE if "--target" in args else "test linux file")
        else:
            out.write_text(args[1])
        return subprocess.CompletedProcess(args, 0, stderr=b"")

    def produce(self):
        with patch.object(build, "run", self.step), patch.object(handoff, "check_hello"), \
                contextlib.redirect_stdout(io.StringIO()):
            handoff.produce(self.stage, self.payload, self.stage / "bootstrap")

    def test_graph(self):
        source = self.root / "example.crates"
        source.write_text("helper helper.rt std\napp hello.rt std helper\n")
        for name in ("helper.rt", "hello.rt"):
            shutil.copyfile(handoff.HELLO, self.root / name)
        with patch.object(build, "run", self.step):
            build.compile_project(self.stage / "bootstrap", self.stage, source,
                                  self.root, self.root / "mac.s")
        self.assertEqual([args[1] for args in self.calls], [*build.KINDS, *build.KINDS, "link"])
        for args in self.calls[:-1]:
            self.assertNotIn("--target", args)
            self.assertNotIn("--unproved", args)
            self.assertEqual("--baseline" in args, args[1] == "object")
        for kind in build.KINDS[:2]:
            self.assertIn(self.root / f"helper.{kind}", self.calls[5])
        link = self.calls[-1]
        self.assertIn("--unproved", link)
        self.assertEqual(link[link.index("--target") + 1], "aarch64-macos")
        self.assertEqual(link[-2:], (self.root / "helper.object", self.root / "app.object"))
        self.assertEqual(sum(str(arg).endswith(".object") for arg in link), 9)

    def test_payload_and_install(self):
        self.produce()
        self.assertNotIn("--target", self.calls[3])
        self.assertIn("--target", self.calls[7])
        self.assertEqual(len(build.LIB_FILES), 21)
        with patch.object(mac, "require_mac"), patch.object(build, "require_mac"), \
                patch.object(mac, "link", shutil.copyfile), patch.object(mac, "check_hello") as check, \
                patch.object(build, "run", self.step), contextlib.redirect_stdout(io.StringIO()):
            mac.install(self.payload, self.prefix)
            self.assertEqual(check.call_count, 2)
            self.assertTrue((self.prefix / "bin/rattle-bootstrap").is_file())
            self.assertEqual(sorted(p.name for p in (self.prefix / "lib").iterdir()),
                             sorted(build.LIB_FILES))
            with self.assertRaisesRegex(ValueError, "new prefix"):
                mac.install(self.payload, self.prefix)

    def test_changed_object_or_checksum(self):
        self.produce()
        obj = self.payload / "lib/std.object"
        obj.write_text("changed")
        with self.assertRaisesRegex(ValueError, "SHA256SUMS"):
            handoff.verify(self.payload)
        (self.payload / "SHA256SUMS").write_text("")
        with self.assertRaisesRegex(ValueError, "SHA256SUMS"):
            handoff.verify(self.payload)
        obj.unlink()
        with self.assertRaisesRegex(ValueError, "missing"):
            handoff.verify(self.payload)

    def test_reject_link_instead_of_data(self):
        self.produce()
        path = self.payload / "lib/core.interface"
        path.unlink()
        path.symlink_to(self.stage / path.name)
        with self.assertRaisesRegex(ValueError, "non-regular"):
            handoff.verify(self.payload)

    def test_rehashed_bad_flags(self):
        self.produce()
        (self.payload / "bootstrap.s").write_text(IMAGE + "// link: -O3\n")
        (self.payload / "SHA256SUMS").write_text(handoff.checksums(self.payload))
        with self.assertRaisesRegex(ValueError, "assembly link flags"):
            handoff.verify(self.payload)

    def test_differing_assembly_has_no_installation(self):
        self.produce()
        def different(prefix, source, output, **kwargs):
            output.write_text(IMAGE + "// changed\n")
        with patch.object(mac, "require_mac"), patch.object(mac, "link", shutil.copyfile), \
                patch.object(mac, "check_hello"), patch.object(mac, "build", different), \
                contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(ValueError, "differs"):
            mac.install(self.payload, self.prefix)
        self.assertFalse(self.prefix.exists())

    def test_bad_program_output(self):
        with patch.object(handoff, "run", return_value=subprocess.CompletedProcess(
                [], 0, stdout=b"wrong", stderr=b"")):
            with self.assertRaisesRegex(ValueError, "unexpected stdout"):
                handoff.check_hello(self.root / "hello")

    def test_syntax(self):
        subprocess.run(["bash", "-n", build.HERE / "linux.sh"], check=True)


if __name__ == "__main__":
    unittest.main()
