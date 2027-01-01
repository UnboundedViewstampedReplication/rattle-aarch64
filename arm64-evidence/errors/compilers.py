#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build this checkout's small compiler for ARM64 Linux and for Apple Silicon from one set of objects, on a Mac.

    compilers.py SEED BUNDLE OUT --manifest-sha256 DIGEST

SEED is a trusted `rattle-host`, and BUNDLE has the three generated sources (macos/rebuild/REGENERATE.md).
The small compiler is `compiler/cli/bootstrap`: the front end and the baseline generator, with no prover.
OUT gets `linux`, `mac` and `compilers.json`. No theorem covers either program.
"""

import argparse
import json
from pathlib import Path
import sys
import tempfile

sys.dont_write_bytecode = True
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "macos/rebuild"))
import seed
from inputs import build, handoff
from native import COMPILER, stage


def make(compiler, bundle, manifest, out):
    build.require_mac()
    if out.exists() or out.is_symlink():
        raise ValueError(f"choose a new folder: {out}")
    generated_from = seed.verify_bundle(bundle, manifest)
    first = handoff.digest(compiler)
    with tempfile.TemporaryDirectory(dir=out.parent) as folder:
        work = Path(folder).resolve()
        units, _, identity = seed.materialize(bundle, work / "sources", True)
        stage(compiler, work / "sources", units, work / "made")
        done = work / "done"
        done.mkdir()
        objects = sorted((work / "made/objects").glob("*.object"))
        # As in bootstrap/steps.sh, a link that names no target is for Linux.
        build.run(compiler, "link", "--library-crates", build.LIBS, "--crate-name", "bootstrap", "--output", done / "linux",
                  "--unproved", *objects, cwd=work / "sources")
        (done / "linux").chmod(0o755)
        (work / "made" / COMPILER).rename(done / "mac")
        if handoff.digest(compiler) != first:
            raise ValueError("the first compiler changed during the build")
        record = {"crates": len(units), "seed": first, "compiler_id": identity, "generated_from": generated_from,
                  "linux": handoff.digest(done / "linux"), "mac": handoff.digest(done / "mac")}
        (done / "compilers.json").write_text(json.dumps(record, indent=1) + "\n")
        done.rename(out)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("seed", type=Path)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--manifest-sha256", required=True)
    options = parser.parse_args()
    print(json.dumps(make(options.seed.resolve(strict=True), options.bundle.resolve(strict=True),
                          options.manifest_sha256, options.out.absolute()), indent=1))


if __name__ == "__main__":
    main()
