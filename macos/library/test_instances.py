#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""One static Rattle library and two dynamic ones, which start when asked, in one process. Takes the
compiler as `build.py` does:

  python3 macos/library/test_instances.py --image MY_IMAGE
"""
from pathlib import Path
import signal
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
INSTANCES = HERE / "instances"


def main():
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        for name, options in (("fixed", []), ("left", ["--dylib", "--explicit-start"]),
                              ("right", ["--dylib", "--explicit-start"])):
            subprocess.run([sys.executable, "-B", HERE / "build.py", *sys.argv[1:], *options,
                            INSTANCES / "counter.crates", "--name", name, "-o", work / name], check=True)
        subprocess.run(["/usr/bin/xcrun", "clang", "-Wall", "-Werror", INSTANCES / "host.c",
                        f"-I{work / 'fixed'}", work / "fixed/libfixed.a",
                        *(work / "fixed/link-flags").read_text().split(), "-o", work / "host"], check=True)
        for what, mode, status, said in (
                ("three instances have their own state, on nine threads", "run", 0,
                 "three instances, three totals\n"),
                ("a call before the start ends the host", "early", -signal.SIGILL, ""),
                ("the start of one doesn't start the other", "other", -signal.SIGILL, "")):
            done = subprocess.run([work / "host", mode, work / "left/libleft.dylib",
                                   work / "right/libright.dylib"], capture_output=True, text=True, timeout=60)
            if (done.returncode, done.stdout, done.stderr) != (status, said, ""):
                sys.exit(f"FAIL {what}: status {done.returncode}\n{done.stdout}{done.stderr}")
            print(f"PASS {what}")


if __name__ == "__main__":
    main()
