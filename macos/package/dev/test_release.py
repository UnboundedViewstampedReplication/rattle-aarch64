#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Tests of parts.py, tap_formula.py and one_source.py on small made-up files, and of the pages that
first_hour.py reads. No Homebrew, no network.

  python3 -B test_release.py               the tests that need only this checkout (macos/ci.sh)
  python3 -B test_release.py --published   write the published 0.3.2 formula again; a release step

--published reads the three commits that hold the files of 0.3.2 and fails where they are not fetched. They are
public tags, 59 MB:

    git fetch --depth 1 origin tag archive/2026-12-27/preview/macos-arm64-0.2.0 \\
        tag archive/2026-12-27/preview/macos-arm64-0.3.0 tag packages/macos-arm64-0.3.2
"""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest

import first_hour
import one_source
import parts
import resources
import tap_formula

REPO = Path(__file__).resolve().parents[3]
NAME = "rattle-host-1.2.0.tar.xz"
# The formula of 0.3.2 as published: its inputs and the SHA-256 of the file in the tap.
PUBLISHED = ("0.3.2", "413d91d2cd668ee17446b78d2d7be0aca1e7ccfa:rattle-tahoe-0.2.0.tar.gz",
             "394e513e02d7b049615cc5d08c476687fab1ae51:rattle-host-0.3.0.tar.xz",
             "ac98ec749e32a595f522115b27f6163ac27e7e6f:rattle-driver-0.3.2.tar.gz")
PUBLISHED_SHA = "f87150e2372647e8f83d5f823d0fb28ad232f7e6021df4058c02cd411e16abea"


class Parts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.archive = self.root / NAME
        self.archive.write_bytes(bytes(range(256)) * 5)
        self.folder = self.root / "parts"
        parts.split(self.archive, self.folder, size=400)

    def tearDown(self):
        self.tmp.cleanup()

    def refused(self, why):
        output = self.root / "joined"
        with self.assertRaisesRegex(ValueError, why):
            parts.join(self.folder, NAME, output)
        self.assertFalse(output.exists())

    def test_same_bytes(self):
        parts.join(self.folder, NAME, self.root / "joined")
        self.assertEqual((self.root / "joined").read_bytes(), self.archive.read_bytes())
        self.assertEqual(sorted(p.name for p in self.folder.glob(NAME + ".?")), [NAME + c for c in (".a", ".b", ".c", ".d")])

    def test_part_missing(self):
        (self.folder / f"{NAME}.b").rename(self.root / "aside")
        self.refused(f"{NAME}.b is missing")

    def test_byte_changed(self):
        path = self.folder / f"{NAME}.c"
        data = bytearray(path.read_bytes())
        data[7] ^= 1
        path.write_bytes(data)
        self.refused(f"{NAME}.c does not match")

    def test_wrong_order(self):
        sums = self.folder / "SHA256SUMS"
        lines = sums.read_text().splitlines(keepends=True)
        sums.write_text("".join([lines[1], lines[0], *lines[2:]]))
        self.refused("wrong order")

    def test_part_left_out_of_the_list(self):
        sums = self.folder / "SHA256SUMS"
        sums.write_text("".join(sums.read_text().splitlines(keepends=True)[:-1]))
        self.refused("left out")


class Formula(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        self.git("init", "-q")
        self.files = {"rattle-tahoe-1.0.0.tar.gz": b"base", f"{NAME}.a": b"one", f"{NAME}.b": b"two",
                      "rattle-driver-1.2.0.tar.gz": b"driver"}
        self.commit = self.commit_of(self.files)

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *words):
        return subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                               "-c", "commit.gpgsign=false", *words], check=True, capture_output=True, text=True).stdout

    def commit_of(self, files):
        for name, data in files.items():
            (self.repo / name).write_bytes(data)
        self.git("add", "-A")
        self.git("commit", "-qm", "files")
        return self.git("rev-parse", "HEAD").strip()

    def made(self, commit, host=NAME):
        return tap_formula.formula(self.repo, "1.2.0", f"{commit}:rattle-tahoe-1.0.0.tar.gz", f"{commit}:{host}",
                                   f"{commit}:rattle-driver-1.2.0.tar.gz")

    def test_every_file_by_commit_and_sha(self):
        text = self.made(self.commit)
        for name, data in self.files.items():
            self.assertIn(f'/{self.commit}/{name}"', text)
            self.assertIn(f'sha256 "{hashlib.sha256(data).hexdigest()}"', text)
        self.assertIn(f'Checksum.new("{hashlib.sha256(b"onetwo").hexdigest()}")', text)
        self.assertIn("%w[host-a host-b].each", text)
        self.assertNotRegex(text, "@[A-Z_]+@")

    def test_gap_in_the_parts(self):
        (self.repo / f"{NAME}.b").rename(self.repo / f"{NAME}.c")
        with self.assertRaisesRegex(ValueError, "without a gap"):
            self.made(self.commit_of({}))

    def test_file_not_at_the_commit(self):
        with self.assertRaisesRegex(ValueError, "cat-file"):
            tap_formula.formula(self.repo, "1.2.0", f"{self.commit}:absent-1.0.0.tar.gz", f"{self.commit}:{NAME}",
                                f"{self.commit}:rattle-driver-1.2.0.tar.gz")


class Pages(unittest.TestCase):
    def test_every_sh_block_is_known(self):
        first_hour.pages()

    def test_a_new_or_changed_block_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            for change, why in ((lambda t: t + "```sh\nrattle-mac new.rt\n```\n", "knows"),
                                (lambda t: t.replace("--run\n", "--runn\n", 1), "isn't the one")):
                for page in first_hour.PAGES:
                    path = Path(tmp) / page
                    path.parent.mkdir(parents=True, exist_ok=True)
                    text = (REPO / page).read_text(encoding="utf-8")
                    path.write_text(change(text) if page == "README.md" else text, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, why):
                    first_hour.pages(Path(tmp))


class Driver(unittest.TestCase):
    def test_build_lands_in_the_host_folder(self):
        """Homebrew strips an archive's one top folder, so build.py has to be directly in it."""
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "rattle-driver-1.2.0.tar.gz"
            resources.driver(Path("/usr/bin/true"), target)
            with tarfile.open(target) as tar:
                names = tar.getnames()
        self.assertIn("rattle/build.py", names)
        self.assertEqual({name.split("/")[0] for name in names}, {"rattle"})
        self.assertEqual(tap_formula.DRIVER_FOLDER, "share/rattle/host")
        self.assertIn('(libexec/"@DRIVER_FOLDER@").install Dir["*"]', tap_formula.TEMPLATE)


class OneSource(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.prefix = Path(self.tmp.name) / "prefix"
        self.commit = subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "HEAD"], text=True).strip()
        (self.prefix / "bin").mkdir(parents=True)
        (self.prefix / "share/rattle/host").mkdir(parents=True)
        for name in one_source.COMPILERS:
            self.compiler(name, "00ff")
        for name in one_source.DRIVER:
            data = subprocess.check_output(["git", "-C", str(REPO), "cat-file", "blob",
                                            f"{self.commit}:macos/package/dev/host/{name}"])
            (self.prefix / "share/rattle/host" / name).write_bytes(data)
        self.records(self.commit)

    def tearDown(self):
        self.tmp.cleanup()

    def compiler(self, name, identity):
        """A stand-in that writes a header as the compiler does."""
        path = self.prefix / "bin" / name
        path.write_text(f"#!/bin/sh\nprintf 'rattle {identity} interface\\n' > core.interface\n")
        path.chmod(0o755)

    def records(self, commit):
        digest = hashlib.sha256((self.prefix / "bin/rattle-bootstrap").read_bytes()).hexdigest()
        (self.prefix / "SOURCE").write_text(commit + "\n")
        (self.prefix / "BUILDINFO.json").write_text(json.dumps({"source": commit, "compiler_sha256": digest}))

    def faults(self):
        return "; ".join(one_source.faults(self.prefix, self.commit, REPO))

    def test_one_commit(self):
        self.assertEqual(self.faults(), "")

    def test_compiler_of_other_sources(self):
        self.compiler("rattle-host", "11ee")
        self.assertIn("different sources: rattle-host 11ee, rattle-bootstrap 00ff", self.faults())

    def test_records_of_another_commit(self):
        self.records("a" * 40)
        self.assertIn("SOURCE names " + "a" * 40, self.faults())

    def test_another_bootstrap(self):
        self.compiler("rattle-bootstrap", "00ff\n")
        self.assertIn("does not describe this rattle-bootstrap", self.faults())

    def test_driver_changed(self):
        (self.prefix / "share/rattle/host/build.py").write_text("")
        self.assertIn("build.py is not that of", self.faults())


class Published(unittest.TestCase):
    def test_published_formula_again(self):
        for value in PUBLISHED[1:]:
            commit = value.split(":")[0]
            there = subprocess.run(["git", "-C", str(REPO), "cat-file", "-e", commit + "^{commit}"],
                                   capture_output=True)
            self.assertEqual(there.returncode, 0, f"commit {commit} is not fetched; see the top of this file")
        text = tap_formula.formula(REPO, *PUBLISHED)
        self.assertEqual(hashlib.sha256(text.encode()).hexdigest(), PUBLISHED_SHA)


def main():
    published = "--published" in sys.argv
    words = [word for word in sys.argv[1:] if word != "--published"]
    if not published:
        print("not among these: the published 0.3.2 formula written again (test_release.py --published)", flush=True)
    wanted = ["Published"] if published else ["Parts", "Formula", "Pages", "Driver", "OneSource"]
    unittest.main(argv=[sys.argv[0], *words], defaultTest=wanted)


if __name__ == "__main__":
    main()
