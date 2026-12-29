#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Open, stat, directory listing and their errors through libSystem's own functions, declared by the program.

  python3 -B macos/darwin-files/check.py PREFIX
"""
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "declared"), str(HERE.parent / "observe")]
import common  # noqa: E402
import words  # noqa: E402

NAMES = ["__error", "close", "closedir", "creat", "fstat", "mkdir", "open", "opendir", "read", "readdir", "rmdir",
         "stat", "unlink", "write"]
ASSUMED = "assumed C functions, whose contracts nothing checks: "


def headers(folder, lines):
    """What the SDK's headers say of each name that the program printed, asked of the C compiler."""
    asked = []
    for name, value in (line.rsplit(" ", 1) for line in lines):
        if name == "size stat":
            asked.append((name, "sizeof(struct stat)", value))
        elif re.fullmatch(r"st_\w+", name):
            asked.append((name, f"offsetof(struct stat, {name})", value))
        elif re.fullmatch(r"d_\w+", name):
            asked.append((name, f"offsetof(struct dirent, {name})", value))
        else:
            asked.append((name, name, value))
    source = "".join(f"#include <{it}>\n" for it in ("dirent.h", "errno.h", "fcntl.h", "stddef.h", "sys/stat.h"))
    source += "".join(f'_Static_assert(({what}) == {value}, "{name}");\n' for name, what, value in asked)
    (folder / "asked.c").write_text(source)
    done = subprocess.run(["xcrun", "clang", "-arch", "arm64", "-mmacosx-version-min=26.0", "-fsyntax-only",
                           folder / "asked.c"], capture_output=True, text=True)
    return sorted(set(re.findall(r'static assertion failed[^:]*: ?"?([\w ]+)', done.stderr))), done.returncode


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    print(f"macOS {platform.mac_ver()[0]}, {platform.machine()}")
    with tempfile.TemporaryDirectory(prefix="rattle-darwin-files-") as folder:
        folder = Path(folder).resolve()
        built = subprocess.run([sys.executable, "-B", HERE.parent / "bootstrap/build.py", sys.argv[1],
                                HERE / "main.rt", "-o", folder / "program"], capture_output=True, text=True,
                               timeout=1800)
        if built.returncode:
            sys.exit(f"FAIL: the build:\n{built.stderr}")
        assumed = [line[len(ASSUMED):] for line in built.stderr.splitlines() if line.startswith(ASSUMED)]
        if len(assumed) != 1 or sorted(assumed[0].split(", ")) != NAMES:
            sys.exit(f"FAIL: the build didn't name what it assumes: {assumed}")
        print(ASSUMED + assumed[0])
        imported = subprocess.run(["nm", "-u", folder / "program"], check=True, capture_output=True,
                                  text=True).stdout.split()
        lacking = [name for name in NAMES if f"_{name}" not in imported]
        if lacking:
            sys.exit(f"FAIL: not imported from libSystem: {lacking}")
        # The runtime imports some of these names too, so the calls themselves are followed: each name has one
        # adapter, whose branch goes to libSystem's function of that name and not to the runtime's Linux calls.
        words.BODIES = dict.fromkeys(NAMES)
        try:
            places, adapters = words.adapters(folder / "program")
            print(f"all {len(NAMES)} are imports of the program, each reached by the branch of its own adapter")
            at = adapters["opendir"]
            while places[at] >> 26 != 0x25:
                at += 4
            try:
                words.adapters(words.edited(folder / "program", folder / "edited", at, 0xD503201F))
            except common.Failed as failure:
                if "opendir" in str(failure):
                    sys.exit(f"FAIL: opendir is reported with its call taken out: {failure}")
                print("control: refused: opendir's adapter with its call taken out")
            else:
                sys.exit("FAIL: opendir's adapter passed without its call")
        except common.Failed as failure:
            sys.exit(f"FAIL: the calls of the C functions: {failure}")

        def run(what):
            work = folder / what
            work.mkdir()
            done = subprocess.run([folder / "program", work, what], capture_output=True, text=True, timeout=60)
            if done.returncode:
                sys.exit(f"FAIL: {what}: status {done.returncode}\n{done.stdout}{done.stderr}")
            return done.stdout

        lines = run("layout").splitlines()
        wrong, status = headers(folder, lines)
        if status or wrong:
            sys.exit(f"FAIL: the SDK's headers say otherwise of {wrong}")
        print(f"{len(lines)} sizes, offsets and numbers are those of the SDK's headers")
        changed = [line if not line.startswith("st_size ") else "st_size 88" for line in lines]
        wrong, status = headers(folder, changed)
        if not status or wrong != ["st_size"]:
            sys.exit(f"FAIL: a changed offset was not refused for its name: {wrong}")
        print("control: refused: st_size at another offset")
        said, expected = run("files"), (HERE / "expected.txt").read_text()
        if said != expected:
            sys.exit(f"FAIL: the run printed\n{said}")
        print(said + "PASS")


if __name__ == "__main__":
    main()
