#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise a matching native prefix and Linux handoff in disposable directories."""
import argparse
from contextlib import contextmanager
import os
import platform
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import formula
import install
import pack
import macho

TAPPED_NAME = "parasxos/rattle/" + formula.NAME


def offline(work, archive, sha):
    script = work / "install.py"
    shutil.copyfile(install.__file__, script)
    prefix = work / "offline install"
    for ext in ("rt", "crates"):
        if ext == "crates":
            prefix.rename(work / "previous")
        subprocess.run([sys.executable, "-IB", script, archive, prefix, "--sha256", sha],
                       cwd=work, check=True, timeout=180)
        app = work / ("hello-" + ext)
        subprocess.run([prefix / install.LAUNCHER, prefix / f"examples/hello.{ext}", "-o", app],
                       cwd=work, check=True, timeout=600)
        pack.handoff.check_hello(app)
        print(f"PASS offline .{ext} install, compile, link and run", flush=True)
    print("PASS offline reinstall from same archive", flush=True)


def stage_linker(work, driver):
    """Keep the two rustup LLVM search locations relative to rust-lld."""
    # The driver may itself be a symlink. Resolve dependencies relative to
    # the real executable, but preserve argv[0] for the Darwin LLD flavor.
    binary = driver.resolve(strict=True)
    lib = work / "linker/lib"
    staged = lib / "rustlib/aarch64-apple-darwin/bin" / driver.name
    staged.parent.mkdir(parents=True)
    shutil.copyfile(binary, staged)
    staged.chmod(0o755)
    with binary.open("rb") as stream:
        if stream.read(2) == b"#!":
            return staged
    # Some releases link LLVM statically. Other releases load libLLVM
    # through @rpath, with either of these two executable-relative roots.
    libraries = subprocess.check_output(["/usr/bin/otool", "-L", binary], text=True, timeout=30)
    for line in libraries.splitlines():
        name = line.strip().split(" (compatibility version", 1)[0]
        if not name.startswith("@rpath/libLLVM") or not name.endswith(".dylib"):
            continue
        leaf = Path(name).name
        for relative in ("../../..", "../lib"):
            source = binary.parent / relative / leaf
            if not source.is_file():
                continue
            folder = (staged.parent / relative).resolve()
            folder.mkdir(exist_ok=True)
            # Materialize the final bytes under the exact load name, even
            # for absolute symlinks or chains pointing back into HOME.
            shutil.copyfile(source.resolve(strict=True), folder / leaf)
            break
        else:
            raise ValueError(f"cannot stage {name} for {driver}")
    return staged


def brew_environment(work, root):
    """Select the linker before replacing PATH and HOME for disposable Homebrew."""
    linker = os.environ.get("RATTLE_LINKER") or "auto"
    if linker == "auto":
        linker = "lld" if platform.mac_ver()[0].split(".")[0] == "15" else "apple"
    if linker not in ("apple", "lld"):
        raise ValueError("RATTLE_LINKER must be auto, lld or apple")
    env = {k: os.environ[k] for k in ("USER", "LOGNAME") if k in os.environ}
    # Use Homebrew's local metadata mode for the disposable tap. Setting only
    # NO_INSTALL_FROM_API makes upgrade try to clone the entire homebrew/core.
    env.update(PATH=f"{root}/bin:/usr/bin:/bin:/usr/sbin:/sbin", GIT_ALLOW_PROTOCOL="file",
               HOMEBREW_NO_ANALYTICS="1", HOMEBREW_NO_AUTO_UPDATE="1", HOMEBREW_DEVELOPER="1",
               HOMEBREW_NO_BOOTSNAP="1", HOMEBREW_NO_INSTALL_FROM_API="1",
               HOMEBREW_AUTOMATICALLY_SET_NO_INSTALL_FROM_API="1",
               HOMEBREW_NO_INSTALL_CLEANUP="1", HOMEBREW_NO_INSTALLED_DEPENDENTS_CHECK="1",
               HOMEBREW_NO_ENV_HINTS="1")
    env["RATTLE_LINKER"] = linker
    if linker == "lld":
        driver = shutil.which(macho.find_lld())
        if not driver:
            raise ValueError("expected an executable RATTLE_LLD for Homebrew tests")
        # Homebrew's test sandbox can deny reads under the original user
        # home, even with a disposable HOME. Move a copy of a rustup linker
        # into the private workspace. Preserve argv[0] for ld64.lld symlinks.
        driver = Path(driver).absolute()
        home = Path.home().resolve()
        if home in driver.parents or home in driver.resolve(strict=True).parents:
            driver = stage_linker(work, driver)
        env["RATTLE_LLD"] = str(driver)
        # /usr/bin/python3 can set an SDK too new for the selected LLD.
        # Homebrew also resets SDKROOT before evaluating a formula's test.
        sdk = macho.sdk().resolve(strict=True)
        if home in sdk.parents:
            raise ValueError("brew test needs an SDKROOT outside the user home")
        env["SDKROOT"] = env["RATTLE_TEST_SDKROOT"] = str(sdk)
    # bin/brew re-execs with a filtered environment. Keep the ordinary
    # variables too for the standalone launcher and direct formula checks.
    for key in ("RATTLE_LINKER", "RATTLE_LLD", "RATTLE_TEST_SDKROOT"):
        if key in env:
            env["HOMEBREW_" + key] = env[key]
    for key in ("HOME", "HOMEBREW_CACHE", "HOMEBREW_LOGS", "HOMEBREW_TEMP", "TMPDIR"):
        directory = work / key.lower()
        directory.mkdir()
        env[key] = str(directory)

    return env


def prefix_parent():
    # The stock build sandbox permits writes to system temporary directories.
    # Its child refuses to start if a formula could overwrite bin/brew there.
    home = Path.home().resolve(strict=True)
    path = Path(os.environ.get("RUNNER_TEMP") or home).resolve(strict=True)
    for writable in (Path("/private/tmp"), Path("/private/var/tmp"),
                     Path("/private/var/folders"), home / "Library/Developer",
                     home / "Library/Caches/org.swift.swiftpm"):
        if path == writable or writable in path.parents:
            raise ValueError(f"choose a RUNNER_TEMP outside {writable} for the isolated Homebrew prefix")
    return path


@contextmanager
def installation(work):
    # Keep the engine out of writable scratch space. Only the temporary
    # logs, cache, linker and IPC files need the short system temp path.
    with tempfile.TemporaryDirectory(prefix=".rattle-brew-", dir=prefix_parent()) as directory:
        yield brew_copy(work, Path(directory) / "brew")


def brew_copy(work, root=None):
    # Keep the host Cellar, taps, cache and configuration out of the test.
    host = shutil.which("brew")
    if not host:
        raise ValueError("--brew needs a local Homebrew with portable Ruby")
    repo = Path(host).resolve().parents[1]
    library = Path("Library/Homebrew")
    if not (repo / library / "vendor/portable-ruby/current/bin/ruby").is_file():
        raise ValueError("portable Ruby must already be present")
    if root is None:
        root = work / "brew"
    brew = root / "bin/brew"
    brew.parent.mkdir(parents=True)
    (root / "Library").mkdir()
    shutil.copyfile(repo / "bin/brew", brew)
    brew.chmod(0o755)
    subprocess.run(["/bin/cp", "-R", repo / library, root / library], check=True, timeout=120)
    env = brew_environment(work, root)

    def invoke(*args, capture=False):
        result = subprocess.run([brew, *args], cwd=work, env=env, stdin=subprocess.DEVNULL,
                                check=True, timeout=900, stdout=subprocess.PIPE if capture else None,
                                text=True)
        return result.stdout

    for arg, expected in (("--prefix", root), ("--repository", root), ("--cellar", root / "Cellar")):
        if Path(invoke(arg, capture=True).strip()).resolve() != expected:
            raise ValueError("Homebrew did not use the disposable prefix")
    return root, invoke


def brew_lifecycle(work, archive):
    with installation(work) as (root, brew):
        check_versions(root, brew, archive)


def check_versions(root, brew, archive):
    output = root / "Library/Taps/parasxos/homebrew-rattle/Formula/rattle-arm64.rb"
    for action, version in (("install", "0.1.0"), ("upgrade", "0.1.1")):
        if action == "upgrade":
            output.unlink()
        formula.generate(archive, version, output)
        brew(action, TAPPED_NAME)
        for name in (install.LAUNCHER, install.COMPILER):
            command = root / name
            expected = root / "Cellar" / formula.NAME / version / "libexec" / name
            if not command.is_symlink() or command.resolve(strict=True) != expected:
                raise ValueError(f"{name} did not link to version {version}")
        brew("test", TAPPED_NAME)
        print(f"PASS Homebrew {action} and test {version}", flush=True)
    brew("uninstall", "--force", TAPPED_NAME)
    for name in (install.LAUNCHER, install.COMPILER, "Cellar/" + formula.NAME):
        if os.path.lexists(root / name):
            raise ValueError(f"left behind {name}")
    print("PASS Homebrew remove", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path)
    parser.add_argument("handoff", type=Path)
    parser.add_argument("--brew", action="store_true", help="also test in a disposable Homebrew copy")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="rattle-package-", dir="/private/tmp") as tmp:
        work = Path(tmp).resolve()
        archive = work / "rattle-arm64.tar.gz"
        sha = pack.pack(args.prefix.resolve(strict=True), args.handoff.resolve(strict=True), archive)
        offline(work, archive, sha)
        if args.brew:
            brew_lifecycle(work, archive)
        else:
            formula.generate(archive, "0.1.0", work / "Formula/rattle-arm64.rb")
            print("PASS formula generation. Homebrew lifecycle requires --brew.")


if __name__ == "__main__":
    main()
