#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Create the Tahoe developer package from a verified bootstrap and its handoff."""
import argparse
import gzip
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))
import pack
sys.path.insert(0, str(HERE / "live"))
import stage as live_stage


def build(bootstrap, source, root):
    pack.stage(bootstrap, source, root)
    launcher = root / "bin/rattle-mac"
    launcher.rename(root / "bin/rattle-baseline")
    shutil.copyfile(HERE / "rattle-mac", launcher)
    launcher.chmod(0o755)
    subprocess.run(["/bin/sh", REPO / "macos/native/build.sh", root], check=True)
    live_stage.stage(REPO, root)
    data = root / "BUILDINFO.json"
    info = json.loads(data.read_text())
    info.update(format=2, minimum="26.0", commands=["rattle-mac", "rattle-live", "rattle-trace"])
    data.write_text(json.dumps(info, indent=2, sort_keys=True) + "\n")


def archive(root, output):
    paths = sorted(root.rglob("*"))
    if any(p.is_symlink() or not (p.is_dir() or p.is_file()) for p in paths):
        raise ValueError("unexpected entry in package")
    names = [p.relative_to(root).as_posix() for p in paths if p.is_file()]
    if any("\n" in name or "\\" in name or "__pycache__" in name for name in names):
        raise ValueError("unexpected file in package")
    (root / "SHA256SUMS").write_text(pack.install.manifest(root, names))
    with output.open("xb") as dst, gzip.GzipFile(filename="", mode="wb", fileobj=dst,
                                                mtime=0, compresslevel=6) as stream:
        with tarfile.open(fileobj=stream, mode="w|") as tar:
            for name in sorted(set(names) | {"SHA256SUMS"}):
                p = root / name
                entry = tarfile.TarInfo("rattle/" + name)
                entry.size = p.stat().st_size
                entry.mode = 0o755 if p.stat().st_mode & 0o111 else 0o644
                with p.open("rb") as src:
                    tar.addfile(entry, src)
    print(pack.install.digest(output), output.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bootstrap", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp).resolve()
        build(args.bootstrap.resolve(), args.source.resolve(), folder)
        archive(folder, args.output)
