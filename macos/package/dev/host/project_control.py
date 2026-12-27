#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise explicit project proof files with the installed driver and test prelude."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def compile_project(prefix, work, output):
    sys.path.insert(0, str(prefix / "share/rattle/host"))
    import build

    manifest = work / "app.crates"
    crates = build.roots(manifest)
    if [name for name, _, _ in crates] != ["core", "app"]:
        raise ValueError("unexpected project control graph")
    crates[0] = ("core", work / "core.rt", ())
    build.compile_graph(manifest, work / output, crates, True, fixture=True)


def check(prefix):
    os.environ.update(RATTLE_MACOS_MIN="26.0", MACOSX_DEPLOYMENT_TARGET="26.0",
                      RATTLE_PROOF_CACHE="off")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve() / "explicit proof"
        shutil.copytree(HERE / "project-example", work)
        (work / "core.rt").write_text('#[lang = "prelude"] pub mod prelude {}\n')
        compile_project(prefix, work, "accepted")
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", work / "accepted"], check=True)
        subprocess.run([work / "accepted"], check=True)
        print("PASS project spec, explicit omega proof and signed execution", flush=True)

        proof = work / "proofs/Lib.antt"
        proof.write_text(proof.read_text().replace("λ _. omega", "λ _. 8"))
        result = subprocess.run([sys.executable, "-IB", Path(__file__).resolve(),
                                 prefix, "--broken", work], text=True, capture_output=True)
        location = f"{proof}:5:32"
        if (result.returncode != 1 or os.path.lexists(work / "rejected")
                or location not in result.stderr or "λ _. 8" not in result.stderr):
            raise ValueError("expected rejection at the broken proof term\n" + result.stderr[-2048:])
        print("PASS broken term at proofs/Lib.antt:5:32, no executable published")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path)
    parser.add_argument("--broken", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    prefix = args.prefix.resolve(strict=True)
    if args.broken:
        try:
            compile_project(prefix, args.broken, "rejected")
        except subprocess.CalledProcessError:
            sys.exit(1)
    else:
        check(prefix)
