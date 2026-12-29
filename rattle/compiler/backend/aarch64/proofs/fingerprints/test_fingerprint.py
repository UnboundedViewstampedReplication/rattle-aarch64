#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""A theorem over a small library: a changed definition under an unchanged statement is refused by
name, and an edit that the statement does not reach changes nothing. Needs ANTT_CORE, the path of
antt-core."""
import os
from pathlib import Path
import tempfile
import unittest

import fingerprint

LIBRARY = '''data "M.Nat" : Type 0 where
  "zero" : "M.Nat"
  "succ" : "M.Nat" → "M.Nat"

data "M.Small" : "M.Nat" → Type 0 where
  "low" : "M.Small" "M.Nat".zero

"M.bound" : "M.Nat"
"M.bound" = "M.Nat".zero

"M.Fits" : Type 0
"M.Fits" = "M.Small" "M.bound"

"M.id" : "M.Fits" → "M.Fits"
"M.id" = λ x . x

"M.theorem" : "M.Fits" → "M.Fits"
"M.theorem" = λ x . "M.id" x
'''
ANTT_CORE = os.environ.get('ANTT_CORE')


@unittest.skipUnless(ANTT_CORE, 'set ANTT_CORE to the path of antt-core')
class Fingerprints(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.run_as('accept', LIBRARY, '--commit', '0000000', '--reason', 'first record')

    def run_as(self, command, library, *more):
        source = self.folder / 'm.core.antt'
        source.write_text(library, encoding='utf-8')
        text = self.folder / 'listing'
        text.write_text(fingerprint.listing(ANTT_CORE, 'M.theorem', [str(source)]),
                        encoding='utf-8')
        fingerprint.main([command, 'small', str(text), '--records', str(self.folder), *more])
        return fingerprint.fingerprints(text.read_text(encoding='utf-8'))

    def test_a_changed_definition_is_refused_by_name_until_reviewed(self):
        changed = LIBRARY.replace('"M.bound" = "M.Nat".zero',
                                  '"M.bound" = "M.Nat".succ "M.Nat".zero')
        before = self.run_as('check', LIBRARY)
        with self.assertRaises(SystemExit) as refused:
            self.run_as('check', changed)
        self.assertEqual(str(refused.exception).splitlines()[1:],
                         ['the definition "M.bound" changed'])
        after = self.run_as('accept', changed, '--commit', '0000001', '--reason',
                            'the bound is one now')
        self.assertEqual(after['statement'], before['statement'])
        self.run_as('check', changed)

    def test_an_edit_of_the_proof_changes_nothing(self):
        self.run_as('check', LIBRARY.replace('λ x . x', 'λ y . y'))
        self.run_as('check', LIBRARY + '\n"M.other" : "M.Nat"\n"M.other" = "M.Nat".zero\n')

    def test_a_changed_statement_is_refused(self):
        with self.assertRaises(SystemExit) as refused:
            self.run_as('check', LIBRARY.replace('"M.theorem" : "M.Fits" → "M.Fits"',
                                                 '"M.theorem" : "M.Fits" → "M.Small" "M.bound"'))
        self.assertIn('the statement differs', str(refused.exception))

    def test_a_difference_that_the_short_hashes_miss_is_refused(self):
        self.run_as('check', LIBRARY)
        listing = self.folder / 'listing'
        text = listing.read_text(encoding='utf-8')
        line = next(one for one in text.splitlines() if one.startswith('-- content hash of "M.bound"'))
        last = '0' if line[-1] != '0' else '1'
        listing.write_text(text.replace(line, line[:-1] + last), encoding='utf-8')
        with self.assertRaises(SystemExit) as refused:
            fingerprint.main(['check', 'small', str(listing), '--records', str(self.folder)])
        self.assertEqual(str(refused.exception).splitlines()[1:],
                         ['the SHA-256 of the whole listing differs, though no short hash does'])


if __name__ == '__main__':
    unittest.main()
