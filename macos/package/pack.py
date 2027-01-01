#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Bundle an existing Apple Silicon bootstrap and its matching Linux handoff."""
import argparse
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

import install

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE.parent / "bootstrap"))
import handoff


def stage(prefix, source, root):
    handoff.verify(source)
    if (prefix / "handoff.sha256").read_bytes() != (source / "SHA256SUMS").read_bytes():
        raise ValueError("compiler prefix and handoff do not match")
    revision = (source / "SOURCE").read_text().strip()
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("SOURCE must contain the Git commit ID")
    files = {install.COMPILER: prefix / install.COMPILER,
             install.LAUNCHER: HERE / "rattle-mac",
             "handoff.sha256": prefix / "handoff.sha256",
             "examples/hello.rt": source / "hello.rt",
             "examples/hello.crates": HERE.parent / "hello.crates"}
    for name in ("LICENSE", "NOTICE", "SOURCE", "inputs.txt"):
        files[name] = source / name
    for name in install.LIBRARY:
        if handoff.digest(prefix / name) != handoff.digest(source / name):
            raise ValueError(f"library differs from the Linux handoff: {name}")
        files[name] = prefix / name
    for name in install.SUPPORT:
        files["libexec/" + name] = REPO / name
    notices = source / "notices"
    if not notices.is_dir() or notices.is_symlink():
        raise ValueError("expected a directory of notices")
    for path in notices.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"unexpected notice symlink {path}")
        if not path.is_dir():
            files[path.relative_to(source).as_posix()] = path
    for name, origin in files.items():
        if not install.permitted(name) or origin.is_symlink() or not origin.is_file() \
                or not origin.stat().st_size:
            raise ValueError(f"invalid package input {origin}")
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(origin, target)
        target.chmod(0o755 if name in install.EXECUTABLES else 0o644)
    info = {"format": 1, "source": revision,
            "compiler_sha256": install.digest(root / install.COMPILER),
            "handoff_sha256": install.digest(root / "handoff.sha256"),
            "build_os": platform.mac_ver()[0], "arch": "arm64", "signature": "adhoc",
            "cli": "compiler/cli/bootstrap", "backend": "baseline",
            "build_id": os.environ.get("GITHUB_RUN_ID", "local"),
            "attempt": os.environ.get("GITHUB_RUN_ATTEMPT", "1")}
    if (REPO / ".git").exists():
        # Inspect only the current local tree. A handoff may have been prepared elsewhere.
        checked = subprocess.run(["git", "rev-parse", "HEAD", "HEAD^{tree}"], cwd=REPO,
                                 capture_output=True, check=True, text=True, timeout=15)
        commit, tree = checked.stdout.splitlines()
        if commit == revision:
            info["git_tree"] = tree
    (root / "BUILDINFO.json").write_text(json.dumps(info, indent=2, sort_keys=True) + "\n")
    names = set(files) | {"BUILDINFO.json", "SHA256SUMS"}
    (root / "SHA256SUMS").write_text(install.manifest(root, names))
    install.check_files(root, names)
    return names


def pack(prefix, source, output):
    install.require_mac()
    sidecar = output.with_name(output.name + ".sha256")
    if any(p.exists() or p.is_symlink() for p in (output, sidecar)):
        raise ValueError("archive or checksum already exists")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        root = Path(tmp) / install.ROOT
        names = stage(prefix, source, root)
        payload = Path(tmp) / "bundle.tar.gz"
        with tarfile.open(payload, "w:gz") as tar:
            for name in sorted(names):
                path = root / name
                entry = tarfile.TarInfo(f"{install.ROOT}/{name}")
                entry.size = path.stat().st_size
                entry.mode = 0o755 if name in install.EXECUTABLES else 0o644
                with path.open("rb") as f:
                    tar.addfile(entry, f)
        digest = install.digest(payload)
        checksum = Path(tmp) / "bundle.sha256"
        checksum.write_text(f"{digest}  {output.name}\n")
        os.link(payload, output)
        os.link(checksum, sidecar)
        return digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="directory created by bootstrap/mac.py")
    parser.add_argument("handoff", type=Path, help="same input with SOURCE, LICENSE, NOTICE and notices/")
    parser.add_argument("archive", type=Path, help="new .tar.gz file")
    args = parser.parse_args()
    try:
        digest = pack(args.prefix.resolve(strict=True), args.handoff.resolve(strict=True),
                      args.archive.absolute())
    except (ValueError, OSError, subprocess.SubprocessError, tarfile.TarError) as error:
        parser.exit(1, f"pack: {error}\n")
    print(f"{digest}  {args.archive.name}")


if __name__ == "__main__":
    main()
