#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Install a release's proof records in this kit: rattle-mac --install-proofs FILE. It fetches nothing.

The file has to be one that share/rattle/proofs.sha256 names, made by this kit's compiler, checker, driver
and logic libraries, complete, and not older than the set that is installed. Each file of a record is
kept as its zlib stream. The records take their place whole or not at all, and a build checks them
again before it takes one.
"""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import sys
import tarfile
import tempfile
import zlib

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from proof_cache import environment

PLACE = "share/rattle/proofs/v1/"
# The first member: what the set was made by, when, and the size of every file.
MANIFEST = "kit.json"


def sha256(path):
    value = hashlib.sha256()
    with path.open("rb") as read:
        while chunk := read.read(1 << 20):
            value.update(chunk)
    return value.hexdigest()


def store(read, path):
    """Keep what `read` gives: a record's manifest as it is, any other file as its zlib stream."""
    packed = path.name != "record.json"
    stream = zlib.compressobj(6) if packed else None
    size = 0
    with path.with_name(path.name + ".z" * packed).open("xb") as write:
        while chunk := read.read(1 << 20):
            size += len(chunk)
            write.write(stream.compress(chunk) if packed else chunk)
        if packed:
            write.write(stream.flush())
    return size


def manifest_of(tar, archive):
    member = tar.next()
    if member is None or member.name != PLACE + MANIFEST or not member.isfile():
        raise ValueError(f"{archive}: not an archive of proof records")
    return json.loads(tar.extractfile(member).read())


def install(share, compiler, archive):
    """Put the records of `archive` in `share`, the kit's share/rattle."""
    listed = share / "proofs.sha256"
    if not listed.is_file():
        raise ValueError(f"this kit names no proof records: {listed} is missing")
    names = {line.split()[0] for line in listed.read_text().splitlines() if line.strip()}
    if sha256(archive) not in names:
        raise ValueError(f"{archive}: not the file that this kit names: incomplete, changed or another release's")
    place = share / "proofs/v1"
    with tempfile.TemporaryDirectory(dir=share, prefix=".proofs-") as tmp:
        staged = Path(tmp) / "v1"
        sizes = {}
        with tarfile.open(archive, "r|xz") as tar:
            manifest = manifest_of(tar, archive)
            context = environment(compiler, share)
            if manifest.get("context") != context:
                raise ValueError(f"{archive}: made with another compiler or kit; nothing installed")
            try:
                installed = json.loads((place / MANIFEST).read_bytes())
            except (OSError, ValueError):
                installed = {}
            if installed.get("context") == context and installed.get("made", 0) > manifest["made"]:
                raise ValueError(f"{archive}: older than the installed records; nothing changed")
            while (member := tar.next()) is not None:
                if member.isdir():
                    continue
                name = member.name.removeprefix(PLACE)
                if (not member.isfile() or name == member.name or name not in manifest["files"]
                        or ".." in PurePosixPath(name).parts or name in sizes):
                    raise ValueError(f"{archive}: unexpected member {member.name}")
                target = staged / name
                target.parent.mkdir(parents=True, exist_ok=True)
                sizes[name] = store(tar.extractfile(member), target)
        if sizes != manifest["files"]:
            raise ValueError(f"{archive}: incomplete; nothing installed")
        (staged / MANIFEST).write_text(json.dumps(manifest, sort_keys=True))
        place.parent.mkdir(exist_ok=True)
        if os.path.lexists(place):
            place.rename(Path(tmp) / "old")
        staged.rename(place)
    return len(sizes)


def main(argv):
    if len(argv) != 1 or argv[0].startswith("-"):
        print("usage: rattle-mac --install-proofs rattle-proofs-V.tar.xz", file=sys.stderr)
        sys.exit(2)
    share = HERE.parent
    try:
        count = install(share, share.parents[1] / "bin/rattle-host", Path(argv[0]))
    except (ValueError, OSError, KeyError, tarfile.TarError, EOFError) as error:
        sys.exit(f"rattle-mac: {error}")
    print(f"installed {count} files of proof records in {share / 'proofs'}")


if __name__ == "__main__":
    main(sys.argv[1:])
