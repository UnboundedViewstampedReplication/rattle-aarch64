#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check a library that has no main with the installed driver and the empty test prelude."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def check_once(prefix, work):
    sys.path.insert(0, str(prefix / "share/rattle/host"))
    import build

    manifest = work / "lib.crates"
    crates = build.roots(manifest)
    if [name for name, _, _ in crates] != ["core", "answer"]:
        raise ValueError("unexpected library control graph")
    crates[0] = ("core", work / "core.rt", ())
    build.check_library(manifest, crates, fixture=True)


def check(prefix):
    os.environ.update(RATTLE_MACOS_MIN="26.0", MACOSX_DEPLOYMENT_TARGET="26.0",
                      RATTLE_PROOF_CACHE="off")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve() / "library"
        shutil.copytree(HERE / "library-example", work)
        (work / "core.rt").write_text('#[lang = "prelude"] pub mod prelude {}\n')
        run = [sys.executable, "-IB", Path(__file__).resolve(), prefix, "--once", work]
        accepted = subprocess.run(run, text=True, capture_output=True)
        if accepted.returncode or "Rattle verdict" in accepted.stderr:
            raise ValueError("expected the library to pass\n" + accepted.stderr[-2048:])
        print("PASS library without main: contracts and the omega tactic checked", flush=True)

        source = work / "src/lib.rt"
        source.write_text(source.read_text().replace("specs.status }", "1 }"))
        refused = subprocess.run(run, text=True, capture_output=True)
        where = f"{work / 'proofs/Lib.antt'}:5:32"
        if refused.returncode != 1 or where not in refused.stderr or "`omega`" not in refused.stderr:
            raise ValueError("expected omega to refuse the changed postcondition\n"
                             + refused.stderr[-2048:])
        print("PASS changed postcondition refused at proofs/Lib.antt:5:32")

        # Without a proof of its own, the report points into the source.
        (work / "proofs/Lib.antt").unlink()
        plain = subprocess.run(run, text=True, capture_output=True)
        where = f"{source}:1:"
        if plain.returncode != 1 or where not in plain.stderr or "goal returns" not in plain.stderr:
            raise ValueError("expected the default tactic to refuse it\n" + plain.stderr[-2048:])
        print("PASS without a proof of its own, refused at src/lib.rt, line 1")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path)
    parser.add_argument("--once", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    prefix = args.prefix.resolve(strict=True)
    if args.once:
        try:
            check_once(prefix, args.once)
        except subprocess.CalledProcessError:
            sys.exit(1)
    else:
        check(prefix)
