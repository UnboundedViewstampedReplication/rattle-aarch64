#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build the ARM64 runtime generator, a multi-crate assembler, with the baseline and Quick
generators on this Mac, run both and compare what they write.

  python3 -B macos/bench/assembler.py --kit PREFIX [--runs N]
"""

import argparse
import hashlib
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent / "observe"))
import common  # noqa: E402
import hosted  # noqa: E402

AARCH64 = ROOT / "rattle/compiler/backend/aarch64"
NATIVE = AARCH64 / "runtime/tests/native"
STD = "core os access global alloc heap std"
# The crates of runtime/tests/native/run.sh, which builds the same program on Linux.
CRATES = (("base", "harness/base/src/lib.rt", ""),
          ("limits", "harness/limits/src/lib.rt", ""),
          ("object", "harness/object/src/lib.rt", "base"),
          ("a64_assembler", "assembler/lib.rt", "object limits"),
          ("runtime", "harness/runtime/lib.rt", "object base limits a64_assembler"),
          ("gen", "harness/gen/src/main.rt", "object base runtime a64_assembler"))


def project(folder):
    """A .crates project of the sources, laid out as run.sh lays them out."""
    shutil.copytree(NATIVE / "harness", folder / "harness")
    shutil.copytree(AARCH64 / "runtime/src", folder / "harness/runtime")
    shutil.copytree(AARCH64 / "assembler/src", folder / "assembler")
    shutil.copy(folder / "harness/helpers.rt", folder / "harness/runtime/helpers.rt")
    with (folder / "harness/runtime/lib.rt").open("a") as root:
        root.write("\npub mod helpers;\n")
    manifest = folder / "gen.crates"
    manifest.write_text("".join(f"{name} {path} {STD} {deps}".rstrip() + "\n"
                                for name, path, deps in CRATES))
    return manifest


def linker(prefix, folder):
    """The repository's native linker, built into a temporary prefix that borrows the kit."""
    (folder / "bin").mkdir(parents=True)
    (folder / "bin/rattle-bootstrap").symlink_to(prefix / "bin/rattle-bootstrap")
    (folder / "lib").symlink_to(prefix / "lib")
    common.run("/bin/sh", ROOT / "macos/native/build.sh", folder)
    return folder / "bin/rattle-native"


def built(prefix, native, manifest, program, generator):
    """The hosted compiler's Linux image, translated to a Mac program by the native linker."""
    image = program.with_suffix(".elf")
    hosted.build(prefix, manifest, image, generator, "linux")
    common.run(native, "--image", image, "-o", program)
    return program


def written(program, folder):
    """Run the generator and digest every file that it writes."""
    (folder / "out/linux").mkdir(parents=True)
    (folder / "out/libc").mkdir()
    began = time.perf_counter()
    printed = subprocess.run([program], cwd=folder, capture_output=True, text=True, timeout=600)
    seconds = time.perf_counter() - began
    common.need(printed.returncode == 0, f"{program.name} ended {printed.returncode}: "
                                          f"{printed.stderr[-1000:]}")
    files = {str(path.relative_to(folder)): (path.stat().st_size,
             hashlib.sha256(path.read_bytes()).hexdigest()[:16])
             for path in sorted((folder / "out").rglob("*")) if path.is_file()}
    common.need(files, "the generator wrote nothing")
    return files, printed.stdout, seconds


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--kit", help="installed Mac compiler prefix, with rattle-host")
    parser.add_argument("--runs", type=int, default=3)
    arguments = parser.parse_args()
    prefix = common.kit(arguments.kit)
    print(common.host())
    digest = hashlib.sha256((prefix / "bin/rattle-host").read_bytes()).hexdigest()
    print(f"compiler: rattle-host sha256 {digest[:16]}")
    print("load: " + common.run("sysctl", "-n", "vm.loadavg").strip())
    try:
        with common.scratch() as scratch:
            folder = scratch.resolve()
            (folder / "project").mkdir()
            manifest = project(folder / "project")
            sources = list((folder / "project").rglob("*.rt"))
            lines = sum(len(path.read_text().splitlines()) for path in sources)
            print(f"{len(CRATES)} crates of the project, {lines} lines, and the standard "
                  "library's seven, built from source")
            native = linker(prefix, folder / "linker")
            outputs = {}
            for generator in ("baseline", "quick"):
                times = []
                for turn in range(arguments.runs):
                    work = folder / f"{generator}{turn}"
                    work.mkdir()
                    began = time.perf_counter()
                    program = built(prefix, native, manifest, work / "gen", generator)
                    times.append(time.perf_counter() - began)
                outputs[generator] = written(program, folder / f"ran-{generator}")
                code = sum(len(words) for _, _, words in hosted.functions(
                    program.with_suffix(".elf"))) * 4
                print(f"{generator}: build and link {statistics.median(times):.1f} s "
                      f"({min(times):.1f} to {max(times):.1f}), code {code} bytes, file "
                      f"{program.stat().st_size} bytes, run {outputs[generator][2]:.2f} s")
            files = outputs["baseline"][0]
            common.need(outputs["quick"][:2] == outputs["baseline"][:2],
                        "the two programs wrote different files")
            all_of_them = hashlib.sha256(repr(sorted(files.items())).encode()).hexdigest()[:16]
            print(f"output: {len(files)} files, {sum(size for size, _ in files.values())} bytes, "
                  f"digest {all_of_them}, the same from both")
            # Control: one changed constant of the runtime has to change what is written.
            constant = folder / "project/harness/runtime/linux.rt"
            text = constant.read_text()
            changed = text.replace("SYS_MMAP: u16 = 222;", "SYS_MMAP: u16 = 223;")
            common.need(changed != text, "nothing to change")
            constant.write_text(changed)
            work = folder / "changed"
            work.mkdir()
            other = written(built(prefix, native, manifest, work / "gen", "quick"), folder / "ran-changed")
            common.need(other[0] != files, "the changed runtime wrote the same files")
            print("control: with mmap's number changed in the runtime, the written files differ")
    except common.Failed as failure:
        sys.exit(f"FAIL: {failure}")
    print("PASS")


if __name__ == "__main__":
    main()
