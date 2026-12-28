#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Stop the actual crate scheduler with a deterministic stand-in for the compiler, and resume it."""
import os
from pathlib import Path
import signal
import sys
import tempfile
import unittest
from unittest.mock import patch

import generations as g
import resume

# Each product depends on the command and on every byte of its inputs. CRAWL makes one crate slow, so
# that a stop comes before it is done.
COMPILER = r"""#!/usr/bin/env python3
import hashlib, os, sys, time
from pathlib import Path
args = sys.argv[1:]
kind, name, output = args[0], args[args.index("--crate-name") + 1], Path(args[args.index("--output") + 1])
digest = hashlib.sha256(Path(__file__).read_bytes() + (kind + name).encode())
if kind == "imports":
    inputs = [Path(it) for it in args if it.endswith(".object")]
else:
    inputs = [Path(args[i + 1]) for i, it in enumerate(args) if it in ("--interface", "--codegen-interface")]
    inputs += sorted(it for it in Path(args[-1]).parent.rglob("*") if it.is_file())
for path in inputs:
    digest.update(path.read_bytes())
if kind == "object":
    slow, _, seconds = os.environ.get("CRAWL", "").partition(" ")
    time.sleep(float(seconds) if name == slow else 0.02)
output.write_text(digest.hexdigest())
"""
# `antt` is where the shims come from. `last` depends on all but `side`.
GRAPH = {"core": (), "side": ("core",), "antt": ("core",), "middle": ("core", "antt"), "wide": ("core",),
         "last": ("core", "middle", "wide")}
BUILD = r"""
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import test_resume
test_resume.build(*map(Path, sys.argv[2:]))
"""


def units():
    return [{"name": name, "deps": list(deps), "source": f"{name}/src/lib.rt"} for name, deps in GRAPH.items()]


def checkpoints(root, objects, compiler=None, scripts=None):
    return g.Checkpoints(root / "kept", objects.parent, units(), g.tree(root / "source"),
                         compiler or g.checksum(root / "compiler"), scripts or {"macos/a.py": "one"})


def build(root, objects):
    outputs, reused = g.compile_all(root / "compiler", root / "source", units(), objects, 2,
                                    checkpoints(root, objects))
    return outputs, reused


class Resume(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        (self.root / "compiler").write_text(COMPILER)
        (self.root / "compiler").chmod(0o700)
        for unit in units():
            path = self.root / "source" / unit["source"]
            path.parent.mkdir(parents=True)
            path.write_text(unit["name"])
        (self.root / "source/middle/src/data").mkdir()
        (self.root / "source/middle/src/data/note.txt").write_text("included")

    def objects(self, name):
        (self.root / name).mkdir()
        return self.root / name / "objects"

    def clean(self, name):
        outputs, reused = g.compile_all(self.root / "compiler", self.root / "source", units(),
                                        self.objects(name), 2)
        self.assertEqual(reused, [])
        return outputs

    def stopped(self, name, stop, how, slow):
        objects = self.objects(name)
        command = [sys.executable, "-B", "-c", BUILD, Path(__file__).parent, self.root, objects]
        with patch.dict(os.environ, CRAWL=slow):
            result = resume.run_until(command, self.root / f"{name}.log", stop, how)
        whole, partial = resume.crates(objects)
        return result, whole, partial, len(list((self.root / "kept").iterdir()))

    def test_two_stops_then_the_clean_products(self):
        result, whole, partial, kept = self.stopped("interrupted", 1, signal.SIGINT, "side 1")
        self.assertEqual((result["reused"], partial, kept), (0, set(), len(whole)))
        self.assertLess(kept, len(GRAPH))
        result, whole, partial, more = self.stopped("killed", kept + 1, signal.SIGKILL, "middle 60")
        self.assertLessEqual(result["reused"], kept)
        self.assertLessEqual(more - kept, len(whole) - result["reused"])
        self.assertLess(kept, more)
        self.assertLess(more, len(GRAPH))
        resume.damage(self.root / "kept")
        outputs, reused = build(self.root, self.objects("resumed"))
        self.assertEqual(len(reused), more - 1)
        self.assertNotIn("middle", reused)
        self.assertEqual(outputs, self.clean("clean"))
        again, reused = build(self.root, self.objects("again"))
        self.assertEqual((again, reused), (outputs, sorted(GRAPH)))

    def test_changed_inputs(self):
        first, _ = build(self.root, self.objects("first"))
        before = g.tree(self.root / "source")
        # A text file counts as well, since `include_str!` can read any file in the folder.
        (self.root / "source/middle/src/data/note.txt").write_text("edited")
        second, reused = build(self.root, self.objects("second"))
        rebuilt = {"middle", "last"}
        self.assertEqual(set(reused), GRAPH.keys() - rebuilt)
        self.assertEqual(resume.affected(units(), before, g.tree(self.root / "source")), rebuilt)
        self.assertEqual(second, self.clean("clean"))
        self.assertNotEqual(first["middle.object"], second["middle.object"])
        # The old checkpoints are still there for the old text.
        (self.root / "source/middle/src/data/note.txt").write_text("included")
        self.assertEqual(build(self.root, self.objects("third")), (first, sorted(GRAPH)))
        (self.root / "source/side/src/more.rt").write_text("new")
        self.assertEqual(set(build(self.root, self.objects("fourth"))[1]), GRAPH.keys() - {"side"})
        with (self.root / "compiler").open("a") as out:
            out.write("# another compiler\n")
        fifth, reused = build(self.root, self.objects("fifth"))
        self.assertEqual((fifth, reused), (self.clean("clean2"), []))

    def test_keys(self):
        objects = self.root / "generation/objects"
        keys = checkpoints(self.root, objects).keys
        self.assertEqual(len(set(keys.values())), len(GRAPH))
        for other in ({"compiler": "0" * 64}, {"scripts": {"macos/a.py": "two"}}):
            self.assertFalse(set(checkpoints(self.root, objects, **other).keys.values()) & set(keys.values()))
        with self.assertRaisesRegex(ValueError, "unordered"):
            g.Checkpoints(self.root / "kept", objects.parent, units()[::-1], {}, "", {})
        with self.assertRaisesRegex(ValueError, "outside"):
            g.Checkpoints(resume.REPO / "kept", objects.parent, units(), {}, "", {})

    def test_a_failed_crate_keeps_nothing(self):
        compiler = self.root / "compiler"
        compiler.write_text(COMPILER.replace("output.write_text", 'name == "wide" and sys.exit(3)\noutput.write_text'))
        with self.assertRaises(g.subprocess.CalledProcessError):
            build(self.root, self.objects("failed"))
        wide = checkpoints(self.root, self.root / "failed/objects").keys["wide"]
        self.assertFalse((self.root / "kept" / wide).exists())


if __name__ == "__main__":
    unittest.main()
