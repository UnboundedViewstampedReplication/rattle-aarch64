#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Make code from the crates' bodies, which are their MIR, without reading their sources again.

    python3 from_bodies.py COMPILER bodies MANIFEST -o DIR
    python3 from_bodies.py COMPILER image DIR -o FILE.s
    python3 from_bodies.py COMPILER relocatable DIR -o FILE.o
    python3 from_bodies.py COMPILER shared DIR -o FILE.so

`bodies` reads the sources and writes what the others compile: `image` the Mac assembly, and, with a compiler
on ARM64 Linux, `relocatable` one object and `shared` one shared library for Linux. No proof is checked here.
"""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import cross
import verify

TARGET = ["--target", "aarch64-linux"]


def bodies(compiler, manifest, out):
    """For each crate its bodies, and the order of the crates in `crates`."""
    units = cross.project(manifest)
    crates = verify.crates_of(manifest, units, HERE.parents[1] / "rattle")
    listed = ",".join(n for n, _, _ in crates if n in cross.LIBRARY)
    out.mkdir()
    for name, root, deps in crates:
        for step, kind in (("interface", "interface"), ("codegen-interface", "rtc"), ("bodies", "rtb")):
            command = [compiler, step, *TARGET, "--library-crates", listed, "--crate-name", name,
                       "--output", out / f"{name}.{kind}", root]
            for dep in deps:
                command += ["--interface", out / f"{dep}.interface", "--codegen-interface", out / f"{dep}.rtc"]
            subprocess.run(command, check=True)
    (out / "crates").write_text("".join(f"{n}\n" for n, _, _ in crates))


def compiled(compiler, made, output, link, host=None):
    """Each crate's object from the files that `bodies` wrote and nothing else, then one `link` of them. `host`
    takes what the objects import and returns the arguments that `link` gets for it."""
    names = (made / "crates").read_text().split()
    listed = ",".join(n for n in names if n in cross.LIBRARY)
    objects = []
    for at, name in enumerate(names):
        objects.append(made / f"{name}.object")
        subprocess.run([compiler, "object", *TARGET, "--library-crates", listed, "--crate-name", name,
                        "--output", objects[-1], made / f"{name}.rtb",
                        *(made / f"{below}.rtb" for below in names[:at])], check=True)
    of = ["--library-crates", listed, "--crate-name", names[-1]]
    if host:
        link = host(lambda out: subprocess.run([compiler, "imports", *TARGET, *of, "--output", out, *objects],
                                               check=True))
    subprocess.run([compiler, "link", "--unproved", *link, "--library-crates", listed,
                    "--crate-name", names[-1], "--output", output, *objects], check=True)


def image(compiler, made, output):
    compiled(compiler, made, output, ["--target", "aarch64-macos"])


def relocatable(compiler, made, output):
    compiled(compiler, made, output, ["--relocatable", *TARGET])


def shared(compiler, made, output):
    """The C compiler makes a shared library of what the objects import, and `link` adds the Rattle code."""
    with tempfile.TemporaryDirectory() as temporary:
        imports, without = Path(temporary) / "imports.o", Path(temporary) / "image.so"

        def host(write):
            write(imports)
            subprocess.run(["cc", "-shared", f"-Wl,-soname,{output.name}", "-Wl,-z,nodelete", imports,
                            "-o", without], check=True)
            return ["--image", without, *TARGET]

        compiled(compiler, made, output, [], host)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("compiler", type=Path)
    parser.add_argument("step", choices=["bodies", "image", "relocatable", "shared"])
    parser.add_argument("input", type=Path)
    parser.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args()
    make = {"bodies": bodies, "image": image, "relocatable": relocatable,
            "shared": shared}[args.step]
    make(args.compiler.resolve(strict=True), args.input.resolve(strict=True), args.output.absolute())


if __name__ == "__main__":
    main()
