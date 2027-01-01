#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The Mac shim's `struct stat` and `struct epoll_event` are AArch64 Linux's.

  python3 -B macos/observe/layouts.py

On AArch64 Linux: the headers and the kernel still give the lines of layouts-linux.txt. On a Mac: the
shim's conversions, run on real files and sockets, put each field, flag and count limit where those
lines say, and a shim with one conversion changed is found out by the field's name.
"""
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
SHIM = HERE.parents[1] / "rattle/compiler/backend/aarch64/macos"
LINUX = HERE / "layouts-linux.txt"
# (the change to a copy of the shim, what the check must name)
PLANTS = [("fs.h", "rat_put32(p + 56, s.st_blksize);", "rat_put32(p + 60, s.st_blksize);", "st_blksize"),
          ("fs.h", "rat_put32(p + 24, s.st_uid);", "rat_put32(p + 24, s.st_gid);", "st_uid"),
          ("epoll.h", "{ready, 0, w->data}", "{ready, 0, w->data >> 32}", "data")]


def header():
    """layouts-linux.txt as C constants."""
    out, counts, flags, devices = [], [], [], []
    for words in map(str.split, LINUX.read_text().splitlines()):
        kind = words[0]
        if kind == "size":
            out.append(f"#define L_{'STAT' if words[1] == 'stat' else 'EVENT'}_SIZE {words[2]}")
        elif kind in ("stat", "epoll"):
            out += [f"#define L_{words[1]} {words[2]}", f"#define W_{words[1]} {words[3]}"]
        elif kind == "flag":
            out.append(f"#define L_{words[1]} {words[2]}u")
        elif kind == "makedev":
            devices.append(f"{{{words[1]}, {words[2]}, {words[3]}ull}}")
        elif kind == "maxevents":
            counts.append(words[1:])
        elif kind == "statflag":
            flags.append(words[1:])
    for name, rows in (("COUNT", counts), ("STAT_FLAG", flags)):
        out.append(f"#define L_{name}S {{{', '.join(a for a, _ in rows)}}}")
        out.append(f"#define L_{name.replace('STAT_FLAG', 'STAT')}_ANSWERS {{{', '.join(b for _, b in rows)}}}")
    out.append(f"#define L_DEVICES {{{', '.join(devices)}}}")
    return "\n".join(out) + "\n"


def probe(folder, plant=None):
    """Build layouts.c against a copy of the shim in `folder` and run it there."""
    for path in SHIM.glob("*.h"):
        shutil.copy(path, folder / path.name)
    if plant:
        name, old, new, _ = plant
        text = (folder / name).read_text()
        assert text.count(old) == 1, f"the plant's line is not in {name}: {old}"
        (folder / name).write_text(text.replace(old, new))
    (folder / "layout.h").write_text(header())
    shutil.copy(HERE / "layouts.c", folder / "layouts.c")
    subprocess.run(["xcrun", "clang", "-arch", "arm64", "-O1", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                    "-Wno-unused-function", "layouts.c", "-o", "probe"], cwd=folder, check=True)
    (folder / "files").mkdir()
    return subprocess.run([folder / "probe"], cwd=folder / "files", capture_output=True, text=True, timeout=60)


def main():
    system = (platform.system(), platform.machine())
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        if system == ("Linux", "aarch64"):
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", HERE / "layouts.c", "-o", tmp / "probe"], check=True)
            found = subprocess.run([tmp / "probe"], cwd=tmp, capture_output=True, text=True, check=True).stdout
            if found != LINUX.read_text():
                sys.exit(f"this Linux gives other lines than {LINUX.name}:\n{found}")
            print(f"{len(found.splitlines())} lines as saved")
            return
        if system != ("Darwin", "arm64"):
            sys.exit("needs an Apple Silicon Mac or AArch64 Linux")
        (tmp / "true").mkdir()
        done = probe(tmp / "true")
        print(done.stdout + done.stderr, end="")
        if done.returncode:
            sys.exit("the shim's layouts differ from Linux's")
        for number, plant in enumerate(PLANTS):
            folder = tmp / f"plant{number}"
            folder.mkdir()
            done = probe(folder, plant)
            named = [line for line in done.stdout.splitlines() if line.startswith("fault:") and plant[3] in line]
            if not done.returncode or not named:
                sys.exit(f"planted `{plant[2]}` was not found:\n{done.stdout}")
            print(f"planted in {plant[0]}, found: {named[0]}")


if __name__ == "__main__":
    main()
