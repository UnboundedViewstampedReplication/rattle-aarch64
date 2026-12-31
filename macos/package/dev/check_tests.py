#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise the packaged test command offline on Apple Silicon."""
import argparse
from pathlib import Path
import subprocess
import tempfile

EXAMPLES = Path(__file__).resolve().parent / "test-example"


def check(kit):
    def run(*args, status=0, lines=()):
        command = [kit / "bin/rattle-mac", "test", *args]
        result = subprocess.run(command, capture_output=True, text=True, timeout=120)
        if result.returncode != status or any(line not in result.stdout.splitlines() for line in lines):
            raise SystemExit(f"{command} returned {result.returncode}, expected {status} and {lines!r}\n"
                             f"{result.stdout}{result.stderr}")
        return result.stdout.splitlines()

    names = run(EXAMPLES / "square.rt", "--list", "--crate-name", "square")
    if [row.split()[1] for row in names] != ["square::one_squared", "square::three_squared", "square::zero_squared"]:
        raise SystemExit(f"unexpected discovery: {names!r}")
    run(EXAMPLES / "square.rt", "--crate-name", "square", "--filter", names[1].split()[0],
        lines=("ok      square::three_squared", "1 passed, 0 failed, 0 ignored"))
    run(EXAMPLES / "square.rt", "--filter", "missing", status=2)
    run(EXAMPLES / "app.crates", lines=("ok      app::sum_of_squares", "1 passed, 0 failed, 0 ignored"))
    run(EXAMPLES / "protocol.rt", status=1, lines=(
        "ignored app::must_be_skipped", "ok      app::expected_panic", "FAILED  app::nonzero_status: returned an error",
        "io", "ok      app::writes_to_stdout", "2 passed, 1 failed, 1 ignored"))
    with tempfile.TemporaryDirectory() as tmp:
        seed = Path(tmp) / "new seed"
        (seed / "src").mkdir(parents=True)
        manifest = seed / "maraca.toml"
        manifest.write_text('[seed]\nname = "square"\nkind = "bin"\n[dependencies]\n')
        source = seed / "src/main.rt"
        original = b'#![targets("x86_64-linux")]\n' + (EXAMPLES / "square.rt").read_bytes()
        source.write_bytes(original.replace(b"square(3), 9", b"square(3), 8"))
        before = source.read_bytes()
        run(seed, status=1, lines=("FAILED  square::three_squared: panicked", "ok      square::zero_squared",
                                    "2 passed, 1 failed, 0 ignored"))
        if source.read_bytes() != before:
            raise SystemExit("test modified the project")
        manifest.write_text(manifest.read_text() + 'other = "0.1.0"\n')
        run(manifest, "--list", status=2)
    print("PASS: file, project, starter, failure, panic, ignore, I/O and selection")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    check(parser.parse_args().kit.resolve(strict=True))
