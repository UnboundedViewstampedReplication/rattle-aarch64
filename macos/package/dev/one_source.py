#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Refuse an installed prefix whose compilers and driver are not of one commit.

  python3 one_source.py PREFIX COMMIT

SOURCE and BUILDINFO.json have to name COMMIT, and BUILDINFO.json the bootstrap that is there. Each compiler
writes a small file, whose header names the sources that compiler was built from: rattle-host and rattle-bootstrap
have to name the same ones. The driver's files have to be those of COMMIT, in the git repository --repo.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

COMPILERS = ("rattle-host", "rattle-bootstrap")
DRIVER = ("build.py", "proof.py", "proof_cache.py", "proof_inputs.py", "elf.py", "install_proofs.py", "Lib.antt")


def writer(compiler):
    """The source ID in the header of a file this compiler writes."""
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "core.rt").write_text('#[lang = "prelude"] pub mod prelude {}\n')
        done = subprocess.run([compiler, "interface", "--crate-name", "core", "--library-crates", "core",
                               "--output", "core.interface", "core.rt"], cwd=tmp, capture_output=True, text=True)
        if done.returncode:
            raise ValueError(f"{compiler.name} did not compile an empty prelude: {done.stderr[-500:]}")
        words = (Path(tmp) / "core.interface").read_bytes().split(b" ", 2)
    if len(words) < 3 or words[0] != b"rattle":
        raise ValueError(f"{compiler.name} wrote a file with no header")
    return words[1].decode()


def faults(prefix, commit, repo):
    found = []
    record = prefix / "BUILDINFO.json"
    info = json.loads(record.read_text()) if record.is_file() else {}
    listed = prefix / "SOURCE"
    for name, value in (("SOURCE", listed.read_text().strip() if listed.is_file() else None),
                        ("BUILDINFO.json", info.get("source"))):
        if value != commit:
            found.append(f"{name} names {value}, not {commit}")
    if info.get("compiler_sha256") != hashlib.sha256((prefix / "bin/rattle-bootstrap").read_bytes()).hexdigest():
        found.append("BUILDINFO.json does not describe this rattle-bootstrap")
    ids = {name: writer(prefix / "bin" / name) for name in COMPILERS}
    if len(set(ids.values())) != 1:
        found.append("compilers of different sources: " + ", ".join(f"{n} {i}" for n, i in ids.items()))
    for name in DRIVER:
        done = subprocess.run(["git", "-C", str(repo), "cat-file", "blob", f"{commit}:macos/package/dev/host/{name}"],
                              capture_output=True)
        if done.returncode:
            raise ValueError(f"{commit}: {done.stderr.decode().strip()}")
        if (prefix / "share/rattle/host" / name).read_bytes() != done.stdout:
            found.append(f"share/rattle/host/{name} is not that of {commit}")
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path)
    parser.add_argument("commit", help="the full commit ID of the release")
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[3])
    args = parser.parse_args()
    try:
        found = faults(args.prefix.resolve(strict=True), args.commit, args.repo)
    except (OSError, ValueError) as error:
        raise SystemExit(f"refused: {error}")
    if found:
        raise SystemExit("\n".join(f"refused: {line}" for line in found))
    print(f"PASS compilers, records and driver are of {args.commit}")


if __name__ == "__main__":
    main()
