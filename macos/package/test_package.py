#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Package tests using a temporary Mach-O command fixture, not a Rattle compiler."""
import io
import json
import os
from pathlib import Path
import platform
import re
import runpy
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import formula
import install
import lifecycle
import pack
import handoff
from test_cross import IMAGE


def fixture(path):
    # This fixture only speaks the build driver's CLI. For a link, it writes
    # the independent hand-assembled image in test_cross, which returns argc.
    program = r"""
#include <stdio.h>
#include <string.h>
int main(int argc, char **argv) {
    if (argc < 4) return 2;
    for (int i = 2; i + 1 < argc; ++i) {
        if (strcmp(argv[i], "--output") != 0) continue;
        FILE *file = fopen(argv[i + 1], "wx");
        if (!file) return 3;
        fputs(strcmp(argv[1], "link") ? "fixture" : IMAGE_LITERAL, file);
        return fclose(file) != 0;
    }
    return 4;
}
""".replace("IMAGE_LITERAL", json.dumps(IMAGE))
    subprocess.run(["xcrun", "clang", "-x", "c", "-arch", "arm64", "-", "-o", path],
                   input=program, text=True, check=True, timeout=90)


class ArchiveTests(unittest.TestCase):
    def test_paths(self):
        self.assertTrue(install.permitted("notices/rattle/third_party/fst/UNLICENSE"))
        self.assertFalse(install.permitted("notices/rattle/../../UNLICENSE"))
        for name in ("notices/../LICENSE", "notices/rattle/a/../../NOTICE",
                     "bin/extra", "notices/antt/a.py", "/etc/passwd"):
            self.assertFalse(install.permitted(name))

    def test_runtime_sources(self):
        # Every file that a program's build of the runtime reads. Libraries have two more.
        folder = pack.REPO / install.RUNTIME
        found, waiting = {"gate.s", "link.sh"}, ["shim.c"]
        while waiting:
            name = waiting.pop()
            if name not in found | {"contain.h", "library.h"}:
                found.add(name)
                waiting += re.findall('(?m)^#include "(.*)"$', (folder / name).read_text())
        live = runpy.run_path(str(pack.HERE / "dev/live/stage.py"))["FILES"]
        for files, extra in ((install.SUPPORT, set()), (live, {"library.s", "library.h"})):
            sources = {Path(f).name for f in files if f.startswith(install.RUNTIME)}
            self.assertEqual(sources, found | extra)
        # What a published package can lack must still be known to the installer.
        self.assertFalse(install.OPTIONAL & install.REQUIRED)
        self.assertLessEqual(install.OPTIONAL, {"libexec/" + name for name in install.SUPPORT})
        self.assertTrue(all(map(install.permitted, install.OPTIONAL)))

    def test_no_links_duplicates_or_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            for i, bad in enumerate(("link", "duplicate", "escape")):
                root = work / str(i)
                root.mkdir()
                path = work / "bad.tar.gz"
                with tarfile.open(path, "w:gz") as tar:
                    entry = tarfile.TarInfo(install.ROOT + "/LICENSE")
                    entry.size = 1
                    tar.addfile(entry, io.BytesIO(b"x"))
                    if bad == "link":
                        entry = tarfile.TarInfo(install.ROOT + "/NOTICE")
                        entry.type = tarfile.SYMTYPE
                        entry.linkname = "/tmp"
                    if bad == "escape":
                        entry.name = install.ROOT + "/../escape"
                    tar.addfile(entry, io.BytesIO(b"x"))
                with self.assertRaisesRegex(ValueError, "unexpected archive entry"):
                    install.unpack(path, root)
                self.assertFalse((work / "escape").exists())


@unittest.skipUnless((platform.system(), platform.machine()) == ("Darwin", "arm64"),
                     "Mach-O fixture requires Apple Silicon")
class PackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix="Mac package ")
        cls.addClassCleanup(temp.cleanup)
        cls.work = Path(temp.name).resolve()
        cls.src = cls.work / "handoff"
        cls.prefix = cls.work / "native"
        cls.archive = cls.work / "runtime.tar.gz"
        (cls.src / "lib").mkdir(parents=True)
        for name in install.LIBRARY:
            (cls.src / name).write_text(name)
        for name in ("bootstrap.s", "hello.s"):
            (cls.src / name).write_text(IMAGE)
        for name in ("LICENSE", "NOTICE", "inputs.txt"):
            (cls.src / name).write_text("test " + name)
        (cls.src / "SOURCE").write_text("a" * 40 + "\n")
        shutil.copyfile(handoff.HELLO, cls.src / "hello.rt")
        notices = cls.src / "notices/rattle"
        notices.mkdir(parents=True)
        (notices / "NOTICE").write_text("fixture notice")
        sums = cls.src / "SHA256SUMS"
        sums.write_text(handoff.checksums(cls.src))
        shutil.copytree(cls.src / "lib", cls.prefix / "lib")
        shutil.copyfile(sums, cls.prefix / "handoff.sha256")
        (cls.prefix / "bin").mkdir()
        fixture(cls.prefix / install.COMPILER)
        cls.sha = pack.pack(cls.prefix, cls.src, cls.archive)

    def test_standalone(self):
        dst = self.work / "relocated package"
        script = self.work / "install.py"
        shutil.copyfile(install.__file__, script)
        subprocess.run([sys.executable, "-IB", script, self.archive, dst, "--sha256", self.sha],
                       cwd=self.work, stdout=subprocess.PIPE, check=True, timeout=30)
        self.assertEqual(self.archive.with_name(self.archive.name + ".sha256").read_text(),
                         self.sha + "  runtime.tar.gz\n")
        self.assertEqual((dst / "notices/rattle/NOTICE").read_text(), "fixture notice")
        self.assertEqual((dst / "LICENSE").read_text(), "test LICENSE")
        self.assertEqual(json.loads((dst / "BUILDINFO.json").read_text())["source"], "a" * 40)
        command = self.work / "rattle-mac"
        command.symlink_to(dst / install.LAUNCHER)
        usage = subprocess.check_output([command, "--help"], cwd=self.work, timeout=10)
        self.assertIn(b"usage: rattle-mac SOURCE", usage)
        wrong = subprocess.run([command, "app.rt", "--run"], cwd=self.work, capture_output=True, timeout=10)
        self.assertEqual(wrong.returncode, 2)
        self.assertIn(b"usage: rattle-mac SOURCE -o OUTPUT", wrong.stderr)
        self.assertNotIn(b"build.py", wrong.stderr)
        report = json.loads(subprocess.check_output([command, "--doctor"], cwd=self.work, timeout=90))
        self.assertEqual(report["runtime_probe"], "passed")
        self.assertEqual(report["compiler"], str(dst / install.COMPILER))
        self.assertEqual(report["library_files"], 21)
        for ext in ("rt", "crates"):
            app = self.work / ("fixture-" + ext)
            options = ["--cache", self.work / "cache"] if ext == "crates" else []
            subprocess.run([command, dst / f"examples/hello.{ext}", "-o", app, *options],
                           cwd=self.work, check=True, timeout=120)
            result = subprocess.run([app, "one", "two"], timeout=10)
            self.assertEqual(result.returncode, 3)
        self.assertFalse(list(dst.rglob("__pycache__")))

    def test_brew_linker_with_isolated_home(self):
        # Exercise the macOS 15 branch even when this test runs on a newer Mac.
        with tempfile.TemporaryDirectory(prefix="brew linker ") as tmp:
            work = Path(tmp).resolve()
            with patch.dict(os.environ, RATTLE_LINKER="auto"), patch.object(
                    lifecycle.platform, "mac_ver", return_value=("15.7", (), "arm64")):
                env = lifecycle.brew_environment(work, work / "brew")
            self.assertEqual(env["RATTLE_LINKER"], "lld")
            driver = Path(env["RATTLE_LLD"])
            self.assertTrue(driver.is_absolute() and os.access(driver, os.X_OK))
            self.assertNotIn(Path.home().resolve(), driver.resolve().parents)
            for key in ("RATTLE_LINKER", "RATTLE_LLD", "RATTLE_TEST_SDKROOT"):
                self.assertEqual(env["HOMEBREW_" + key], env[key])
            self.assertEqual(env["RATTLE_TEST_SDKROOT"], env["SDKROOT"])
            self.assertTrue((Path(env["SDKROOT"]) / "usr/lib/libSystem.tbd").is_file())
            self.assertEqual(env["HOME"], str(work / "home"))
            self.assertEqual(env["HOMEBREW_NO_INSTALL_FROM_API"], "1")
            self.assertEqual(env["HOMEBREW_AUTOMATICALLY_SET_NO_INSTALL_FROM_API"], "1")
            self.assertIsNone(shutil.which("rustup", path=env["PATH"]))
            prefix = work / "package"
            install.install(self.archive, prefix, self.sha)
            # Exercise the generated Ruby preamble with only the variables
            # that survive bin/brew's env -i. Then run the installed driver.
            filtered = {k: v for k, v in env.items() if not k.startswith("RATTLE_")}
            filtered["SDKROOT"] = str(work / "reset SDK")
            headers = work / "stale headers"
            headers.mkdir()
            (headers / "unistd.h").write_text('#error "wrong SDK header"\n')
            filtered["CPATH"] = str(headers)
            launch = ["/usr/bin/ruby", "-e", formula.TEST_LINKER + "exec(*ARGV)",
                      "--", prefix / install.LAUNCHER]
            report = json.loads(subprocess.check_output([*launch, "--doctor"], cwd=work,
                                                        env=filtered, timeout=90))
            self.assertEqual(report["linker"], "lld")
            self.assertEqual(report["sdk"], env["SDKROOT"])
            self.assertEqual(report["driver"], env["RATTLE_LLD"])
            app = work / "app"
            subprocess.run([*launch, prefix / "examples/hello.rt", "-o", app],
                           cwd=work, env=filtered, check=True, timeout=120)
            self.assertEqual(subprocess.run([app, "one"], timeout=10).returncode, 2)

    def test_brew_dynamic_lld(self):
        # The fixture calls into a dynamic library before handing the
        # requested link over to the real LLVM driver. Cover both rustup
        # layouts and remove the entire source toolchain before --doctor.
        real = Path(shutil.which(lifecycle.macho.find_lld())).absolute()
        source = """
#include <unistd.h>
extern int check_library(void);
int main(int argc, char **argv) {
    if (check_library() != 42 || argc < 2) return 98;
    execv(REAL_DRIVER, argv);
    return 99;
}
""".replace("REAL_DRIVER", json.dumps(str(real)))
        clang = ["xcrun", "clang", "-arch", "arm64", "-x", "c", "-"]
        for relative in ("../../..", "../lib"):
            with self.subTest(relative=relative), tempfile.TemporaryDirectory(prefix="LLVM ") as tmp:
                work = Path(tmp).resolve()
                home = work / "toolchain"
                driver = home / "lib/rustlib/aarch64-apple-darwin/bin" / real.name
                driver.parent.mkdir(parents=True)
                library = (driver.parent / relative).resolve() / "libLLVM.dylib"
                library.parent.mkdir(exist_ok=True)
                target = library.with_name("libLLVM-version.dylib")
                subprocess.run([*clang, "-dynamiclib", "-install_name", "@rpath/libLLVM.dylib",
                                "-o", target], input=b"int check_library(void) { return 42; }",
                               check=True, timeout=60)
                alias = library.with_name("libLLVM-current.dylib")
                alias.symlink_to(target)
                library.symlink_to(alias.name)
                subprocess.run([*clang, "-x", "none", library,
                                "-Wl,-rpath,@executable_path/../../..",
                                "-Wl,-rpath,@executable_path/../lib", "-o", driver],
                               input=source, text=True, check=True, timeout=60)
                with patch.dict(os.environ, HOME=str(home), RATTLE_LINKER="lld", RATTLE_LLD=str(driver)):
                    env = lifecycle.brew_environment(work, work / "brew")
                staged = Path(env["RATTLE_LLD"])
                runtime = staged.parent / relative / library.name
                self.assertFalse(runtime.is_symlink())
                self.assertEqual(install.digest(runtime), install.digest(target))
                home.rename(work / "unavailable")
                prefix = work / "package"
                install.install(self.archive, prefix, self.sha)
                report = json.loads(subprocess.check_output([prefix / install.LAUNCHER, "--doctor"],
                                                            cwd=work, env=env, timeout=90))
                self.assertEqual(report["driver"], str(staged))
                self.assertEqual(report["runtime_probe"], "passed")

    def test_brew_explicit_linker(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            with patch.dict(os.environ, RATTLE_LINKER="apple", RATTLE_LLD="missing"):
                env = lifecycle.brew_environment(work, work / "brew")
            self.assertEqual(env["RATTLE_LINKER"], "apple")
            self.assertEqual(env["HOMEBREW_RATTLE_LINKER"], "apple")
            self.assertNotIn("RATTLE_LLD", env)
            self.assertNotIn("HOMEBREW_RATTLE_LLD", env)
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            with patch.dict(os.environ, RATTLE_LINKER="lld", RATTLE_LLD=str(work / "missing")):
                with self.assertRaisesRegex(ValueError, "executable RATTLE_LLD"):
                    lifecycle.brew_environment(work, work / "brew")

    def test_formula(self):
        target = self.work / "Formula/rattle-arm64.rb"
        url = f"{formula.REPOSITORY}/releases/download/v1.2.3/{self.archive.name}"
        for version, bad in (("x", url), ("0.1.0", "https://example.org/runtime.tar.gz"),
                             ("1.0", url + "?extra"), ("1.0", url.replace("v1.2.3", ".."))):
            with self.assertRaises(ValueError):
                formula.generate(self.archive, version, target, bad)
        formula.generate(self.archive, "1.2.3", target, url)
        text = target.read_text()
        self.assertIn("  test do\n" + formula.TEST_LINKER, text)
        self.assertIn(f'url "{url}"', text)
        self.assertIn(f'sha256 "{self.sha}"', text)
        self.assertIn(r'assert_equal "Hello from ARM64\n", shell_output(program)', text)
        self.assertNotIn(str(self.work), text)
        with self.assertRaises(FileExistsError):
            formula.generate(self.archive, "1.2.4", target)
        self.assertEqual(target.read_text(), text)
        subprocess.run(["/usr/bin/ruby", "-c", target], check=True, timeout=30)

    @unittest.skipUnless(os.environ.get("RATTLE_TEST_HOMEBREW") == "1",
                         "set RATTLE_TEST_HOMEBREW=1 to test Formula#install with local Homebrew")
    def test_formula_install_method(self):
        # Exercise the actual install method with the argc fixture. Only the
        # separate --brew lifecycle runs brew install/test/upgrade/uninstall.
        with tempfile.TemporaryDirectory(prefix="rattle-formula-", dir="/private/tmp") as tmp:
            work = Path(tmp).resolve()
            root, brew = lifecycle.brew_copy(work)
            target = work / "Formula/rattle-arm64.rb"
            formula.generate(self.archive, "0.1.0", target)
            staging = work / "staging"
            staging.mkdir()
            install.unpack(self.archive, staging)
            prefix = root / "Cellar/rattle-arm64/0.1.0"
            brew("ruby", "-e", formula.TEST_LINKER + """
raise unless ENV.fetch("RATTLE_LINKER") == ENV.fetch("HOMEBREW_RATTLE_LINKER")
if ENV["RATTLE_LINKER"] == "lld"
  raise unless File.executable?(ENV.fetch("RATTLE_LLD"))
  raise unless File.file?(File.join(ENV.fetch("SDKROOT"), "usr/lib/libSystem.tbd"))
end
require "formulary"
f = Formulary.from_path(Pathname(ARGV.fetch(0)))
raise unless f.test_defined? && f.prefix == Pathname(ARGV.fetch(2))
raise unless f.stable.checksum.to_s == ARGV.fetch(3)
f.prefix.mkpath
Dir.chdir(ARGV.fetch(1)) { f.install }
require "metafiles"
f.prefix.install_metafiles Pathname(ARGV.fetch(1))
if f.prefix.children.none? { |p| p.file? && Metafiles.copy?(p.basename.to_s) }
  f.prefix.install_metafiles f.libexec
end
""", target, staging, prefix, self.sha)
            payload = prefix / "libexec"
            for name in ("LICENSE", "NOTICE"):
                self.assertEqual((prefix / name).read_bytes(), (payload / name).read_bytes())
            names = {p.relative_to(payload).as_posix() for p in payload.rglob("*") if p.is_file()}
            install.check_files(payload, names)
            for ext in ("rt", "crates"):
                app = work / ("fixture-" + ext)
                source = prefix / f"libexec/examples/hello.{ext}"
                subprocess.run([prefix / install.LAUNCHER, source, "-o", app],
                               cwd=work, check=True, timeout=120)
                self.assertEqual(subprocess.run([app, "one"], timeout=10).returncode, 2)

    def test_bad_digest(self):
        dest = self.work / "bad-digest"
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            install.install(self.archive, dest, "0" * 64)
        self.assertFalse(dest.exists())

    def test_no_overwrite(self):
        with self.assertRaisesRegex(ValueError, "already exists"):
            pack.pack(self.prefix, self.src, self.archive)
        occupied = self.work / "taken"
        occupied.mkdir()
        with self.assertRaisesRegex(ValueError, "new destination"):
            install.install(self.archive, occupied, self.sha)
        fresh = self.work / "fresh"
        fresh.mkdir()
        with self.assertRaises(FileExistsError):
            install.publish(fresh, occupied)
        self.assertTrue(fresh.is_dir())

    def test_tampering(self):
        # Even with a recalculated outer digest, internal changes must fail.
        for signed in (False, True):
            root = self.work / ("broken-signature" if signed else "broken-data")
            names = pack.stage(self.prefix, self.src, root)
            if signed:
                binary = root / install.COMPILER
                data = bytearray(binary.read_bytes())
                data[8192] ^= 1
                binary.write_bytes(data)
                info = root / "BUILDINFO.json"
                details = json.loads(info.read_text())
                details["compiler_sha256"] = install.digest(binary)
                info.write_text(json.dumps(details))
                (root / "SHA256SUMS").write_text(install.manifest(root, names))
            else:
                (root / "lib/core.object").write_text("changed")
            altered = self.work / f"{root.name}.tar.gz"
            with tarfile.open(altered, "w:gz") as tar:
                for name in sorted(names):
                    tar.add(root / name, arcname=install.ROOT + "/" + name)
            dest = self.work / f"{root.name}-install"
            with self.assertRaises(subprocess.CalledProcessError if signed else ValueError):
                install.install(altered, dest, install.digest(altered))
            self.assertFalse(dest.exists())


if __name__ == "__main__":
    unittest.main()
