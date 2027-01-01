#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise the installed project command from outside all source directories."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

MAC = Path(__file__).resolve().parents[1]


def check(kit, base):
    cmd = kit / "bin/rattle-mac"
    project = base / "program"
    shutil.copytree(MAC / "package/dev/test-example", project)
    shutil.copyfile(kit / "examples/hello.rt", project / "hello.rt")
    shutil.copytree(MAC / "manifest/example", base / "mixed")
    shutil.copytree(kit / "lib", base / "other library")
    (project / "hello.rs").write_text((project / "hello.rt").read_text().replace("#[unconfined]", ""))
    (project / "square.rs").write_text((project / "square.rt").read_text().replace("#![dialect(Rust)]", ""))
    (project / "app.crates").write_text((project / "app.crates").read_text().replace("square.rt", "square.rs"))

    def invoke(source, name, *options, refuse=None):
        out = base / name
        result = subprocess.run([cmd, "project", source, "-o", "../" + name, *options],
                                cwd=base, capture_output=True, text=True, timeout=600)
        if refuse:
            if result.returncode != 2 or refuse not in result.stderr or out.exists():
                raise RuntimeError(f"expected refusal {refuse}: {result.stderr}")
            return
        if result.returncode or not out.is_file():
            raise RuntimeError(result.stderr)
        if "--unproved" not in options and "Program MIR checked." not in result.stderr:
            raise RuntimeError("no MIR verdict")
        return subprocess.check_output([out], cwd=base, text=True, timeout=15)

    opts = ["--work", "../scratch space", "--jobs", "2", "--store", "../store"]
    invoke("program/hello.rt", "bad", "--library", "../other library", refuse="requires --unproved")
    invoke("program/app.crates", "bad", "--jobs", "0", refuse="--jobs")
    invoke("mixed/project.toml", "bad", "--unproved", *opts, refuse="mixed builds do not accept")
    invoke("mixed/project.toml", "bad", refuse="mixed builds need --unproved")
    if (base / "store").exists() or (base / "scratch space").exists():
        raise RuntimeError("unsupported flags left scratch data")
    if invoke("program/hello.rt", "checked", *opts) != "Hello from ARM64\n":
        raise RuntimeError("wrong checked result")
    if invoke("program/hello.rs", "dialect", "--unproved") != "Hello from ARM64\n":
        raise RuntimeError("wrong dialect result")
    if invoke("program/app.crates", "app", *opts, "--unproved", "--library", "../other library") != "25\n":
        raise RuntimeError("wrong project result")
    if (not (base / "store/proofs/v1").is_dir() or len(list((base / "store/baseline").glob("[0-9a-f]" * 64))) != 2
            or list((base / "scratch space").iterdir())):
        raise RuntimeError("expected separate caches and an empty scratch parent")
    result = invoke("mixed/project.toml", "foreign", "--unproved", "--work", "../scratch space")
    if "c 22" not in result.splitlines() or "slice 6" not in result.splitlines():
        raise RuntimeError(f"wrong mixed result: {result}")
    print("PASS checked file, Rust dialect, two crates, mixed manifest and refusal controls")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(sys.argv[1]).resolve(strict=True), Path(tmp).resolve())
