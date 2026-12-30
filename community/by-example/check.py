#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compile the original Rattle by Example lessons without running them."""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys
import tempfile

REV = "9134a74ce0c38f2eff424023d7138f126b6b898f"
LIBS = "core,os,access,heap,global,alloc,std"


def lessons(repo):
    def git(*args):
        return subprocess.check_output(["git", "--no-replace-objects", "-C", repo, *args], timeout=15)

    # Read the pinned blobs directly. No checkout, JS, npm or Bazel needed.
    for name in git("ls-tree", "--name-only", REV, "content/").decode().splitlines():
        if name.endswith(".json"):
            yield from json.loads(git("show", f"{REV}:{name}"))


def compile_one(kit, lesson, root):
    if lesson.get("excerpt"):
        return "excerpt"
    source = lesson["files"][0]
    path = source["path"]
    if path == "src/main.rt":
        kind = "executable"
        cmd = [kit / "bin/rattle-mac", "main.rt", "--unproved", "-o", "out"]
    elif path == "src/lib.rt":
        kind = "library-mir"
        cmd = [kit / "bin/rattle-bootstrap", "mir", "--crate-name",
               lesson["slug"].replace("-", "_"), "--library-crates", LIBS, "--output", "out"]
        for dep in LIBS.split(","):
            cmd.extend(["--interface", kit / "lib" / (dep + ".interface")])
        if lesson.get("test"):
            cmd.append("--tests")
        cmd.append("lib.rt")
    else:
        raise ValueError(path)

    (root / Path(path).name).write_text(source["code"] + "\n", encoding="utf-8")
    subprocess.run(cmd, cwd=root, stdin=subprocess.DEVNULL, capture_output=True,
                   check=True, timeout=15)
    with (root / "out").open("rb") as output:
        header = output.read(16)
    # Little endian Mach-O 64, CPU_TYPE_ARM64, any subtype, MH_EXECUTE.
    if kind == "executable" and (header[:8] + header[12:]) != bytes.fromhex("cffaedfe0c00000102000000"):
        raise ValueError("expected an arm64 Mach-O executable")
    if not header:
        raise ValueError("empty output")
    return kind


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path, help="local drpaneas/rattlebyexample repository")
    parser.add_argument("kit", type=Path, help="Mac kit containing bin and lib")
    args = parser.parse_args()
    kit = args.kit.resolve()
    rows = sorted(lessons(args.repo), key=lambda row: row["slug"])
    if len(rows) != 78 or len({row["slug"] for row in rows}) != 78:
        sys.exit("expected 78 distinct lessons")

    counts = Counter()
    print("lesson\tresult")
    for row in rows:
        try:
            with tempfile.TemporaryDirectory() as work:
                result = compile_one(kit, row, Path(work))
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired, ValueError) as error:
            print(row["slug"], error, file=sys.stderr)
            if getattr(error, "stderr", None):
                print(error.stderr.decode(errors="replace"), file=sys.stderr)
            result = "failed"
        counts[result] += 1
        print(row["slug"], result, sep="\t", flush=True)
    print(", ".join(f"{n} {key}" for key, n in sorted(counts.items())), file=sys.stderr)
    return int(bool(counts["failed"]))


if __name__ == "__main__":
    sys.exit(main())
