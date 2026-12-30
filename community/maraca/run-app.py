#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a trusted Maraca binary starter with rattle-mac, then run it in its project."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--unproved", action="store_true", help="explicitly skip proof checking")
    parser.add_argument("project", type=Path, help="directory containing maraca.toml")
    parser.add_argument("args", nargs=argparse.REMAINDER, help="arguments for the program")
    options = parser.parse_args()
    root = options.project.resolve()
    try:
        with (root / "maraca.toml").open("rb") as f:
            manifest = tomllib.load(f)
        seed = manifest.get("seed")
        if not isinstance(seed, dict) or seed.get("kind") != "bin":
            parser.error('expected [seed] with kind = "bin"')
        if any(value for key, value in manifest.items() if key not in {"seed", "toolchain"}):
            parser.error("only standalone starters without dependencies or policies are supported")
        if seed.get("root", "src/main.rt") != "src/main.rt" or any(
            seed.get(key) for key in ("crate_name", "crate_features", "crate_edition",
                                      "const_eval", "no_std", "o3", "unproved_tests")
        ):
            parser.error("expected a standard src/main.rt starter without custom build options")
        source = root / "src/main.rt"
        original = source.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            # Only adapt the exact first line that maraca new emits. Keep modules
            # and proof files beside their root. Never write into the checkout.
            if original.splitlines()[:1] == [b'#![targets("x86_64-linux")]']:
                print("Adding aarch64-linux to a temporary copy of src/main.rt", file=sys.stderr)
                for folder in ("src", "proofs", "specs", "lemmas"):
                    if (root / folder).is_dir():
                        shutil.copytree(root / folder, work / folder)
                source = work / "src/main.rt"
                source.write_bytes(original.replace(b'"x86_64-linux"',
                                                    b'"x86_64-linux", "aarch64-linux"', 1))
            output = work / "app"
            mode = "--unproved" if options.unproved else "--prove"
            build = subprocess.run(["rattle-mac", source, mode, "-o", output], stdout=sys.stderr)
            if build.returncode:
                return build.returncode
            return subprocess.run([output, *options.args], cwd=root).returncode
    except (OSError, tomllib.TOMLDecodeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    status = main()
    sys.exit(status if status >= 0 else 128 - status)
