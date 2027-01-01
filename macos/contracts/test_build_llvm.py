# SPDX-License-Identifier: Apache-2.0
"""Exercise runtime behavior separately from kernel-gated publication."""
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import unittest

import build_llvm
from test_contracts import CORE, KERNEL_CASES, BROKEN, HERE, RELAY, translate


@unittest.skipUnless((platform.system(), platform.machine()) == ("Darwin", "arm64"),
                     "requires Apple Silicon")
class Native(unittest.TestCase):
    def test_lowering(self):
        for source in KERNEL_CASES:
            with self.subTest(source=source), tempfile.TemporaryDirectory() as work:
                parsed = translate.Parser(source).parse()
                exe, rows = build_llvm.exercise(parsed, Path(work))
                self.assertEqual(len(rows), 2**len(parsed.args))
                wrong = ["0"] * (len(parsed.args)-1) + ["10"]
                self.assertEqual(subprocess.run([exe, *wrong]).returncode, 2)

    def test_changed_claim_cannot_change_computation(self):
        def ir(source):
            return build_llvm.lower(translate.Parser(source).parse())
        self.assertEqual(ir(RELAY), ir(BROKEN))
        self.assertNotEqual(ir(RELAY), ir(RELAY.replace(b"!(!x)", b"!x")))

    @unittest.skipUnless(CORE, "requires native AnTT")
    def test_publication(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, out = Path(tmp)/"test.rt", Path(tmp)/"relay"
            command = [sys.executable, "-B", HERE/"build_llvm.py", source, "--checker", CORE, "-o", out]
            source.write_bytes(BROKEN)
            result = subprocess.run(command, capture_output=True, timeout=120)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn(b"IndexMismatch", result.stderr)
            self.assertFalse(out.exists())
            source.write_bytes(RELAY)
            subprocess.run(command, check=True, timeout=120)
            self.assertEqual(subprocess.check_output([out, "1", "0"]), b"1\n")
            self.assertEqual(subprocess.check_output([out, "0", "1"]), b"0\n")


if __name__ == "__main__":
    unittest.main()
