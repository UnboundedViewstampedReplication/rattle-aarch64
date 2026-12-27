# SPDX-License-Identifier: Apache-2.0
"""Exercise the fixed coverage denominator and its evidence joins."""
from pathlib import Path
import tempfile
import unittest

import status


class Ledger(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.matrix, self.results = [self.root / name for name in status.FIELDS]
        self.matrix.write_bytes((status.HERE / self.matrix.name).read_bytes())
        self.results.write_bytes((status.HERE / self.results.name).read_bytes())

    def test_partition(self):
        report = status.report(self.root)
        self.assertEqual(len(report["open"]) + report["recorded"], 87)
        self.assertEqual(report["one_install"] + report["original"], report["recorded"])
        self.assertEqual(sum(r["area"] == "One install" for r in report["checks"]), 7)
        for check in report["checks"]:
            self.assertEqual(check["id"] in report["open"], check["evidence"] is None)
        self.results.write_text(self.results.read_text().splitlines()[0] + "\n")
        self.assertEqual(len(status.report(self.root)["open"]), 87)

    def test_duplicate_missing_or_bad_evidence(self):
        header, row, *_ = self.results.read_text().splitlines()
        for bad in (row, row.replace("port", "external"), "I03\tport\t \tplaceholder",
                    row+"\tmore", row.replace(row[:3], "D99")):
            self.results.write_text(f"{header}\n{row}\n{bad}\n")
            with self.assertRaises(ValueError):
                status.report(self.root)

    def test_relabel_and_remove(self):
        source = self.matrix.read_text()
        for wrong in (source.replace("Distribution", "Native", 1),
                      "\n".join(source.splitlines()[:-1]), source.replace("D01", "L01")):
            self.matrix.write_text(wrong)
            with self.assertRaises(ValueError):
                status.report(self.root)


if __name__ == "__main__":
    unittest.main()
