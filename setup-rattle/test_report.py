# SPDX-License-Identifier: Apache-2.0
"""Exercise reporting without a compiler or a runner."""
import contextlib
import io
import os
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

from report import VERDICT, report


class Reports(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(tmp.name)
        self.project = Path('app.crates')
        self.project.write_text('app main.rt std\n')
        Path('main.rt').write_text('#[test]\nfn check_answer() {}\n')
        self.pass_build = (0, VERDICT)
        self.pass_test = (0, 'ok      app::check_answer\nignored app::later\n')

    def check(self, build, tests, status):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(report(self.project, build, tests, 'junit.xml'), status)
        self.assertIn('rattle-mac' if status else '', output.getvalue())
        return ET.parse('junit.xml').getroot(), output.getvalue()

    def test_pass(self):
        xml, msg = self.check(self.pass_build, self.pass_test, 0)
        self.assertEqual((xml.get('tests'), xml.get('skipped'), msg), ('3', '1', ''))

    def test_contract(self):
        failure = (1, f'error: bad promise\n --> {Path.cwd()}/main.rt:3:1')
        xml, message = self.check(failure, self.pass_test, 1)
        self.assertIn('::error file=main.rt,line=3::', message)
        self.assertIn('--prove', message)
        self.assertEqual(xml.get('failures'), '1')

    def test_assertion(self):
        failure = (1, 'FAILED  app::check_answer: panicked')
        xml, message = self.check(self.pass_build, failure, 1)
        self.assertIn('::error file=main.rt,line=2::', message)
        self.assertIn('rattle-mac test', message)
        self.assertEqual(xml.find('testcase/failure').get('message'), 'panicked')

    def test_incomplete(self):
        xml, message = self.check((0, 'missing verdict'), (0, 'ignored app::unused'), 1)
        self.assertNotIn(',line=', message)
        self.assertEqual(xml.get('failures'), '2')


if __name__ == '__main__':
    unittest.main()
