#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Open, stat, directory listing and their errors through libSystem's own functions, declared by the program.

  python3 -B macos/darwin-files/check.py PREFIX

The checks of the other programs with declared Darwin calls use `check` from here.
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


def headers(folder, includes, lines):
    """The lines that the SDK's headers don't agree with, asked of the C compiler. A line is a C expression and the
    number that the program has for it."""
    asked = [line.rsplit(" ", 1) for line in lines]
    source = "".join(f"#include <{it}>\n" for it in includes)
    source += "".join(f'_Static_assert(({what}) == {value}, "row{at};");\n' for at, (what, value) in enumerate(asked))
    (folder / "asked.c").write_text(source)
    done = subprocess.run(["xcrun", "clang", "-arch", "arm64", "-mmacosx-version-min=26.0", "-fsyntax-only",
                           folder / "asked.c"], capture_output=True, text=True)
    wrong = sorted({int(at) for at in re.findall(r"row(\d+);", done.stderr.replace("row{at};", ""))})
    return [asked[at][0] for at in wrong], done.returncode


def check(here, names, includes, broken, prefix, reached=(), planted=None):
    """Build `main.rt` of `here` with `prefix`, follow the call of each of `names`, compare what `layout` prints with
    the headers and what `run` prints with expected.txt. `broken` names the adapter whose call the control takes
    out. `reached` are functions of libSystem that the run has to reach through the runtime, for std's calls, and the
    layout run must not. `planted` is a text of main.rt, another for it, and the line that then has to differ."""
    print(f"macOS {platform.mac_ver()[0]}, {platform.machine()}")
    with tempfile.TemporaryDirectory(prefix="rattle-darwin-") as folder:
        folder = Path(folder).resolve()
        built = subprocess.run([sys.executable, "-B", HERE.parent / "bootstrap/build.py", prefix,
                                here / "main.rt", "-o", folder / "program"], capture_output=True, text=True,
                               timeout=1800)
        if built.returncode:
            sys.exit(f"FAIL: the build:\n{built.stderr}")
        assumed = [line[len(ASSUMED):] for line in built.stderr.splitlines() if line.startswith(ASSUMED)]
        if len(assumed) != 1 or sorted(assumed[0].split(", ")) != sorted(names):
            sys.exit(f"FAIL: the build didn't name what it assumes: {assumed}")
        print(ASSUMED + assumed[0])
        imported = subprocess.run(["nm", "-u", folder / "program"], check=True, capture_output=True,
                                  text=True).stdout.split()
        lacking = [name for name in names if f"_{name}" not in imported]
        if lacking:
            sys.exit(f"FAIL: not imported from libSystem: {lacking}")
        # The runtime imports some of these names too, so the calls themselves are followed: each name has one
        # adapter, whose branch goes to libSystem's function of that name and not to the runtime's Linux calls.
        words.BODIES = dict.fromkeys(names)
        try:
            places, adapters = words.adapters(folder / "program")
            print(f"all {len(names)} are imports of the program, each reached by the branch of its own adapter")
            at = adapters[broken]
            while places[at] >> 26 != 0x25:
                at += 4
            try:
                words.adapters(words.edited(folder / "program", folder / "edited", at, 0xD503201F))
            except common.Failed as failure:
                if broken in str(failure):
                    sys.exit(f"FAIL: {broken} is reported with its call taken out: {failure}")
                print(f"control: refused: {broken}'s adapter with its call taken out")
            else:
                sys.exit(f"FAIL: {broken}'s adapter passed without its call")
        except common.Failed as failure:
            sys.exit(f"FAIL: the calls of the C functions: {failure}")

        watch = {}
        if reached:
            subprocess.run(["xcrun", "clang", "-arch", "arm64", "-mmacosx-version-min=26.0", "-dynamiclib", "-Wall",
                            "-Werror", here / "calls.c", "-o", folder / "calls.dylib"], check=True)
            watch = {"env": {**os.environ, "DYLD_INSERT_LIBRARIES": str(folder / "calls.dylib")}}
        seen = {}

        def run(what, program=folder / "program", name=None):
            work = folder / (name or what)
            work.mkdir()
            done = subprocess.run([program, work, what], capture_output=True, text=True, timeout=60, **watch)
            seen[what] = {line[len("reached "):] for line in done.stderr.splitlines() if line.startswith("reached ")}
            if done.returncode:
                sys.exit(f"FAIL: {what}: status {done.returncode}\n{done.stdout}{done.stderr}")
            return done.stdout

        lines = run("layout").splitlines()
        wrong, status = headers(folder, includes, lines)
        if status or wrong:
            sys.exit(f"FAIL: the SDK's headers say otherwise of {wrong}")
        print(f"{len(lines)} sizes, offsets and numbers are those of the SDK's headers")
        what, value = lines[0].rsplit(" ", 1)
        wrong, status = headers(folder, includes, [f"{what} {int(value) + 8}", *lines[1:]])
        if not status or wrong != [what]:
            sys.exit(f"FAIL: a changed number was not refused for its name: {wrong}")
        print(f"control: refused: another number for {what}")
        said, expected = run("run"), (here / "expected.txt").read_text()
        if said != expected:
            sys.exit(f"FAIL: the run printed\n{said}")
        if reached:
            lacking = sorted(set(reached) - seen["run"])
            if lacking or seen["layout"] & set(reached):
                sys.exit(f"FAIL: std's calls: not reached {lacking}, reached without them {seen['layout']}")
            print(f"std's calls reach libSystem's {', '.join(reached)}; a run without them reaches none")
        if planted:
            old, new, line = planted
            source = (here / "main.rt").read_text()
            if source.count(old) != 1:
                sys.exit("FAIL: the control's text is gone")
            (folder / "wrong").mkdir()
            (folder / "wrong/main.rt").write_text(source.replace(old, new))
            build = subprocess.run([sys.executable, "-B", HERE.parent / "bootstrap/build.py", prefix,
                                    folder / "wrong/main.rt", "-o", folder / "other"], capture_output=True,
                                   text=True, timeout=1800)
            if build.returncode:
                sys.exit(f"FAIL: the control's build:\n{build.stderr}")
            other = run("run", folder / "other", "control")
            differ = [(a, b) for a, b in zip(expected.splitlines(), other.splitlines()) if a != b]
            if differ != [(f"{line} true", f"{line} false")]:
                sys.exit(f"FAIL: the control differs in {differ}")
            print(f"control: refused: {line} false, against another field of Darwin's")
        print(said + "PASS")


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    check(HERE, NAMES, ["dirent.h", "errno.h", "fcntl.h", "stddef.h", "sys/stat.h"], "opendir", sys.argv[1],
          reached=("openat", "fstatat", "mkdirat", "unlinkat", "fdopendir"),
          planted=("metadata.len() as i64 == status.st_size", "metadata.len() as i64 == status.st_blocks", "same size"))


if __name__ == "__main__":
    main()
