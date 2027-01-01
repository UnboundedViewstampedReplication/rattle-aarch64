#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Call an ordinary Rattle program from a C host.

usage: check.py --kit PREFIX

The host runs runs.rt four times in its own process and requires each status. It is then told to require a
wrong status, and has to fail there. A file without `main` has to be refused. """
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
EXPECTED = ("run 1\nfirst run returned 3\nrun 2\nsecond run returned 4\nrun 3\n"
            "third run panicked, the host goes on\na fourth run is refused\n")


def need(condition, message):
    if not condition:
        sys.exit(f"check: {message}")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--kit", type=Path, required=True)
    kit = parser.parse_args().kit.resolve(strict=True)
    embed = [sys.executable, "-B", HERE / "embed.py"]
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder).resolve()
        out = work / "out"
        subprocess.run([*embed, HERE / "runs.rt", "--kit", kit, "--name", "runs", "-o", out], check=True)
        flags = (out / "link-flags").read_text().split()
        subprocess.run(["/usr/bin/xcrun", "clang", "-Wall", "-Werror", HERE / "host.c", f"-I{out}",
                        out / "libruns.a", *flags, "-o", work / "host"], check=True)

        ran = subprocess.run([work / "host"], capture_output=True, text=True, timeout=60)
        need((ran.returncode, ran.stdout) == (0, EXPECTED),
             f"the host ended with {ran.returncode}:\n{ran.stdout}{ran.stderr}")
        print(ran.stdout, end="")
        wrong = subprocess.run([work / "host", "9"], capture_output=True, text=True, timeout=60)
        need(wrong.returncode == 1 and "didn't return the required status" in wrong.stderr,
             f"a wrong status was accepted: {wrong.returncode} {wrong.stderr}")
        print("refused: a required status of 9 for the first run")

        (work / "no.rt").write_text("pub fn other() {}\n")
        none = subprocess.run([*embed, work / "no.rt", "--kit", kit, "--name", "no", "-o", work / "no"],
                              capture_output=True, text=True)
        need(none.returncode != 0 and "needs one `fn main()`" in none.stderr,
             f"a file without `main` was accepted: {none.stderr}")
        print("refused: a file without `main`")


if __name__ == "__main__":
    main()
