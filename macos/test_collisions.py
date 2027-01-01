#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Export names from a Mac image that the runtime imports.

The names are read from a linked program, so they are the ones that the runtime
takes from libSystem. Each link has to refuse them and leave no program, and an image
with other exports has to run. The same goes for static and dynamic libraries for C.
No Rattle compiler is needed.
"""
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import cross
import macho
from test_cross import IMAGE
from test_reach import exit_stub

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE / "checks"), str(HERE / "library")]
import build as library
import sections

MAC = (platform.system(), platform.machine()) == ("Darwin", "arm64")
REFUSED = "the image defines names that the runtime imports: "
# Neither the runtime nor its own names. The last is a libSystem function that the runtime leaves alone.
OTHERS = ["_unrelated2", "_getpid2", "_write_all", "getpid", "write", "_getpgid"]


def function(name, scope=".globl"):
    return [*([f"{scope} {name}"] if scope else []), f"{name}:", "mov w0, #3", "ret"]


def assembly(extra=()):
    """An image that asks for its process number and exits with what its export makes of that."""
    ask = [line.replace("#94", "#172") for line in exit_stub()]
    code = ["b L_start", ".globl _unrelated", "_unrelated:", "and w0, w0, #0x7f", "eor w0, w0, #0x1f", "ret",
            *extra, ".p2align 2", "L_start:", *ask[:-1], "adr x17, L_back", "str x17, [x16, #152]", ask[-1],
            "L_back:", "bl _unrelated", *exit_stub()]
    head, tail = IMAGE.split("ldr x0, [sp]\n", 1)
    return "\n".join([head + code[0], *code[1:], tail[tail.index(".section __RDATA,__data"):]])


def library_assembly(extra=()):
    """The same for a library, in what macos.rt writes for one. `process_code` is what the program above does."""
    stub = [line.replace("#94", "#172") for line in exit_stub()]
    code = ["ret", ".globl _unrelated", "_unrelated:", "and w0, w0, #0x7f", "eor w0, w0, #0x1f", "ret",
            ".globl _process_code", "_process_code:", "stp x29, x30, [sp, #-16]!", *stub[:-2],
            "cbnz x16, L_have", "stp x29, x30, [sp, #-16]!", "bl _rat_adopt", "ldp x29, x30, [sp], #16",
            "L_have:", stub[-2], "adrp x17, L_back@PAGE", "add x17, x17, L_back@PAGEOFF", "str x17, [x16, #152]",
            stub[-1], "L_back:", "bl _unrelated", "ldp x29, x30, [sp], #16", "ret",
            "b _pthread_key_create", *extra]
    head, tail = IMAGE.split("ldr x0, [sp]\n", 1)
    return "\n".join([head + code[0], *code[1:], tail[tail.index(".section __RDATA,__data"):]])


def answer(program):
    """What the program made of its process number, and what it should have."""
    with subprocess.Popen([program], stdin=subprocess.DEVNULL) as process:
        return process.wait(60), process.pid & 0x7f ^ 0x1f


@unittest.skipUnless(MAC, "requires Apple Silicon")
class CollisionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="collisions ")
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve()
        self.source = self.work / "image.s"
        self.program = self.work / "program"

    def link(self, linker, extra=(), **env):
        self.source.write_text(assembly(extra))
        self.program.unlink(missing_ok=True)
        return sections.run(["/bin/sh", cross.LINK, self.source, self.program],
                            env={**os.environ, "RATTLE_LINKER": linker, **env})

    def linked(self, linker, extra=(), **env):
        result = self.link(linker, extra, **env)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertEqual(*answer(self.program))

    def captured(self):
        # Two processes can't both have a number that gives this.
        self.assertEqual([answer(self.program)[0] for _ in range(2)], [3 ^ 0x1f] * 2)

    def refused(self, linker, extra):
        """The names in the message."""
        result = self.link(linker, extra)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.program.exists())
        self.assertIn(REFUSED, result.stderr)
        return result.stderr.split(REFUSED, 1)[1].split()

    def test_every_import(self):
        for linker in sections.linkers():
            with self.subTest(linker=linker):
                self.linked(linker)
                names = sorted(macho.names("-uj", self.program) - {"dyld_stub_binder"})
                self.assertGreater(len(names), 100)
                self.assertLessEqual({"___error", "_getpid", "_mmap", "_write"}, set(names))
                self.assertFalse(set(names).intersection(OTHERS))
                every = [line for name in names for line in function(name)]
                self.assertEqual(self.refused(linker, every), names)

    def test_kinds(self):
        # gate.s calls the first and shim.c the second.
        for linker in sections.linkers():
            for name in ("_getpid", "_write"):
                for kind in (*(function(name, scope) for scope in (
                                 ".globl", ".private_extern", f".globl {name}\n.weak_definition")),
                             [f".comm {name},8"], [f".globl {name}", f"{name} = 64"]):
                    with self.subTest(linker=linker, kind=kind):
                        self.assertEqual(self.refused(linker, kind), [name])

    def test_other_exports(self):
        # A name that is not exported is the image's own, whatever it is.
        extra = [*(line for name in OTHERS for line in function(name)),
                 *function("_getpid", None), *function("_write", None)]
        for linker in sections.linkers():
            with self.subTest(linker=linker):
                self.linked(linker, extra)
                self.assertLessEqual({"_unrelated", *OTHERS}, macho.names("-gUj", self.program))

    def test_older_targets(self):
        # The runtime then asks which macOS it runs on. Clang has a function for
        # that in a library of its own, so this import is not left to libSystem.
        for linker in sections.linkers():
            for target in ("15.0", "26.0"):
                with self.subTest(linker=linker, target=target):
                    self.linked(linker, MACOSX_DEPLOYMENT_TARGET=target)

    def test_runtime_names(self):
        # The linkers refuse a second definition themselves.
        for linker in sections.linkers():
            for name in ("_main", "_rat_gate", "_rat_linux_call"):
                with self.subTest(linker=linker, name=name):
                    result = self.link(linker, function(name))
                    self.assertNotEqual(result.returncode, 0)
                    self.assertRegex(result.stderr, f"duplicate symbol.*{name[1:]}")
                    self.assertFalse(self.program.exists())

    def test_object(self):
        self.source.write_text(assembly(function("_getpid")))
        obj = self.work / "image.o"
        macho.build(self.source, obj, True)
        with self.assertRaisesRegex(ValueError, re.escape(REFUSED) + "_getpid$"):
            macho.build(obj, self.program)
        self.assertFalse(self.program.exists())
        # Without the check the link succeeds, and the runtime calls the image's function.
        with patch.object(macho, "check_imports"):
            macho.build(obj, self.program)
        self.captured()

    def test_unchecked_apple_link(self):
        if "apple" not in sections.linkers():
            self.skipTest("see link.sh")
        self.source.write_text(assembly(function("_getpid")))
        flags = re.search("^// link: (.*)$", self.source.read_text(), re.M)[1].split()
        sections.quiet(["xcrun", "clang", "-arch", "arm64", macho.RUNTIME / "shim.c", macho.RUNTIME / "gate.s",
                        self.source, *flags, "-Wl,-no_compact_unwind", "-o", self.program])
        self.captured()


class LibraryCase(unittest.TestCase):
    """Builds a handwritten library and C programs with it."""
    KINDS = {"plain": {}, "contained": {"contain": True}, "started": {"explicit_start": True}}
    CALLS = {"plain": "return process_code();", "started": "names_start(); return process_code();",
             "contained": "int code; return try_process_code(&code) ? code : 125;"}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="collisions ")
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve()
        self.out = self.work / "out"
        (self.work / "lib.rt").write_text("".join(
            f'#[unsafe(no_mangle)]\npub extern "C" fn {declared} -> i32 {{\n    0\n}}\n'
            for declared in ("process_code()", "unrelated(x: i32)")))
        (self.work / "names.crates").write_text("names lib.rt core\n")
        # The build chooses a target for the whole process.
        environment = patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)

    def build(self, kind, extra=(), dylib=True):
        shutil.rmtree(self.out, ignore_errors=True)
        source = self.work / "image.s"
        source.write_text(library_assembly(extra))
        library.library(self.work / "names.crates", None, source, "names", self.out, dylib,
                        **self.KINDS[kind])

    def hosts(self, kind):
        """A program with each form of the library."""
        source = self.work / "host.c"
        source.write_text(f'#include "names.h"\nint main(void) {{ {self.CALLS[kind]} }}\n')
        for form, link in (("static", [self.out / "libnames.a", *(self.out / "link-flags").read_text().split()]),
                           ("dynamic", [self.out / "libnames.dylib", f"-Wl,-rpath,{self.out}"])):
            program = self.work / form
            sections.quiet(["xcrun", "clang", "-arch", "arm64", "-Wall", "-Werror", source, f"-I{self.out}", *link,
                            "-o", program])
            yield program


@unittest.skipUnless(MAC, "requires Apple Silicon")
class LibraryTests(LibraryCase):
    """The library's runtime is another one, and `ar` links nothing. The host is written in C."""

    def refused(self, kind, extra, message):
        """The names in the message."""
        with self.assertRaises(ValueError) as caught:
            self.build(kind, extra)
        self.assertFalse(self.out.exists())
        self.assertIn(message, str(caught.exception))
        return str(caught.exception).split(": ", 1)[1].split()

    def test_every_import(self):
        for kind in self.KINDS:
            with self.subTest(kind=kind):
                self.build(kind)
                for program in self.hosts(kind):
                    self.assertEqual(*answer(program))
                names = sorted(macho.names("-uj", self.out / "libnames.dylib") - {"dyld_stub_binder"})
                self.assertGreater(len(names), 100)
                self.assertLessEqual({"___error", "_getpid", "_mmap", "_write"}, set(names))
                every = [line for name in names for line in function(name)]
                self.assertEqual(self.refused(kind, every, REFUSED), names)

    def test_other_exports(self):
        for kind in self.KINDS:
            with self.subTest(kind=kind):
                self.build(kind, [line for name in OTHERS for line in function(name)])
                for program in self.hosts(kind):
                    self.assertEqual(*answer(program))

    def test_own_names(self):
        for kind, name in (("plain", "_rat_gate"), ("plain", "_rat_adopt"), ("started", "_names_start"),
                           ("contained", "_try_unrelated")):
            with self.subTest(kind=kind, name=name):
                self.assertEqual(self.refused(kind, function(name), "names of the library's own functions"), [name])

    def test_unchecked(self):
        with patch.object(library, "check_names"):
            # A static library's own `_rat_adopt` replaces the runtime's.
            self.build("plain", function("_rat_adopt"), dylib=False)
            self.assertTrue(next(self.hosts("plain")).exists())
            self.build("plain", function("_getpid"))
        for program in self.hosts("plain"):
            self.assertEqual([answer(program)[0] for _ in range(2)], [3 ^ 0x1f] * 2)


if __name__ == "__main__":
    unittest.main()
