#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build the release AnTT checker for Apple Silicon from cached, locked dependencies."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def native(path):
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise ValueError("the native checker requires Apple Silicon")
    subprocess.run(["/usr/bin/lipo", path, "-verify_arch", "arm64"], check=True)


def rejected(status, text, name):
    # Resource limits, unreadable inputs and kernel errors are not counterexamples.
    # The judge checks constructors of indexed types via conv_tele. It
    # reports IndexMismatch when the proof constructs a different equality.
    reason = "(TypeMismatch|IndexMismatch)" if name in ("Copy.post", "Contract.post") else "(TypeMismatch)"
    diagnostic = rf'"{re.escape(name)}": (?:[0-9]+:[0-9]+: )?{reason}:'
    match = re.search(diagnostic, text)
    if status != 1 or not match or "passed" in text.splitlines():
        raise ValueError(f"expected a type error at {name}, got status {status}\n{text[-500:]}")

    return match[1]

def smoke(checker, work):
    native(checker)
    core = work / "controls.core.antt"
    command = [checker, "--kernel", "new", "--show", "Copy.post", core]
    source = Path(__file__).with_name("copy.core.antt").read_text()
    core.write_text(source)
    result = subprocess.run(command, capture_output=True, text=True, timeout=60, check=True)
    lines = result.stdout.splitlines()
    if (not lines or lines[-1] != "passed" or
            not re.search(r'^"Copy\.post" : .+\n-- it rests on .*; axioms: none$',
                          result.stdout, re.M)):
        raise ValueError("the identity function's postcondition was not checked")
    # Keep the postcondition and proof, replace the implementation by a constant.
    core.write_text(source.replace("copy = λ x. x", "copy = λ x. high"))
    result = subprocess.run(command, capture_output=True, text=True, timeout=60)
    rejected(result.returncode, result.stdout + result.stderr, "Copy.post")


def install(root, destination, vendor):
    if destination.exists() or destination.is_symlink():
        raise ValueError("choose a new output file for antt-core")
    source = root / "antt"
    lock = digest(source / "Cargo.lock")
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        work = Path(tmp).resolve()
        cargo = ["cargo"]
        if vendor:
            cargo += ["--config", 'source.crates-io.replace-with="vendored-sources"',
                      "--config", "source.vendored-sources.directory=" +
                      json.dumps(str(vendor.resolve(strict=True)))]
        subprocess.run(cargo + ["build", "--frozen", "--release", "-p", "antt-core",
                                "--target", "aarch64-apple-darwin", "--target-dir", work],
                       cwd=source, check=True)
        checker = work / "aarch64-apple-darwin/release/antt-core"
        smoke(checker, work)
        if lock != digest(source / "Cargo.lock"):
            raise ValueError("Cargo.lock changed while building")
        os.link(checker, destination)
    print(json.dumps({"checker_sha256": digest(destination), "lock_sha256": lock,
                      "kernel": "new", "controls": ["accepted", "rejected"]}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="new path for the antt-core executable")
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--vendor", type=Path, help="local directory from cargo vendor --locked")
    args = parser.parse_args()
    try:
        install(args.root.resolve(), args.destination.absolute(), args.vendor)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"install: {error}")


if __name__ == "__main__":
    main()
