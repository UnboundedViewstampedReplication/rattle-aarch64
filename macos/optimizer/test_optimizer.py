# SPDX-License-Identifier: Apache-2.0
"""Check the real ARM64 release graph. Execute compiler builds only with a real handoff."""
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import capture
import compile as compiler
import install

TREE = Path(os.environ.get("RATTLE_OPT_TREE", capture.MAC.parent / "rattle")).resolve()
PREFIX = os.environ.get("RATTLE_REBUILT_PREFIX")
HANDOFF = os.environ.get("RATTLE_OPT_HANDOFF")


class Optimizer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.units = capture.plan(TREE)
        cls.labels = [u["label"] for u in cls.units]
        cls.shared = capture.closure(cls.units, ("cli", "goal_lemmas", "pool", "std"))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)

    def test_graph(self):
        self.assertEqual(len(self.units), 218)
        self.assertEqual(len(self.shared), 80)
        chosen = capture.validate(self.units, self.shared, self.labels)
        self.assertEqual(len(chosen), 199)
        labels = {u["label"] for u in chosen}
        self.assertTrue({"compiler/backend/aarch64/quick:flat",
                         "compiler/backend/aarch64/o3/emit:o3_emit",
                         "compiler/backend/aarch64/build:backend",
                         "compiler/backend/passes/optimize:mir_optimizer"} <= labels)
        self.assertFalse(any(n.startswith(("compiler/antt", "compiler/proving/")) for n in labels))
        self.assertEqual({u["name"] for u in chosen if u["source"].startswith("build/")},
                         {"table_listings", "compiler_source"})
        self.assertEqual(len(labels - {u["label"] for u in self.shared}), 119)

    def test_changed_plan(self):
        for key, value in (("name", "oops"), ("source", "../outside.rt"), ("deps", ["rattle"])):
            changed = copy.deepcopy(self.units)
            changed[0][key] = value
            with self.assertRaises(ValueError):
                capture.validate(changed, self.shared, self.labels)
        with self.assertRaises(ValueError):
            capture.validate(self.units, self.shared, self.labels[::-1])
        with self.assertRaisesRegex(ValueError, "unknown compiler graph of 217 crates"):
            capture.validate(self.units[:-1], self.shared, self.labels[:-1])

    def test_driver_modules(self):
        target = self.work / "driver"
        install.driver_source(TREE, target)
        source = TREE / "compiler/cli/rattle/src"
        for name in ("config.rt", "notes.rt"):
            self.assertEqual((target / name).read_bytes(), (source / name).read_bytes())
        bodies = (target / "bodies.rt").read_text()
        self.assertIn("objects::compile(", bodies)
        self.assertNotIn("crate::proved::", bodies)
        self.assertIn("Level::Dev => Config::dev(", (target / "config.rt").read_text())
        self.assertIn("Level::O3 => Config::o3(", (target / "config.rt").read_text())
        main = (target / "main.rt").read_text()
        self.assertNotIn("Step::Verdict", main)
        self.assertIn("bodies::object(&options, &pool)", main)

    def test_all_release_inputs(self):
        count = 0
        for unit in self.units:
            if unit["name"] in capture.GENERATED:
                continue
            root = (TREE / unit["source"]).parent
            for file in capture.inputs.files(TREE, root, allow_links=True):
                count += file.suffix == ".rt"
        self.assertGreater(count, 4000)

    @unittest.skipUnless(shutil.which("sha256sum"), "requires release script's sha256sum")
    def test_hash_matches_release_script(self):
        # Exercise path normalization on a generated location as well as an ordinary one.
        data = {"compiler/example/src/lib.rt": "driver.rt",
                "build/compiler/generated/src/lib.rt": "driver.rt",
                "build/compiler/cli/source-hash/src/lib.rt": "driver.rt"}
        units = []
        hashes = {}
        for path, name in data.items():
            dest = self.work / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(capture.HERE / name, dest)
            hashes[path] = hashlib.sha256(dest.read_bytes()).hexdigest()
            units.append({"name": "compiler_source" if "source-hash" in path else "example",
                          "source": path})
        expected = subprocess.check_output(
            ["bash", TREE / "bazel/hash_sources.sh", *list(data)[:2]], cwd=self.work, text=True)
        self.assertEqual(capture.compiler_id(units, hashes), expected)
        hashes[next(iter(data))] = "0" * 64
        self.assertNotEqual(capture.compiler_id(units, hashes), expected)

    def test_object_modes(self):
        self.assertEqual(compiler.object_args("quick"), ("--notes",))
        self.assertEqual(compiler.object_args("o3"), ("-O3", "--no-fallback", "--notes"))
        with self.assertRaises(ValueError):
            compiler.object_args("llvm")
        graph = {"core": [], "a": ["core"], "b": ["core"], "app": ["b", "a"]}
        self.assertEqual(compiler.transitive("app", graph), ["core", "b", "a"])

    @unittest.skipUnless(PREFIX and HANDOFF, "requires matching native rebuild and optimizer handoff")
    def test_native_install(self):
        root = self.work / "install"
        full = os.environ.get("RATTLE_FULL_OBJECTS") == "1"
        install.install(Path(PREFIX).resolve(), Path(HANDOFF).resolve(), root, full)
        report = json.loads((root / "optimizer.json").read_text())
        self.assertEqual(set(report["executions"]), {"quick", "o3"})
        self.assertFalse(report["hosted_cli"])
        self.assertFalse(report["proved"])
        if full:
            self.assertEqual(len(list((root / "full").glob("*.object"))), 218)
            self.assertIn("antt.shims", report["full_objects"])
            self.assertIn("rattle.imports", report["full_objects"])
        for mode in compiler.MODES:
            exe = self.work / mode
            compiler.compile_app(root, capture.MAC / "hello.crates", exe, mode)
            capture.handoff.check_hello(exe)


if __name__ == "__main__":
    unittest.main()
