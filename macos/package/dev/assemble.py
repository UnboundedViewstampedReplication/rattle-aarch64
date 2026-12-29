#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Make, in a new folder, what `brew install` of a formula puts in the formula's libexec.

  python3 assemble.py FORMULA FILES DEST

FORMULA is one that tap_formula.py wrote. The folder FILES holds the files it names, each checked against the
formula's SHA-256 before anything is written. DEST must not exist. Homebrew's own links and wrappers are not made.
"""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

import tap_formula


def codesign(path):
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", path], check=True)


def checked(path, sha):
    if not path.is_file():
        raise ValueError(f"{path.name} is missing")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        raise ValueError(f"{path.name} does not match the formula's SHA-256")
    return data


def unpack(archive, target):
    """Extract without the one top folder, which Homebrew strips."""
    with tarfile.open(archive) as tar:
        members = tar.getmembers()
        for member in members:
            top, _, rest = member.name.partition("/")
            if top != "rattle" or not rest:
                raise ValueError(f"{archive.name}: unexpected entry {member.name}")
            member.name = rest
        tar.extractall(target, members=members, filter="data")


def inventory(folder):
    """What `shasum -a 256 -c SHA256SUMS` checks."""
    for line in (folder / "SHA256SUMS").read_text().splitlines():
        sha, name = line.split("  ", 1)
        checked(folder / name, sha)


def assemble(formula, files, dest, verify=codesign):
    if dest.exists() or dest.is_symlink():
        raise ValueError(f"{dest} exists: name a new folder")
    base, parts, whole, driver = tap_formula.listed(formula.read_text(encoding="utf-8"))
    checked(files / base[0], base[1])
    data = b"".join(checked(files / name, sha) for name, sha in parts)
    if hashlib.sha256(data).hexdigest() != whole:
        raise ValueError("the joined parts do not match the formula's SHA-256")
    checked(files / driver[0], driver[1])
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        work = Path(tmp)
        prefix, hosted, host = work / "prefix", work / "hosted", work / "host.tar.xz"
        unpack(files / base[0], prefix)
        inventory(prefix)
        for name in tap_formula.SIGNED:
            verify(prefix / "bin" / name)
        host.write_bytes(data)
        unpack(host, hosted)
        inventory(hosted)
        for name in tap_formula.HOSTED:
            verify(hosted / "bin" / name)
        for name in (*(f"bin/{n}" for n in tap_formula.HOSTED), *tap_formula.TREES, tap_formula.NOTICES):
            if (prefix / name).exists():
                raise ValueError(f"the base archive already has {name}")
            (prefix / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.move(hosted / name, prefix / name)
        shutil.move(hosted / "SHA256SUMS", prefix / "HOST.sha256")
        folder = prefix / tap_formula.DRIVER_FOLDER
        unpack(files / driver[0], folder)
        inventory(folder)
        verify(folder / tap_formula.EMITTER)
        prefix.rename(dest)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("formula", type=Path)
    parser.add_argument("files", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    try:
        assemble(args.formula, args.files, args.dest.absolute())
    except (OSError, ValueError, subprocess.CalledProcessError, tarfile.TarError) as error:
        raise SystemExit(f"refused: {error}")
    print(f"assembled {args.dest}")


if __name__ == "__main__":
    main()
