#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise the comparison protocol without requiring either compiler."""
from pathlib import Path
import tempfile
import unittest

from compare import compare, HERE


class Comparison(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.ours = self.driver("one", "Program MIR checked.")
        self.app = HERE / "fixtures/app.crates"

    def driver(self, name, log, answer=10, status=0):
        command = self.root / name
        command.write_text(f"""#!/bin/sh
set -eu
test -s "$1"
test ! -e private
touch private
echo '{log}' >&2
[ {status} = 0 ] || exit {status}
shift
if [ "$1" = --prove ]; then shift; fi
[ "$1" = -o ]
printf '#!/bin/sh\\necho {answer}\\n' > "$2"
chmod +x "$2"
""")
        command.chmod(0o755)
        return command

    def test_equal_output_separate_proof(self):
        peer = self.driver("two", "rattle-mac: route: plain")
        result = compare(self.app, self.ours, peer, False)
        self.assertTrue(result["same_outputs_and_exit"])
        self.assertEqual(result["results"]["ours"]["proof"], "MIR checked")
        self.assertEqual(result["results"]["mpe"]["proof"], "none (documented default)")
        self.assertEqual(result["results"]["mpe"]["run"]["stdout"], "10\n")

    def test_different_output_and_missing_verdict(self):
        result = compare(self.app, self.ours, self.driver("two", "", 11), True)
        self.assertFalse(result["same_outputs_and_exit"])
        self.assertEqual(result["results"]["mpe"]["proof"], "unconfirmed")

    def test_proof_failure_and_unsupported_are_distinct(self):
        for log, expected in [("rattle-prove: error: no input", "proof step failed"),
                              ("unknown option --prove", "unsupported"),
                              ("missing SDK", "unknown")]:
            with self.subTest(log=log):
                result = compare(self.app, self.ours, self.driver("two", log, status=2), True)
                self.assertIsNone(result["same_outputs_and_exit"])
                self.assertEqual(result["results"]["mpe"]["proof"], expected)
                self.assertIsNone(result["results"]["mpe"]["build_seconds"])

    def test_same_installation(self):
        alias = self.root / "alias"
        alias.symlink_to(self.ours)
        with self.assertRaisesRegex(ValueError, "same driver"):
            compare(self.app, self.ours, alias, False)


if __name__ == "__main__":
    unittest.main()
