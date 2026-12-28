#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare what four calls answer and write with linux.txt and darwin.txt.

On Apple Silicon this builds guest.c for the Mac layer and for libSystem
itself, and then with faults planted in copies of the Mac layer. On ARM64
Linux it builds the same guest for the kernel. No Rattle compiler is needed.
"""
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
RUNTIME = HERE.parents[1] / "rattle/compiler/backend/aarch64/macos"
HOST = platform.system(), platform.machine()
MAC = HOST == ("Darwin", "arm64")
CFLAGS = ["-O1", "-ffreestanding", "-fno-builtin", "-fno-stack-protector",
          "-Wall", "-Wextra", "-Wno-missing-field-initializers", "-Werror"]

# The shim follows a program's pointers itself and only looks for null ones. Safe
# Rattle code passes no null pointer for a name and always 128 as its length.
DIFFERENT = {
    "getsockname to a null pointer": "-14",
    "getsockname to a null pointer, room for 0": "-14",
    "getsockname, a length of -1": "0, bytes 0-6 = 01 00 6e 61 6d 65 00, length 7",
}

# What is changed in a file of the Mac layer, and a case whose line has to show it.
FAULTS = {
    "an error of 32 bits": (
        "linux-error.h", "return -errno;", "return (uint32_t)-errno;", "close again"),
    "Darwin's own EAGAIN": (
        "linux-error.h", "case EAGAIN: return -11;", "case EAGAIN: return -errno;", "read 64 from an empty pipe"),
    "a second close that works": (
        "fs.h", "r = rat_fs_result(close(fd));", "close(fd), r = 0;", "close again"),
    "a count that Darwin refuses": (
        "signals.h", "if (n > 0x7ffff000) n = 0x7ffff000;", "", "read 2^31 + 64 with 5 in a pipe"),
    "a written count that Darwin refuses": (
        "fs.h", "(int64_t)n > 0x7ffff000 ? 0x7ffff000 : n", "n", "write 2^31 + 64 to nowhere"),
    "a zero after what was read": (
        "signals.h", "if (r >= 0) return r;",
        "if (r >= 0) { if ((size_t)r < n) ((char *)p)[r] = 0; return r; }", "read 64 with 5 in a pipe"),
    "a status that is too long": (
        "fs.h", "memset(p, 0, 128);", "memset(p, 0, 136);", "fstat a folder"),
    "a status that is too short": (
        "fs.h", "memset(p, 0, 128);", "memset(p, 0, 127);", "fstat a folder"),
    "Darwin's working directory as descriptor -2": (
        "fs.h", "case 80: return fd < 0 ? -9 : ", "case 80: return ", "fstat descriptor -2"),
    "a name longer than its room": (
        "net.h", "capacity < n ? capacity : n", "n", "getsockname of a path, room for 6"),
    "the length of what was copied": (
        "net.h", "memcpy(len, &n, 4);", "n = capacity < n ? capacity : n; memcpy(len, &n, 4);",
        "getsockname of a path, room for 6"),
    "a length of eight bytes": (
        "net.h", "memcpy(len, &n, 4);", "uint64_t wide = n; memcpy(len, &wide, 8);",
        "getsockname of a path, room for 128"),
    "a name after a failure": (
        "net.h", "if (r == 0) rat_net_name(", "rat_net_name(", "getsockname of a file, room for 128"),
}


def lines(name):
    return (HERE / name).read_text().splitlines()


def cases(output):
    return dict(line.split(": ", 1) for line in output)


class Replies(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="rattle replies ")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()

    def build(self, command):
        result = subprocess.run(command, cwd=self.work, capture_output=True, text=True, timeout=120)
        self.assertEqual((result.returncode, result.stdout + result.stderr), (0, ""), command)

    def mac(self, runtime=RUNTIME, *flags):
        """The guest behind the gate, linked as the image of a compiled program is."""
        self.build(["xcrun", "clang", "-arch", "arm64", *CFLAGS, *flags, "-S", HERE / "guest.c", "-o", "guest.s"])
        # A compiled program's image names no macOS version, and link.sh chooses it. link.sh also keeps local
        # labels as symbols, and Clang then refuses short branches in split sections.
        image = self.work / "guest.s"
        image.write_text(re.sub(r"(?m)^[ \t]*\.(build_version .*|subsections_via_symbols)\n", "", image.read_text()))
        self.build(["/bin/sh", runtime / "link.sh", "guest.s", "guest"])
        return self.answers()

    def answers(self):
        """Run the guest where it can make its files."""
        with tempfile.TemporaryDirectory(dir=self.work) as folder:
            result = subprocess.run([self.work / "guest"], cwd=folder, stdin=subprocess.DEVNULL, text=True,
                                    capture_output=True, timeout=60, umask=0o022)
        self.assertEqual((result.returncode, result.stderr), (0, ""), result.stdout)
        return result.stdout.splitlines()

    @unittest.skipUnless(HOST == ("Linux", "aarch64"), "needs ARM64 Linux")
    def test_linux(self):
        self.build(["cc", *CFLAGS, "-nostdlib", "-static", HERE / "guest.c", "-o", "guest"])
        self.assertEqual(self.answers(), lines("linux.txt"))

    @unittest.skipUnless(MAC, "needs Apple Silicon")
    def test_mac_layer(self):
        expected = cases(lines("linux.txt")) | DIFFERENT
        self.assertEqual(self.mac(), [f"{case}: {answer}" for case, answer in expected.items()])

    @unittest.skipUnless(MAC, "needs Apple Silicon")
    def test_libsystem(self):
        self.assertEqual(self.mac(RUNTIME, "-DDIRECT"), lines("darwin.txt"))

    @unittest.skipUnless(MAC, "needs Apple Silicon")
    def test_planted_faults(self):
        for number, (name, (file, old, new, case)) in enumerate(FAULTS.items()):
            with self.subTest(name):
                runtime = self.work / f"runtime {number}"
                shutil.copytree(RUNTIME, runtime)
                source = (runtime / file).read_text()
                self.assertEqual(source.count(old), 1, old)
                (runtime / file).write_text(source.replace(old, new))
                # A write past the block would kill the guest and leave a report on the Mac.
                changed = self.mac(runtime, "-DPLACES=2")
                self.assertNotEqual(cases(changed)[case], cases(lines("linux.txt"))[case])

    def test_the_same_cases(self):
        """Both lists have one line for each case, in the same order."""
        linux, darwin = lines("linux.txt"), lines("darwin.txt")
        self.assertEqual(list(cases(linux)), list(cases(darwin)))
        self.assertEqual(len(cases(linux)), len(linux))


if __name__ == "__main__":
    unittest.main()
