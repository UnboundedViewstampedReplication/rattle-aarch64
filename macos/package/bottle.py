#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Make a local Homebrew bottle and test a one-command install in a second disposable Homebrew."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile

import formula
import install
import lifecycle

TAP = Path("Library/Taps/parasxos/homebrew-rattle")
PAYLOAD = TAP / "prebuilt/rattle-arm64.tar.gz"


def expected(archive):
    sidecar = archive.with_name(archive.name + ".sha256")
    sha = install.digest(archive)
    if sidecar.read_text() != f"{sha}  {archive.name}\n":
        raise ValueError("pack.py checksum does not match the archive")
    return sha


def staging_formula(root, archive, version, digest):
    """Use a relative location in the disposable tap. Never embed a CI machine's path."""
    payload = root / PAYLOAD
    payload.parent.mkdir(parents=True)
    with archive.open("rb") as src, payload.open("xb") as dest:
        shutil.copyfileobj(src, dest)
    if install.digest(payload) != digest:
        raise ValueError("input archive changed")
    target = root / TAP / "Formula" / (formula.NAME + ".rb")
    formula.generate(payload, version, target)
    local = f'url "{payload.resolve(strict=True).as_uri()}"'
    portable = 'url "file://#{HOMEBREW_REPOSITORY}/' + str(PAYLOAD) + '"'
    text = target.read_text()
    if text.count(local) != 1:
        raise ValueError("unexpected source formula")
    target.write_text(text.replace(local, portable))
    return target


def check_bottle(path, version, target):
    if (path.is_symlink() or not path.is_file() or not re.fullmatch(
            re.escape(f"{formula.NAME}--{version}") + r"\.arm64_[a-z0-9_]+\.bottle\.tar\.gz",
            path.name)):
        raise ValueError("expected an ARM64 Homebrew bottle")
    base = f"{formula.NAME}/{version}/"
    with tarfile.open(path, "r:gz") as tar:
        required = {base + "INSTALL_RECEIPT.json", base + ".brew/" + target.name,
                    base + "libexec/" + install.COMPILER}
        if not required <= {entry.name for entry in tar if entry.isfile()}:
            raise ValueError("bottle lacks a receipt, embedded formula or compiler")
        with tar.extractfile(base + ".brew/" + target.name) as src:
            if src.read() != target.read_bytes():
                raise ValueError("bottle formula changed")


def produce(work, archive, version, sha):
    with lifecycle.installation(work) as (root, brew):
        target = staging_formula(root, archive, version, sha)
        brew("install", "--build-bottle", lifecycle.TAPPED_NAME)
        brew("test", lifecycle.TAPPED_NAME)
        brew("bottle", "--no-rebuild", lifecycle.TAPPED_NAME)
        matches = list(work.glob("*.bottle*.tar.gz"))
        if len(matches) != 1:
            raise ValueError("expected one bottle from Homebrew")
        check_bottle(matches[0], version, target)
        return matches[0]


def verify_pour(root, version, original):
    keg = root / "Cellar" / formula.NAME / version
    receipt = json.loads((keg / "INSTALL_RECEIPT.json").read_text())
    if receipt.get("poured_from_bottle") is not True:
        raise ValueError("Homebrew did not pour the supplied bottle")
    payload = keg / "libexec"
    for name in (install.LAUNCHER, install.COMPILER):
        link = root / name
        if not link.is_symlink() or link.resolve(strict=True) != payload / name:
            raise ValueError(f"{name} did not resolve to the new keg")
    names = {p.relative_to(original).as_posix() for p in original.rglob("*") if p.is_file()}
    if (payload / "SHA256SUMS").read_bytes() != (original / "SHA256SUMS").read_bytes():
        raise ValueError("bottle does not match the input package")
    install.check_files(payload, names)
    return payload


def exercise(work, path, version, original):
    # This Homebrew has no source tap or cache from the producer.
    with lifecycle.installation(work) as (root, brew):
        copied = work / path.name
        shutil.copyfile(path, copied)
        if install.digest(path) != install.digest(copied):
            raise ValueError("bottle changed in transit")
        if (root / TAP).exists():
            raise ValueError("consumer must start without the producer tap")
        brew("install", "./" + path.name)
        if (root / TAP).exists():
            raise ValueError("bottle unexpectedly installed the source tap")
        payload = verify_pour(root, version, original)
        for ext in ("rt", "crates"):
            app = work / ("hello-" + ext)
            subprocess.run([root / install.LAUNCHER, payload / f"examples/hello.{ext}", "-o", app],
                           cwd=work, check=True, timeout=600, stdin=subprocess.DEVNULL)
            lifecycle.pack.handoff.check_hello(app)
        brew("uninstall", formula.NAME)
        for name in (install.LAUNCHER, install.COMPILER, "Cellar/" + formula.NAME):
            if os.path.lexists(root / name):
                raise ValueError(f"uninstall left {name}")
        print("PASS local Homebrew bottle install, receipt, .rt, .crates and uninstall", flush=True)


def package(archive, version, destination):
    install.require_mac()
    if destination.exists() or destination.is_symlink():
        raise ValueError("choose a new output directory")
    sha = expected(archive)
    destination.parent.mkdir(exist_ok=True, parents=True)
    # Keep Homebrew's Unix socket names short. Only final publication needs
    # a directory on the same filesystem as the destination.
    with tempfile.TemporaryDirectory(prefix="rat-btl-", dir="/private/tmp") as tmp:
        work = Path(tmp).resolve()
        producer, consumer, original = [work / name for name in ("make", "use", "package")]
        for folder in (producer, consumer, original):
            folder.mkdir()
        install.unpack(archive, original)
        bottle = produce(producer, archive, version, sha)
        digest = install.digest(bottle)
        exercise(consumer, bottle, version, original)
        with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
            publish = Path(temp) / "homebrew"
            publish.mkdir()
            result = publish / bottle.name
            shutil.copyfile(bottle, result)
            if install.digest(result) != digest or expected(archive) != sha:
                raise ValueError("input or bottle changed during validation")
            (publish / "SHA256SUMS").write_text(f"{digest}  {result.name}\n")
            (publish / "INSTALL.txt").write_text(
                "From this directory on a matching Apple Silicon Mac with Homebrew, "
                "Python 3.9+ and Xcode command line tools, run\n\n"
                f"brew install ./{result.name}\n\n"
                "Use only a trusted archive and verify SHA256SUMS against the build log.\n"
                "Run rattle-mac --help to check the launcher.\n"
                "On macOS 15 the linker also needs Darwin LLD from stable Rust.\n"
                "This baseline compiler does not check proofs.\n"
                f"To remove it run brew uninstall {formula.NAME}\n")
            install.publish(publish, destination)
        print(f"{digest}  {bottle.name}")
        print(f"brew install ./{bottle.name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="trusted pack.py output with .sha256 sidecar")
    parser.add_argument("--version", required=True, help="numeric dotted version such as 0.1.0")
    parser.add_argument("-o", "--output", required=True, type=Path, help="new directory")
    args = parser.parse_args()
    try:
        package(args.archive.resolve(strict=True), args.version, args.output.absolute())
    except (ValueError, OSError, subprocess.SubprocessError, tarfile.TarError) as error:
        parser.exit(1, f"bottle: {error}\n")
