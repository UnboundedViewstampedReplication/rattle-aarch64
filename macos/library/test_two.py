#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""A program linked against two Rattle dylibs, run after its folder has moved.

The libraries are built at Quick, baseline and O3, and all get the same checks and have to give the
same answers. At O3 a hosted compiler writes each crate by itself, not optimised across crates. The
compiler of an image writes a whole program only, which starts at `main`, so O3 is not checked
with `--image`.

  python3 macos/library/test_two.py --compiler MAC_HOSTED_RATTLE
  python3 macos/library/test_two.py --image MY_IMAGE

The compiler has to be one that writes libraries, from the sources of this checkout.
"""
import argparse
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
TWO = HERE / "two"
sys.path.insert(0, str(HERE.parent))
import cross  # noqa: E402

NAMES = ("shapes", "tally")
SAID = {"shapes": "285 332833500\n", "tally": "42\n0 7\n"}
REFUSAL = "the linked program doesn't start at `fn shapes::main() -> u8`"


def host_compile(compiler, level, manifest, output):
    """What `cross.py --compiler` runs on Linux, for a hosted compiler that runs here.

    At O3 `build` wants a program's `main`, so each crate is written by itself there, as
    linux-arm64/ci/build.sh writes the library, and the objects are linked. Nothing is then
    optimised across crates."""
    lib = HERE.parents[1] / "rattle/library"
    units = cross.project(manifest)
    crates = [(n, lib / n / "src/lib.rt", deps) for n, deps in cross.LIBRARY.items()]
    crates += [(n, manifest.parent / root, deps) for n, root, deps in units]
    if level == "-O3":
        return each_crate(compiler, crates, units[-1][0], output)
    # `build` has no flag for Quick, its default.
    flags = [] if level == "--quick" else [level]
    return subprocess.run([compiler, "build", "--unproved", "--target", "aarch64-macos", *flags,
                           "--library-crates", ",".join(cross.LIBRARY), "--crate-name", units[-1][0],
                           "--output", output, *[f"{n}=" + ",".join([str(root), *deps]) for n, root, deps in crates]
                           ]).returncode


def each_crate(compiler, crates, main_crate, output):
    """The steps before `link` take the Linux target only, and only `link` writes for the Mac."""
    listed = ",".join(cross.LIBRARY)
    step = lambda what, *args, target="aarch64-linux": subprocess.run(
        [compiler, what, "--target", target, "--library-crates", listed, *args], check=True)
    with tempfile.TemporaryDirectory(prefix="rattle-crates-") as tmp:
        below, bodies, objects = [], [], []
        for name, root, _ in crates:
            made = Path(tmp) / name
            own = ["--crate-name", name]
            step("interface", *own, *below, "--codegen-output", f"{made}.rtc", "--output", f"{made}.rti", root)
            step("bodies", *own, *below, "--export-output", f"{made}.rtg", "--output", f"{made}.rtb", root)
            step("object", *own, "-O3", "--output", f"{made}.rto", f"{made}.rtb", *bodies)
            below += ["--interface", f"{made}.rti", "--codegen-interface", f"{made}.rtc"]
            bodies.append(f"{made}.rtb")
            objects.append(f"{made}.rto")
        step("link", "--unproved", "--crate-name", main_crate, "--output", output, *objects,
             target="aarch64-macos")
    return 0


def check(wanted, got, what):
    if got != wanted:
        sys.exit(f"FAIL {what}: {got!r}, not {wanted!r}")


def build(level, compile_with, name, output):
    return subprocess.run([sys.executable, "-B", HERE / "build.py", "--compile-with", f"{compile_with} {level}",
                           "--dylib", TWO / name / f"{name}.crates", "--name", name, "-o", output],
                          capture_output=True, text=True)


def application(level, compile_with, work):
    """Build both libraries and the host, move the folder, and give it where it went."""
    app = work / "made"
    (app / "bin").mkdir(parents=True)
    (app / "lib").mkdir()
    headers = []
    for name in NAMES:
        built = build(level, compile_with, name, work / name)
        print(built.stderr, end="", file=sys.stderr)
        if built.returncode:
            sys.exit(f"FAIL {level}: no {name} library")
        shutil.copy2(work / name / f"lib{name}.dylib", app / "lib")
        headers.append(f"-I{work / name}")
    subprocess.run(["/usr/bin/xcrun", "clang", "-arch", "arm64", "-Wall", "-Werror", TWO / "host.c", *headers,
                    *(app / "lib" / f"lib{name}.dylib" for name in NAMES), "-Wl,-rpath,@loader_path/../lib",
                    "-o", app / "bin/host"], check=True, env={**os.environ, "MACOSX_DEPLOYMENT_TARGET": "26.0"})
    moved = work / "elsewhere/moved"
    moved.parent.mkdir()
    app.rename(moved)
    # Nothing that the program could still find at its old place.
    for name in NAMES:
        (work / name).rename(work / f"built-{name}")
    return moved


def commands(program):
    """The libraries that the file's load commands name, and its search paths."""
    lines = subprocess.check_output(["/usr/bin/xcrun", "otool", "-l", program], text=True).splitlines()
    found = {"LC_LOAD_DYLIB": [], "LC_RPATH": []}
    command = None
    for line in lines:
        words = line.split()
        if words[:1] == ["cmd"]:
            command = words[1]
        elif command in found and words[:1] in (["name"], ["path"]):
            found[command].append(words[1])
    return found


def run(level, compile_with, work):
    moved = application(level, compile_with, work)
    program = moved / "bin/host"
    found = commands(program)
    check([f"@rpath/lib{name}.dylib" for name in NAMES],
          [name for name in found["LC_LOAD_DYLIB"] if "libSystem" not in name], f"{level}: the load commands")
    check(["@loader_path/../lib"], found["LC_RPATH"], f"{level}: the search path")
    for name in NAMES:
        done = subprocess.run([program, name], cwd="/", capture_output=True, text=True, timeout=60,
                              env={"DYLD_PRINT_LIBRARIES": "1"})
        check((0, SAID[name]), (done.returncode, done.stdout), f"{level}: the {name} branch")
        # The loader's own account: both files come from the folder's new place.
        loaded = sorted(line.split()[-1] for line in done.stderr.splitlines()
                        if line.endswith(tuple(f"lib{n}.dylib" for n in NAMES)))
        check([str(moved / "lib" / f"lib{n}.dylib") for n in NAMES], loaded, f"{level}: what was loaded")
        print(f"PASS {level}: the {name} branch, moved, both libraries loaded from the new place")
    (moved / "lib/libtally.dylib").rename(work / "taken.dylib")
    done = subprocess.run([program, "shapes"], cwd="/", capture_output=True, text=True, timeout=60)
    check((True, True), (done.returncode != 0, "libtally.dylib" in done.stderr), f"{level}: a missing library")
    print(f"PASS {level}: without libtally.dylib the program doesn't start")
    return (moved / "lib/libshapes.dylib").read_bytes()


def main():
    if sys.argv[1:2] == ["--host-compile"]:
        compiler, level, manifest, _, output = sys.argv[2:]
        sys.exit(host_compile(compiler, level, Path(manifest), output))
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    made = parser.add_mutually_exclusive_group(required=True)
    made.add_argument("--compiler", type=Path, help="a hosted Mac compiler of this checkout's sources")
    made.add_argument("--image", help="a local Docker image with a compiler, as `cross.py --image`")
    args = parser.parse_args()
    if args.compiler:
        command = [sys.executable, "-B", __file__, "--host-compile", args.compiler.resolve(strict=True)]
    else:
        command = [sys.executable, "-B", HERE.parent / "cross.py", "--image", args.image]
    compile_with = shlex.join(map(str, command))
    with tempfile.TemporaryDirectory(prefix="rattle-two-") as tmp:
        work = Path(tmp).resolve()
        for folder in ("quick", "baseline", "refused", "o3"):
            (work / folder).mkdir()
        run("--quick", compile_with, work / "quick")
        baseline = run("--baseline", compile_with, work / "baseline")
        tried = build("-O3", compile_with, "shapes", work / "refused/shapes")
        if tried.returncode:
            check(True, REFUSAL in tried.stderr, f"-O3 failed another way:\n{tried.stderr}")
            print(f"NOT CHECKED at -O3: {REFUSAL}")
            return
        check(True, baseline != run("-O3", compile_with, work / "o3"), "the two levels gave the same library")
    print("PASS Quick, baseline and O3 gave the same answers, and O3 another library than baseline")


if __name__ == "__main__":
    main()
