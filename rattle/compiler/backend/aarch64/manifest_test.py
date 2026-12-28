# SPDX-License-Identifier: Apache-2.0
"""manifest.py on a small made-up action graph: what it records and what it refuses."""
from pathlib import Path
import tempfile
import unittest

import manifest

PROVED = "compiler/backend/aarch64/build/src/lib.rt"
OTHER = "compiler/base/src/lib.rt"


def graph(actions):
    fragments, artifacts, sets, out = [], [], [], []
    for number, (step, crate, files, *more) in enumerate(actions, 1):
        ids = []
        for file in files:
            fragments.append({"id": len(fragments) + 1, "label": file})
            artifacts.append({"id": len(artifacts) + 1, "pathFragmentId": len(fragments)})
            ids.append(len(artifacts))
        sets.append({"id": number, "directArtifactIds": ids})
        out.append({"mnemonic": "Rattle" + step.title(), "inputDepSetIds": [number],
                    "arguments": ["rattle", step, "--crate-name", crate, *more]})
    return {"pathFragments": fragments, "artifacts": artifacts, "depSetOfFiles": sets,
            "actions": out}


class Manifest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for file in (PROVED, OTHER, "view/lib.rt", "rattle"):
            (self.root / file).parent.mkdir(parents=True, exist_ok=True)
            (self.root / file).write_text(f"fn {Path(file).stem}() {{}} // {file == OTHER}\n")
        self.query = graph([("theorem", "backend", ["view/lib.rt"]),
                            ("object", "backend", [PROVED], "-O3", "--whole-program"),
                            ("object", "base", [OTHER])])

    def record(self):
        return manifest.manifest(self.query, self.root, self.root / "rattle")

    def check(self, record):
        manifest.check(record, self.root, self.root / "rattle")

    def test_records_sources_exclusions_and_configuration(self):
        record = self.record()
        self.assertEqual(record["replacements"], [PROVED])
        self.assertEqual(record["exclusions"]["crates without a proof step"], ["base"])
        self.assertEqual(record["compiler"]["flags"], ["--whole-program", "-O3"])
        self.check(record)

    def test_refuses_a_changed_replacement(self):
        record = self.record()
        (self.root / PROVED).write_text("fn other() {}\n")
        with self.assertRaisesRegex(ValueError, "changed: " + PROVED):
            self.check(record)
        with self.assertRaisesRegex(ValueError, "no proof step read"):
            self.record()

    def test_refuses_a_missing_replacement(self):
        record = self.record()
        (self.root / PROVED).unlink()
        with self.assertRaisesRegex(ValueError, "missing: " + PROVED):
            self.check(record)

    def test_refuses_a_build_without_replacements(self):
        self.query = graph([("theorem", "base", [OTHER]), ("object", "base", [OTHER])])
        with self.assertRaisesRegex(ValueError, "no AArch64 replacement"):
            self.record()


if __name__ == "__main__":
    unittest.main()
