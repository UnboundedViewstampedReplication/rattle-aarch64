#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build the Cargo application of `cargo/` with its Rattle proofs checked, give it a contract that is
false, and undo that. Takes the installed kit that checks and `build.py`'s choice of compiler:

  python3 macos/library/test_proofs.py ~/rattle-kit --image=MY_IMAGE
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
TRUE = "pub extern \"C\" fn double_all(values: &mut [u64]) {"
PROVED = """pub fn one() -> u64
    ensures { result ≡ 1 }
{
    1
}
"""


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    with tempfile.TemporaryDirectory() as tmp:
        app = Path(tmp).resolve() / "app"
        shutil.copytree(HERE / "cargo", app)
        source = app / "rattle/shop.rt"
        good = source.read_text() + "\n" + PROVED
        source.write_text(good)
        env = dict(os.environ, RATTLE_LIBRARY=str(HERE), RATTLE_CHECK=sys.argv[1],
                   RATTLE_COMPILE=sys.argv[2], CARGO_TARGET_DIR=str(app / "target"))

        def cargo():
            return subprocess.run(["cargo", "build", "--offline", "--locked"], cwd=app, env=env,
                                  capture_output=True, text=True, timeout=3600)

        def left():
            return [*app.glob("target/debug/build/**/libhost_rattle.a"),
                    *app.glob("target/debug/rattle-host")]

        built = cargo()
        if built.returncode != 0 or len(left()) != 2:
            sys.exit(f"FAIL the checked host: status {built.returncode}\n{built.stderr}")
        print("PASS a host with checked contracts builds")

        source.write_text(good.replace("result ≡ 1", "result ≡ 2"))
        refused = cargo()
        said = refused.stdout + refused.stderr
        if refused.returncode == 0 or "shop.rt" not in said or "≡ 2" not in said:
            sys.exit(f"FAIL a false contract: status {refused.returncode}\n{said}")
        print("PASS a false contract fails the build, and Cargo shows its goal:")
        print("\n".join(line for line in said.splitlines() if "≡" in line or "shop.rt" in line))
        # Cargo keeps the earlier program, but no library to link it from, and won't run it.
        if list(app.glob("target/debug/build/**/libhost_rattle.a")):
            sys.exit("FAIL the earlier library is still there")
        ran = subprocess.run(["cargo", "run", "--offline", "--locked"], cwd=app, env=env,
                             capture_output=True, text=True, timeout=3600)
        if ran.returncode == 0 or ran.stdout:
            sys.exit(f"FAIL the earlier program ran: {ran.stdout}")
        print("PASS no earlier library is left, and the earlier program doesn't stand in")

        source.write_text(good)
        if cargo().returncode != 0:
            sys.exit("FAIL the true contract again")
        print("PASS the true contract builds again")


if __name__ == "__main__":
    main()
