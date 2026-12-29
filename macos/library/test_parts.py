#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Link handwritten libraries into C programs and look at where their three parts are.

The parts have to follow one another, whatever else the program has, and a library
whose parts a linker moved apart has to say so. No Rattle compiler is needed.
"""
from pathlib import Path
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import macho
import test_collisions

PARTS = list(macho.PROTECTION)


@unittest.skipUnless(test_collisions.MAC, "requires Apple Silicon")
class PartsTests(test_collisions.LibraryCase):
    def in_a_row(self, image, kind):
        """The parts follow one another, with their rights and no gap before them."""
        segments = macho.layout(image, kind)[0]
        placed = sorted((at, size, name) for name, (at, size, _) in segments.items())
        first = [name for _, _, name in placed].index(PARTS[0])
        self.assertEqual([name for _, _, name in placed[first:first + 3]], PARTS)
        for (at, size, _), (after, _, _) in zip(placed[first - 1:first + 2], placed[first:]):
            self.assertEqual(at + size, after)
        self.assertEqual({name: segments[name][2] for name in PARTS}, macho.PROTECTION)

    def test_places(self):
        for kind in self.KINDS:
            with self.subTest(kind=kind):
                self.build(kind)
                static, _ = self.hosts(kind)
                self.in_a_row(static, 2)
                self.in_a_row(self.out / "libnames.dylib", 6)

    def test_large_host(self):
        # More than the 16 MiB between a program's start and the places in the assembly's own flags.
        self.CALLS = {"plain": "static char large[64 << 20]; large[sizeof large - 1] = 1; "
                               "return process_code() + large[1];"}
        self.build("plain")
        for program in self.hosts("plain"):
            self.assertEqual(*test_collisions.answer(program))
        self.in_a_row(self.work / "static", 2)

    def test_apart(self):
        # The host has a page of its own in one of the library's segments, which comes first.
        calls = self.CALLS
        for kind in self.KINDS:
            for part in PARTS[1:]:
                with self.subTest(kind=kind, part=part):
                    self.CALLS = {kind: f'__attribute__((used, section("{part},__host"))) static const char '
                                        f"more[{macho.PAGE}] = {{1}}; {calls[kind]}"}
                    self.build(kind, dylib=False)
                    result = subprocess.run([next(self.hosts(kind))], capture_output=True, text=True, timeout=60)
                    self.assertEqual((result.returncode, result.stderr),
                                     (-6, "rattle library: the linker moved the library's parts apart\n"))


if __name__ == "__main__":
    unittest.main()
