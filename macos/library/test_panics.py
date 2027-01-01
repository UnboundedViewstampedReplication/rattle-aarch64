#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Panic inside one of two libraries in a process, built with `--contain`, and go on with the other.
Takes the compiler as `build.py` does:

  python3 macos/library/test_panics.py --image MY_IMAGE
"""
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
PANICS = HERE / "panics"
PLAIN = """#include "fragile.h"
int main(void) { refuse(6); refuse(7); return 0; }
"""


def main():
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        build = [sys.executable, "-B", HERE / "build.py", *sys.argv[1:], PANICS / "fragile.crates",
                 "--name", "fragile", "--dylib"]
        subprocess.run([*build, "--contain", "-o", work / "one"], check=True)
        subprocess.run([*build, "-o", work / "plain"], check=True)
        libraries = work / "one/libfragile.dylib", work / "two.dylib"
        shutil.copy(*libraries)
        clang = ["/usr/bin/xcrun", "clang", "-Wall", "-Werror"]
        subprocess.run([*clang, PANICS / "host.c", f"-I{work / 'one'}", "-o", work / "host"], check=True)

        def expect(what, command, status, said, error):
            done = subprocess.run(command, capture_output=True, text=True, timeout=120)
            if done.returncode != status or said not in done.stdout or error not in done.stderr:
                sys.exit(f"FAIL {what}: status {done.returncode}\n{done.stdout}{done.stderr}")
            print(f"PASS {what}")

        after = "a local is dropped\nthe host goes on\n"  # The healthy library's, and only that.
        for mode, message in (("refuse", ":\nseven is refused\n"), ("pick", ":\nindex out of bounds\n"),
                              ("sink", "stopped without a message, as a full stack does\n")):
            expect(f"{mode}: the call fails, the library is retired, its sibling and the host go on",
                   [work / "host", mode, *libraries], 0, message + after, "")
        expect("a panic on a thread of the library's own ends the host",
               [work / "host", "astray", *libraries], -signal.SIGILL, "", "seven is refused")

        (work / "plain.c").write_text(PLAIN)
        plain = work / "plain"
        subprocess.run([*clang, work / "plain.c", f"-I{plain}", plain / "libfragile.dylib",
                        f"-Wl,-rpath,{plain}", "-o", work / "ends"], check=True)
        expect("without --contain the same panic ends the host", [work / "ends"], -signal.SIGILL, "",
               "seven is refused")


if __name__ == "__main__":
    main()
