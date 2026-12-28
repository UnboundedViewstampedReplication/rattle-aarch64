# SPDX-License-Identifier: Apache-2.0
"""manifest.py on a small made-up action graph: what it records and what it refuses."""
from pathlib import Path
import tempfile
import unittest

import manifest

PROVED = "compiler/backend/aarch64/build/src/lib.rt"
OTHER = "compiler/base/src/lib.rt"


def graph(asked, steps, idle=()):
    """The query's answer for `asked`, an action (label, mnemonic) that needs all of `steps` and none
    of `idle`. A step is its name, its label, its files and more words."""
    fragments, artifacts, sets, out, targets = [], [], [], [], []

    def add(label, mnemonic, files, words):
        ids = []
        for file in files:
            fragments.append({"id": len(fragments) + 1, "label": file})
            artifacts.append({"id": len(artifacts) + 1, "pathFragmentId": len(fragments)})
            ids.append(len(artifacts))
        fragments.append({"id": len(fragments) + 1, "label": f"made{len(out)}"})
        artifacts.append({"id": len(artifacts) + 1, "pathFragmentId": len(fragments)})
        targets.append({"id": len(targets) + 1, "label": label})
        sets.append({"id": len(sets) + 1, "directArtifactIds": ids})
        out.append({"mnemonic": mnemonic, "inputDepSetIds": [len(sets)], "arguments": words,
                    "targetId": len(targets), "outputIds": [len(artifacts)]})
        return len(artifacts)

    made = []
    for step, label, files, *more in [*steps, *idle]:
        words = ["rattle", step, "--crate-name", label.split(":")[1], *more]
        made.append(add(label, "Rattle" + step.title(), files, words))
    add(*asked, [], [])
    sets[-1]["directArtifactIds"] = made[:len(steps)]
    return {"pathFragments": fragments, "artifacts": artifacts, "depSetOfFiles": sets,
            "actions": out, "targets": targets}


BACKEND, BASE = "//backend:backend", "//base:base"
BUILT, TESTED = (manifest.COMPILER, "RattleLink"), ("//backend:test", "TestRunner")


class Manifest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for file in (PROVED, OTHER, "view/lib.rt", "rattle"):
            (self.root / file).parent.mkdir(parents=True, exist_ok=True)
            (self.root / file).write_text(f"fn {Path(file).stem}() {{}} // {file == OTHER}\n")
        self.built = graph(BUILT, [("object", BACKEND, [PROVED], "-O3", "--whole-program"),
                                   ("object", BASE, [OTHER])])
        self.tested = graph(TESTED, [("theorem", "//proofs:backend", ["view/lib.rt"])])

    def record(self):
        return manifest.manifest(self.built, self.tested, self.root, self.root / "rattle")

    def check(self, record):
        manifest.check(record, self.root, self.root / "rattle")

    def test_records_sources_exclusions_and_configuration(self):
        record = self.record()
        self.assertEqual(record["replacements"], [PROVED])
        self.assertEqual(record["crates"][BACKEND]["proved by"], ["//proofs:backend"])
        self.assertEqual(record["exclusions"]["crates that none of these proofs covers"], [BASE])
        self.assertEqual(record["exclusions"]["replacements that none of these proofs covers"], [])
        self.assertEqual(record["compiler"]["flags"], ["--whole-program", "-O3"])
        self.check(record)

    def test_a_proof_step_that_no_test_needs_covers_nothing(self):
        self.tested = graph(TESTED, [("theorem", "//proofs:base", [OTHER])],
                            idle=[("theorem", "//proofs:backend", ["view/lib.rt"])])
        record = self.record()
        self.assertEqual(record["exclusions"]["crates that none of these proofs covers"], [BACKEND])
        self.assertEqual(record["exclusions"]["replacements that none of these proofs covers"],
                         [PROVED])

    def test_refuses_a_changed_replacement(self):
        record = self.record()
        (self.root / PROVED).write_text("fn other() {}\n")
        with self.assertRaisesRegex(ValueError, "changed: " + PROVED):
            self.check(record)

    def test_refuses_a_crate_that_its_proof_read_differently(self):
        self.tested = graph(TESTED, [("theorem", BACKEND, [OTHER])])
        with self.assertRaisesRegex(ValueError, "no proof step read"):
            self.record()

    def test_refuses_a_missing_replacement(self):
        record = self.record()
        (self.root / PROVED).unlink()
        with self.assertRaisesRegex(ValueError, "missing: " + PROVED):
            self.check(record)

    def test_refuses_a_build_without_replacements(self):
        self.built = graph(BUILT, [("object", BASE, [OTHER])])
        self.tested = graph(TESTED, [("theorem", BASE, [OTHER])])
        with self.assertRaisesRegex(ValueError, "no AArch64 replacement"):
            self.record()


if __name__ == "__main__":
    unittest.main()
