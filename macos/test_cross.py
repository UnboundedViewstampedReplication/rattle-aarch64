# SPDX-License-Identifier: Apache-2.0
"""Check compiler arguments and, on Apple Silicon, link and execute a hand-written image."""
from argparse import Namespace
import contextlib
import io
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import cross

HERE = Path(__file__).resolve().parent

# Independent fixture in compiler/cli/src/macos.rt's output format. Return argc
# through exit_group using the same gate as the emitted assembly.
IMAGE = """\
// No theorem covers this file, nor what is made of it.
// link: -Wl,-segaddr,__RRO,0x101000000 -Wl,-segprot,__RRO,r,r -Wl,-segaddr,__RTEXT,0x101004000 -Wl,-segprot,__RTEXT,rx,rx -Wl,-segaddr,__RDATA,0x101008000 -Wl,-segprot,__RDATA,rw,rw
.section __RRO,__const
.globl _rat_image
_rat_image:
.byte 0
.section __RTEXT,__text,regular,pure_instructions
.p2align 2
ldr x0, [sp]
mov x8, #94
mrs x16, TPIDRRO_EL0
and x16, x16, #0xfffffffffffffff8
adrp x17, _rat_key_offset@PAGE
ldr x17, [x17, _rat_key_offset@PAGEOFF]
ldr x16, [x16, x17]
str x0, [x16]
b _rat_gate
.section __RDATA,__data
.byte 0
.section __DATA,__const
.p2align 3
.globl _rat_entry
_rat_entry:
.quad _rat_image + 16384
"""


class CrossTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="rattle cross ")
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve()
        self.src = self.work / "main $(literal).rt"
        self.src.touch()
        self.library = self.work / "my library"
        for name in cross.LIBRARY:
            folder = self.library / name / "src"
            folder.mkdir(parents=True)
            (folder / "lib.rt").touch()
        self.manifest = self.work / "demo.crates"
        self.options = Namespace(library=self.library, image=None,
                                 compiler="/bin with spaces/rattle", mode=None)

    def test_linux_and_modes(self):
        for mode in (None, "--quick", "-O3", "--baseline"):
            self.options.mode = mode
            cmd = cross.command(self.options, self.src, self.work)
            self.assertEqual(cmd[:5], [self.options.compiler, "build", "--unproved",
                                       "--target", "aarch64-macos"])
            self.assertNotIn("--quick", cmd)
            self.assertEqual("--baseline" in cmd, mode == "--baseline")
            self.assertEqual("-O3" in cmd, mode == "-O3")
            self.assertEqual(cmd[-1], f"app={self.src},core,std")
            self.assertEqual(cmd[-2], f"std={self.library}/std/src/lib.rt,core,access,alloc,global,heap,os")
            self.assertIn(f"heap={self.library}/heap/src/lib.rt,core,access,os", cmd)

    def test_docker_read_only_inputs_and_manifest(self):
        self.options.image = "localhost:5000/local/rattle:v1"
        lib = self.work / "helper/lib.rt"
        lib.parent.mkdir()
        lib.touch()
        self.manifest.write_text("# one crate per line\n\nhelper helper/lib.rt std\n"
                                 f'app "{self.src.name}" std helper\n')
        cmd = cross.command(self.options, self.manifest, self.work / "temp")
        self.assertEqual(cmd[:2], ["docker", "run"])
        for flag in ("--platform=linux/arm64", "--network=none", "--pull=never"):
            self.assertIn(flag, cmd)
        index = cmd.index("--entrypoint")
        self.assertEqual(cmd[index+1:index+4], [self.options.compiler, self.options.image, "build"])
        self.assertIn(f"type=bind,src={self.work},dst=/project,readonly", cmd)
        self.assertIn(f"type=bind,src={self.library},dst=/library,readonly", cmd)
        self.assertIn(f"type=bind,src={self.work}/temp,dst=/out", cmd)
        self.assertEqual(cmd[cmd.index("--output") + 1], "/out/image.s")
        self.assertEqual(cmd[-2:], ["helper=/project/helper/lib.rt,core,std",
                                   f"app=/project/{self.src.name},core,std,helper"])
        self.assertNotIn("-c", cmd)

    def test_bundled_examples(self):
        for suffix, name in (("rt", "app"), ("crates", "hello")):
            cmd = cross.command(self.options, HERE / f"hello.{suffix}", self.work)
            self.assertEqual(cmd[-1], f"{name}={HERE}/hello.rt,core,std")

    def test_bad_manifest(self):
        (self.work / "a.rt").touch()
        (self.work / "escape.rt").symlink_to(HERE / "hello.rt")
        for text in ("", "app", "1app a.rt", "std a.rt", "self a.rt", "x a.rt\nx a.rt",
                     "x a.rt core core", "x a.rt later\nlater a.rt", "x /a.rt", "x ../a.rt",
                     "x a.rt --bad", "x escape.rt", "x bad.txt", 'x "a.rt', "x missing.rt"):
            with self.subTest(text=text), self.assertRaises((ValueError, OSError)):
                self.manifest.write_text(text)
                cross.command(self.options, self.manifest, self.work)

    def test_bad_image_or_ambiguous_delimiters(self):
        for name in ("", "--privileged", "image with spaces", "one;two"):
            self.options.image = name
            with self.assertRaises(ValueError):
                cross.command(self.options, self.src, self.work)
        self.options.image = "rattle"
        with self.assertRaises(ValueError):
            cross.command(self.options, self.src, self.work / "temp,readonly")
        with self.assertRaises(ValueError):
            cross.command(self.options, self.work / "main,core.rt", self.work)

    def test_only_emitted_flags(self):
        image = self.work / "file.s"
        image.write_text(IMAGE)
        cross.check_image(image)
        for text in ("", "ELF", IMAGE + IMAGE, IMAGE + "// link: -o /tmp/unexpected\n",
                     IMAGE.replace("rx,rx", "rx,rwx"), IMAGE.replace("0x101004000", "*")):
            image.write_text(text)
            with self.assertRaises(ValueError):
                cross.check_image(image)

    @patch("cross.platform.machine", return_value="aarch64")
    @patch("cross.platform.system", return_value="Linux")
    def test_linux_handoff_and_rejection(self, *_):
        out = self.work / "out.s"
        argv = [str(self.src), "-o", str(out), "--library", str(self.library)]
        def emit(cmd, **kwargs):
            self.assertTrue(kwargs["check"])
            self.assertEqual(cmd[0], "rattle")
            Path(cmd[cmd.index("--output") + 1]).write_text(IMAGE)

        with patch("cross.subprocess.run", side_effect=emit) as run:
            with contextlib.redirect_stderr(io.StringIO()):
                for flags in (["--run"], ["--baseline", "-O3"], ["--image", "rattle"], ["--", "x"]):
                    with self.assertRaises(SystemExit):
                        cross.main(argv + flags)
            run.assert_not_called()
            self.assertEqual(cross.main(argv), 0)
            self.assertEqual(out.read_text(), IMAGE)
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                cross.main(argv)
            run.assert_called_once()

    @unittest.skipUnless((platform.system(), platform.machine()) == ("Darwin", "arm64"),
                         "linking and running require Apple Silicon")
    def test_native_link_run_and_status(self):
        image = self.work / "program image.s"
        image.write_text(IMAGE)
        output = self.work / "program with spaces"
        cmd = [sys.executable, "-B", str(HERE / "cross.py"), str(image), "-o", str(output),
               "--run", "--", "--flag", "two words", "$(touch unexpected)"]
        run = subprocess.run(cmd, capture_output=True, timeout=60, cwd=self.work)
        self.assertEqual(run.returncode, 4, run.stderr)
        self.assertFalse((self.work / "unexpected").exists())
        self.assertEqual(subprocess.run([output], timeout=10).returncode, 1)


if __name__ == "__main__":
    unittest.main()
