#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Package the build dependency and use it in a fresh, offline Cargo application."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
DEPENDENCY = "rattle-mac-build-0.1.0"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path, help="directory with bin/rattle-mac")
    kit = parser.parse_args().kit.resolve(strict=True)
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("RATTLE", "CARGO_")) and k != "OUT_DIR"}
    env["PATH"] = str(kit / "bin") + os.pathsep + env["PATH"]
    with tempfile.TemporaryDirectory(prefix="rust host ") as temp:
        work = Path(temp).resolve()
        cargo = ["cargo", "--offline"]
        dep = work / "builder"
        shutil.copytree(HERE / "rattle-mac-build", dep, ignore=shutil.ignore_patterns("target"))
        subprocess.run([*cargo, "package"], cwd=dep, env=env, check=True)
        app = work / "fresh"
        subprocess.run([*cargo, "new", "--vcs", "none", "fresh"], cwd=work, env=env, check=True)
        archive = dep / "target/package" / (DEPENDENCY + ".crate")
        subprocess.run(["/usr/bin/tar", "-xf", archive], cwd=app, check=True)
        shutil.rmtree(dep)
        shutil.copytree(HERE / "cargo/rattle", app / "rattle")
        shutil.copyfile(HERE / "cargo/src/main.rs", app / "src/main.rs")
        with (app / "Cargo.toml").open("a") as out:
            out.write(f'\n[build-dependencies]\nrattle-mac-build = {{ path = "{DEPENDENCY}", version = "=0.1.0" }}\n')
        (app / "build.rs").write_text('fn main() { rattle_mac_build::compile_unproved("rattle/app.crates"); }\n')
        run = subprocess.run([*cargo, "run", "--quiet"], cwd=app, env=env,
                             check=True, text=True, stdout=subprocess.PIPE)
        if run.stdout != "Rust says 42 over 2 lines, limit 100, [2, 4, 6]\n":
            raise SystemExit(f"unexpected output: {run.stdout!r}")
        print(run.stdout, end="")
        print("PASS packaged dependency with no checkout paths or RATTLE variables")


if __name__ == "__main__":
    main()
