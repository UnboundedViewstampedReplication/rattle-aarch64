#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Stack arguments of a Mac library's exports: each arrives, and for a compiler that reads them as Linux
does, the exports that it would misread are refused. Takes the compiler as `build.py` does:

  python3 macos/library/test_arguments.py --image MY_IMAGE
"""
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build

REFUSED = {
    "a 16-byte word in an odd register": "i: u64, j: u128",
    "two narrow words": "a: u64, b: u64, c: u64, d: u64, e: u64, f: u64, g: u64, h: u64, i: u8, j: u16",
    "two narrow floats": "a: f64, b: f64, c: f64, d: f64, e: f64, f: f64, g: f64, h: f64, i: f32, j: f32",
}


def main():
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        subprocess.run([sys.executable, "-B", HERE / "build.py", *sys.argv[1:], HERE / "arguments/arguments.crates",
                        "--name", "arguments", "-o", work / "arguments"], check=True)
        flags = (work / "arguments/link-flags").read_text().split()
        subprocess.run(["/usr/bin/xcrun", "clang", "-Wall", "-Werror", HERE / "arguments/host.c",
                        "-I", work / "arguments", work / "arguments/libarguments.a", *flags, "-o", work / "host"],
                       check=True)
        done = subprocess.run([work / "host"], capture_output=True, text=True, timeout=60)
        if (done.returncode, done.stdout) != (0, "4321 4321 1211000010009009 433\n"):
            sys.exit(f"FAIL {done.returncode} {done.stdout}{done.stderr}")
        print("PASS the ninth and later arguments arrive, packed ones too")

        for what, listed in REFUSED.items():
            source = work / "refused.rt"
            source.write_text(f'#[unsafe(no_mangle)]\npub extern "C" fn packed({listed}) {{}}\n')
            try:
                build.check_stacks([source])
            except ValueError as error:
                if "packed would misread `j`" not in str(error):
                    sys.exit(f"FAIL {what}: {error}")
                print(f"PASS an old compiler is refused {what}: {error}")
            else:
                sys.exit(f"FAIL {what} are accepted")


if __name__ == "__main__":
    main()
