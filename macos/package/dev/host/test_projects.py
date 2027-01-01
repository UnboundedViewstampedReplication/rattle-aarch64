# SPDX-License-Identifier: Apache-2.0
"""Check crate-local AnTT names and compiler arguments without running a compiler."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[3])]
import proof


class ProjectProofs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def file(self, name):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        return path

    def test_crate_arguments(self):
        self.file("logic/hashes")
        crates = [("helper", self.file("helper/src/lib.rt"), ()),
                  ("app", self.file("app/main.rt"), ("helper",))]
        helper = self.file("helper/specs/Lib.antt")
        app = self.file("app/specs/Lib.antt")
        term = self.file("app/proofs/Lib.antt")
        calls = {}

        def run(args, *, cwd, **kwargs):
            calls[args[1], args[args.index("--crate-name") + 1]] = args
            (cwd / args[args.index("--output") + 1]).write_bytes(b"checked")

        def values(action, name, flag):
            args = calls[action, name]
            return [args[i + 1] for i, word in enumerate(args) if word == flag]

        with patch.object(proof.subprocess, "run", run):
            proof.verify("rattle", self.root, crates, self.root)
        self.assertEqual(values("contracts", "helper", "--antt"), [f"Lib.antt={helper}"])
        self.assertEqual(values("theorem", "helper", "--antt"),
                         [f"Lib.antt={self.root}/host/Lib.antt"])
        self.assertEqual(values("theorem", "app", "--spec"), [f"Lib.antt={app}"])
        self.assertEqual(values("theorem", "app", "--antt"), [f"Lib.antt={term}"])

    def test_nested_names(self):
        lemma = self.file("lemmas/Num/Add.antt")
        impl = self.file("proofs/Impls/Add.antt")
        crates = [("app", self.file("src/main.rt"), ())]
        specs, proofs = proof.project_files(crates)["app"]
        self.assertEqual(specs, {"Lemmas/Num/Add.antt": lemma, "../proofs/Impls/Add.antt": impl})
        self.assertEqual(proofs, {"Impls/Add.antt": impl})

    def test_duplicate_spec(self):
        self.file("lemmas/Add.antt")
        self.file("specs/Lemmas/Add.antt")
        with self.assertRaisesRegex(ValueError, "duplicate specification"):
            proof.project_files([("app", self.file("main.rt"), ())])

    def test_shared_directory(self):
        crates = [("helper", self.file("lib.rt"), ()), ("app", self.file("main.rt"), ("helper",))]
        self.assertEqual(proof.project_files(crates), {})
        self.file("proofs/Lib.antt")
        with self.assertRaisesRegex(ValueError, "share proof files"):
            proof.project_files(crates)


if __name__ == "__main__":
    unittest.main()
