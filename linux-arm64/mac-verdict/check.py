#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""python3 -B linux-arm64/mac-verdict/check.py KIT --container NAME [--cache DIR]

On a Mac: the hosted compiler of KIT (bin/rattle-host and share/rattle) proves macos/clamp and its verdict
writes the MIR and the ARM64 Linux executable. A receipt names both and the compiler. A running ARM64 Linux
container gets them, checks the hashes with receive.py and runs the program. Controls: one changed byte in the
MIR or in the executable is refused there, and a copy that promises too much gets no file and no receipt.
"""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "macos/package/dev/host"), str(ROOT / "macos")]
import cross  # noqa: E402

PROJECT = ROOT / "macos/clamp"
SAID = "clamp: 10 15 20\n"
PROMISE = ("(result ≤ high) }", "(result < high) }")


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(kit, project, out, cache):
    """Prove `project` and write program.mir, program and receipt.json to the new folder `out`."""
    from proof import project_files, verify
    library = kit / "share/rattle/library"
    units = cross.project(project / "app.crates")
    need = {d for _, _, deps in units for d in deps}
    for name in reversed(cross.LIBRARY):
        if name in need:
            need.update(cross.LIBRARY[name])
    crates = [(n, library / n / "src/lib.rt", deps) for n, deps in cross.LIBRARY.items() if n in need]
    crates += [(n, project / path, deps) for n, path, deps in units]
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        mir = verify(kit / "bin/rattle-host", kit / "share/rattle", crates, work, cache=cache,
                     projects=project_files(crates), executable="image.elf")
        out.mkdir()
        (out / "program.mir").write_bytes(mir)
        shutil.copy(work / "image.elf", out / "program")
    receipt = dict(
        claim="the program's MIR, under the ARM64 Linux model; no theorem covers the executable",
        compiler=sha256(kit / "bin/rattle-host"), made_on=f"macOS {platform.mac_ver()[0]}",
        files={n: sha256(out / n) for n in ("program.mir", "program")}, status=0, stdout=SAID)
    (out / "receipt.json").write_text(json.dumps(receipt, indent=1) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("kit", type=Path)
    parser.add_argument("--container", help="a running ARM64 Linux container with python3")
    parser.add_argument("--cache", type=Path, help="keep library proofs in this folder")
    parser.add_argument("--build", nargs=2, type=Path, metavar=("PROJECT", "OUT"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    kit = args.kit.resolve()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        cache = args.cache.resolve() if args.cache else work / "cache"
        cache.mkdir(parents=True, mode=0o700, exist_ok=True)
        if args.build:
            build(kit, args.build[0], args.build[1], cache)
            return
        if not args.container:
            parser.error("--container is required")

        def child(project, out):
            return subprocess.run([sys.executable, "-B", __file__, kit, "--cache", cache, "--build", project, out],
                                  capture_output=True, text=True)

        good = work / "good"
        made = child(PROJECT, good)
        if made.returncode:
            sys.exit(f"FAIL: the build: {made.stderr[-3000:]}")
        receipt = json.loads((good / "receipt.json").read_text())
        print(f"proved and built on {receipt['made_on']}: compiler {receipt['compiler'][:16]}, "
              + ", ".join(f"{n} {h[:16]}" for n, h in receipt["files"].items()))

        def docker(*words):
            return subprocess.run(["docker", *words], capture_output=True, text=True)

        def there(folder):
            """Copy `folder` and receive.py into the container and run it."""
            place = docker("exec", args.container, "mktemp", "-d", "/tmp/mac-verdict.XXXXXX")
            if place.returncode:
                sys.exit(f"FAIL: the container: {place.stderr}")
            place = place.stdout.strip()
            for file in (*folder.iterdir(), HERE / "receive.py"):
                copied = docker("cp", "-q", str(file), f"{args.container}:{place}/{file.name}")
                if copied.returncode:
                    sys.exit(f"FAIL: copying {file.name}: {copied.stderr}")
            return docker("exec", args.container, "python3", "-B", f"{place}/receive.py", place)

        ran = there(good)
        if ran.returncode:
            sys.exit(f"FAIL: {ran.stdout}{ran.stderr}")
        print(ran.stdout, end="")
        for name in receipt["files"]:
            changed = work / f"changed-{name}"
            shutil.copytree(good, changed)
            data = bytearray((changed / name).read_bytes())
            data[len(data) // 2] ^= 1
            (changed / name).write_bytes(data)
            ran = there(changed)
            if ran.returncode != 1 or ran.stderr.strip() != f"refused: {name} isn't the receipt's":
                sys.exit(f"FAIL: a changed byte in {name}: {ran.returncode} {ran.stdout}{ran.stderr}")
            print(f"control, one byte of {name} changed: {ran.stderr.strip()}")

        wrong = work / "wrong-project"
        shutil.copytree(PROJECT, wrong)
        source = wrong / "src/main.rt"
        text = source.read_text()
        if text.count(PROMISE[0]) != 1:
            sys.exit("FAIL: the program has changed")
        source.write_text(text.replace(*PROMISE))
        out = work / "wrong"
        made = child(wrong, out)
        error = made.stderr.partition("\nerror")
        if not made.returncode or out.exists() or "main.rt" not in error[2]:
            sys.exit(f"FAIL: a promise of too much was not refused at the program: {made.stderr[-3000:]}")
        print("control, a promise of too much: no executable and no receipt, refused with "
              + " ".join(("error" + error[2]).split())[:200])
        print("PASS; the proof is about the MIR under the ARM64 Linux model, not the executable")


if __name__ == "__main__":
    main()
