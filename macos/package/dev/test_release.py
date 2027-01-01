#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Tests of parts.py, tap_formula.py, assemble.py, build_release.py and one_source.py on small made-up files,
and of the pages that first_hour.py reads. No Homebrew, no network.

  python3 -B test_release.py               the tests that need only this checkout (macos/ci.sh)
  python3 -B test_release.py --published   write the published 0.3.2 formula again; a release step

--published reads the three commits that hold the files of 0.3.2 and fails where they are not fetched. They are
public tags, 59 MB:

    git fetch --depth 1 origin tag archive/2026-12-27/preview/macos-arm64-0.2.0 \\
        tag archive/2026-12-27/preview/macos-arm64-0.3.0 tag packages/macos-arm64-0.3.2
"""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

import assemble
import build_release
import bundle
import driver_files
import first_hour
import one_source
import parts
import preflight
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


class GitRepo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "repo"
        self.repo.mkdir()
        self.git("init", "-q")

    def git(self, *words):
        return subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                               "-c", "commit.gpgsign=false", *words], check=True, capture_output=True, text=True).stdout

    def commit_of(self, files):
        for name, data in files.items():
            (self.repo / name).parent.mkdir(exist_ok=True, parents=True)
            (self.repo / name).write_bytes(data)
        self.git("add", "-A")
        self.git("commit", "-qm", "files")
        return self.git("rev-parse", "HEAD").strip()


class Formula(GitRepo):
    def setUp(self):
        super().setUp()
        self.files = {"rattle-tahoe-1.0.0.tar.gz": b"base", f"{NAME}.a": b"one", f"{NAME}.b": b"two",
                      "rattle-driver-1.2.0.tar.gz": b"driver"}
        self.commit = self.commit_of(self.files)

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
        self.assertIn('(bin/"rattle").write_env_script libexec/"bin/rattle"', text)
        self.assertNotRegex(text, "@[A-Z_]+@")

    def test_the_proofs_are_fetched_and_installed(self):
        records = self.repo / "outside"
        records.write_bytes(b"records")
        url = "https://example.invalid/releases/rattle-proofs-1.2.0.tar.xz"
        words = ("1.2.0", f"{self.commit}:rattle-tahoe-1.0.0.tar.gz", f"{self.commit}:{NAME}",
                 f"{self.commit}:rattle-driver-1.2.0.tar.gz")
        sha = hashlib.sha256(b"records").hexdigest()
        with_them = tap_formula.formula(self.repo, *words, proofs=(records, url))
        for part in (f'url "{url}"', f'sha256 "{sha}"', f'write "{sha}  rattle-proofs-1.2.0.tar.xz\\n"',
                     "share/rattle/host/install_proofs.py", 'libexec/"examples/hello.#{extension}", "-o"'):
            self.assertIn(part, with_them)
        without = tap_formula.formula(self.repo, *words)
        self.assertNotIn("proofs", without)
        self.assertIn('libexec/"examples/hello.#{extension}", "--unproved", "-o"', without)
        for text in (with_them, without):
            self.assertNotRegex(text, "@[A-Z_]+@")
        self.assertEqual(tap_formula.listed(with_them), tap_formula.listed(without))
        with self.assertRaisesRegex(ValueError, "https"):
            tap_formula.formula(self.repo, *words, proofs=(records, "http://example.invalid/a"))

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
    def test_installed_driver(self):
        """Homebrew strips the archive's top folder. Run the installed launcher outside the kit."""
        self.assertEqual(tap_formula.DRIVER_FOLDER, "share/rattle/host")
        self.assertIn('(libexec/"@DRIVER_FOLDER@").install Dir["*"]', tap_formula.TEMPLATE)
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "rattle-driver-1.2.0.tar.gz"
            for name in ("rattle-emit", "rattle-mac-check"):
                shutil.copy("/usr/bin/true", Path(tmp) / name)
            resources.driver(Path(tmp) / "rattle-emit", target)
            kit = Path(tmp) / "a kit"
            host = kit / tap_formula.DRIVER_FOLDER
            assemble.unpack(target, host)
            assemble.inventory(host)
            self.assertTrue((host / "build.py").is_file())
            self.assertTrue((host / "rattle-mac-check").is_file())
            self.assertFalse((host / "test_runner.py").exists())
            for name in ("test_runner.py", "starter.py", "plain.rt", "protocol.rt", "with_io.rt"):
                self.assertTrue((host / "tests" / name).is_file(), name)
            (kit / "bin").mkdir()
            launcher = shutil.copy(REPO / "macos/package/dev/rattle-mac", kit / "bin")
            (host.parent / "macos").mkdir()
            shutil.copy(REPO / "macos/cross.py", host.parent / "macos")
            help_text = subprocess.check_output([launcher, "test", "--help"], cwd=tmp, text=True)
            self.assertIn("usage: rattle-mac test", help_text)
            empty = Path(tmp) / "empty.crates"
            empty.touch()
            result = subprocess.run([launcher, "test", "--list", empty], cwd=tmp, text=True, capture_output=True)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn("empty .crates manifest", result.stderr)


class Identity(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="kit with spaces ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "libexec"
        self.bin = self.root / "bin"
        self.bin.mkdir(parents=True)
        for name in ("rattle-mac", "live/rattle-live", "live/rattle-trace"):
            shutil.copy(bundle.HERE / name, self.bin)
        for name in ("rattle-host", "rattle-native", "rattle-bootstrap", "rattle-baseline", "antt-core"):
            path = self.bin / name
            path.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
            path.chmod(0o755)
        host = self.root / "share/rattle/host"
        (host / "tests").mkdir(parents=True)
        for name in ("rattle-emit", "rattle-mac-check", "build.py", "tests/test_runner.py"):
            (host / name).write_text(name)
        (self.root / "SOURCE").write_text("a" * 40 + "\n")
        (self.root / "BUILDINFO.json").write_text(json.dumps({"source": "a" * 40, "arch": "arm64"}))
        bundle.identity(self.root, "1.2.0", self.root)
        self.env = dict(os.environ, PATH=str(self.bin) + os.pathsep + os.environ["PATH"])

    def report(self, *args, status=0):
        proc = subprocess.run([self.bin / args[0], *args[1:], "--version", "--json"],
                              env=self.env, text=True, capture_output=True)
        self.assertEqual(proc.returncode, status, proc.stdout + proc.stderr)
        return json.loads(proc.stdout)

    def test_commands_agree(self):
        result = self.report("rattle")
        self.assertEqual((result["version"], result["commit"], result["arch"], result["minimum"]),
                         ("1.2.0", "a" * 40, "arm64", "26.0"))
        self.assertEqual(result["compiler"], str(self.bin / "rattle-host"))
        self.assertIn("sdk", result)
        self.assertFalse(result["mixed"])
        for args in (("rattle-mac",), ("rattle-mac", "test"), ("rattle-live",), ("rattle-trace",)):
            self.assertEqual(self.report(*args), result)
        out = subprocess.check_output([self.bin / "rattle", "--help", "x y"], env=self.env, text=True)
        self.assertEqual(out, "--help\nx y\n")

    def test_doctor_repair(self):
        other = self.root.parent / "other"
        other.mkdir()
        shutil.copy(self.bin / "rattle", other)
        self.env["PATH"] = str(other) + os.pathsep + self.env["PATH"]
        probe = subprocess.run([self.bin / "rattle-mac", "--doctor"], env=self.env,
                               text=True, capture_output=True)
        self.assertEqual(probe.returncode, 2, probe.stdout + probe.stderr)
        report = json.loads(probe.stdout)
        self.assertEqual(report["runtime_probe"], "skipped")
        self.assertIn("rattle on PATH", report["conflicts"][0])
        self.assertIn("export PATH=", probe.stderr)
        self.assertIn("Missing library proof records", probe.stderr)
        repair = next(line for line in probe.stderr.splitlines() if line.startswith("export PATH="))
        found = subprocess.check_output(["/bin/sh", "-ec", repair + "\ncommand -v rattle"], env=self.env, text=True)
        self.assertEqual(found.strip(), str(self.bin / "rattle"))

    def test_doctor_platform_records_and_disk(self):
        root = self.root / "share/rattle/proofs/v1"
        (root / "one").mkdir(parents=True)
        (root / "kit.json").write_text(json.dumps({"files": {"one/record.json": 12, "one/core": 30}}))
        (root / "one/record.json").write_text("record")
        info = dict(problems=[], version="1", sdk=None)
        with mock.patch.object(preflight.identity, "identify", return_value=info):
            issues = " ".join(preflight.preflight(self.root, "x86_64")["issues"])
            for part in ("Rosetta", "xcode-select --install", "one/core.z"):
                self.assertIn(part, issues)
            (root / "one/core.z").write_text("packed")
            with mock.patch.object(preflight.shutil, "disk_usage", return_value=mock.Mock(free=41)):
                report = preflight.preflight(self.root, "arm64")
            self.assertIn("TMPDIR", report["disk_warning"])
            self.assertEqual(report["proof_bytes_unpacked"], 42)
            self.assertEqual(report["proof_records"], "present")

    def test_mixed_kit(self):
        (self.root / "SOURCE").write_text("b" * 40)
        (self.bin / "rattle-host").write_text("other compiler")
        (self.root / "share/rattle/host/tests/test_runner.py").unlink()
        result = self.report("rattle-live", status=2)
        self.assertTrue(result["mixed"])
        for name in ("SOURCE", "bin/rattle-host", "tests/test_runner.py"):
            self.assertIn(name, " ".join(result["problems"]))

    def test_another_compiler_first_on_path(self):
        other = self.root.parent / "other"
        other.mkdir()
        shutil.copy(self.bin / "rattle", other)
        self.env["PATH"] = str(other) + os.pathsep + self.env["PATH"]
        self.assertIn("rattle on PATH", self.report("rattle-mac", "test", status=2)["problems"][0])


class OneSource(GitRepo):
    def setUp(self):
        super().setUp()
        self.prefix = Path(self.tmp.name) / "prefix"
        self.commit = self.commit_of({path: (REPO / path).read_bytes() for path in driver_files.SOURCES})
        (self.prefix / "bin").mkdir(parents=True)
        (self.prefix / "share/rattle/host").mkdir(parents=True)
        for name in one_source.COMPILERS:
            self.compiler(name, "00ff")
        driver_files.stage(self.repo, self.prefix / "share/rattle/host")
        self.records(self.commit)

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
        return "; ".join(one_source.faults(self.prefix, self.commit, self.repo))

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
        changed = ("build.py", "tests/test_runner.py", "tests/protocol.rt")
        for name in changed:
            (self.prefix / "share/rattle/host" / name).write_text("")
        faults = self.faults()
        for name in changed:
            self.assertIn(f"{name} is not that of", faults)


class Assemble(unittest.TestCase):
    """A formula from made-up archives, and the install that assemble.py makes of it."""
    NAMES = ("rattle-tahoe-1.0.0.tar.gz", "rattle-driver-1.0.0.tar.gz", "rattle-host-1.0.0.tar.xz")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.files = self.root / "files"
        host = self.root / NAME
        self.archive(host, {"bin/rattle-host": b"host", "bin/antt-core": b"core", "share/rattle/library/a": b"a",
                            "share/rattle/logic/hashes": b"h", "notices/antt/hosted/LICENSE": b"l"})
        parts.split(host, self.files, size=200)
        self.archive(self.files / "rattle-tahoe-1.2.0.tar.gz",
                     {"bin/rattle-bootstrap": b"boot", "bin/rattle-native": b"native", "SOURCE": b"c"})
        self.archive(self.files / "rattle-driver-1.2.0.tar.gz", {"build.py": b"build", "rattle-emit": b"emit"})
        git = ["git", "-C", str(self.files), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
               "-c", "commit.gpgsign=false"]
        for words in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "files"]):
            subprocess.run([*git, *words], check=True)
        commit = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
        self.formula = self.root / "f.rb"
        self.formula.write_text(tap_formula.formula(
            self.files, "1.2.0", f"{commit}:rattle-tahoe-1.2.0.tar.gz", f"{commit}:{NAME}",
            f"{commit}:rattle-driver-1.2.0.tar.gz"))

    def tearDown(self):
        self.tmp.cleanup()

    def archive(self, path, files):
        folder = Path(tempfile.mkdtemp(dir=self.root))
        files = dict(files)
        files["SHA256SUMS"] = "".join(f"{hashlib.sha256(d).hexdigest()}  {n}\n" for n, d in files.items()).encode()
        path.parent.mkdir(exist_ok=True)
        with tarfile.open(path, "w:xz" if path.suffix == ".xz" else "w:gz") as tar:
            for name, data in files.items():
                (folder / "data").write_bytes(data)
                tar.add(folder / "data", "rattle/" + name)

    def make(self):
        self.verified = []
        assemble.assemble(self.formula, self.files, self.root / "prefix", verify=self.verified.append)

    def refused(self, why):
        with self.assertRaisesRegex(ValueError, why):
            self.make()
        self.assertFalse((self.root / "prefix").exists())

    def test_what_the_formula_names(self):
        base, chunks, whole, driver = tap_formula.listed(self.formula.read_text())
        on_disk = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in self.files.iterdir() if p.is_file()}
        for name in ("SHA256SUMS", NAME + ".sha256"):  # parts.py's own lists, which the formula doesn't name
            on_disk.pop(name)
        self.assertEqual(dict([base, *chunks, driver]), on_disk)
        self.assertEqual(whole, hashlib.sha256((self.root / NAME).read_bytes()).hexdigest())
        self.make()
        prefix = self.root / "prefix"
        self.assertEqual(sorted(p.relative_to(prefix).as_posix() for p in prefix.rglob("*") if p.is_file()), sorted([
            "HOST.sha256", "SHA256SUMS", "SOURCE", "bin/antt-core", "bin/rattle-bootstrap", "bin/rattle-host",
            "bin/rattle-native", "notices/antt/hosted/LICENSE", "share/rattle/host/SHA256SUMS",
            "share/rattle/host/build.py", "share/rattle/host/rattle-emit", "share/rattle/library/a",
            "share/rattle/logic/hashes"]))
        self.assertEqual([p.name for p in self.verified],
                         [*tap_formula.SIGNED, *tap_formula.HOSTED, tap_formula.EMITTER])

    def test_changed_archive(self):
        path = self.files / "rattle-driver-1.2.0.tar.gz"
        path.write_bytes(path.read_bytes() + b"\0")
        self.refused("rattle-driver-1.2.0.tar.gz does not match")

    def test_missing_part(self):
        (self.files / f"{NAME}.b").rename(self.root / "aside")
        self.refused(f"{NAME}.b is missing")

    def test_folder_that_exists(self):
        (self.root / "prefix").mkdir()
        with self.assertRaisesRegex(ValueError, "exists"):
            self.make()


class Steps(unittest.TestCase):
    def test_order_and_stop_at_the_first_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "log"

            def stub(code):
                return [sys.executable, "-c", f"raise SystemExit({code})"]

            listed = [("one", stub(0), {}), ("two", lambda: stub(3), {"ok": lambda code, text: code == 3}),
                      ("three", stub(1), {}), ("four", stub(0), {})]
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(ValueError, "step three failed"):
                build_release.run(listed, log)
            lines = [line.split("\t")[:2] for line in (log / "steps.tsv").read_text().splitlines()]
            self.assertEqual(lines, [["one", "exit 0"], ["two", "exit 3"], ["three", "exit 1"]])

    def test_go_on_from_a_step(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            def make(name):
                code = f"import pathlib; pathlib.Path({str(out / name)!r}).touch(exist_ok=False)"
                return (name, [sys.executable, "-c", code], {"makes": [out / name]})

            listed = [make("one"), make("two"), make("three")]
            listed[2][2]["makes"].append(out / "two/never")
            with contextlib.redirect_stdout(io.StringIO()):
                build_release.run(listed, out / "log")
                (out / "one").write_bytes(b"kept")
                build_release.run(listed, out / "log", first="two")
                with self.assertRaisesRegex(ValueError, "no step four"):
                    build_release.run(listed, out / "log", first="four")
            self.assertEqual((out / "one").read_bytes(), b"kept")
            self.assertEqual(sorted(p.name for p in (out / "aside-1").iterdir()), ["three", "two"])
            ran = [line.split("\t")[0] for line in (out / "log/steps.tsv").read_text().splitlines()]
            self.assertEqual(ran, ["one", "two", "three", "two", "three"])

    def test_changed_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "a").write_bytes(b"x")
            pins = {"in": build_release.digest(folder)}
            build_release.check_inputs({"in": folder}, pins)
            (folder / "a").write_bytes(b"y")
            with self.assertRaisesRegex(ValueError, "not the pinned in"):
                build_release.check_inputs({"in": folder}, pins)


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
    wanted = ["Published"] if published else ["Parts", "Formula", "Pages", "Driver", "Identity", "OneSource", "Assemble", "Steps"]
    unittest.main(argv=[sys.argv[0], *words], defaultTest=wanted)


if __name__ == "__main__":
    main()
