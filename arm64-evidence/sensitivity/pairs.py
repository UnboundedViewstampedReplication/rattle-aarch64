#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build the four linked pairs that flips.py alters, on an Apple Silicon Mac.

    pairs.py OUT --host .../rattle-host

`cat` is rattle/tests/programs/cat and `app` the two crates of
macos/hosted/modes-example, each at Quick and O3 with the standard library. The
compiler writes the Linux file, and this checkout's writer and link.sh make the
Mac program of it. Each Mac program runs once unaltered. OUT gets
NAME-MODE.elf.xz and NAME-MODE.mac.xz, and pairs.json with the digests.
"""

import argparse
import hashlib
import json
import lzma
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "macos"), str(ROOT / "macos/optimizer")]
import cross
import mir_replay
import validate

FLAGS = {"quick": [], "o3": ["-O3"]}
EXAMPLE = ROOT / "macos/hosted/modes-example"
# Each crate's name, root and dependencies besides core, then an argument list and an input.
PROGRAMS = {
    "cat": ([("cat", ROOT / "rattle/tests/programs/cat/src/main.rt", ("std",))], [], b"Rattle\x00on Mac\n" * 700),
    "app": ([("kernels", EXAMPLE / "kernels.rs", ("std",)), ("app", EXAMPLE / "app.rs", ("std", "kernels"))],
            ["7"], b""),
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def compile_linux(host, crates, mode, work, elf):
    library = ROOT / "rattle/library"
    roots = [",".join([f"{name}={library / name / 'src/lib.rt'}", *deps]) for name, deps in cross.LIBRARY.items()]
    for name, source, deps in crates:
        # Copied, so that no path of this machine gets into the program.
        shutil.copyfile(source, work / f"{name}{source.suffix}")
        roots.append(f"{name}={name}{source.suffix},core," + ",".join(deps))
    subprocess.run([host, "build", "--unproved", "--threads", "1", "--library-crates", ",".join(cross.LIBRARY),
                    "--crate-name", crates[-1][0], *FLAGS[mode], "--target", "aarch64-linux", "--output", elf, *roots],
                   cwd=work, check=True, timeout=3600)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=Path)
    parser.add_argument("--host", type=Path, required=True)
    options = parser.parse_args()
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        parser.error("this needs an Apple Silicon Mac")
    options.out.mkdir(parents=True, exist_ok=True)
    host = options.host.resolve(strict=True)
    about = {"rattle-host": digest(host.read_bytes()), "macos": platform.mac_ver()[0], "pairs": {}}
    with tempfile.TemporaryDirectory(dir=options.out) as folder:
        work = Path(folder).resolve()
        about["writer"] = mir_replay.translator(work)
        for name, (crates, arguments, given) in PROGRAMS.items():
            for mode in FLAGS:
                pair = f"{name}-{mode}"
                elf, image, mac = work / f"{pair}.elf", work / f"{pair}.s", work / f"{pair}.mac"
                compile_linux(host, crates, mode, work, elf)
                subprocess.run([work / "translator", elf, image], check=True, timeout=300)
                cross.check_image(image)
                subprocess.run(["/bin/sh", cross.LINK, image, mac], cwd=work, check=True, timeout=900)
                image.unlink()
                validate.check(elf, mac, [f"{crates[-1][0]}::main"])
                run = subprocess.run([mac, *arguments], input=given, stdout=subprocess.PIPE, check=True, timeout=300)
                if name == "cat" and run.stdout != given:
                    raise SystemExit(f"{pair} gave other bytes back")
                about["pairs"][pair] = {"elf": digest(elf.read_bytes()), "mac": digest(mac.read_bytes()),
                                        "output": digest(run.stdout)}
                for path in (elf, mac):
                    (options.out / f"{path.name}.xz").write_bytes(lzma.compress(path.read_bytes(), preset=9))
                print(pair, about["pairs"][pair], flush=True)
    (options.out / "pairs.json").write_text(json.dumps(about, indent=1) + "\n")


if __name__ == "__main__":
    main()
