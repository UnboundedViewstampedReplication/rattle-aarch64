#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Swap system call numbers and check that check.py fails.

Each number of each table changes places in turn with the next one that differs from it.
"""
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check


def read(path):
    return (check.ROOT / path).read_text(encoding="utf-8")


def swaps(text, pattern):
    """The text with two numbers exchanged, for each number that group 1 of the pattern finds."""
    spans = [found.span(1) for found in re.finditer(pattern, text, re.M)]
    for at, (start, end) in enumerate(spans):
        later = [span for span in spans[at + 1:] + spans[:at] if text[slice(*span)] != text[start:end]]
        (a, b), (c, d) = sorted([(start, end), later[0]])
        yield text[:a] + text[c:d] + text[b:c] + text[a:b] + text[d:]


class Swapped(unittest.TestCase):
    headers = check.Headers(read(check.HEADERS))

    def refused(self, path, pattern, count, problems):
        """Each swap in this file gives a problem, and the file as it is gives none."""
        text = read(path)
        self.assertEqual(problems(text), [])
        changed = list(swaps(text, pattern))
        self.assertEqual(len(changed), count)
        for other in changed:
            self.assertGreaterEqual(len(problems(other)), 1)

    def test_runtime_rows(self):
        x86 = read(check.X86_ROWS)
        self.refused(check.ROWS, r'^    \("\w+", (\d+), \d+, \w+\),$', 301,
                     lambda text: check.runtime(text, x86, self.headers)[0])

    def test_x86_rows(self):
        rows = read(check.ROWS)
        self.refused(check.X86_ROWS, r'^    \("\w+", (\d+), \d+\),$', 301,
                     lambda text: check.runtime(rows, text, self.headers)[0])

    def test_runtime_constants(self):
        self.refused(check.CONSTANTS, r"const SYS_\w+: u16 = (\d+);", 15,
                     lambda text: check.constants(text, self.headers)[0])

    def test_labels(self):
        texts = {path: read(path) for path in check.LABELS}
        forms = read(check.FORMS)
        for path, count in zip(check.LABELS, (7, 6, 6, 4)):
            self.refused(path, r"const \w+_ROW: u16 = (\d+);", count, lambda text: check.labels(
                [text if other == path else texts[other] for other in texts], forms, self.headers)[0])
        self.refused(check.FORMS, r"^        (\d+)$", 16,
                     lambda text: check.labels(texts.values(), text, self.headers)[0])

    def test_first_compiler(self):
        x86 = read(check.X86_ROWS)
        self.refused(check.STAGE0, r"\(some (\d+)\)", 194,
                     lambda text: check.stage0(text, x86, self.headers)[0])
        self.refused(check.STAGE0, r"\(eqb n (\d+)\)", 194,
                     lambda text: check.stage0(text, x86, self.headers)[0])
        self.refused(check.STAGE0_RUNTIME, r"\bcalls (\d+)\b", 18,
                     lambda text: check.stage0_runtime(text, self.headers)[0])

    def test_proof_pairs(self):
        self.refused(check.PAIRS, r"\((\d+), \d+\)", 449, lambda text: check.pairs(text, self.headers)[0])

    def test_model(self):
        base, patch = read(check.X86_MODEL), read(check.MODEL)
        # The numbers above 2^32 are arbitrary: they stand for the calls that AArch64 lacks.
        self.refused(check.MODEL, r"^\+  \((\d{1,9}), \w+\),$", 249,
                     lambda text: check.model(base, text, self.headers)[0])
        self.refused(check.X86_MODEL, r"^  \((\d+), \w+\),$", 320,
                     lambda text: check.model(text, patch, self.headers)[0])
        self.refused(check.NEWER, r"^\w+ (\d+)$", 8, lambda text: check.newer(text, self.headers)[0])

    def test_command_names_read_and_write(self):
        paths = [check.HEADERS, check.ROWS, check.X86_ROWS, check.CONSTANTS, *check.LABELS, check.FORMS,
                 check.STAGE0, check.STAGE0_RUNTIME, check.PAIRS, check.X86_MODEL, check.MODEL, check.NEWER]
        with TemporaryDirectory() as copy:
            for path in paths:
                (Path(copy) / path).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(check.ROOT / path, Path(copy) / path)
            run = [sys.executable, "-IB", check.__file__, "--root", copy]
            self.assertEqual(subprocess.run(run, capture_output=True).returncode, 0)
            rows = Path(copy) / check.ROWS
            text = rows.read_text(encoding="utf-8")
            swapped = text.replace('("read", 63,', '("read", 64,').replace('("write", 64,', '("write", 63,')
            self.assertNotEqual(swapped, text)
            rows.write_text(swapped, encoding="utf-8")
            result = subprocess.run(run, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn("row read: 64, and the headers have 63 for read", result.stderr)
            self.assertIn("row write: 63, and the headers have 64 for write", result.stderr)


if __name__ == "__main__":
    unittest.main()
