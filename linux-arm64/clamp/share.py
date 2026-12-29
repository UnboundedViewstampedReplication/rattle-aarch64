#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""share.py SOURCE GENERATED NEW_SHARE

The logic/ and library/ that check.py needs, from SOURCE, a tree of the compiler's revision. GENERATED
holds that compiler's generated files; each logic library that it names must have the hash it gives.
"""
import hashlib
from pathlib import Path
import shutil
import sys
import tempfile

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "macos/package/dev/host")]
import inputs  # noqa: E402


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    source, generated, share = (Path(a).resolve() for a in sys.argv[1:])
    share.mkdir()
    recorded = {inputs.HASHES: hashlib.sha256((generated / inputs.HASHES).read_bytes()).hexdigest()}
    with tempfile.TemporaryDirectory() as tmp:
        count = inputs.logic(share / "logic", source, generated, recorded, Path(tmp).resolve())
    for name in inputs.CRATES:
        shutil.copytree(source / "rattle/library" / name, share / "library" / name)
    print(f"{count} logic libraries and {len(inputs.CRATES)} library crates in {share}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError) as error:
        sys.exit(f"share: {error}")
