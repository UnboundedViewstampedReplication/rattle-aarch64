#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Prove a printing project with the standard library and link it with no C or Apple tool.

A copy of an installed hosted kit gets this checkout's proof driver and linker. It
holds no C or assembly source and can start only its own programs and Python. The
build has to record the verdict's MIR, the same project with a changed proof has to be refused,
and a kit without the linker has to name its fallback. A first run proves the
whole standard library, which takes a long time and several GB.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import boundary

PROJECT = boundary.ROOT / "macos/native/proved"
HOST = boundary.ROOT / "macos/package/dev/host"
FALLBACK = b"Apple's tools link it"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def assemble(prefix, work):
    """The kit's compiler, library and logic, with the linker built from this checkout."""
    kit = work / "kit"
    share = kit / "share/rattle"
    (kit / "bin").mkdir(parents=True)
    for name in ("rattle-host", "rattle-bootstrap", "antt-core"):
        shutil.copy(prefix / "bin" / name, kit / "bin")
    shutil.copytree(prefix / "lib", kit / "lib")
    if (prefix / "SOURCE").is_file():
        shutil.copy(prefix / "SOURCE", kit)
    for name in ("library", "logic"):
        shutil.copytree(prefix / "share/rattle" / name, share / name)
    for name in ("macos", "host"):
        (share / name).mkdir()
    shutil.copy(boundary.ROOT / "macos/cross.py", share / "macos")
    for name in ("build.py", "proof.py", "proof_cache.py", "proof_inputs.py", "elf.py", "Lib.antt"):
        shutil.copy(HOST / name, share / "host")
    boundary.must("/bin/sh", boundary.ROOT / "macos/native/build.sh", kit)
    shutil.rmtree(kit / "lib")
    return kit


def check(prefix, cache):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        kit = assemble(prefix, work)
        sources = sorted(p.name for p in kit.rglob("*") if p.suffix in (".c", ".s", ".h"))
        if sources:
            raise ValueError(f"the kit holds C or assembly sources: {sources}")
        python = Path(sys.base_prefix).resolve()
        profile = ('(version 1)(allow default)(deny process-exec*)'
                   f'(allow process-exec* (subpath "{kit}") (subpath "{python}"))')

        def build(name, proof=None, record=True):
            project = work / f"{name}-project"
            shutil.copytree(PROJECT, project)
            if proof:
                file = project / "proofs/Lib.antt"
                text = file.read_text()
                if text.count(proof[0]) != 1:
                    raise ValueError("the control's proof text is gone")
                file.write_text(text.replace(*proof))
            source = project / "app.crates"
            return subprocess.run(
                ["/usr/bin/sandbox-exec", "-p", profile, Path(sys.executable).resolve(), "-IB",
                 kit / "share/rattle/host/build.py", source, "--prove", "-o", work / name,
                 *(["--record", work / f"{name}.json"] if record else [])], capture_output=True, stdin=subprocess.DEVNULL,
                env={"PATH": "", "RATTLE_PROOF_CACHE": str(cache or work / "cache")})

        result = build("hello")
        if result.returncode or FALLBACK in result.stderr:
            raise ValueError(f"proved build failed:\n{result.stderr.decode()[-3000:]}")
        boundary.must("/usr/bin/codesign", "--verify", "--strict", work / "hello")
        if boundary.run(work / "hello").stdout != b"Hello from ARM64\n":
            raise ValueError("unexpected output")
        record = json.loads((work / "hello.json").read_text())
        inputs = record["inputs"]
        expected = {"compiler": kit / "bin/rattle-host", "linker": kit / "bin/rattle-native",
                    "source/app": work / "hello-project/src/main.rt"}
        if record["writer"] != "rattle-native" or set(inputs) != {*expected, "verdict.mir", "image"} \
                or any(inputs[name] != digest(path) for name, path in expected.items()):
            raise ValueError(f"unexpected record: {record}")

        result = build("changed", ("omega", "tt"))
        if not result.returncode or (work / "changed").exists() or (work / "changed.json").exists():
            raise ValueError("a project with a changed proof was built")
        refused = result.stderr.decode().strip().splitlines()[-1]

        (kit / "bin/rattle-native").rename(work / "linker")
        result = build("fallback", record=False)
        if not result.returncode or FALLBACK not in result.stderr or (work / "fallback").exists():
            raise ValueError(f"a kit without the linker: {result.stderr.decode()[-3000:]}")
        print(f"PASS proved hello printed; writer {record['writer']}, verdict MIR "
              f"{inputs['verdict.mir'][:12]}, no C or assembly source in the kit; the changed "
              f"proof was refused ({refused}); without the linker the fallback was named")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="an installed kit with the hosted compiler")
    parser.add_argument("--cache", type=Path, help="keep library proofs in this folder")
    args = parser.parse_args()
    try:
        check(args.prefix.resolve(), args.cache and args.cache.resolve())
    except (ValueError, OSError) as error:
        parser.exit(1, f"proved: {error}\n")


if __name__ == "__main__":
    main()
