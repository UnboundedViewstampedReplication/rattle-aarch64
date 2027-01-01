#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise the rebuild driver with substitutes. No Rattle compiler is built."""
import contextlib
import io
import json
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import inputs
from inputs import build, handoff
import native
from test_cross import IMAGE


class Tests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="rebuild test ")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()
        self.tree = self.work / "tree"
        self.folder = self.work / "handoff"
        self.data = self.folder / "rebuild"
        self.prefix = self.work / "native"
        self.out = self.work / "out"
        (self.prefix / "bin").mkdir(parents=True)
        (self.prefix / native.COMPILER).write_text(IMAGE)
        (self.folder / "lib").mkdir(parents=True)
        for name in build.LIB_FILES:
            (self.folder / "lib" / name).write_text(name)
        for name in ("bootstrap.s", "hello.s"):
            (self.folder / name).write_text(IMAGE)
        shutil.copyfile(handoff.HELLO, self.folder / "hello.rt")
        (self.folder / "inputs.txt").write_text("fixture")
        sums = self.folder / "SHA256SUMS"
        sums.write_text(handoff.checksums(self.folder))
        self.sha = handoff.digest(sums)
        shutil.copyfile(sums, self.prefix / "handoff.sha256")
        labels = ["library/" + name for name in build.LIBS.split(",")]
        labels += ["compiler/cli/bootstrap"]
        # A tiny stand-in for the checkout's Bash 5 graph functions.
        script = self.tree / "bootstrap/steps.sh"
        script.parent.mkdir(parents=True)
        script.write_text("""
crates() {
    test "$RATTLE_BACKEND" = aarch64
    printf '%s\\n' """ + " ".join(labels[:-1]) + """ "$1"
}
name() { echo "${1##*/}"; }
root() {
    case $1 in
        compiler/*) echo "$1/src/main.rt" ;;
        library/std) echo "build/$1/src/lib.rt" ;;
        *) echo "$1/src/lib.rt" ;;
    esac
}
dependencies() {
    if [ "$1" != library/core ]; then echo library/core; fi
    if [ "$1" = compiler/cli/bootstrap ]; then echo library/std; fi
}
""")
        for label in labels:
            path = ("build/" if label == "library/std" else "") + label
            source = self.tree / path / "src"
            source.mkdir(parents=True)
            filename = "main.rt" if label.startswith("compiler") else "lib.rt"
            shutil.copyfile(handoff.HELLO, source / filename)
        source = self.tree / "library/core/src"
        (source / "other.rt").symlink_to("lib.rt")
        (source / "shared").symlink_to(self.tree / "library/os/src", target_is_directory=True)
        with contextlib.redirect_stdout(io.StringIO()):
            inputs.capture(self.tree, self.data, self.sha)
        self.calls = []
        self.changed = None

    def test_capture(self):
        with contextlib.redirect_stdout(io.StringIO()):
            units = inputs.verify(self.data, self.sha)
        self.assertEqual(len(units), 8)
        self.assertEqual(units[-2]["source"], "build/library/std/src/lib.rt")
        self.assertEqual(units[-1]["deps"], ["core", "std"])
        self.assertFalse(any(path.is_symlink() for path in self.data.rglob("*")))
        self.assertTrue((self.data / "sources/library/core/src/shared/lib.rt").is_file())
        inputs.capture(self.tree, self.folder / "other", self.sha)
        self.assertEqual((self.data / "manifest.json").read_bytes(),
                         (self.folder / "other/manifest.json").read_bytes())
        with self.assertRaisesRegex(ValueError, "new destination"):
            inputs.capture(self.tree, self.data, self.sha)

    def test_refuse_mutation_and_bad_graph(self):
        with self.assertRaisesRegex(ValueError, "different handoff"):
            inputs.verify(self.data, "0" * 64)
        path = self.data / "sources/library/core/src/lib.rt"
        path.write_text("changed")
        with self.assertRaisesRegex(ValueError, "inputs differ"):
            inputs.verify(self.data, self.sha)
        meta = self.data / "manifest.json"
        data = json.loads(meta.read_text())
        data["units"][0]["deps"].append("std")
        meta.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "dependency order"):
            inputs.verify(self.data, self.sha)

    def test_escape_and_cycle(self):
        path = self.tree / "library/core/src/bad"
        for target in (self.folder, path.parent):
            path.symlink_to(target, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "directory or cycle"):
                inputs.capture(self.tree, self.folder / "other", self.sha)
            path.unlink()

    def step(self, *args, **kwargs):
        if args[0] == "/usr/bin/codesign":
            return
        self.calls.append(args)
        output = args[args.index("--output") + 1]
        is_second = "native-2" in output.parts
        dirty = is_second and output.name == self.changed
        contents = IMAGE if args[1] == "link" else output.name
        output.write_text(contents + ("x" if dirty else ""))
        return subprocess.CompletedProcess(args, 0, stderr=b"")

    def exercise(self, keep=False):
        with patch.object(build, "require_mac"), patch.object(build, "run", self.step), \
                patch.object(build, "link", shutil.copyfile), patch.object(handoff, "check_hello"), \
                contextlib.redirect_stdout(io.StringIO()):
            native.rebuild(self.prefix, self.folder, self.out, keep)

    def test_kept_stage(self):
        self.exercise(keep=True)
        first = self.out / "first"
        for name in ("comparison.json", "handoff.sha256", "objects/std.object", native.COMPILER):
            a, b = first / name, self.out / name
            self.assertFalse(a.samefile(b))
            self.assertEqual(a.read_bytes(), b.read_bytes())

    def test_native_cycle(self):
        self.exercise()
        self.assertEqual(len(self.calls), 2 * (3 * 8 + 1) + 4)
        self.assertEqual(self.calls[0][0], self.prefix / native.COMPILER)
        self.assertIn("native-1", self.calls[25][0].parts)
        self.assertIn("native-2", self.calls[-1][0].parts)
        for kind, args in zip(build.KINDS, self.calls[21:24]):
            self.assertEqual(args[1], kind)
            self.assertEqual(kind == "object", "--baseline" in args)
            self.assertEqual(args[-1], "compiler/cli/bootstrap/src/main.rt")
            self.assertEqual(args.count("--interface"), 2)
            self.assertEqual(args.count("--codegen-interface"), 2)
        link = self.calls[24]
        self.assertEqual(link[-11:-8], ("--unproved", "--target", "aarch64-macos"))
        self.assertEqual([p.name for p in link[-8:]],
                         sorted([n + ".object" for n in build.LIBS.split(",")] + ["bootstrap.object"]))
        result = json.loads((self.out / "comparison.json").read_text())
        self.assertEqual(result["native_1"], result["native_2"])
        self.assertEqual(result["crates"], 8)
        with self.assertRaisesRegex(ValueError, "new destination"):
            self.exercise()

    def test_difference_stops_install(self):
        for changed in ("bootstrap.s", "bootstrap.interface", "std.object"):
            self.changed = changed
            with self.assertRaisesRegex(ValueError, "differ"):
                self.exercise()
            self.assertFalse(self.out.exists())

    @unittest.skipUnless((platform.system(), platform.machine()) == ("Darwin", "arm64"),
                         "Apple linker requires Apple Silicon")
    def test_signed_link_repeatability(self):
        outputs = []
        for slot in ("first", "second"):
            directory = self.work / slot
            directory.mkdir()
            image = directory / "bootstrap.s"
            image.write_text(IMAGE)
            output = directory / "rattle-bootstrap"
            build.link(image, output)
            outputs.append(handoff.digest(output))
        self.assertEqual(outputs[0], outputs[1])


if __name__ == "__main__":
    unittest.main()
