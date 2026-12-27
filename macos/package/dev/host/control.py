#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise the installed proof pipeline with the upstream tests' empty prelude."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def run(prefix, work, negative):
    sys.path.insert(0, str(prefix / "share/rattle/host"))
    import build

    # Minimal language fixture from rattle/tests/prover/files/trial.sh.
    (work / "core.rt").write_text('#[lang = "prelude"] pub mod prelude {}\n')
    body = 8 if negative else 0
    (work / "helper.rt").write_text(
        f"pub fn choice() -> u8 ensures {{ result ≡ 0 }} {{ {body} }}\n")
    (work / "app.rt").write_text(
        "fn main() -> u8 ensures { result ≡ 0 } { helper::choice() }\n")
    source = work / "app.crates"
    source.write_text("helper helper.rt\napp app.rt helper\n")
    crates = build.roots(source)
    if [name for name, _, _ in crates] != ["core", "helper", "app"]:
        raise ValueError("unexpected control graph")
    crates[0] = ("core", work / "core.rt", ())
    output = work / "checked"
    build.compile_graph(source, output, crates, True, fixture=True)
    subprocess.run([output], check=True)


def check(prefix):
    os.environ.update(RATTLE_MACOS_MIN="26.0", MACOSX_DEPLOYMENT_TARGET="26.0")
    with tempfile.TemporaryDirectory() as tmp:
        run(prefix, Path(tmp), False)
    with tempfile.TemporaryDirectory() as tmp:
        result = subprocess.run([sys.executable, "-IB", Path(__file__).resolve(),
                                 prefix, "--negative", tmp], text=True, capture_output=True)
        if (result.returncode != 1 or (Path(tmp) / "checked").exists()
                or "goal returns" not in result.stderr or "result = 8" not in result.stderr):
            raise ValueError("failure did not identify the false contract\n" + result.stderr[-2048:])
    print("PASS 3-crate proof fixture, signed Mac execution and rejected false postcondition")
    print("The fixture uses the empty test prelude. Run a std project separately.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path)
    parser.add_argument("--negative", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.negative:
        run(args.prefix.resolve(strict=True), args.negative, True)
    else:
        check(args.prefix.resolve(strict=True))
