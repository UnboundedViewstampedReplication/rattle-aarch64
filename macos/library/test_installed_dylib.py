#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a pair of named libraries, move both, link one and load the other by path."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

TESTS = Path(__file__).resolve().parent / "tests"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="Mac kit installation prefix")
    driver = parser.parse_args().prefix.resolve(strict=True) / "bin/rattle-mac"
    with tempfile.TemporaryDirectory(prefix="named libraries ") as tmp:
        work = Path(tmp).resolve()
        for item in ("app.crates", "dep.rt", "app.rt", "named.cpp"):
            shutil.copyfile(TESTS / item, work / item)
        args = [driver, "staticlib", "app.crates", "--unproved", "--dylib"]
        refused = subprocess.run([*args, "-o", "missing"], cwd=work, capture_output=True, text=True)
        if refused.returncode != 2 or "--name" not in refused.stderr or (work / "missing").exists():
            raise SystemExit("FAIL a dylib needs a name")
        app = work / "app"
        (app / "lib").mkdir(parents=True)
        for name in ("arithmetic", "other"):
            subprocess.run([*args, "--name", name, "-o", name], cwd=work, check=True)
            file = f"lib{name}.dylib"
            lib = work / name / file
            subprocess.run(["/usr/bin/codesign", "--verify", "--strict", lib], check=True)
            install = subprocess.check_output(["/usr/bin/xcrun", "otool", "-D", lib], text=True)
            if install.splitlines()[1:] != [f"@rpath/{file}"]:
                raise SystemExit("FAIL install name: " + install)
            names = subprocess.check_output(["/usr/bin/xcrun", "nm", "-gUj", lib], text=True)
            starts = {s for s in names.split() if s.endswith("_start")}
            if starts != {f"_{name}_start"}:
                raise SystemExit(f"FAIL unexpected startup symbols: {starts}")
            lib.rename(app / "lib" / file)
        clang = ["/usr/bin/xcrun", "clang++", "-std=c++17", "-Wall", "-Werror",
                 "named.cpp", "-Iarithmetic"]
        subprocess.run([*clang, app / "lib/libarithmetic.dylib", "-Wl,-rpath,@executable_path/lib",
                        "-o", app / "linked"], cwd=work, check=True)
        subprocess.run([*clang, "-DLOOKUP", "-o", app / "lookup"], cwd=work, check=True)
        moved = app.rename(work / "moved app")
        for cwd in (work, work / "other"):
            for command in ([moved / "linked"], [moved / "lookup", moved / "lib/libother.dylib"]):
                result = subprocess.check_output(command, cwd=cwd, text=True, timeout=30)
                if result != "42\n":
                    raise SystemExit(f"FAIL unexpected answer: {result!r}")
        print("PASS separate starts, linked and path-loaded C++ clients after relocation and cwd change")


if __name__ == "__main__":
    main()
