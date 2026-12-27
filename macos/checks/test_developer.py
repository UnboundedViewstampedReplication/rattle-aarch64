# SPDX-License-Identifier: Apache-2.0
"""Preflight only. No Rattle compiler runs and no native coverage IDs are awarded."""
from pathlib import Path
import platform
import shutil
import sqlite3
from contextlib import closing
import tempfile
import unittest

import developer
from test_live import ASM

# The real driver executes this substitute for every compiler step. The fixture
# emits the gate test's tiny JSON-printing image, varied by the edit in app.
STAND_IN = '''#!/usr/bin/env python3
from pathlib import Path
import sys
args = sys.argv
output = Path(args[args.index("--output") + 1])
if args[1] == "link":
    value = Path(args[-1]).read_text()
    output.write_text(IMAGE.replace('"42"', '"' + value + '"'))
else:
    text = Path(args[-1]).read_text()
    output.write_text("11" if "AWARD + 1" in text else "10")
'''.replace("IMAGE", repr(ASM))


class Preflight(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="check driver ")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()

    @unittest.skipUnless((platform.system(), platform.machine()) == ("Darwin", "arm64"),
                         "Apple Silicon required for signed fixtures")
    def test_driver_and_watcher_with_assembly_fixture(self):
        src = developer.project(self.work)
        prefix = self.work / "prefix"
        binary = prefix / "bin/rattle-bootstrap"
        binary.parent.mkdir(parents=True)
        binary.write_text(STAND_IN)
        binary.chmod(0o700)
        (prefix / "lib").mkdir()
        for name in developer.build.LIB_FILES:
            (prefix / "lib" / name).write_text(name)
        clean = developer.incremental(prefix, src, self.work)
        developer.recovery(prefix, src, self.work, clean)
        self.assertEqual(len(list(src.parent.rglob("*.rt"))), 2)
        self.assertFalse(list(src.parent.rglob("*.sqlite*")))

    def test_only_exact_baseline_function_counts(self):
        target = ("score::weighted_score", 0x4000, 16)
        decoys = [(name, 0x5000, 8) for name in (
            "weighted_score", "other::weighted_score", "score::sub::weighted_score",
            "score::weighted_score_extra", "score::weighted_score.thunk",
            "score::weighted_score.shortcut", "score::weighted_score#0123456789abcdef")]
        self.assertEqual(developer.score_symbol([*decoys, target]), target[0])
        for table in ([], [target, target], *([entry] for entry in decoys)):
            with self.subTest(table=table), self.assertRaisesRegex(ValueError, "score::weighted_score"):
                developer.score_symbol(table)

    def test_adjacent_database_and_output(self):
        src = developer.project(self.work)
        units = developer.build.cross.project(src)
        tool = self.work / "tool"
        tool.write_bytes(b"test")
        directory = self.work / "cache"

        def keys():
            with tempfile.TemporaryDirectory(dir=self.work) as tmp:
                cache = developer.build.Cache(directory, src, units, tool, self.work, [], Path(tmp))
                return [cache.key(*unit, []) for unit in units]

        original = keys()
        db = src.parent / "app/history.sqlite"
        with closing(sqlite3.connect(db)) as conn:
            conn.execute("CREATE TABLE edits(n INTEGER)")
            conn.commit()
            first = keys()
            conn.execute("INSERT INTO edits VALUES(1)")
            conn.commit()
        second = keys()
        self.assertEqual(original[0], second[0])
        self.assertEqual(len({original[1], first[1], second[1]}), 3)
        db.unlink()
        self.assertEqual(original, keys())
        (src.parent / "rates/program").write_bytes(b"product")
        self.assertTrue(all(x != y for x, y in zip(original, keys())))

    @unittest.skipUnless(shutil.which("rustc"), "requires rustc")
    def test_rust_reference(self):
        reference = developer.rust(self.work)
        for seed in (0, 7, 4294967295):
            developer.observation(reference, seed)


if __name__ == "__main__":
    unittest.main()
