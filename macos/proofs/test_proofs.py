# SPDX-License-Identifier: Apache-2.0
"""Unit checks use release sources. Integration checks require real checker inputs."""
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import unittest

import handoff
import install
import replay

ROOT = Path(os.environ.get("RATTLE_PROOF_ROOT", install.ROOT)).resolve()
CORE = os.environ.get("RATTLE_CORE")
BUNDLE = os.environ.get("RATTLE_CAT_BUNDLE")
EXPECTED = os.environ.get("RATTLE_BUNDLE_SHA256")


class Proofs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.source = (ROOT / handoff.INSTANCE).read_text()

    def test_pinned_claim_and_negative(self):
        self.assertEqual(install.digest(ROOT / handoff.INSTANCE), handoff.PIN)
        (crates, main), wrong = replay.control(self.source)
        self.assertEqual(len(crates), 14)
        self.assertEqual(main, "12030360571016714414")
        self.assertEqual(wrong, self.source.replace(main, str(int(main) + 1), 1))
        self.assertEqual(wrong.splitlines()[-1], self.source.splitlines()[-1])
        self.assertIn('"Rattle-cat-contracts.main-guarantee"', wrong)
        self.assertIn('"RattleLanguage.Target.aarch64"', wrong)

    def test_malformed_claims(self):
        line = self.source.splitlines()[2]
        with self.assertRaises(ValueError):
            replay.claim(line + r" \nat 1")
        with self.assertRaises(ValueError):
            replay.control(self.source + self.source)
        with self.assertRaises(ValueError):
            replay.claim(r"arbitrary \nat 42")

    def test_no_partial_success(self):
        asked, _ = replay.control(self.source)
        for text in ("", "passed", self.source, "checked: 1 item\npassed",
                     self.source + "checked: 1 item\npassed"):
            with self.assertRaises(ValueError):
                replay.accepted(0, text, asked)

    def test_no_wrong_reason(self):
        diagnostic = '"Instance.theorem": 2:1: TypeMismatch: example'
        for status, text in [(3, diagnostic), (2, diagnostic), (1, "failed"),
                             (1, diagnostic.replace("TypeMismatch", "Parse")),
                             (1, diagnostic.replace("Instance", "Other")),
                             (1, diagnostic + "\npassed\n"), (-9, "")]:
            with self.assertRaises(ValueError):
                install.rejected(status, text, "Instance.theorem")

    def test_driver_order(self):
        driver = ["compiler/backend_logic", "bazel/checked_linux_logic",
                  "compiler/backend/aarch64/proofs/cat/a64_cat.theorem.cache"]
        order = handoff.order(driver)
        self.assertEqual(order[:3], ["cat/bazel/checked_linux_logic",
                                    "drv/compiler/backend_logic", "drv/compiler/front_logic"])
        self.assertEqual(len(order), 20)
        self.assertEqual(order[-1], "drv/" + driver[-1])
        self.assertEqual(order[-2], "cat/tests/programs/cat/cat.baseline.verdict.cache")
        for extra in ("", "../x.cache", "/tmp/file.cache", driver[-1], "a//b.cache"):
            with self.assertRaises(ValueError):
                handoff.order(driver + [extra])

    def test_no_symlinks_or_untrusted_manifest(self):
        path = self.work / handoff.MANIFEST
        path.write_text("{}")
        with self.assertRaisesRegex(ValueError, "identifier"):
            handoff.verify(self.work, ROOT, "0" * 64)
        (self.work / "other").symlink_to(path)
        with self.assertRaisesRegex(ValueError, "symlink"):
            handoff.verify(self.work, ROOT, install.digest(path))

    def test_translation_keeps_assembly_function(self):
        replay.translator_sources(ROOT, self.work)
        module = (self.work / "macos.rt").read_bytes()
        original = (ROOT / "rattle/compiler/cli/src/macos.rt").read_bytes()
        self.assertTrue(original.startswith(module))
        self.assertIn(b"pub fn assembly", module)
        self.assertNotIn(b"crate::disk", module)
        sources = handoff.sources(ROOT)
        self.assertEqual(sources[str(handoff.INSTANCE)], handoff.PIN)
        self.assertIn("rattle/tests/programs/cat/src/main.rt", sources)

    def test_cache_integrity_and_no_promotion(self):
        checker = ROOT / "antt/Cargo.lock"
        k = replay.key(checker, "first")
        self.assertNotEqual(k, replay.key(checker, "second"))
        path = self.work / "record"
        runs = [[1, "failed"], [3, "resource limit"]]
        replay.save_receipt(path, k, runs)
        self.assertEqual(replay.read_receipt(path, k), runs)
        with self.assertRaises(ValueError):
            replay.read_receipt(path, "other")
        path.write_text(path.read_text().replace("failed", "altered"))
        with self.assertRaises(ValueError):
            replay.read_receipt(path, k)

    @unittest.skipUnless(platform.system() == "Darwin" and platform.machine() == "arm64"
                         and shutil.which("clang"), "Apple Silicon with clang required")
    def test_native_success_without_evidence_fails(self):
        # A successful process exit by itself must never authorize publication.
        tool = self.work / "noop"
        subprocess.run(["clang", "-arch", "arm64", "-x", "c", "-", "-o", tool],
                       input=b"int main(void) { return 0; }", check=True)
        with self.assertRaisesRegex(ValueError, "postcondition"):
            install.smoke(tool, self.work)

    @unittest.skipUnless(CORE, "set RATTLE_CORE to a native antt-core")
    def test_actual_control(self):
        install.smoke(Path(CORE).resolve(), self.work)

    @unittest.skipUnless(CORE and BUNDLE and EXPECTED, "requires real cat caches and trusted digest")
    def test_actual_replay(self):
        args = (ROOT, Path(BUNDLE).resolve(), EXPECTED, Path(CORE).resolve(), self.work / "cache")
        fresh = replay.replay(*args)
        self.assertEqual(fresh["evidence"], "fresh native check")
        cached = replay.replay(*args)
        self.assertEqual(cached["evidence"], "reused private receipt")
        self.assertEqual(cached["receipt_key"], fresh["receipt_key"])
        if os.environ.get("RATTLE_NATIVE_PREFIX"):
            result = replay.link(*args[:3], Path(os.environ["RATTLE_NATIVE_PREFIX"]),
                                 self.work / "cat")
            self.assertEqual(result["binary_copy"], "passed")
            self.assertFalse(result["mach_o_proved"])


if __name__ == "__main__":
    unittest.main()
