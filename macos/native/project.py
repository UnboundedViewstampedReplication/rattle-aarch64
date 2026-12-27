#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a project of two crates with a moved kit that can't start Apple's tools.

The kit is assembled from an installed one and this checkout, then renamed. A
sandbox lets the build start only the kit's programs and Python, so no compiler
driver, assembler, linker or signer of the system can run. Apple's codesign
verifies the finished program afterwards, outside the sandbox.
"""
import argparse
from pathlib import Path
import shutil
import sys
import tempfile

import boundary

PROJECT = boundary.ROOT / "macos/native/project"
EXPECTED = b"23 letters\n"


def assemble_kit(prefix, work):
    built = work / "built"
    (built / "bin").mkdir(parents=True)
    shutil.copytree(prefix / "lib", built / "lib")
    shutil.copy(prefix / "bin/rattle-bootstrap", built / "bin")
    shutil.copy(boundary.ROOT / "macos/package/rattle-mac", built / "bin/rattle-baseline")
    for name in ("bootstrap/build.py", "bootstrap/cache.py", "cross.py"):
        (built / "libexec/macos" / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(boundary.ROOT / "macos" / name, built / "libexec/macos" / name)
    boundary.must("/bin/sh", boundary.ROOT / "macos/native/build.sh", built)
    return built.rename(work / "moved kit")


def check(prefix):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        kit = assemble_kit(prefix, work)
        python = Path(sys.base_prefix).resolve()
        profile = ('(version 1)(allow default)(deny process-exec*)'
                   f'(allow process-exec* (subpath "{kit}") (subpath "{python}"))')
        alone = ("/usr/bin/sandbox-exec", "-p", profile)
        interpreter = Path(sys.executable).resolve()
        build = (*alone, interpreter, "-IB", kit / "bin/rattle-baseline")
        for tool in ("/usr/bin/codesign", "/usr/bin/xcrun", "/usr/bin/clang", "/usr/bin/ld"):
            result = boundary.run(*alone, tool, "--version")
            if not result.returncode or b"Operation not permitted" not in result.stderr:
                raise ValueError(f"the sandbox lets {tool} start: {result.stderr.decode()}")

        source = shutil.copytree(PROJECT, work / "source")
        boundary.must(*build, source / "app.crates", "-o", work / "app", env={"PATH": ""})
        boundary.must("/usr/bin/codesign", "--verify", "--strict", work / "app")
        result = boundary.run(work / "app")
        if (result.returncode, result.stdout) != (0, EXPECTED):
            raise ValueError(f"status {result.returncode}, output {result.stdout!r}")
        # The same build with Apple's linker has to be stopped by the sandbox.
        result = boundary.run(*build, source / "app.crates", "-o", work / "apple",
                              "--apple-link", env={"PATH": ""})
        if not result.returncode or (work / "apple").exists():
            raise ValueError("the Apple link ran inside the sandbox")

        refused = (("app main.rt words std\n", b"unknown or out-of-order dependency"),
                   ("words words.rt std\napp main.rt std\n", b"words"))
        for manifest, reason in refused:
            (source / "missing.crates").write_text(manifest)
            result = boundary.run(*build, source / "missing.crates", "-o", work / "missing", env={"PATH": ""})
            if not result.returncode or reason not in result.stderr or (work / "missing").exists():
                raise ValueError(f"a missing dependency was not refused: {result.stderr.decode()}")
        print("PASS two crates built and self-linked by a moved kit that can't start Apple's tools; "
              "signature verified; Apple link and both missing dependencies refused")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="an installed kit, for its compiler and library")
    args = parser.parse_args()
    try:
        check(args.prefix.resolve())
    except (ValueError, OSError) as error:
        parser.exit(1, f"project: {error}\n")


if __name__ == "__main__":
    main()
