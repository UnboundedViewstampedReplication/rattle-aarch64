# SPDX-License-Identifier: Apache-2.0
"""Exercise the server comparison with synthetic process recordings."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import signal
import tempfile
import unittest

import compare


class Comparison(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "results.json"
        kinds = ["ordinary"] * 150 + ["abort"] * 6 + ["unwind"]
        status = {"ordinary": 50, "abort": -signal.SIGILL, "unwind": 0}
        self.rows = [dict(name=f"server::{i}", id=f"{i:016x}", kind=kind, status=status[kind],
                          engine="rustc" if kind == "unwind" else "rattle",
                          stdout="", stderr="", timeout=False, missing=False)
                     for i, kind in enumerate(kinds)]
        self.path.write_text(json.dumps(self.rows))
        self.x86 = compare.load(self.path)
        self.arm = compare.load(self.path)

    def check(self, *failures):
        with redirect_stdout(io.StringIO()) as log:
            self.assertCountEqual(compare.compare(self.x86, self.arm), failures)
        return log.getvalue()

    def test_one_byte(self):
        self.check()
        for field in ("stdout", "stderr"):
            with self.subTest(field=field):
                self.arm["server::0"][field] = b"\xff"
                self.check("server::0")
                self.arm["server::0"][field] = b""

    def test_matching_failures_and_signal_lookalike(self):
        for side in (self.x86, self.arm):
            side["server::0"]["status"] = 0
            side["server::1"].update(status=None, timeout=True)
        self.arm["server::150"]["status"] = 128 + signal.SIGILL
        self.check("server::0", "server::1", "server::150")

    def test_omitted_case(self):
        self.path.write_text(json.dumps(self.rows[:-1]))
        with self.assertRaisesRegex(ValueError, "full inventory"):
            compare.load(self.path)

    def test_rustc_timing_is_reported_but_the_test_must_run(self):
        self.x86["server::156"]["stdout"] = b"finished in 0.01s\n"
        self.arm["server::156"]["stdout"] = b"finished in 0.02s\n"
        self.assertIn("0.02s", self.check())
        self.arm["server::156"]["missing"] = True
        self.check("server::156")


if __name__ == "__main__":
    unittest.main()
