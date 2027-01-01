# SPDX-License-Identifier: Apache-2.0
"""Shipping test: python3 -B macos/python/test_discovery.py --installed"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from rattle_py import _kit

HERE = Path(__file__).resolve().parent


class Discovery(unittest.TestCase):
    def test_missing_command(self):
        with patch.dict(os.environ, {"PATH": ""}), self.assertRaisesRegex(ValueError, "brew install"):
            _kit.discover()

    def test_explicit_driver_needs_a_prefix(self):
        import rattle_py
        with patch.dict(os.environ, {"RATTLE_PY_NATIVE": ""}):
            with self.assertRaisesRegex(ValueError, "explicit driver"):
                rattle_py.load(HERE / "scoreops.rt", driver="somewhere")

    @patch("platform.system", return_value="Darwin")
    @patch("platform.machine", return_value="arm64")
    def test_mixed_kit_refused(self, *unused):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            driver = path / "libexec/macos/bootstrap/build.py"
            driver.parent.mkdir(parents=True)
            driver.touch()
            binary = path / "bin/rattle-mac"
            binary.parent.mkdir()
            binary.write_text('#!/bin/sh\necho \'{"mixed": true}\'\nexit 2\n')
            binary.chmod(0o755)
            (path / "SOURCE").write_text("1" * 40)
            (path / "BUILDINFO.json").write_text(json.dumps(dict(
                arch="arm64", commands=["rattle-mac"], source="1" * 40, version="1")))
            with patch.dict(os.environ, {"PATH": str(binary.parent)}), self.assertRaisesRegex(
                    ValueError, "mixed"):
                _kit.discover()


def installed():
    """Only PATH from the user's shell is needed to locate the compiler."""
    with tempfile.TemporaryDirectory(prefix="rattle wheel ") as tmp:
        tmp = Path(tmp)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "RATTLE_", "VIRTUAL_ENV"))}

        def run(*args):
            subprocess.run(args, cwd=tmp, env=env, stdin=subprocess.DEVNULL, check=True)

        env["PYTHONDONTWRITEBYTECODE"] = "1"
        run(sys.executable, "-I", "-m", "venv", "venv")
        py = tmp / "venv/bin/python"
        run(py, "-I", "-m", "pip", "wheel", "--no-index", "--no-deps", "--no-build-isolation",
            "--no-cache-dir", HERE)
        artifact, = tmp.glob("rattle_arm64_py-*.whl")
        run(py, "-I", "-m", "pip", "install", "--no-index", "--no-deps", artifact)
        run(py, "-I", "-m", "rattle_py", "doctor")
        run(py, "-I", "-c", """
from pathlib import Path
import platform, rattle_py, sys
assert platform.machine() == "arm64"
assert Path(rattle_py.__file__).is_relative_to(sys.prefix)
with rattle_py.imports(Path(rattle_py.__file__).parent / "examples"):
    import scoreops
    result = scoreops.advance(7, 3)
    assert result == 10 and scoreops.accepted(result, True)
    print("advance(7, 3) =", result)
""")


if __name__ == "__main__":
    if sys.argv[1:] == ["--installed"]:
        installed()
    else:
        unittest.main()
