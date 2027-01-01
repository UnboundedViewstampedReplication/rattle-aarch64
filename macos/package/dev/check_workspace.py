#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise workspace discovery and test statuses with a staged Mac kit."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

EXAMPLE = Path(__file__).resolve().parent / "test-example"


def check(kit, root):
    def run(*options, expect=0):
        result = subprocess.run([kit / "bin/rattle-mac", "test", *options], cwd=root,
                                text=True, capture_output=True, timeout=100)
        if result.returncode != expect:
            raise RuntimeError(f"{options}: exit {result.returncode}\n{result.stdout}{result.stderr}")
        return result.stdout + result.stderr

    lib = root / "packages/square"
    app = root / "packages/driver"
    for package in (lib, app):
        (package / "src").mkdir(parents=True)
    (root / "maraca.toml").write_text('[workspace]\nmembers = ["packages/*"]\n')
    (lib / "maraca.toml").write_text(
        '[seed]\nname = "mylib"\ncrate_name = "square"\nkind = "lib"\n'
        'version = "0.1.0"\nroot = "src/custom.rt"\n')
    (app / "maraca.toml").write_text(
        '[seed]\nname = "mybin"\nkind = "bin"\nversion = "0.1.0"\n'
        '[dependencies]\nmylib = { path = "../square" }\n')
    source = lib / "src/custom.rt"
    original = (EXAMPLE / "square.rt").read_text() + """
#[test]
#[should_panic(expected = "not a square")]
fn rejects() { panic!("not a square"); }

#[test]
#[ignore]
fn skipped() { panic!("ignored"); }
"""
    source.write_text(original)
    main = app / "src/main.rt"
    shutil.copyfile(EXAMPLE / "main.rt", main)
    listing = run("maraca.toml", "--list")
    assert "mybin::sum_of_squares" in listing and "square::skipped ignored" in listing
    ident, = [r.split()[0] for r in listing.splitlines() if "square::rejects panics" in r]
    assert "5 passed, 0 failed, 1 ignored" in run()
    assert "1 passed, 0 failed, 0 ignored" in run("--filter", ident)
    assert "no tests match" in run("--filter", "not_found", expect=2)
    assert "4 passed, 0 failed, 0 ignored" in run(EXAMPLE / "app.crates", "--workspace")
    with main.open("a") as out:
        out.write("\n#[test]\nfn too_slow() { loop {} }\n")
    assert "FAILED  mybin::too_slow: timed out" in run("--filter", "too_slow", "--timeout", "1", expect=1)
    source.write_text('#![targets("x86_64-linux")]\n' + original)
    assert "aarch64-linux" in run("--list", expect=2)
    print("PASS two packages, list, filters, panic, ignore, timeout, .crates and incompatible target")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="Mac workspace ") as tmp:
        check(Path(sys.argv[1]).resolve(strict=True), Path(tmp))
