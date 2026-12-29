#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The stage-1 compiler compiles the libraries and test.rt; the program runs and its output is compared."""
import sys
import time

from stage1 import HERE, Crates, Failure, name_of, run

LIBS = "core,os,access,heap,global,alloc,std"


def step(compiler, what, crate, root, out, dependencies):
    command = [compiler, what, "--library-crates", LIBS, "--crate-name", crate, "--output", out / f"{crate}.{what}"]
    for dependency in dependencies:
        command += ["--interface", out / f"{dependency}.interface",
                    "--codegen-interface", out / f"{dependency}.codegen-interface"]
    if what == "object":
        command.append("--baseline")
    began = time.monotonic()
    run(command + [root], cwd=out, label=f"{crate}.{what}")
    print(f"  {crate}.{what}: {time.monotonic() - began:.1f} s", flush=True)


def sealed(compiler, out):
    """The compiler is the file that the writer signed; with one byte changed it is not."""
    run(["/usr/bin/codesign", "--verify", "--strict", compiler], label="codesign")
    changed = bytearray(compiler.read_bytes())
    changed[len(changed) // 2] ^= 1
    copy = out / "compiler.one-byte-changed"
    copy.write_bytes(changed)
    code, _ = run(["/usr/bin/codesign", "--verify", "--strict", copy], label="codesign control", check=False)
    copy.unlink()
    if not code:
        raise Failure("the compiler with one byte changed was not refused")
    print("control: the compiler with one byte changed is refused")


def compile_and_run(rattle, compiler, writer, out):
    crates = Crates(rattle)
    out.mkdir(parents=True, exist_ok=True)
    sealed(compiler, out)
    libraries = crates.closure("library/std")
    for crate in libraries + [None]:
        if crate:
            name, root = name_of(crate), crates.root(crate)
            dependencies = [name_of(d) for d in crates.dependencies(crate)]
        else:
            name, root, dependencies = "app", HERE / "test.rt", ["core", "std"]
        for what in ("interface", "codegen-interface", "object"):
            if (out / f"{name}.{what}").exists() or (not crate and what != "object"):
                continue
            step(compiler, what, name, root, out, dependencies)
    elf, program = out / "app.link", out / "program"
    if not elf.exists():
        run([compiler, "link", "--library-crates", LIBS, "--crate-name", "app", "--output", elf, "--unproved"]
            + [out / f"{name_of(c)}.object" for c in libraries] + [out / "app.object"], cwd=out, label="link")
    program.unlink(missing_ok=True)
    run([writer, "--image", elf, "-o", program], label="rattle-native")
    check(program, (HERE / "test.out").read_bytes())


def check(program, expected):
    code, output = run([program], stdout=-1, label="the program", check=False)
    print(f"the program exits with {code} and writes {output!r}")
    if code or output != expected:
        raise Failure(f"expected exit 0 and {expected!r}")
    # The control: the same comparison with one byte of what is expected changed.
    changed = expected.replace(b"338350", b"338351")
    if changed == expected or output == changed:
        raise Failure("the changed expectation was not refused")
    print("control: a changed expectation is refused")


if __name__ == "__main__":
    from pathlib import Path
    compile_and_run(*(Path(a).resolve() for a in sys.argv[1:5]))
