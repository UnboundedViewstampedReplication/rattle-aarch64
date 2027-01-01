# SPDX-License-Identifier: Apache-2.0
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from changes import delta


class Revisions(unittest.TestCase):
    def setUp(self):
        release = dict(pin={'version': '1'}, help={'run': 'run [--fast] {start,stop}'},
                       features={'proof': 'checks inputs'})
        self.old = dict(date='2027-01-01', ours=release, mpe=deepcopy(release),
                        host='arm64', sdk='27.3')
        self.new = deepcopy(self.old)
        self.new['date'] = '2027-01-02'
        self.new['ours']['pin']['version'] = '2'

    def diff(self):
        return delta(self.old, self.new, {'run --fast': ['F'], 'feature proof': ['F', 'P'],
                                         'run stop': ['S']}, ['F', 'S'])

    def test_release_number_alone(self):
        self.assertEqual(self.diff()['changes'], [])

    def test_scope_and_unmatched(self):
        self.new['mpe']['features']['proof'] = 'checks outputs too'
        self.new['mpe']['help']['run'] = 'run {start,stop,pause} --dry-run'
        result = self.diff()
        self.assertEqual(result['reopen'], ['F'])
        self.assertEqual(result['already_open'], ['P'])
        self.assertEqual([x['key'] for x in result['add']], ['run --dry-run', 'run pause'])

    def test_new_in_both(self):
        for port in ('mpe', 'ours'):
            self.new[port]['help']['run'] += ' [--new]'
        self.assertEqual(self.diff()['add'], [])

    def test_missing_is_unknown(self):
        self.new['ours']['help'].clear()
        with self.assertRaisesRegex(ValueError, 'missing observation'):
            self.diff()
        self.new['ours']['help']['run'] = '[absent]'
        self.assertEqual(self.diff()['reopen'], ['F', 'S'])

    def test_wording_requires_review_without_reopening(self):
        self.new['mpe']['help']['run'] += '\nUsage changed.'
        result = self.diff()
        self.assertEqual(result['review_help'], [['mpe', 'run']])
        self.assertEqual(result['reopen'], [])

    def test_keep_existing_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, data in [('old', self.old), ('new', self.new), ('links', {}), ('ids', [])]:
                (root / name).write_text(json.dumps(data))
            out = root / 'report'
            args = [sys.executable, Path(__file__).with_name('changes.py').resolve(), 'diff',
                    'old', 'new', 'links', 'ids', out]
            subprocess.run(args, cwd=root, check=True, capture_output=True)
            data = out.read_bytes()
            self.assertEqual(len(json.loads(data)['sha256']), 4)
            self.assertNotEqual(subprocess.run(args, cwd=root, capture_output=True).returncode, 0)
            self.assertEqual(data, out.read_bytes())


if __name__ == '__main__':
    unittest.main()
