#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a trusted Maraca binary starter with rattle-mac, then run it in its project."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import starter


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--unproved", action="store_true", help="explicitly skip proof checking")
    parser.add_argument("project", type=Path, help="directory containing maraca.toml")
    parser.add_argument("args", nargs=argparse.REMAINDER, help="arguments for the program")
    options = parser.parse_args()
    root = options.project.resolve()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            source, _ = starter.prepare(root, work)
            output = work / "app"
            mode = "--unproved" if options.unproved else "--prove"
            build = subprocess.run(["rattle-mac", source, mode, "-o", output], stdout=sys.stderr)
            if build.returncode:
                return build.returncode
            return subprocess.run([output, *options.args], cwd=root).returncode
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    status = main()
    sys.exit(status if status >= 0 else 128 - status)
