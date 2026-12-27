#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a printing program with the standard library and no C compiled or added.

The kit is the one of project.py: moved, without the runtime's C and assembly
sources, in a sandbox that starts only its programs and Python. The build records
its writer and inputs. A kit without the linker has to say that it falls back.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile

import boundary
import project

HELLO = boundary.ROOT / "macos/hello.rt"
FALLBACK = b"Apple's tools compile and link the runtime's C and assembly sources"
LIBRARY = ("core", "os", "access", "heap", "global", "alloc", "std")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(prefix):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        kit = project.assemble_kit(prefix, work)
        sources = sorted(p.name for p in kit.rglob("*") if p.suffix in (".c", ".s", ".h"))
        if sources:
            raise ValueError(f"the kit holds C or assembly sources: {sources}")
        python = Path(sys.base_prefix).resolve()
        profile = ('(version 1)(allow default)(deny process-exec*)'
                   f'(allow process-exec* (subpath "{kit}") (subpath "{python}"))')
        build = ("/usr/bin/sandbox-exec", "-p", profile, Path(sys.executable).resolve(), "-IB",
                 kit / "bin/rattle-baseline")
        source = work / "hello.rt"
        shutil.copyfile(HELLO, source)
        result = boundary.must(*build, source, "-o", work / "hello", "--record", work / "record.json",
                               env={"PATH": ""})
        if FALLBACK in result.stderr:
            raise ValueError("the build fell back to Apple's tools")
        boundary.must("/usr/bin/codesign", "--verify", "--strict", work / "hello")
        if boundary.run(work / "hello").stdout != b"Hello from ARM64\n":
            raise ValueError("unexpected output")
        record = json.loads((work / "record.json").read_text())
        expected = {"compiler": kit / "bin/rattle-bootstrap", "linker": kit / "bin/rattle-native",
                    "source/app": source}
        expected.update({f"library/{n}.object": kit / f"lib/{n}.object" for n in LIBRARY})
        inputs = record["inputs"]
        if record["writer"] != "rattle-native" or set(inputs) != {*expected, "image"} \
                or any(inputs[name] != digest(path) for name, path in expected.items()):
            raise ValueError(f"unexpected record: {record}")

        (kit / "bin/rattle-native").rename(work / "linker")
        result = boundary.run(*build, source, "-o", work / "fallback", env={"PATH": ""})
        if not result.returncode or FALLBACK not in result.stderr or (work / "fallback").exists():
            raise ValueError(f"a kit without the linker: {result.stderr.decode()}")
        print(f"PASS hello printed; writer {record['writer']}, {len(inputs)} recorded inputs, no C or "
              "assembly source in the kit; without the linker the fallback was named and refused")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="an installed kit, for its compiler and library")
    args = parser.parse_args()
    try:
        check(args.prefix.resolve())
    except (ValueError, OSError) as error:
        parser.exit(1, f"noc: {error}\n")


if __name__ == "__main__":
    main()
