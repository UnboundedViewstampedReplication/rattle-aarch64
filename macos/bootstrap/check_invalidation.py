#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the staged Mac driver against clean outputs on one editable crate graph."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def fixture(kit, src):
    src.mkdir()
    for name, value in (("first", 4), ("second", 7)):
        dep = src / name
        (dep / "src").mkdir(parents=True)
        (dep / "src/lib.rt").write_text(f"pub fn choice() -> u8 {{ {value} }}\n")
        (dep / "proofs").mkdir()
        (dep / "proofs/Lib.antt").write_bytes((kit / "share/rattle/host/Lib.antt").read_bytes())
    (src / "link").symlink_to("first", target_is_directory=True)
    (src / "sibling").mkdir()
    (src / "sibling/lib.rt").write_text("pub fn pass(value: u8) -> u8 { value }\n")
    (src / "app").mkdir()
    (src / "app/message").write_text("first")
    (src / "app/main.rt").write_text(
        '#[unconfined]\nfn main() { println!("{} {}", include_str!("message"), '
        'sibling::pass(helper::choice())); }\n')
    libs = "helper link/src/lib.rt\nsibling sibling/lib.rt\n"
    (src / "lib.crates").write_text(libs)
    (src / "app.crates").write_text(libs + "app app/main.rt std sibling helper\n")


def check(kit, base):
    driver = kit / "bin/rattle-mac"
    src = base / "source"
    fixture(kit, src)
    entries = base / "store/baseline"

    def run(label, expected, additions):
        before = set(entries.glob("[0-9a-f]" * 64)) if entries.is_dir() else set()
        for mode in (("warm", "clean") if before else ("warm",)):
            dst = base / f"{label}-{mode}"
            opts = ["--store", "../store"] if mode == "warm" else []
            subprocess.run([driver, "project", src / "app.crates", "--unproved",
                            "--jobs", "2", *opts, "-o", dst], check=True, timeout=300)
            if subprocess.check_output([dst], text=True, timeout=15) != expected + "\n":
                raise ValueError(f"{label} {mode}: wrong output")
        if len(set(entries.glob("[0-9a-f]" * 64)) - before) != additions:
            raise ValueError(f"{label}: unexpected object invalidation")
        print(f"{label}: {expected}, {additions} new records", flush=True)

    def verify(cache, reject=False):
        result = subprocess.run([driver, src / "lib.crates", "--prove", "--library"],
                                env=dict(os.environ, RATTLE_PROOF_JOBS="2", RATTLE_PROOF_CACHE=str(base / cache)),
                                capture_output=True, text=True, timeout=600)
        if reject:
            if not result.returncode or "changed_proof" not in result.stderr:
                raise ValueError("expected rejection at the edited proof\n" + result.stderr)
        elif result.returncode:
            raise ValueError(result.stderr)
        return result.stderr

    run("initial", "first 4", 3)
    verify("warm")
    proof = src / "first/proofs/Lib.antt"
    original = proof.read_text()
    proof.write_text(original.replace("lengths as default_tactic", "changed_proof as default_tactic"))
    log = verify("warm", reject=True)
    if "Proof cache hit sibling " not in log or "Proof cache rejected helper " not in log:
        raise ValueError(log)
    verify("clean", reject=True)
    print("Both checks rejected the edited proof. The warm check reused sibling.", flush=True)
    proof.write_text(original)
    (src / "link").unlink()
    (src / "link").symlink_to("second", target_is_directory=True)
    run("link", "first 7", 2)
    (src / "app/message").write_text("other")
    run("include", "other 7", 1)
    (src / "second/src/lib.rt").write_text("pub fn choice() -> u8 { 8 }\n")
    run("body", "other 8", 2)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        check(Path(sys.argv[1]).resolve(strict=True), Path(work).resolve())
