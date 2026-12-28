#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Install a trusted Rattle bootstrap archive offline into a new directory."""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import struct
import subprocess
import tarfile
import tempfile

ROOT = "rattle-bootstrap"
COMPILER = "bin/rattle-bootstrap"
LAUNCHER = "bin/rattle-mac"
RUNTIME = "rattle/compiler/backend/aarch64/macos"
SUPPORT = ("macos/bootstrap/build.py", "macos/bootstrap/cache.py", "macos/cross.py", "macos/macho.py",
           "macos/doctor.py", "macos/probe.s", *(
    f"{RUNTIME}/{name}" for name in ("gate.s", "link.sh", "shim.c", "linux-error.h", "placed.h",
                                    "fs.h", "epoll.h", "io.h", "signals.h", "net.h", "process.h")))
LIBRARY = tuple(f"lib/{name}.{kind}"
                for name in ("core", "os", "access", "heap", "global", "alloc", "std")
                for kind in ("interface", "codegen-interface", "object"))
REQUIRED = {COMPILER, LAUNCHER, *LIBRARY, "LICENSE", "NOTICE", "SOURCE", "BUILDINFO.json",
            "inputs.txt", "handoff.sha256", "examples/hello.rt", "examples/hello.crates",
            *("libexec/" + name for name in SUPPORT)}
# Newer than published packages, which are still installed. Their runtime doesn't include it.
OPTIONAL = {f"libexec/{RUNTIME}/{name}" for name in ("epoll.h", "placed.h")}
REQUIRED -= OPTIONAL
EXECUTABLES = {COMPILER, LAUNCHER, f"libexec/{RUNTIME}/link.sh"}


def require_mac():
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise ValueError("this package requires an Apple Silicon Mac")


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def verify_binary(path):
    with path.open("rb") as f:
        header = f.read(16)
    if len(header) != 16 or struct.unpack_from("<2I", header) != (0xfeedfacf, 0x0100000c) \
            or struct.unpack_from("<I", header, 12)[0] != 2:
        raise ValueError("expected an arm64 Mach-O executable")
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", "--all-architectures", path],
                   check=True, timeout=60)
    details = subprocess.run(["/usr/bin/codesign", "-d", "--verbose=4", path],
                             capture_output=True, check=True, timeout=60).stderr.splitlines()
    if b"Signature=adhoc" not in details:
        raise ValueError("expected an ad hoc Apple linker signature")


def permitted(name):
    if name in REQUIRED | OPTIONAL or name == "SHA256SUMS":
        return True
    path = PurePosixPath(name)
    return (len(path.parts) >= 3 and path.parts[0] == "notices"
            and path.parts[1] in ("rattle", "antt", "x86-model")
            and path.as_posix() == name and ".." not in path.parts
            and re.fullmatch(r"[a-zA-Z0-9._+/@-]+", name)
            and path.name.upper().startswith(("LICENSE", "LICENCE", "UNLICENSE", "NOTICE", "COPYING",
                                              "COPYRIGHT", "AUTHORS")))


def manifest(root, names):
    return "".join(f"{digest(root / name)}  {name}\n" for name in sorted(names)
                   if name != "SHA256SUMS")


def check_files(root, names):
    missing = (REQUIRED | {"SHA256SUMS"}) - names
    if missing:
        raise ValueError(f"missing package file {min(missing)}")
    if not any(n.startswith("notices/") for n in names):
        raise ValueError("missing notices")
    if (root / "SHA256SUMS").read_text() != manifest(root, names):
        raise ValueError("internal SHA256SUMS mismatch")
    info = json.loads((root / "BUILDINFO.json").read_text())
    source = (root / "SOURCE").read_text().strip()
    if not re.fullmatch("[0-9a-f]{40}", source) or not isinstance(info, dict) or \
            info.get("source") != source or info.get("format") != 1 or \
            info.get("handoff_sha256") != digest(root / "handoff.sha256") or \
            info.get("compiler_sha256") != digest(root / COMPILER):
        raise ValueError("inconsistent build information")
    verify_binary(root / COMPILER)


def unpack(archive, root):
    # Only ordinary payload files, never archive permissions, links, owners
    # or special files. Exclusive opens also catch case-folding collisions.
    names = set()
    remaining = 4 << 30
    with tarfile.open(archive, mode="r:gz") as tar:
        for entry in tar:
            name = entry.name.removeprefix(ROOT + "/")
            if (entry.name != ROOT + "/" + name or not permitted(name) or name in names
                    or not entry.isfile() or entry.issparse() or entry.size <= 0
                    or entry.size > remaining or len(names) >= 4096):
                raise ValueError(f"unexpected archive entry {entry.name!r}")
            remaining -= entry.size
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(entry) as src, path.open("xb") as dst:
                shutil.copyfileobj(src, dst, 1024 * 1024)
            path.chmod(0o755 if name in EXECUTABLES else 0o644)
            names.add(name)
    check_files(root, names)


def publish(root, dest):
    # Darwin renamex_np(RENAME_EXCL) also refuses an existing empty directory.
    rename = ctypes.CDLL(None, use_errno=True).renamex_np
    rename.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(os.fsencode(root), os.fsencode(dest), 0x4) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(dest))


def install(archive, dest, expected):
    require_mac()
    if dest.exists() or dest.is_symlink():
        raise ValueError(f"choose a new destination, found {dest}")
    if not re.fullmatch("[0-9a-f]{64}", expected):
        raise ValueError("supply the expected lowercase SHA-256 digest")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        work = Path(tmp)
        # Verify a private copy, then unpack those exact bytes.
        payload = work / "package.tar.gz"
        shutil.copyfile(archive, payload)
        if digest(payload) != expected:
            raise ValueError("archive SHA-256 mismatch")
        root = work / ROOT
        root.mkdir()
        unpack(payload, root)
        publish(root, dest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("prefix", type=Path, help="new directory")
    parser.add_argument("--sha256", required=True, help="expected archive digest from a trusted source")
    args = parser.parse_args()
    try:
        install(args.archive, args.prefix.expanduser().absolute(), args.sha256)
    except (ValueError, OSError, EOFError, subprocess.SubprocessError, tarfile.TarError) as error:
        parser.exit(1, f"install: {error}\n")
    print("Installed", args.prefix / LAUNCHER)


if __name__ == "__main__":
    main()
