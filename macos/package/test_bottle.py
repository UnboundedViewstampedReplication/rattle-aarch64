# SPDX-License-Identifier: Apache-2.0
"""Check local bottle prerequisites. Only bottle.py tests a complete real compiler install."""
import os
from pathlib import Path
import platform
import shutil
import tempfile
import unittest
from unittest.mock import patch

import bottle
import formula
import install
import lifecycle
import test_package


class Guards(unittest.TestCase):
    def test_isolate_engine_from_writable_temp(self):
        for path in ("/private/tmp", "/tmp", "/private/var/tmp"):
            with self.subTest(path=path), patch.dict(os.environ, RUNNER_TEMP=path):
                with self.assertRaisesRegex(ValueError, "RUNNER_TEMP"):
                    lifecycle.prefix_parent()
        with patch.dict(os.environ, RUNNER_TEMP=str(Path.home())):
            self.assertEqual(lifecycle.prefix_parent(), Path.home().resolve())

    def test_require_exact_archive_and_filename(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "test.tar.gz"
            archive.write_bytes(b"first")
            sha = install.digest(archive)
            sidecar = archive.with_name(archive.name + ".sha256")
            sidecar.write_text(f"{sha}  wrong.tar.gz\n")
            with self.assertRaises(ValueError):
                bottle.expected(archive)
            sidecar.write_text(f"{sha}  test.tar.gz\n")
            self.assertEqual(bottle.expected(archive), sha)
            archive.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                bottle.expected(archive)

    def test_reject_source_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            keg = root / "Cellar" / formula.NAME / "0.1.0"
            keg.mkdir(parents=True)
            (keg / "INSTALL_RECEIPT.json").write_text('{"poured_from_bottle":false}')
            with self.assertRaisesRegex(ValueError, "did not pour"):
                bottle.verify_pour(root, "0.1.0", root)


@unittest.skipUnless((platform.system(), platform.machine()) == ("Darwin", "arm64"),
                     "requires the existing Apple Silicon Mach-O fixture")
class LocalFormula(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_package.PackageTests.setUpClass()
        cls.addClassCleanup(test_package.PackageTests.doClassCleanups)
        cls.archive = test_package.PackageTests.archive
        cls.sha = test_package.PackageTests.sha

    def test_formula_is_relocatable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = bottle.staging_formula(root, self.archive, "0.1.0", self.sha)
            text = path.read_text()
            self.assertNotIn(str(root), text)
            self.assertNotIn(str(self.archive), text)
            self.assertIn('url "file://#{HOMEBREW_REPOSITORY}/', text)
            self.assertIn(f'sha256 "{self.sha}"', text)
            self.assertEqual(install.digest(root / bottle.PAYLOAD), self.sha)

    def test_plain_archive_is_not_a_bottle(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rattle-arm64--0.1.0.arm64_sequoia.bottle.tar.gz"
            shutil.copyfile(self.archive, path)
            with self.assertRaisesRegex(ValueError, "receipt"):
                bottle.check_bottle(path, "0.1.0", Path("rattle-arm64.rb"))

    @unittest.skipUnless(os.environ.get("RATTLE_TEST_HOMEBREW") == "1",
                         "set RATTLE_TEST_HOMEBREW=1 for disposable Homebrew formula checks")
    def test_formula_in_brew(self):
        with tempfile.TemporaryDirectory(dir="/private/tmp", prefix="rat-test-") as tmp:
            root, brew = lifecycle.brew_copy(Path(tmp).resolve())
            target = bottle.staging_formula(root, self.archive, "0.1.0", self.sha)
            # Trust only the just generated fixture inside this disposable Homebrew.
            brew("trust", "--formula", lifecycle.TAPPED_NAME)
            brew("ruby", "-e", """
require "formulary"
f = Formulary.from_path(Pathname(ARGV.fetch(0)))
raise unless f.test_defined? && f.stable.checksum.to_s == ARGV.fetch(1)
raise unless f.stable.url.to_s == ARGV.fetch(2)
raise unless f.tap && f.tap.installed?
""", target, self.sha, (root / bottle.PAYLOAD).as_uri())
            brew("fetch", lifecycle.TAPPED_NAME)


if __name__ == "__main__":
    unittest.main()
