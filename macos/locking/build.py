#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build guest.rs for macOS and ARM64 Linux with a native hosted compiler. No theorem covers the programs."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
LIBRARY = HERE.parents[1] / "rattle/library"
sys.path.insert(0, str(HERE.parent))
import cross
import macho

# The release options, the default development generator, and the simplest one.
MODES = {"o3": ("-O3", "--whole-program", "--no-fallback"), "quick": (), "baseline": ("--baseline",)}
TARGETS = {"macos": "aarch64-macos", "linux": "aarch64-linux"}


def command(compiler, target, mode, output):
    crates = [(name, LIBRARY / name / "src/lib.rt", deps) for name, deps in cross.LIBRARY.items()]
    crates.append(("guest", HERE / "guest.rs", ("core", "std")))
    return [compiler, "build", "--unproved", "--target", TARGETS[target],
            "--library-crates", ",".join(cross.LIBRARY), "--crate-name", "guest", *MODES[mode],
            "--output", output, *(f"{name}=" + ",".join([str(path), *deps]) for name, path, deps in crates)]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def is_arm64_elf(path):
    with path.open("rb") as f:
        start = f.read(20)
    return start[:6] == b"\x7fELF\2\1" and start[18:] == b"\xb7\0"


def build(compiler, destination):
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise ValueError("use an Apple Silicon Mac")
    if destination.exists() or destination.is_symlink():
        raise ValueError("choose a new output folder")
    if "," in str(HERE):
        raise ValueError("the checkout's path cannot contain a comma")
    macho.layout(compiler, 2)
    report = {"compiler_sha256": digest(compiler), "guest_sha256": digest(HERE / "guest.rs"),
              "proved": False, "programs": {}}
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        work = Path(tmp).resolve()
        made = work / "programs"
        for target in TARGETS:
            (made / target).mkdir(parents=True)
            for mode in MODES:
                print(f"Building for {target} with {mode}", flush=True)
                program = made / target / mode
                output = work / "image.s" if target == "macos" else program
                subprocess.run(command(compiler, target, mode, output), check=True,
                               stdin=subprocess.DEVNULL, timeout=3600)
                if target == "macos":
                    cross.check_image(output)
                    subprocess.run(["/bin/sh", cross.LINK, output, program], check=True, stdin=subprocess.DEVNULL)
                    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", program], check=True)
                    output.unlink()
                elif not is_arm64_elf(program):
                    raise ValueError("expected an ARM64 ELF program")
                program.chmod(0o755)
                report["programs"][f"{target}/{mode}"] = digest(program)
        (made / "build.json").write_text(json.dumps(report, indent=2) + "\n")
        made.rename(destination)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiler", type=Path, help="trusted native hosted rattle executable")
    parser.add_argument("output", type=Path, help="new folder for the programs")
    args = parser.parse_args()
    try:
        build(args.compiler.resolve(strict=True), args.output.absolute())
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f"native build: {error}\n")


if __name__ == "__main__":
    main()
