# SPDX-License-Identifier: Apache-2.0
"""Fault injection at the proof driver's link boundary, with no external tools."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[3])]
import build
import proof


class LinkBoundary(unittest.TestCase):
    def exercise(self, change, message):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp).resolve()
            source = directory / "main.rt"
            output = directory / "app"
            emitter = directory / "rattle-emit"
            source.write_bytes(b"source")
            emitter.write_bytes(b"emitter")
            linked = False

            def verify(compiler, share, graph, work, **kwargs):
                (work / "program.mir").write_bytes(b"accepted")
                return b"accepted"

            def run(args, *, cwd, **kwargs):
                nonlocal linked
                if args[0] == emitter:
                    self.assertEqual(kwargs["input"], b"accepted")
                    kwargs["stdout"].write(b"assembly")
                    if change == "verdict":
                        (cwd / "program.mir").write_bytes(b"different")
                    elif change == "root":
                        source.write_bytes(b"edited")
                    elif change == "failure":
                        raise subprocess.CalledProcessError(1, args)
                    return
                self.assertEqual(args[:2], ["/bin/sh", build.cross.LINK])
                linked = True
                args[3].write_bytes(b"unpublished")
                if change == "assembly":
                    args[2].write_bytes(b"edited")

            with patch.object(build, "EMITTER", emitter), patch.object(proof, "verify", verify), \
                    patch.object(build.cross, "check_image"), patch.object(subprocess, "run", run), \
                    patch.dict(os.environ, RATTLE_PROOF_CACHE="off"):
                failure = subprocess.CalledProcessError if change == "failure" else ValueError
                with self.assertRaisesRegex(failure, message):
                    build.compile_graph(source, output, [("app", source, [])], True)
            self.assertEqual(linked, change == "assembly")
            self.assertFalse(output.exists())

    def test_changed_mir(self):
        self.exercise("verdict", "program.mir changed before linking")

    def test_changed_crate(self):
        self.exercise("root", "main.rt changed before linking")

    def test_changed_assembly(self):
        self.exercise("assembly", "image.s changed during compilation")

    def test_emitter_failure_never_builds_from_source(self):
        self.exercise("failure", "rattle-emit")


if __name__ == "__main__":
    unittest.main()
