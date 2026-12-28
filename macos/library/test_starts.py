#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Many starts of one linked and two loaded libraries, some after the host has reserved 40 GiB of
address space, and what a host sees when a stack can't be placed. Takes the compiler as `build.py`
does:

  python3 macos/library/test_starts.py --image MY_IMAGE
"""
import os
from pathlib import Path
import platform
import signal
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
PLAIN, RESERVED = 300, 100


def main():
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        for name, options in (("fixed", ["--explicit-start"]),
                              ("left", ["--dylib", "--explicit-start"]), ("right", ["--dylib"])):
            subprocess.run([sys.executable, "-B", HERE / "build.py", *sys.argv[1:], *options,
                            HERE / "instances/counter.crates", "--name", name, "-o", work / name],
                           check=True)
        clang = ["/usr/bin/xcrun", "clang", "-Wall", "-Werror"]
        subprocess.run([*clang, HERE / "starts/host.c", f"-I{work / 'fixed'}",
                        work / "fixed/libfixed.a", *(work / "fixed/link-flags").read_text().split(),
                        "-o", work / "host"], check=True)
        subprocess.run([*clang, "-dynamiclib", HERE / "starts/placement.c", "-o",
                        work / "placement.dylib"], check=True)
        libraries = [work / "left/libleft.dylib", work / "right/libright.dylib"]

        def host(mode, left=libraries[0], right=libraries[1], **environment):
            return subprocess.run([work / "host", mode, left, right], capture_output=True, text=True,
                                  timeout=60, env=dict(os.environ, **environment))

        def expect(what, done, status, said, complaint):
            if done.returncode != status or done.stdout != said or complaint not in done.stderr:
                sys.exit(f"FAIL {what}: status {done.returncode}\n{done.stdout}{done.stderr}")

        for mode, count, what in (("plain", PLAIN, "ordinary starts"),
                                  ("reserve", RESERVED, "starts after 40 GiB were reserved")):
            for number in range(count):
                expect(f"{what}, number {number}", host(mode), 0, "started\n", "")
            print(f"PASS {count} of {count} {what}: own state, the host's mappings as they were")

        insert = str(work / "placement.dylib")
        # The library's own stop, a trap, follows the refusal at once. It says nothing itself.
        refused = host("reserve", DYLD_INSERT_LIBRARIES=insert, PLACEMENT="refuse")
        expect("a refused stack", refused, -signal.SIGTRAP, "", "refused a mapping of ")
        if len(refused.stderr.splitlines()) != 1:
            sys.exit(f"FAIL a refused stack: it asked again\n{refused.stderr}")
        print(f"PASS a refused stack ends the process with SIGTRAP at once: {refused.stderr.strip()}")

        # Controls: the host's checks see ground that was taken, and state that is shared.
        expect("control: a stack on the host's ground",
               host("plain", DYLD_INSERT_LIBRARIES=insert, PLACEMENT="taken"), 1, "", "held(ground")
        print("PASS control: a stack put on the host's ground is found")
        expect("control: one library twice", host("plain", right=libraries[0]), 1, "", "left.add != right.add")
        print("PASS control: one library in two places is found")
    compiler = subprocess.run(["/usr/bin/xcrun", "clang", "--version"], capture_output=True,
                              text=True, check=True).stdout.splitlines()[0]
    print(f"macOS {platform.mac_ver()[0]} on {platform.machine()}, host compiler {compiler}")


if __name__ == "__main__":
    main()
