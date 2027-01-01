#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Prepare a checked standalone preview and record both source revisions."""
import argparse
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile

import install
import lifecycle
import pack


def git(*args):
    return subprocess.check_output(["git", *args], cwd=pack.REPO, text=True, timeout=30).strip()


def write_inputs(prefix, source, output):
    binary = prefix / install.COMPILER
    install.verify_binary(binary)
    subprocess.run(["/usr/bin/lipo", binary, "-verify_arch", "arm64"], check=True, timeout=30)
    loads = subprocess.check_output(["xcrun", "otool", "-l", binary], text=True, timeout=30)
    if not re.search(r"^\s*minos 15\.0(?:\.0)?$", loads, re.M):
        raise ValueError("the compiler must target macOS 15.0")
    commit, tree = git("rev-parse", "HEAD", "HEAD^{tree}").splitlines()
    if git("status", "--porcelain", "--untracked-files=normal", "--", "macos", install.RUNTIME):
        raise ValueError("release scripts or Mac compiler support changed since checkout")
    metadata = {
        "compiler_commit": (source / "SOURCE").read_text().strip(),
        "runtime_commit": commit,
        "runtime_tree": tree,
        "linux_build": os.environ.get("BOOTSTRAP_RUN"),
        "mac_build": os.environ.get("GITHUB_RUN_ID"),
        "attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
        "compiler_sha256": install.digest(binary),
        "linux_manifest_sha256": install.digest(source / "SHA256SUMS"),
        "min_macos": "15.0",
        "build_os": platform.mac_ver()[0],
        "build_chip": subprocess.check_output(["sysctl", "-n", "machdep.cpu.brand_string"],
                                              text=True, timeout=30).strip(),
        "architecture": "arm64", "signature": "adhoc",
        "compiler": "compiler/cli/bootstrap", "backend": "baseline", "proved": False,
        "clang": subprocess.check_output(["xcrun", "clang", "--version"], text=True).splitlines()[0],
    }
    (output / "BUILD.json").write_text(json.dumps(metadata, indent=2, sort_keys=True) + "\n")
    for path, target in ((source / "inputs.txt", "linux-inputs.txt"),
                         (source / "SHA256SUMS", "handoff.sha256"),
                         (Path(install.__file__), "install.py"),
                         (Path(__file__).with_name("BOTTLE.md"), "BOTTLE.md"),
                         (Path(__file__).with_name("README.md"), "README.md")):
        shutil.copyfile(path, output / target)


def prepare(prefix, source, dest):
    install.require_mac()
    if os.path.lexists(dest):
        raise ValueError("choose a new output directory")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        work = Path(tmp).resolve()
        pending = work / "preview"
        pending.mkdir()
        write_inputs(prefix, source, pending)
        archive = pending / "rattle-arm64.tar.gz"
        digest = pack.pack(prefix, source, archive)
        lifecycle.offline(work, archive, digest)
        checks = install.manifest(pending, {f.name for f in pending.iterdir()})
        (pending / "SHA256SUMS").write_text(checks)
        print((pending / "BUILD.json").read_text(), flush=True)
        print(checks, flush=True)
        pending.rename(dest)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("prefix", type=Path)
    cli.add_argument("handoff", type=Path)
    cli.add_argument("destination", type=Path)
    args = cli.parse_args()
    prepare(args.prefix.resolve(strict=True), args.handoff.resolve(strict=True),
            args.destination.absolute())
