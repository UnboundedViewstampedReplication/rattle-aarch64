#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Link and exercise a trusted Linux-produced bootstrap on Apple Silicon."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

from build import LIB_FILES, build, link, require_mac
from handoff import check_hello, digest, verify


def install(root, dest):
    require_mac()
    if dest.exists() or dest.is_symlink():
        raise ValueError(f"choose a new prefix, found {dest}")
    verify(root)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        work = Path(tmp).resolve()
        prefix = work / "prefix"
        (prefix / "bin").mkdir(parents=True)
        (prefix / "lib").mkdir()
        for name in LIB_FILES:
            shutil.copyfile(root / "lib" / name, prefix / "lib" / name)
        # Separate the cross-compiled example from the locally compiled one.
        link(root / "hello.s", work / "control")
        check_hello(work / "control")
        print("PASS Linux-generated hello.s ran on macOS", flush=True)
        link(root / "bootstrap.s", prefix / "bin/rattle-bootstrap")
        build(prefix, root / "hello.rt", work / "native.s", emit_asm=True)
        link(work / "native.s", work / "native")
        check_hello(work / "native")
        if digest(root / "hello.s") != digest(work / "native.s"):
            raise ValueError("native assembly differs from the Linux bootstrap's output")
        shutil.copyfile(root / "SHA256SUMS", prefix / "handoff.sha256")
        prefix.rename(dest)
    print("PASS N01 native bootstrap compiler emitted matching hello assembly and ran the program")
    print(f"Installed {dest / 'bin/rattle-bootstrap'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("handoff", type=Path)
    parser.add_argument("prefix", type=Path)
    args = parser.parse_args()
    try:
        install(args.handoff.resolve(strict=True), args.prefix.absolute())
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"bootstrap: {error}\n")


if __name__ == "__main__":
    main()
