#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Carry Linux programs from an Apple Silicon Mac to ARM64 Linux, every file named by its SHA-256.

    release.py objects KIT OUT              on the Mac: the programs, and the objects of the dynamic ones
    release.py image   IN DIGEST OUT        on ARM64 Linux: the C library and the images, with gcc
    release.py link    KIT IN DIGEST OUT    on the Mac: link the dynamic programs
    release.py run     IN DIGEST            on ARM64 Linux: check the receipt and run every program
    release.py local   KIT CONTAINER DIR THERE   all four from a Mac, with a container that has gcc and python3

Each stage writes receipt.json in OUT: every target, built or skipped with the reason, and the hash of
each of its files. It prints the receipt's own SHA-256, which the next stage is given as DIGEST and
checks before anything else. OUT, DIR and THERE are new folders; THERE is in the container. No C compiler
runs on the Mac.
"""
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LINUX = HERE.parent
ROOT = LINUX.parent
CRATES = ("core", "os", "access", "heap", "global", "alloc", "std")
STATIC = ("hello", "threads")
SAID = {"hello": "hello from a static program\n",
        "threads": "squares [0, 1, 4, 9, 16, 25, 36, 49]\ntotal 8000\n"}
DYNAMIC = ("baseline", "O3")
SKIPPED = {
    "musl": "not one of this release's targets (a cross-built dynamic program does run under musl: linux-arm64/musl)",
    "shared-libraries": "two libraries and their search paths are checked on ARM64 Linux only, "
                        "in linux-arm64/shared-libraries",
    "c-archive-and-library": "libraries for C are made and checked on ARM64 Linux only",
}
TARGETS = ([f"static-{p}-{level}" for p in STATIC for level in ("baseline", "dev", "O3")]
           + [f"dynamic-{level}" for level in DYNAMIC] + ["proved-static"] + list(SKIPPED))


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def must(words, cwd=None):
    done = subprocess.run([str(w) for w in words], cwd=cwd, capture_output=True, text=True, timeout=3600)
    if done.returncode:
        sys.exit(f"FAIL: {Path(str(words[0])).name} {words[1]} ended with {done.returncode}\n"
                 f"{(done.stdout + done.stderr)[-3000:]}")
    return done.stdout


def machine(system):
    here = (platform.system(), platform.machine().replace("aarch64", "arm64"))
    if here != (system, "arm64"):
        sys.exit(f"FAIL: this stage runs on {system} arm64, not on {here[0]} {here[1]}")


def write(out, receipt):
    """Hash every file of every built target and write the receipt; return its own hash."""
    for name, target in receipt["targets"].items():
        if "files" in target:
            target["files"] = {f: sha256(out / f) for f in sorted(target["files"])}
    (out / "receipt.json").write_text(json.dumps(receipt, indent=1, sort_keys=True) + "\n")
    digest = sha256(out / "receipt.json")
    print(f"receipt {digest}")
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            output.write(f"receipt={digest}\n")
    return digest


class Refused(Exception):
    pass


def read(folder, digest):
    """The receipt of `folder`, if it is the one named and every file in it is as it says."""
    path = folder / "receipt.json"
    if not path.is_file() or sha256(path) != digest:
        raise Refused("receipt.json isn't the one that was named")
    receipt = json.loads(path.read_text())
    missing = sorted(set(TARGETS) - set(receipt["targets"]))
    if missing:
        raise Refused(f"the receipt says nothing about {', '.join(missing)}")
    for name, target in receipt["targets"].items():
        if "skipped" in target:
            continue
        for file, wanted in target["files"].items():
            if not (folder / file).is_file() or sha256(folder / file) != wanted:
                raise Refused(f"{name}: {file} isn't the receipt's")
    return receipt


def carried(folder, digest, out):
    """Copy a checked folder to the new folder `out`."""
    try:
        receipt = read(folder, digest)
    except Refused as reason:
        sys.exit(f"FAIL: refused: {reason}")
    shutil.copytree(folder, out)
    return receipt


def steps(kit, work):
    host = kit / "bin/rattle-host"

    def step(what, *words):
        must([host, what, "--library-crates", ",".join(CRATES), "--target", "aarch64-linux", *words], cwd=work)

    return step


def objects(kit, out):
    """The static and the proved programs, and each dynamic program's objects."""
    machine("Darwin")
    out.mkdir()
    out = out.resolve()
    sys.path[:0] = [str(LINUX / "static-cross")]
    from build import build
    targets = {name: {"skipped": why} for name, why in SKIPPED.items()}
    for program in STATIC:
        for level in ("baseline", "dev", "O3"):
            name = f"static-{program}-{level}"
            build(kit, LINUX / "static-cross" / f"{program}.rt", out / name, level)
            targets[name] = {"files": [name], "status": 0, "stdout": SAID[program]}
            print(f"built {name}")

    if (kit / "share/rattle/host").is_dir():
        proved = out / "proved"
        (out / "cache").mkdir(mode=0o700)
        done = subprocess.run([sys.executable, "-B", str(LINUX / "mac-verdict/check.py"), str(kit), "--cache",
                               str(out / "cache"), "--build", str(ROOT / "macos/clamp"), str(proved)],
                              capture_output=True, text=True)
        shutil.rmtree(out / "cache")
        if done.returncode:
            sys.exit(f"FAIL: the proved build: {done.stderr[-3000:]}")
        receipt = json.loads((proved / "receipt.json").read_text())
        targets["proved-static"] = {"files": [f"proved/{n}" for n in ("program", "program.mir", "receipt.json")],
                                    "status": receipt["status"], "stdout": receipt["stdout"]}
        print("built proved-static")
    else:
        targets["proved-static"] = {"skipped": "this compiler's package is too old to prove (no share/rattle/host)"}
        print("skipped proved-static")

    library = out / "library"
    library.mkdir()
    step = steps(kit, out)
    sources = kit / "share/rattle/library"
    interfaces = {}
    for crate in CRATES:
        below = [w for d in interfaces for w in interfaces[d]]
        for what, kind in (("interface", "rti"), ("codegen-interface", "rtc"), ("bodies", "rtb")):
            step(what, "--crate-name", crate, *below, "--output", library / f"{crate}.{kind}",
                 sources / crate / "src/lib.rt")
        interfaces[crate] = ["--interface", library / f"{crate}.rti", "--codegen-interface", library / f"{crate}.rtc"]

    source = LINUX / "dynamic-glibc/hosted.rt"
    for level in DYNAMIC:
        folder = out / f"dynamic-{level}"
        folder.mkdir()
        here = steps(kit, folder)
        below = [w for d in interfaces for w in interfaces[d]]
        own = ["--crate-name", "hosted", *below]
        for what in ("interface", "codegen-interface", "bodies"):
            here(what, *own, "--output", f"hosted.{what}", source)
        if level == "baseline":
            made, under = [], []
            for crate in (*CRATES, "hosted"):
                root = source if crate == "hosted" else sources / crate / "src/lib.rt"
                made.append(f"{crate}.rto")
                here("object", "--crate-name", crate, "--baseline", *under, "--output", made[-1], root)
                under += interfaces.get(crate, [])
        else:
            here("object", *own, "-O3", "--whole-program", "--no-fallback", "--output", "hosted.rto",
                 "hosted.bodies", *(library / f"{c}.rtb" for c in CRATES))
            made = ["hosted.rto"]
        here("imports", "--crate-name", "hosted", "--output", "imports.o", *made)
        files = [f"dynamic-{level}/{f}" for f in (*made, "imports.o")]
        targets[f"dynamic-{level}"] = {"files": files, "objects": made}
        print(f"compiled dynamic-{level}")
    shutil.rmtree(library)
    return write(out, {"kit": sha256(kit / "bin/rattle-host"), "targets": targets,
                       "objects_on": f"macOS {platform.mac_ver()[0]}"})


def image(folder, digest, out):
    machine("Linux")
    receipt = carried(folder, digest, out)
    for level in DYNAMIC:
        place = out / f"dynamic-{level}"
        must(["gcc", "-O2", "-Wall", "-fPIC", "-shared", "-pthread", LINUX / "dynamic-glibc/host.c",
              "-Wl,-soname,libhost.so", "-o", "libhost.so"], cwd=place)
        must(["gcc", "imports.o", "-L.", "-lhost", "-pthread", "-Wl,-rpath,$ORIGIN", "-pie", "-o", "image"],
             cwd=place)
        receipt["targets"][f"dynamic-{level}"]["files"] = [
            *receipt["targets"][f"dynamic-{level}"]["files"], f"dynamic-{level}/libhost.so", f"dynamic-{level}/image"]
        print(f"made the image of dynamic-{level}")
    receipt["image_on"] = f"Linux {platform.release()}"
    return write(out, receipt)


def link(kit, folder, digest, out):
    machine("Darwin")
    receipt = carried(folder, digest, out)
    if sha256(kit / "bin/rattle-host") != receipt["kit"]:
        sys.exit("FAIL: this is not the compiler that wrote the objects")
    sys.path[:0] = [str(LINUX / "dynamic-glibc"), str(LINUX)]
    from check import WAYS
    for level in DYNAMIC:
        name = f"dynamic-{level}"
        target = receipt["targets"][name]
        place = out / name
        steps(kit, place)("link", "--unproved", "--crate-name", "hosted", "--output", "hosted", "--image",
                          "image", *target["objects"])
        target["files"] = [f"{name}/hosted", f"{name}/libhost.so"]
        target["ways"] = WAYS
        print(f"linked {name}")
    receipt["linked_on"] = f"macOS {platform.mac_ver()[0]}"
    return write(out, receipt)


def run(folder, digest):
    machine("Linux")
    try:
        receipt = read(folder, digest)
    except Refused as reason:
        sys.exit(f"FAIL: refused: {reason}")
    sys.path[:0] = [str(LINUX)]
    from common import differences

    def one(program, arguments, env, status, stdout, label):
        program.chmod(0o755)
        done = subprocess.run([str(program), *arguments], env=env, cwd="/", capture_output=True, text=True, timeout=60)
        wrong = differences(stdout, done.stdout)
        if done.returncode != status or done.stderr or wrong:
            sys.exit(f"FAIL: {label}: ended with {done.returncode}, not {status}. {wrong or ''} {done.stderr[:500]}")

    ran = skipped = 0
    for name in TARGETS:
        target = receipt["targets"][name]
        if "skipped" in target:
            skipped += 1
            print(f"SKIPPED {name}: {target['skipped']}")
            if "GITHUB_ACTIONS" in os.environ:
                print(f"::warning title=Target skipped::{name}: {target['skipped']}")
            continue
        if name.startswith("dynamic-"):
            for way, (status, stdout) in target["ways"].items():
                one((folder / name / "hosted").resolve(), ["one", "two words", ""],
                    {"GIVEN": "a value", "LEAVE": way}, status, stdout, f"{name}, {way}")
        else:
            file = "proved/program" if name == "proved-static" else name
            one((folder / file).resolve(), [], {}, target["status"], target["stdout"], name)
        ran += 1
        print(f"ran {name}: as expected")

    # Controls, on private copies: a changed byte, a target left out, another receipt.
    import tempfile
    for label in ("a changed byte", "a target left out", "another digest"):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "copy"
            shutil.copytree(folder, copy)
            named = digest
            if label == "a changed byte":
                data = bytearray((copy / "static-hello-O3").read_bytes())
                data[len(data) // 2] ^= 1
                (copy / "static-hello-O3").write_bytes(data)
                wanted = "static-hello-O3: static-hello-O3 isn't the receipt's"
            elif label == "a target left out":
                changed = json.loads((copy / "receipt.json").read_text())
                del changed["targets"]["musl"]
                (copy / "receipt.json").write_text(json.dumps(changed))
                named = sha256(copy / "receipt.json")
                wanted = "the receipt says nothing about musl"
            else:
                named = "0" * 64
                wanted = "receipt.json isn't the one that was named"
            try:
                read(copy, named)
            except Refused as reason:
                if str(reason) != wanted:
                    sys.exit(f"FAIL: control, {label}: refused for another reason: {reason}")
                print(f"control refused, {label}: {reason}")
            else:
                sys.exit(f"FAIL: control, {label}: accepted")
    proof = ("Only proved-static has a proof, and it is of the MIR."
             if "files" in receipt["targets"]["proved-static"] else "None of them has a proof.")
    print(f"PASS: {ran} targets ran, {skipped} skipped. {proof}")


def local(kit, container, work, remote):
    work.mkdir()
    work = work.resolve()

    def docker(*words):
        return must(["docker", *words])

    docker("exec", container, "mkdir", remote)
    packed = subprocess.run(["git", "-C", str(ROOT), "archive", "HEAD", "linux-arm64"], capture_output=True, check=True)
    subprocess.run(["docker", "exec", "-i", container, "tar", "-C", remote, "-xf", "-"], input=packed.stdout, check=True)

    def there(*words):
        out = docker("exec", container, "python3", "-B", f"{remote}/linux-arm64/mac-release/release.py", *words)
        print(out, end="")
        return out

    def send(folder):
        docker("cp", "-q", str(folder), f"{container}:{remote}/{folder.name}")

    first = objects(kit, work / "objects")
    send(work / "objects")
    second = there("image", f"{remote}/objects", first, f"{remote}/images").split()[-1]
    docker("cp", "-q", f"{container}:{remote}/images", str(work / "images"))
    third = link(kit, work / "images", second, work / "linked")
    send(work / "linked")
    there("run", f"{remote}/linked", third)
    print(f"left in the container: {remote}")


def main():
    stages = {"objects": (objects, "pp"), "image": (image, "psp"), "link": (link, "ppsp"),
              "run": (run, "ps"), "local": (local, "psps")}
    words = sys.argv[1:]
    if not words or words[0] not in stages or len(words) - 1 != len(stages[words[0]][1]):
        sys.exit(__doc__)
    stage, kinds = stages[words[0]]
    stage(*(Path(w).resolve() if k == "p" else w for w, k in zip(words[1:], kinds)))


if __name__ == "__main__":
    main()
