#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""A signed Apple Silicon executable written on Linux, then verified and run on a Mac.

  from-linux.py template NEW_FILE                          on the Mac: clang prelinks the runtime template
  from-linux.py emit COMPILER LIBRARY TEMPLATE NEW_FOLDER  on ARM64 Linux: links hello.rt into the folder
  from-linux.py check FOLDER PREFIX TEMPLATE               on the Mac: verifies and runs that folder

COMPILER is an ARM64 Linux compiler, LIBRARY its library's sources, PREFIX a hosted Mac compiler of the
same source. No Apple tool runs on Linux: the template is an input, which Apple's linker made before."""

import hashlib
import json
import platform
import subprocess
import sys
from pathlib import Path

import writer
from writer import common

MH_EXECUTE, MH_PIE = 2, 0x200000
ARM64 = 0x0100000C


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sources(library):
    """One hash of everything the links read besides the template: hello.rt and the crates that it links.
    A hosted prefix has these crates without their tests."""
    files = [("hello.rt", writer.common.ROOT / "macos/hello.rt")]
    found = (p for name in writer.cross.LIBRARY for p in (library / name).rglob("*.rt"))
    files += sorted((str(p.relative_to(library)), p) for p in found if "tests" not in p.relative_to(library).parts)
    return hashlib.sha256("".join(f"{name} {digest(path)}\n" for name, path in files).encode()).hexdigest()


def emit(compiler, library, template, out):
    common.need(platform.system() == "Linux" and platform.machine() == "aarch64", "emit needs ARM64 Linux")
    out.mkdir()
    with common.scratch() as folder:
        link = writer.linker(compiler, library, Path(folder).resolve())
        first = link("first", "aarch64-macos", "--macos-runtime", template).read_bytes()
        second = link("second", "aarch64-macos", "--macos-runtime", template).read_bytes()
    common.need(first == second, "two links of one input differ")
    (out / "hello").write_bytes(first)
    (out / "hello").chmod(0o755)
    record = dict(system="Linux", kernel=platform.release(), machine=platform.machine(),
                  compiler=digest(compiler), template=digest(template), source=sources(library), executable=digest(out / "hello"),
                  path_during_compile_and_link="")
    (out / "record.json").write_text(json.dumps(record, indent=1) + "\n")
    print(f"PASS: {len(first)} bytes, the same in two links, {record['executable']}")


def load_commands(path):
    """The header and the load commands that a relocatable, signed ARM64 executable has to have."""
    data = path.read_bytes()
    word = lambda at: int.from_bytes(data[at:at + 4], "little")
    common.need(word(0) == 0xFEEDFACF and word(4) == ARM64, "not a 64-bit ARM Mach-O file")
    common.need(word(12) == MH_EXECUTE, "not an executable")
    common.need(word(24) & MH_PIE, "not position independent: no MH_PIE")
    said = common.run("/usr/bin/otool", "-l", path)
    for command in ("LC_SEGMENT_64", "LC_BUILD_VERSION", "LC_MAIN", "LC_LOAD_DYLINKER", "LC_CODE_SIGNATURE"):
        common.need(command in said, f"no {command}")
    return word(16)


def check(out, prefix, template):
    common.need(platform.system() == "Darwin", "check needs a Mac")
    record = json.loads((out / "record.json").read_text())
    program = out / "hello"
    common.need(record["system"] == "Linux", "the record isn't from Linux")
    common.need(digest(program) == record["executable"], "the executable isn't the one in the record")
    common.need(digest(template) == record["template"], "Linux used another template")
    common.need(sources(prefix / "share/rattle/library") == record["source"], "Linux linked other sources")
    program.chmod(0o755)
    commands = load_commands(program)
    common.run("/usr/bin/codesign", "--verify", "--strict", program)
    common.need(common.run(program) == "Hello from ARM64\n", "the program prints something else")
    with common.scratch() as folder:
        work = Path(folder).resolve()
        link = writer.linker(prefix / "bin/rattle-host", prefix / "share/rattle/library", work)
        own = link("own", "aarch64-macos", "--macos-runtime", template)
        common.need(own.read_bytes() == program.read_bytes(), "the Mac's own link of the same source differs")
        changed = bytearray(program.read_bytes())
        changed[len(changed) // 2] ^= 1
        broken = work / "changed"
        broken.write_bytes(changed)
        said = subprocess.run(["/usr/bin/codesign", "--verify", "--strict", broken], capture_output=True, text=True)
        common.need(said.returncode != 0 and "invalid signature" in said.stderr,
                    f"codesign took a changed byte: {said.returncode} {said.stderr}")
    print(f"PASS: written on Linux {record['kernel']}, {commands} load commands, position independent, signature "
          f"verified, ran on macOS {platform.mac_ver()[0]}, equal to the Mac's own link; one changed byte refused")


if __name__ == "__main__":
    steps = {"template": (writer.template, 1), "emit": (emit, 4), "check": (check, 3)}
    name, given = (sys.argv + [""])[1], sys.argv[2:]
    if name not in steps or len(given) != steps[name][1]:
        sys.exit(__doc__)
    try:
        steps[name][0](*(Path(value).resolve() for value in given))
    except common.Failed as error:
        sys.exit(f"FAIL: {error}")
