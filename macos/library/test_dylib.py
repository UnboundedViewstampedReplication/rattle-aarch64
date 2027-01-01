#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the dylib that `build.py --dylib` writes: its signature, install name and exports, and that a
host that links against it and one that looks its functions up get the same results. Takes the
compiler as `build.py` does:

  python3 macos/library/test_dylib.py --image MY_IMAGE
"""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
TESTS = HERE / "tests"
NAME = "librattle_exports.dylib"
EXPORTS = {"app_store", "app_total", "dep_add", "dep_count"}
OUTPUT = "add 42\ntotal of 3 bytes is 6\ntotal of 3 bytes is 294\n6 28 294 1 2\n"


def run(*command):
    return subprocess.run([str(word) for word in command], capture_output=True, text=True, timeout=60)


def must(*command):
    result = run(*command)
    if result.returncode:
        sys.exit(f"FAIL {Path(str(command[0])).name}: status {result.returncode}\n{result.stderr}")
    return result.stdout


def require(what, holds, seen=""):
    if not holds:
        sys.exit(f"FAIL {what}\n{seen}")
    print(f"PASS {what}")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        out = work / "out"
        subprocess.run([sys.executable, "-B", HERE / "build.py", *sys.argv[1:], "--dylib",
                        TESTS / "app.crates", "-o", out], check=True)
        dylib = work / "lib" / NAME
        dylib.parent.mkdir()
        shutil.copy2(out / NAME, dylib)

        signed = run("/usr/bin/codesign", "--verify", "--strict", dylib)
        require("the dylib is signed", signed.returncode == 0, signed.stderr)
        changed = work / "changed.dylib"
        data = bytearray(dylib.read_bytes())
        data[len(data) // 3] ^= 1
        changed.write_bytes(data)
        require("a changed byte breaks the signature",
                run("/usr/bin/codesign", "--verify", "--strict", changed).returncode != 0)

        installed = must("/usr/bin/xcrun", "otool", "-D", dylib).splitlines()[1:]
        require(f"the install name is @rpath/{NAME}", installed == [f"@rpath/{NAME}"], installed)
        exported = set(must("/usr/bin/xcrun", "nm", "-gUj", dylib).split())
        require("the export table has the four functions alone",
                exported == {f"_{name}" for name in EXPORTS}, sorted(exported))
        within = must("/usr/bin/xcrun", "nm", "-Uj", dylib).split()
        require("the library has rat_enter, which it doesn't export", "_rat_enter" in within)

        clang = ["/usr/bin/xcrun", "clang", "-Wall", "-Werror", TESTS / "dylib.c", f"-I{out}"]
        linking = [dylib, "-Wl,-rpath,@executable_path/lib"]
        must(*clang, *linking, "-o", work / "linked")
        must(*clang, "-DLOOKUP", "-o", work / "looks-up")
        linked, found = run(work / "linked"), run(work / "looks-up", dylib)
        require("a linked host gets the expected results",
                (linked.returncode, linked.stdout) == (0, OUTPUT), linked.stdout + linked.stderr)
        require("a host that looks the functions up gets the same",
                (found.returncode, found.stdout) == (linked.returncode, linked.stdout),
                found.stdout + found.stderr)

        refused = run(*clang, "-DMISSING", *linking, "-o", work / "linked-missing")
        require("linking reports the function that isn't exported",
                refused.returncode != 0 and '"_rat_enter", referenced from' in refused.stderr,
                refused.stderr)
        must(*clang, "-DMISSING", "-DLOOKUP", "-o", work / "looks-up-missing")
        absent = run(work / "looks-up-missing", dylib)
        require("dlsym reports the same function",
                (absent.returncode, absent.stderr) == (3, "missing: rat_enter\n"),
                f"{absent.returncode} {absent.stderr}")


if __name__ == "__main__":
    main()
