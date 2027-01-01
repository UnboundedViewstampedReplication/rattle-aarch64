#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a Rust caller, break one Rattle promise, then restore it without cargo clean."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
SOURCE = '''use std::alloc::Heap;

#[global_allocator]
static HEAP: Heap = Heap;

#[total]
#[unsafe(no_mangle)]
pub extern "C" fn answer() -> u8
    ensures { result ≡ 42 }
{
    42
}
'''


def trial(kit, project):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("RATTLE", "CARGO_")) and k != "OUT_DIR"}
    env["PATH"] = str(kit / "bin") + os.pathsep + env["PATH"]
    env["CARGO_TARGET_DIR"] = str(project / "target")
    shutil.copytree(HERE / "rattle-mac-build", project / "builder",
                    ignore=shutil.ignore_patterns("target"))
    (project / "Cargo.toml").write_text('''[package]
name = "checked-caller"
version = "0.1.0"
edition = "2024"

[build-dependencies]
rattle-mac-build = { path = "builder" }
''')
    (project / "build.rs").write_text(
        'fn main() { rattle_mac_build::check_then_compile("rattle/app.crates"); }\n')
    (project / "src").mkdir()
    (project / "src/lib.rs").write_text('''include!(concat!(env!("OUT_DIR"), "/rattle/host_rattle.rs"));
#[test]
fn the_answer() { assert_eq!(answer(), 42); }
''')
    source = project / "rattle/answer.rt"
    source.parent.mkdir()
    source.with_name("app.crates").write_text("answers answer.rt std\n")

    def build(text, refused=None):
        source.write_text(text)
        result = subprocess.run(["cargo", "test", "--lib", "--offline"], env=env, cwd=project,
                                text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        output = result.stdout
        expected = 0 if refused else 1
        for name in ("libhost_rattle.a", "host_rattle.rs"):
            if len(list((project / "target").rglob(name))) != expected:
                raise RuntimeError(f"expected {expected} copies of {name}\n{output}")
        if refused:
            if not result.returncode or refused not in output or "answer.rt" not in output:
                raise RuntimeError(output)
            print("Refused without stale archive or wrapper:", refused)
        else:
            if result.returncode or "test the_answer ... ok" not in output:
                raise RuntimeError(output)
            print("Rust called the exported answer and got 42")

    build(SOURCE)
    build(SOURCE.replace("result ≡ 42", "result ≡ 43"), "theorem failed")
    build(SOURCE)
    build('''#[unsafe(no_mangle)]
pub extern "C" fn bytes(input: &[u8]) -> u64 { input.len() as u64 }
''', "checked bindings require scalar parameters")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("kit", type=Path, help="directory with bin/rattle-mac")
    with tempfile.TemporaryDirectory(prefix="cargo host ") as folder:
        trial(cli.parse_args().kit.resolve(strict=True), Path(folder).resolve())
