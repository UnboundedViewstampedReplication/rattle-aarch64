#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Require a Rattle verdict on a project's proved crates: prove.py PREFIX proof.crates

The proof driver and cache of macos/package/dev/host, with PREFIX's compiler,
library and logic. No executable is made here.
"""
from pathlib import Path
import sys
import tempfile

sys.dont_write_bytecode = True
MACOS = Path(__file__).resolve().parents[1]
HOST = MACOS / "package/dev/host"
if not HOST.is_dir():
    HOST = MACOS.parent / "host"  # Installed under share/rattle.
sys.path[:0] = [str(HOST), str(MACOS)]
import build  # noqa: E402
import proof  # noqa: E402
import proof_cache  # noqa: E402


def main():
    prefix, manifest = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(strict=True)
    build.LIBRARY = prefix / "share/rattle/library"
    crates = build.roots(manifest)
    with tempfile.TemporaryDirectory(prefix="rattle-prove-") as work:
        proof.verify(prefix / "bin/rattle-host", prefix / "share/rattle", crates,
                     Path(work).resolve(), cache=proof_cache.directory())


if __name__ == "__main__":
    main()
