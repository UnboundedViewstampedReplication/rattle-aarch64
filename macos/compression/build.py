#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build examples/zlib as signed Mac programs with a native hosted compiler. No theorem covers them."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

MAC = Path(__file__).resolve().parents[1]
ROOT = MAC.parent / "rattle"
sys.path.insert(0, str(MAC))
import cross
import macho

# deps in each BUILD.bazel, with :codec at its default. test_check.py compares them. All need std too.
CRATES = {
    "cli": ("examples/zlib/cli", ()),
    "format": ("examples/zlib/format", ()),
    "lemmas": ("examples/zlib/lemmas", ("format",)),
    "bytes": ("examples/zlib/bytes", ("format", "lemmas")),
    "common": ("examples/zlib/common", ("bytes", "format", "lemmas")),
    "blocks": ("examples/zlib/blocks", ("bytes", "common", "format", "lemmas")),
    "deflate": ("examples/zlib/deflate", ("blocks", "bytes", "common", "lemmas")),
    "inflate": ("examples/zlib/inflate", ("bytes", "common", "format", "lemmas")),
    "codec": ("examples/zlib/variants/faster", ("common", "deflate", "inflate")),
    "checksum": ("third_party/adler2/checksum", ("format", "lemmas")),
    "zip": ("examples/zlib/zip", ("codec", "bytes", "common", "format", "lemmas", "checksum")),
    "compress": ("examples/zlib/compress", ("cli", "format", "zip")),
    "decompress": ("examples/zlib/decompress", ("cli", "format", "lemmas", "zip")),
    "reference": ("examples/zlib/reference", ("cli", "format")),
}
PROGRAMS = ("compress", "decompress", "reference")
# The options of these programs in BUILD.bazel, the default development generator, and the simplest one.
MODES = {"o3": ("-O3", "--whole-program", "--no-fallback"), "quick": (), "baseline": ("--baseline",)}


def needed(program):
    """The crates of a program, dependencies first."""
    names = {program}
    for name in reversed(CRATES):
        if name in names:
            names.update(CRATES[name][1])
    return [name for name in CRATES if name in names]


def root(name):
    main = "main.rt" if name in PROGRAMS else "lib.rt"
    return ROOT / CRATES[name][0] / "src" / main


def command(compiler, program, mode, output):
    crates = [(name, ROOT / "library" / name / "src/lib.rt", deps) for name, deps in cross.LIBRARY.items()]
    crates += [(name, root(name), ("core", "std", *CRATES[name][1])) for name in needed(program)]
    return [compiler, "build", "--unproved", "--target", "aarch64-macos",
            "--library-crates", ",".join(cross.LIBRARY), "--crate-name", program, *MODES[mode],
            "--output", output, *(f"{name}=" + ",".join([str(path), *deps]) for name, path, deps in crates)]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(compiler, mode, destination):
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise ValueError("use an Apple Silicon Mac")
    if destination.exists() or destination.is_symlink():
        raise ValueError("choose a new output folder")
    if "," in str(ROOT):
        raise ValueError("the checkout's path cannot contain a comma")
    macho.layout(compiler, 2)
    report = {"compiler_sha256": digest(compiler), "mode": mode, "proved": False, "programs": {}}
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        work = Path(tmp).resolve()
        made = work / "programs"
        made.mkdir()
        for program in PROGRAMS:
            print(f"Building {program} with {mode}", flush=True)
            image = work / (program + ".s")
            subprocess.run(command(compiler, program, mode, image), check=True, stdin=subprocess.DEVNULL, timeout=3600)
            cross.check_image(image)
            subprocess.run(["/bin/sh", cross.LINK, image, made / program], check=True, stdin=subprocess.DEVNULL)
            subprocess.run(["/usr/bin/codesign", "--verify", "--strict", made / program], check=True)
            report["programs"][program] = {"assembly_sha256": digest(image), "sha256": digest(made / program)}
        (made / "build.json").write_text(json.dumps(report, indent=2) + "\n")
        made.rename(destination)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiler", type=Path, help="trusted native hosted rattle executable")
    parser.add_argument("output", type=Path, help="new folder for the programs")
    parser.add_argument("--mode", choices=MODES, default="o3")
    args = parser.parse_args()
    try:
        build(args.compiler.resolve(strict=True), args.mode, args.output.absolute())
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f"native build: {error}\n")


if __name__ == "__main__":
    main()
