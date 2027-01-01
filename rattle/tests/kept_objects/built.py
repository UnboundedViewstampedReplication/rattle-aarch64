#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Keep the objects that a checked Quick build links, and check that they give its image.

The compiler that is built from these sources writes no objects. This copies the Bazel workspace to a new
folder and builds the two samples there with build/rattle, which writes the files that their verdicts read.
build/rattle then builds a compiler from these sources, and its verdicts give the reference images. Then
this applies driver.patch to the copy, and build/rattle builds a compiler from it, with the steps of bootstrap/steps.sh
over the image in build/cargo. So the patched compiler carries the same antt library as build/rattle and
reads the files that the samples' verdicts read. It proves nothing itself. It runs each sample's own
verdict again with `--objects`. This needs the build/ folder of a finished bootstrap.sh. The checkout
isn't changed.

    python3 tests/kept_objects/built.py NEW_FOLDER [BAZEL_OPTION]...

NEW_FOLDER/kept/app and /two are what arm64-evidence/wc/relax/holds.py takes on a Mac, with the image that
the Mac kit's own checked Quick build kept.
"""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
PATCH = Path(__file__).resolve().parent / "driver.patch"
SAMPLES = ("app", "two")
LIBRARY_FILE = "bazel-bin/library/core/core.theorem"
# The crate whose one constant is the version that a compiler writes into its files.
HASHED = "build/compiler/cli/source-hash/src/lib.rt"
QUOTE = "compiler/cli/source-hash/quote.sh"
# The verdicts are run again by hand, so their inputs have to be on the disk, also from a cache.
INPUTS = r"--remote_download_regex=.*/bin/(library|logic|bazel|tests/kept_objects)/.*|.*\.hashes"
# What bootstrap.sh's stage 3 does, over the image that the checkout's build/ already has. $1 is the version
# of the files that the compiler has to read.
STEPS = """set -euo pipefail
source bootstrap/steps.sh
export ANTT_CACHE_DIR=$PWD/build/stage1/antt-cache
generate_sources
""" + f'echo "$1" | sh {QUOTE} > {HASHED}\n' + """bootstrap/mounts/generate.sh
mkdir -p build/$2
optimize build/rattle build/$2
link build/rattle build/$2 rattle --image "$image"
"""
# The control: the driver keeps one object less.
KEPT = "        )?;\n        Ok(objects)\n"
LEFT = "        )?;\n        let mut objects = objects;\n        objects.pop();\n        Ok(objects)\n"
WRITER = "compiler/backend/codegen/src/unlinked.rt"


def run(cwd, *command):
    return subprocess.run([str(c) for c in command], cwd=cwd, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL)


def done(cwd, *command):
    result = run(cwd, *command)
    if result.returncode:
        raise ValueError(f"{command[0]} {command[1]} failed:\n{result.stderr[-4000:]}")
    return result.stdout


def word(words, option):
    return words[words.index(option) + 1]


def libraries(words):
    """The option that names a verdict's library crates. A program that has none gives no option."""
    return ["--library-crates", word(words, "--library-crates")] if "--library-crates" in words else []


def refusals(compiler, work):
    """The uses of the two options that are refused."""
    common = ["--crate-name", "main", "--output", work / "none"]
    objects, whole = ["--objects", work], ["--whole", "--unproved"]
    for step, options in (("build", ["--unproved", *objects]),
                          ("verdict", ["--baseline", *objects]),
                          ("verdict", ["-O3", "--whole-program", *objects]),
                          ("verdict", ["--mir", *objects]),
                          ("verdict", ["--image", work / "none", *objects]),
                          ("verdict", ["--library-crates", "main", *objects]),
                          ("verdict", ["--whole"]), ("build", whole),
                          ("link", ["-O3", *whole]),
                          ("link", ["--image", work / "none", *whole])):
        result = run(work, compiler, step, *common, *options)
        if not result.returncode or not any(w in result.stderr
                                            for w in ("--objects", "--whole", "-O3")):
            raise ValueError(f"{step} {options} was not refused for its options: {result.stderr}")
        print(f"refused: {step} {' '.join(str(o) for o in options if str(o).startswith('-'))}")


def main(argv):
    if not argv:
        raise ValueError("name a new folder for the copy")
    top, options = Path(argv[0]).resolve(), argv[1:]
    tree, kept = top / "tree", top / "kept"
    made = ROOT / "build"
    for needed in (made / "rattle", made / "cargo"):
        if not needed.exists():
            raise ValueError(f"{needed} is missing: run bootstrap.sh first")

    def left_out(folder, names):
        return [n for n in names if n == ".git" or Path(folder) == ROOT and (n == "build" or n.startswith("bazel-"))]

    shutil.copytree(ROOT, tree, symlinks=True, ignore=left_out)
    (tree / "build").mkdir()
    for needed in ("rattle", "cargo"):
        (tree / "build" / needed).symlink_to(made / needed)
    kept.mkdir()
    # The workspace takes the prover's sources, and the model of x86 if
    # it is there, from the folders beside it.
    (top / "antt").symlink_to(ROOT.parent / "antt")
    if (ROOT.parent / "x86-model").is_dir():
        (top / "x86-model").symlink_to(ROOT.parent / "x86-model")

    def bazel(command, *words):
        outputs = ["--remote_download_outputs=toplevel", INPUTS] if command == "build" else []
        return done(tree, "bazel", command, *options, *outputs, *words)

    labels = [f"//tests/kept_objects:{name}" for name in SAMPLES]
    bazel("build", *labels)
    # The version in the files that the verdicts read, which is that of the compiler that wrote them.
    header = (tree / LIBRARY_FILE).read_bytes()[:23]
    if not header.startswith(b"rattle "):
        raise ValueError(f"{LIBRARY_FILE} has no version")
    version = header[7:].decode("ascii")
    execroot = Path(bazel("info", "execution_root").strip())
    references, verdicts = {}, {}
    for name, label in zip(SAMPLES, labels):
        actions = json.loads(bazel("aquery", f'mnemonic("RattleVerdict", {label})',
                                   "--output=jsonproto", "--include_param_files"))["actions"]
        if len(actions) != 1:
            raise ValueError(f"expected one verdict action, found {len(actions)}")
        verdicts[name] = actions[0]["arguments"]

    if not version.isalnum():
        raise ValueError(f"{LIBRARY_FILE} has no version")

    def driver(folder):
        done(tree, "bash", "-c", STEPS, "steps", version, folder)
        return tree / "build" / folder / "rattle"

    def verdict(compiler, name, folder):
        """The sample's verdict once more, which keeps the objects and the image in `folder`."""
        (folder / "objects").mkdir(parents=True)
        command = [compiler, *verdicts[name][1:], "--objects", folder / "objects"]
        command[command.index("--output") + 1] = folder / "image.elf"
        done(execroot, *command)
        return (folder / "image.elf").read_bytes(), sorted((folder / "objects").glob("*.object"))

    def relink(compiler, name, objects, output):
        words = verdicts[name]
        return run(execroot, compiler, "link", "--whole", "--unproved",
                   "--crate-name", word(words, "--crate-name"),
                   *libraries(words),
                   "--output", output, *objects)

    plain = driver("plain")
    for name in SAMPLES:
        output = top / f"{name}.reference"
        command = [plain, *verdicts[name][1:]]
        command[command.index("--output") + 1] = output
        done(execroot, *command)
        references[name] = output.read_bytes()

    done(tree, "patch", "-p2", "--forward", "--fuzz=0", "-i", PATCH)
    compiler = driver("patched")
    found = {}
    for name in SAMPLES:
        folder = kept / name
        image, objects = verdict(compiler, name, folder)
        if image != references[name]:
            raise ValueError(f"{name}: the patched compiler's image isn't the reference")
        again = top / f"{name}.again"
        result = relink(compiler, name, objects, again)
        if result.returncode or again.read_bytes() != references[name]:
            raise ValueError(f"{name}: linking the objects doesn't give the image: {result.stderr}")
        words = verdicts[name]
        (folder / "crate").write_text(f"{word(words, '--crate-name')}\n{' '.join(libraries(words))}\n")
        (folder / "record").write_text("".join(
            f"{hashlib.sha256(path.read_bytes()).hexdigest()} {path.name}\n"
            for path in [*objects, folder / "image.elf"]))
        found[name] = objects
        print(f"{name}: {len(objects)} objects give the checked image, byte for byte")

    refusals(compiler, top)
    first, theirs = found["app"][0], found["two"][0]
    if first.read_bytes() == theirs.read_bytes():
        raise ValueError("the two samples have the same program object")
    changed = bytearray(first.read_bytes())
    changed[len(changed) // 2] ^= 1
    (top / "changed.object").write_bytes(changed)
    result = relink(compiler, "app", [top / "changed.object", *found["app"][1:]], top / "bad.elf")
    if not result.returncode or "is damaged" not in result.stderr:
        raise ValueError("the linker took an object with a changed byte")
    print("refused: the linker takes no object with a changed byte")
    swapped = top / "swapped.elf"
    result = relink(compiler, "app", [theirs, *found["app"][1:]], swapped)
    if not result.returncode and swapped.read_bytes() == references["app"]:
        raise ValueError("an altered table gave the same image")
    print("refused: the objects with an altered table don't give the image")

    text = (tree / WRITER).read_text(encoding="utf-8")
    if text.count(KEPT) != 1:
        raise ValueError("the patch's writer of the objects has changed")
    (tree / WRITER).write_text(text.replace(KEPT, LEFT), encoding="utf-8")
    compiler = driver("control")
    image, objects = verdict(compiler, "app", top / "short")
    if image != references["app"] or len(objects) != len(found["app"]) - 1:
        raise ValueError("the control's compiler didn't keep one object less")
    short = top / "short.again"
    result = relink(compiler, "app", objects, short)
    if not result.returncode and short.read_bytes() == references["app"]:
        raise ValueError("the image comparison passed with one object left out")
    print("refused: with one object left out the image comparison fails:",
          result.stderr.strip().splitlines()[0] if result.stderr.strip() else "other bytes")
    print("PASS")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (ValueError, OSError) as error:
        sys.exit(f"built: {error}")
