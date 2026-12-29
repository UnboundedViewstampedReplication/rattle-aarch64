#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""check.py --rattle COMPILER --share SHARE [--cache DIR]

The Linux half of macos/clamp: proves that program on ARM64 Linux, lets the verdict write the Linux
executable and runs it, and refuses the two changed copies. SHARE holds logic/ and library/ as the
hosted kit's share/rattle does, the library being of the compiler's revision. antt-core has to be
beside COMPILER when a cache is used. A first run proves the whole standard library.
"""
import argparse
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "macos/clamp"
HOST = ROOT / "macos/package/dev/host"
sys.path[:0] = [str(HOST), str(ROOT / "macos"), str(EXAMPLE)]
import cross  # noqa: E402
import proof  # noqa: E402
from check import PROGRAMS  # noqa: E402

_, SAID, REFUSED = PROGRAMS["clamp"]


def crates(share, manifest):
    """The library crates that the program needs, then its own."""
    units = cross.project(manifest)
    need = {d for _, _, deps in units for d in deps}
    for name in reversed(cross.LIBRARY):
        if name in need:
            need.update(cross.LIBRARY[name])
    return [(n, share / "library" / n / "src/lib.rt", deps) for n, deps in cross.LIBRARY.items() if n in need] \
        + [(n, manifest.parent / path, deps) for n, path, deps in units]


def check(rattle, share, cache):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        view = work / "share"
        (view / "host").mkdir(parents=True)
        shutil.copy(HOST / "Lib.antt", view / "host")
        for name in ("logic", "library"):
            (view / name).symlink_to(share / name)

        def build(name, change=None):
            project = work / f"{name}-project"
            shutil.copytree(EXAMPLE, project)
            source = project / "src/main.rt"
            if change:
                before = source.read_text()
                if before.count(change[0]) != 1:
                    raise ValueError(f"the program has changed: {change[0]!r}")
                source.write_text(before.replace(*change))
            folder = work / name
            folder.mkdir()
            proof.verify(rattle, view, crates(view, project / "app.crates"), folder,
                         cache=cache, executable="clamp")
            return folder / "clamp"

        ran = subprocess.run([build("clamp")], capture_output=True, timeout=60)
        if (ran.returncode, ran.stdout) != (0, SAID):
            raise ValueError(f"the program ended with {ran.returncode} and said {ran.stdout}")
        print(f"proved and ran: status 0, {SAID.decode().strip()}")
        for number, (what, change) in enumerate(REFUSED.items()):
            try:
                build(f"refused-{number}", change)
            except subprocess.CalledProcessError as error:
                # Only a step about the program's own crate counts as the refusal.
                if list(map(str, error.cmd[1:4])) not in (["theorem", "--crate-name", "app"],):
                    raise
                print(f"refused: {what}")
            else:
                raise ValueError(f"{what} was proved")
        print("PASS; the proof is about the MIR, not the executable")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rattle", type=Path, required=True)
    parser.add_argument("--share", type=Path, required=True)
    parser.add_argument("--cache", type=Path)
    args = parser.parse_args()
    if (platform.system(), platform.machine()) != ("Linux", "aarch64"):
        parser.error("this runs on ARM64 Linux; macos/clamp/check.py is the Mac half")
    try:
        check(args.rattle.resolve(), args.share.resolve(), args.cache and args.cache.resolve())
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"clamp: {error}\n")


if __name__ == "__main__":
    main()
