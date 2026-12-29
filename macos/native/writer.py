#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""`link --target aarch64-macos --macos-runtime` writes a signed executable, with no Apple tool in the link.

PREFIX is a hosted compiler's: bin/rattle-host and share/rattle/library. clang first makes the runtime
template, which the link takes as an input file, and the C writer that the result is compared with."""

import subprocess
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "observe"), str(Path(__file__).resolve().parents[1])]
import common
import cross

NATIVE = Path(__file__).resolve().parent
RUNTIME = common.ROOT / "rattle/compiler/backend/aarch64/macos"
CLANG = ["/usr/bin/xcrun", "clang", "-arch", "arm64", "-mmacosx-version-min=26.0"]


def inputs(names, files):
    return [word for name in names for word in
            ("--interface", files[name] + ".interface", "--codegen-interface", files[name] + ".codegen-interface")]


def template(out):
    """The runtime that the link takes as an input file, prelinked here on a Mac by clang."""
    common.run(*CLANG, "-O1",
               "-Wl,-no_adhoc_codesign,-no_fixup_chains,-headerpad,0x200,-x",
               "-Wl,-segprot,__RRO,r,r,-segprot,__RTEXT,rx,rx,-segprot,__RDATA,rw,rw",
               RUNTIME / "shim.c", RUNTIME / "gate.s", NATIVE / "runtime.s", "-o", out)
    return out


def linker(host, library, work):
    """Compile hello.rt and the library into `work` with `host`, and give the function that links them."""
    libs = ",".join(cross.LIBRARY)

    def rattle(step, name, *rest):
        # An empty search path: the compiler can find no tool to start.
        common.run(host, step, "--library-crates", libs, "--crate-name", name, *rest, cwd=work, env={"PATH": ""})

    files = {name: str(work / name) for name in cross.LIBRARY}
    roots = {name: str(library / name / "src/lib.rt") for name in cross.LIBRARY}
    files["app"], roots["app"] = str(work / "app"), str(common.ROOT / "macos/hello.rt")
    deps = dict(cross.LIBRARY, app=("core", "std"))
    for name in deps:
        for step in ("interface", "codegen-interface", "object"):
            level = ["--baseline"] if step == "object" else []
            rattle(step, name, *level, *inputs(deps[name], files), "--output", f"{files[name]}.{step}", roots[name])
    objects = [files[name] + ".object" for name in deps]

    def link(output, target, *rest):
        rattle("link", "app", "--unproved", "--target", target, *rest, "--output", work / output, *objects)
        return work / output

    return link


def check(prefix):
    host, library = prefix / "bin/rattle-host", prefix / "share/rattle/library"
    common.need(host.is_file() and library.is_dir(), f"{prefix} is not a hosted compiler's prefix")
    with common.scratch() as folder:
        work = Path(folder).resolve()
        runtime, reference = template(work / "runtime"), work / "c-writer"
        common.run(*CLANG, "-O2", f"-Wl,-sectcreate,__TEXT,__rtemplate,{runtime}", NATIVE / "main.c", "-o", reference)
        link = linker(host, library, work)

        first = link("first", "aarch64-macos", "--macos-runtime", runtime)
        second = link("second", "aarch64-macos", "--macos-runtime", runtime)
        common.need(first.read_bytes() == second.read_bytes(), "two links of one input differ")
        common.run("/usr/bin/codesign", "--verify", "--strict", first)
        common.need(common.run(first) == "Hello from ARM64\n", "the program prints something else")

        common.run(reference, "--image", link("image.elf", "aarch64-linux"), "-o", work / "c")
        common.need(first.read_bytes() == (work / "c").read_bytes(), "the C writer's file differs")

        common.need(".section" in link("app.s", "aarch64-macos").read_text(), "no assembly without a runtime")

        changed = bytearray(first.read_bytes())
        changed[len(changed) // 2] ^= 1
        broken = work / "changed"
        broken.write_bytes(changed)
        said = subprocess.run(["/usr/bin/codesign", "--verify", "--strict", broken], capture_output=True, text=True)
        common.need(said.returncode != 0 and "invalid signature" in said.stderr,
                    f"codesign took a changed byte: {said.returncode} {said.stderr}")
        print(f"PASS: {first.stat().st_size} bytes, the same twice and as the C writer's, verified by codesign; "
              f"one changed byte refused ({said.stderr.strip().split(': ', 1)[-1]})")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 -B macos/native/writer.py PREFIX")
    try:
        check(Path(sys.argv[1]).resolve())
    except common.Failed as error:
        sys.exit(f"FAIL: {error}")
