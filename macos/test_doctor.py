# SPDX-License-Identifier: Apache-2.0
"""Exercise runtime tool discovery without executing a compiler."""
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import unittest

TOOL = Path(__file__).resolve().with_name("doctor.py")


@unittest.skipUnless((platform.system(), platform.machine()) == ("Darwin", "arm64"),
                     "requires Apple Silicon")
class Discovery(unittest.TestCase):
    def run_tool(self, **overrides):
        env = {k: v for k, v in os.environ.items() if not k.startswith("RATTLE_") and k != "SDKROOT"}
        env.update(overrides)
        with tempfile.TemporaryDirectory(prefix="no checkout here ") as temp:
            return subprocess.run([sys.executable, "-B", TOOL], cwd=temp, env=env,
                                  timeout=120, capture_output=True, text=True)

    def test_auto(self):
        result = self.run_tool()
        self.assertEqual(result.returncode, 0, result.stderr)
        details = json.loads(result.stdout)
        self.assertEqual(details["runtime_probe"], "passed")
        self.assertNotIn("compiler", details)
        self.assertEqual(details["linker"], "lld" if platform.mac_ver()[0].startswith("15.") else "apple")
        for key in ("driver", "codesign", "clang"):
            self.assertTrue(os.access(details[key], os.X_OK))
        self.assertTrue((Path(details["sdk"]) / "usr/lib/libSystem.tbd").is_file())

    def test_lld(self):
        result = self.run_tool(RATTLE_LINKER="lld")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["runtime_probe"], "passed")

    def test_wrong_override(self):
        result = self.run_tool(RATTLE_LINKER="lld", RATTLE_LLD="/no/rattle/linker")
        self.assertEqual(result.returncode, 1)
        self.assertFalse(result.stdout)
        self.assertIn("missing executable for driver", result.stderr)


if __name__ == "__main__":
    unittest.main()
