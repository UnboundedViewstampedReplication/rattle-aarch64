#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build the Cargo application of `cargo/` offline, then edit it: a Rust edit doesn't run Rattle, and
a Rattle edit updates the library. Takes `build.py`'s choice of compiler, joined by `=`:

  python3 macos/library/test_cargo.py --image=MY_IMAGE
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    with tempfile.TemporaryDirectory() as tmp:
        app = Path(tmp).resolve() / "app"
        shutil.copytree(HERE / "cargo", app)
        env = dict(os.environ, RATTLE_LIBRARY=str(HERE), RATTLE_COMPILE=sys.argv[1],
                   CARGO_TARGET_DIR=str(app / "target"))

        def run(what, said):
            built = subprocess.run(["cargo", "run", "--offline", "--locked", "--quiet"], cwd=app,
                                   env=env, capture_output=True, text=True, timeout=1800)
            if built.returncode != 0 or built.stdout != said + "\n":
                sys.exit(f"FAIL {what}: status {built.returncode}\n{built.stdout}{built.stderr}")
            archives = list(app.glob("target/debug/build/**/libhost_rattle.a"))
            if len(archives) != 1:
                sys.exit(f"FAIL {what}: {len(archives)} libraries")
            print(f"PASS {what}")
            return archives[0].stat().st_mtime_ns

        def edit(path, old, new):
            text = (app / path).read_text()
            assert text.count(old) == 1, old
            (app / path).write_text(text.replace(old, new))

        first = run("the application builds offline", "Rust says 42 over 2 lines, limit 100, [2, 4, 6]")
        edit("src/main.rs", "Rust says", "Rust now says")
        second = run("a Rust edit is built", "Rust now says 42 over 2 lines, limit 100, [2, 4, 6]")
        if second != first:
            sys.exit("FAIL a Rust edit ran Rattle")
        print("PASS a Rust edit didn't run Rattle")
        edit("rattle/shop.rt", "LIMIT: u32 = 100", "LIMIT: u32 = 10")
        third = run("a Rattle edit reaches the program", "Rust now says 21 over 1 lines, limit 10, [2, 4, 6]")
        if third == second:
            sys.exit("FAIL a Rattle edit left the old library")
        print("PASS a Rattle edit updated the library")


if __name__ == "__main__":
    main()
