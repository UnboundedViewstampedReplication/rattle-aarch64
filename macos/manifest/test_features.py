#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise offline feature choices and Cargo freshness in an installed kit."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def inventory(root):
    return {p.relative_to(root): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in root.rglob('*') if p.is_file()}


def check(kit, work):
    src = Path(shutil.copytree(Path(__file__).parent / "example", work / "mixed project"))
    dep = src / "greeting"
    base = src / "base"
    (base / "src").mkdir(parents=True)
    (base / "Cargo.toml").write_text(
        '[package]\nname = "base"\nversion = "1.2.3"\nedition = "2021"\n[workspace]\n')
    (base / "src/lib.rs").write_text('pub fn unit() -> u32 { 3 }\n')
    (dep / "Cargo.toml").write_text("""[package]
name = "greeting"
version = "0.1.0"
edition = "2021"
[features]
default = ["regular"]
regular = []
loud = []
[dependencies]
base = { version = "=1.2.3", path = "../base" }
[workspace]
""")
    (dep / "src/lib.rs").write_text("""pub fn volume() -> u32 {
    base::unit() + 10 * cfg!(feature="regular") as u32 + 20 * cfg!(feature="loud") as u32
}
""")
    subprocess.run(["cargo", "generate-lockfile", "--offline"], cwd=dep, check=True)
    source = src / "local.rs"
    source.write_text(source.read_text().replace("values.iter().sum()",
                      "values.iter().sum::<u32>() + greeting::volume()"))
    project = src / "app.crates"
    rows = project.read_text().replace("edition=2021", "edition=2021 greeting")
    cache = work / "cargo work"

    def run(tag, options, volume, fresh):
        output = work / tag
        project.write_text(rows.replace("greeting/Cargo.toml", "greeting/Cargo.toml " + options))
        before = inventory(src)
        result = subprocess.run([kit / "bin/rattle-mac", "manifest", project, "--unproved",
                                 "--cargo-cache", cache, "-o", output],
                                cwd=work, text=True, capture_output=True, timeout=300)
        assert before == inventory(src), "input or Cargo.lock changed"
        if volume is None:
            assert result.returncode and not output.exists() and "0.1.1" in result.stderr, result.stderr
            print("Wrong version refused, no output", flush=True)
            return
        assert result.returncode == 0, result.stderr
        lines = subprocess.check_output([output], cwd=work, text=True).splitlines()
        assert f"volume {volume}" in lines and f"slice {volume + 6}" in lines, lines
        for name in ("base", "greeting", "local", "rattle_foreign"):
            expected = "reused" if name in fresh else "built"
            assert f"cargo {expected} {name}" in result.stderr.splitlines(), result.stderr
        print(tag, volume, "reused", sorted(fresh), flush=True)

    pin = "version=0.1.0"
    run("defaults", pin, 13, set())
    run("same", pin, 13, {"base", "greeting", "local", "rattle_foreign"})
    run("plain", pin + " default-features=false", 3, {"base"})
    run("selected", pin + " default-features=false features=loud", 23, {"base"})
    run("mismatch", "version=0.1.1", None, set())


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(sys.argv[1]).resolve(), Path(tmp).resolve())
