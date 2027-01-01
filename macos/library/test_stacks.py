#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Where a library's stacks lie on this Mac: what is asked of macOS, what comes back, and what happens
to sizes that can't be had. Takes the compiler as `build.py` does:

  python3 macos/library/test_stacks.py --image MY_IMAGE
"""
import os
from pathlib import Path
import platform
import signal
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def main():
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        subprocess.run([sys.executable, "-B", HERE / "build.py", *sys.argv[1:], "--dylib",
                        HERE / "stacks/stacks.crates", "--name", "stacks", "-o", work / "stacks"],
                       check=True)
        clang = ["/usr/bin/xcrun", "clang", "-Wall", "-Werror"]
        subprocess.run([*clang, HERE / "stacks/host.c", "-o", work / "host"], check=True)
        subprocess.run([*clang, "-dynamiclib", HERE / "stacks/watch.c", "-o", work / "watch.dylib"],
                       check=True)

        for plant in ([], ["-DPLANT_PLACED"]):
            subprocess.run([*clang, *plant, f"-I{HERE.parents[1] / 'rattle/compiler/backend/aarch64/macos'}",
                            HERE / "stacks/bounds.c", "-o", work / "bounds"], check=True)
            done = subprocess.run([work / "bounds"], capture_output=True, text=True, timeout=60)
            if (done.returncode, "judged wrong" in done.stdout) != ((1, True) if plant else (0, False)):
                sys.exit(f"FAIL the check of a placement {plant}: {done.returncode} {done.stdout}")
            print(f"PASS control: a bound that wraps: {done.stdout.strip()}" if plant else
                  f"PASS the check of a placement, {done.stdout.strip()} at its edges")

        def host(how, *size):
            return subprocess.run([work / "host", work / "stacks/libstacks.dylib", *size], capture_output=True,
                                  text=True, timeout=120,
                                  env=dict(os.environ, DYLD_INSERT_LIBRARIES=str(work / "watch.dylib"),
                                           STACKS=how))

        for how, what in (("watch", "as the library asks"), ("hint", "with an occupied hint added")):
            done = host(how)
            lines = done.stdout.splitlines()
            if done.returncode != 0 or lines[1:] != ["threads with a stack work"]:
                sys.exit(f"FAIL {what}: status {done.returncode}\n{done.stdout}{done.stderr}")
            words = lines[0].split()
            local, low, end, guard, page = (int(words[at]) for at in (1, 3, 4, 6, 8))
            asked = [[int(n) for n in line.split()[1:]] for line in done.stderr.splitlines()
                     if line.startswith("map ")]
            got = [(at, length) for _, _, length, _, at in asked if at]
            for at, fixed, length, hint, given in asked:
                if at or fixed:
                    sys.exit(f"FAIL {what}: the library asked for a place, at {at:#x}, fixed {fixed}")
                if given and (given % page or given + length >= 1 << 47
                              or (hint and given == hint)):
                    sys.exit(f"FAIL {what}: {length} bytes at {given:#x}, hint {hint:#x}")
            # The borrowed stack is one of the mappings, without its guard at the bottom.
            holding = [(at, length) for at, length in got if at < local < at + length]
            if not holding or low != holding[0][0] + guard or end < sum(holding[0]) or guard < page:
                sys.exit(f"FAIL {what}: the local {local:#x} is in {holding}, region {low:#x}")
            print(f"PASS {what}: {len(got)} mappings of a megabyte or more given of {len(asked)} asked, none at a chosen "
                  f"place, each aligned to {page} and ending below 2^47; a guard of {guard} bytes; "
                  "earlier mappings intact")

        # Sizes that would wrap or can't be had. The library has no way to hand the refusal back.
        for size in (2**64 - 1, 2**64 - 4096, 2**63, 2**48, 2**47):
            done = host("watch", str(size))
            refused = [int(line.split()[3]) for line in done.stderr.splitlines()
                       if line.startswith("map ") and line.endswith(" 0")]
            # The library caps a size at 2^48 before it adds to it, so nothing wraps to a small one.
            if (done.returncode != -signal.SIGTRAP or "returned" in done.stdout or not refused
                    or min(refused) < min(size, 2**48)):
                sys.exit(f"FAIL a stack of {size:#x}: status {done.returncode}\n{done.stdout}{done.stderr}")
            print(f"PASS a thread stack of {size:#x}: macOS refuses {min(refused):#x} bytes, "
                  "and the library ends the process with SIGTRAP")

        for how, what in (("crooked", "a mapping that doesn't start a page"),
                          ("high", "a mapping that ends above the user's addresses")):
            done = host(how)
            if done.returncode != -signal.SIGTRAP or done.stdout:
                sys.exit(f"FAIL {what}: status {done.returncode}\n{done.stdout}{done.stderr}")
            print(f"PASS {what} is refused, and the library ends the process with SIGTRAP")

        bare = host("unguarded")
        if bare.returncode != 1 or "below == VM_PROT_NONE" not in bare.stderr:
            sys.exit(f"FAIL control: status {bare.returncode}\n{bare.stdout}{bare.stderr}")
        print("PASS control: a stack without its guard is found")
    print(f"macOS {platform.mac_ver()[0]} on {platform.machine()}")


if __name__ == "__main__":
    main()
