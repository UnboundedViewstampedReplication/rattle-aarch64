#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Export a dependency and an application in a static library, and call both from C and from Rust, in
a sandbox that refuses a second process. Takes the compiler as `build.py` does:

  python3 macos/library/test_library.py --image MY_IMAGE
"""
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
TESTS = HERE / "tests"
ALONE = "(version 1)(allow default)(deny process-fork)"


def alone(program):
    return subprocess.run(["/usr/bin/sandbox-exec", "-p", ALONE, program], capture_output=True,
                          text=True, timeout=60)


def expect(what, program, output):
    result = alone(program)
    if result.returncode != 0 or result.stdout != output:
        sys.exit(f"FAIL {what}: status {result.returncode}\n{result.stdout}{result.stderr}")
    print(f"PASS {what}")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        out = work / "out"
        subprocess.run([sys.executable, "-B", HERE / "build.py", *sys.argv[1:], TESTS / "app.crates",
                        "-o", out], check=True)
        flags = (out / "link-flags").read_text().split()
        clang = ["/usr/bin/xcrun", "clang", "-Wall", "-Werror"]
        subprocess.run([*clang, TESTS / "host.c", f"-I{out}", out / "librattle_exports.a", *flags,
                        "-o", work / "c"], check=True)
        subprocess.run(["rustc", "--edition=2021", TESTS / "host.rs", f"-L{out}",
                        *(f"-Clink-arg={flag}" for flag in flags), "-o", work / "rust"], check=True)
        expect("a C host calls both", work / "c",
               "add 42\ntotal of 3 bytes is 6\ntotal of 3 bytes is 294\n6 28 294 1 2\n")
        expect("a Rust host calls both", work / "rust",
               "add 42\ntotal of 3 bytes is 294\n294\ncaught true\n")
        subprocess.run([*clang, TESTS / "forks.c", "-o", work / "forks"], check=True)
        if alone(work / "forks").returncode != 1:
            sys.exit("FAIL the sandbox let a process fork")
        print("PASS the sandbox refuses a second process")


if __name__ == "__main__":
    main()
