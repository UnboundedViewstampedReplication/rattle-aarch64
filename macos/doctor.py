#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Discover the linker, SDK and runtime, then assemble, sign and execute an ARM64 probe."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "bootstrap"))
import build
import macho


def output(*args):
    return subprocess.check_output(args, timeout=30, stdin=subprocess.DEVNULL, text=True).strip()


def installed(prefix):
    compiler = prefix / "bin/rattle-bootstrap"
    if compiler.is_symlink() or not compiler.is_file() or not os.access(compiler, os.X_OK):
        raise ValueError(f"no installed compiler at {compiler}")
    output("/usr/bin/lipo", compiler, "-verify_arch", "arm64")
    output("/usr/bin/codesign", "--verify", "--strict", compiler)
    records = (prefix / "handoff.sha256").read_text().splitlines()
    for name in build.LIB_FILES:
        path = prefix / "lib" / name
        if path.is_symlink() or not path.is_file() or not path.stat().st_size:
            raise ValueError(f"missing library input {name}")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if records.count(f"{digest}  lib/{name}") != 1:
            raise ValueError(f"library input differs from compiler handoff: {name}")
    return {"compiler": str(compiler), "library_files": len(build.LIB_FILES)}


def inspect(prefix=None):
    build.require_mac()
    os_version = output("/usr/bin/sw_vers", "-productVersion")
    if int(os_version.split(".")[0]) < 13:
        raise ValueError("macOS 13 or later is required")
    mode = os.environ.get("RATTLE_LINKER", "") or "auto"
    if mode == "auto":
        mode = "lld" if os_version.startswith(("13.", "14.", "15.")) else "apple"
    if mode not in ("apple", "lld"):
        raise ValueError("RATTLE_LINKER must be auto, apple or lld")
    info = {"os": os_version, "arch": platform.machine(), "python": sys.executable,
            "clang": output("xcrun", "--find", "clang"), "linker": mode,
            "codesign": shutil.which("codesign"), "runtime": str(build.cross.LINK.parent)}
    if mode == "lld":
        info.update(sdk=str(macho.sdk()), driver=shutil.which(macho.find_lld()))
    else:
        info.update(sdk=output("xcrun", "--show-sdk-path"), driver=output("xcrun", "--find", "ld"))
    for name in ("clang", "driver", "codesign"):
        if not info[name] or not os.access(info[name], os.X_OK):
            raise ValueError(f"missing executable for {name}")
    if prefix is not None:
        info.update(installed(prefix))
    with tempfile.TemporaryDirectory(prefix="rattle doctor ") as tmp:
        exe = Path(tmp) / "probe"
        build.link(HERE / "probe.s", exe)
        output("/usr/bin/codesign", "--verify", "--strict", exe)
        for args in ([], ["one", "two"]):
            result = subprocess.run([exe, *args], stdin=subprocess.DEVNULL, capture_output=True,
                                    timeout=10)
            if result.returncode != 1 + len(args) or result.stdout or result.stderr:
                raise ValueError(f"runtime probe failed on {mode}: {result.returncode} "
                                 f"{result.stderr[:512]!r}")
    info["runtime_probe"] = "passed"
    return info


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--prefix", type=Path, help="check the installed compiler and library too")
    args = cli.parse_args()
    try:
        print(json.dumps(inspect(args.prefix), sort_keys=True))
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        cli.exit(1, f"doctor: {error}\n")
