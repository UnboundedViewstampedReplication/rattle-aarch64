#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""From an empty directory, build a two-crate archive with the installed driver and call it from C."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_library import TESTS, expect


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="Mac kit installation prefix")
    args = parser.parse_args()
    driver = args.prefix.resolve(strict=True) / "bin/rattle-mac"
    with tempfile.TemporaryDirectory(prefix="library test ") as tmp:
        work = Path(tmp).resolve()
        for name in ("app.crates", "dep.rt", "app.rt", "host.c"):
            shutil.copyfile(TESTS / name, work / name)
        cmd = [driver, "staticlib", "app.crates", "-o", "out"]
        out = work / "out"
        refused = subprocess.run(cmd, cwd=work, capture_output=True, text=True)
        if not refused.returncode or "--unproved" not in refused.stderr or out.exists():
            raise SystemExit("FAIL built a library without explicit --unproved")
        subprocess.run([*cmd, "--unproved"], cwd=work, check=True)
        archive = out / "librattle_exports.a"
        subprocess.run(["/usr/bin/xcrun", "lipo", archive, "-verify_arch", "arm64"], check=True)
        refused = subprocess.run([*cmd, "--unproved"], cwd=work, capture_output=True, text=True)
        if not refused.returncode or "new output directory" not in refused.stderr:
            raise SystemExit("FAIL accepted an existing output directory")
        flags = (out / "link-flags").read_text().split()
        subprocess.run(["/usr/bin/xcrun", "clang", "-Wall", "-Werror", "host.c", "-Iout",
                        archive, *flags, "-o", "client"], cwd=work, check=True)
        expect("a C client calls both crates in the installed kit's archive", work / "client",
               "add 42\ntotal of 3 bytes is 6\ntotal of 3 bytes is 294\n6 28 294 1 2\n")


if __name__ == "__main__":
    main()
