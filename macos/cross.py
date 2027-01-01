#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a Mac program with Rattle's Linux ARM64 compiler and Apple linker.

  # Apple Silicon, using an already installed Linux ARM64 Docker image
  python3 macos/cross.py --image MY_IMAGE macos/hello.crates -o hello --run
  # Or build on Linux ARM64, copy hello.s, then link on Apple Silicon
  python3 macos/cross.py --compiler ./rattle/build/rattle macos/hello.rt -o hello.s
  python3 macos/cross.py hello.s -o hello --run -- 'first argument' --flag

A .rt file is the root of one crate with core and std. Its directory supplies
modules. For .crates use one line per crate, dependencies first, main last:
  helper helper/src/lib.rt std
  app src/main.rt std helper
Paths are relative to the manifest's directory. Quote paths containing spaces.
core is implicit. Blank lines and lines beginning with # are ignored.

Only use trusted inputs, compilers and images. The project directory and
library are mounted read-only. This is an unproved build. No theorem covers
the assembly or the resulting executable.
"""
import argparse
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1] / "rattle"
LINK = ROOT / "compiler/backend/aarch64/macos/link.sh"

# library/*/BUILD.bazel and bootstrap/steps.sh (dependencies adds core).
LIBRARY = {
    "core": (),
    "os": ("core",),
    "access": ("core", "os"),
    "global": ("core",),
    "alloc": ("core", "global"),
    "heap": ("core", "access", "os"),
    "std": ("core", "access", "alloc", "global", "heap", "os"),
}
RESERVED = {"_", "crate", "self", "Self", "super", "extern"}


def project(source):
    if source.suffix in (".rt", ".rs"):
        return [("app", Path(source.name), ["core", "std"])]
    if source.suffix != ".crates":
        raise ValueError("expected .rt, dialect .rs, .crates or .s")
    seen = set(LIBRARY)
    units = []
    for line_no, line in enumerate(source.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        where = f"{source}:{line_no}"
        words = shlex.split(line)
        if len(words) < 2:
            raise ValueError(f"{where}: expected NAME ROOT.rt|ROOT.rs [DEPENDENCIES...]")
        name, filename, *deps = words
        if (not re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", name)
                or name in RESERVED or name in seen):
            raise ValueError(f"{where}: invalid or duplicate crate name {name!r}")
        if len(set(deps)) != len(deps) or not seen.issuperset(deps):
            raise ValueError(f"{where}: repeated, unknown or out-of-order dependency")
        path = Path(filename)
        if path.is_absolute() or ".." in path.parts or path.suffix not in (".rt", ".rs"):
            raise ValueError(f"{where}: expected a relative .rt or .rs root within the project")
        root = (source.parent / path).resolve(strict=True)
        if not root.is_file() or source.parent not in root.parents:
            raise ValueError(f"{where}: crate root outside the project or not a file")
        if "core" not in deps:
            deps.insert(0, "core")
        units.append((name, path, deps))
        seen.add(name)
    if not units:
        raise ValueError("empty .crates manifest")
    return units


def command(args, source, work):
    units = project(source)
    lib = (args.library or ROOT / "library").resolve(strict=True)
    for name in LIBRARY:
        root = lib / name / "src/lib.rt"
        if not root.is_file():
            raise ValueError(f"missing library source {root}")
    compiler = args.compiler or "rattle"
    cmd = [compiler]
    directory, output = source.parent, work / "image.s"
    if args.image is not None:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@-]*", args.image):
            raise ValueError("expected a local Docker image name")
        cmd = ["docker", "run", "--rm", "--pull=never", "--network=none",
               "--platform=linux/arm64", "--user", f"{os.getuid()}:{os.getgid()}"]
        for path, dest, mode in ((directory, "/project", ",readonly"),
                                 (lib, "/library", ",readonly"), (work, "/out", "")):
            if any(c in str(path) for c in ',"\r\n'):
                raise ValueError(f"unsupported character in Docker mount path {path!s}")
            cmd.extend(["--mount", f"type=bind,src={path},dst={dest}{mode}"])
        cmd.extend(["--entrypoint", compiler, args.image])
        directory, lib, output = Path("/project"), Path("/library"), Path("/out/image.s")

    cmd.extend(["build", "--unproved", "--target", "aarch64-macos",
                "--library-crates", ",".join(LIBRARY), "--crate-name", units[-1][0],
                "--output", str(output)])
    # The Quick generator is the compiler default. There is no --quick flag.
    if args.mode and args.mode != "--quick":
        cmd.append(args.mode)
    roots = [(n, lib / n / "src/lib.rt", d) for n, d in LIBRARY.items()]
    roots.extend((n, directory / p, d) for n, p, d in units)
    for name, path, deps in roots:
        if "," in str(path):
            raise ValueError(f"comma in compiler crate root {path!s}")
        cmd.append(f"{name}=" + ",".join([str(path), *deps]))
    return cmd


# link.sh takes flags from this line. Accept only compiler/cli/src/macos.rt's
# three address/protection pairs, with no second line of options.
LINK_LINE = "// link:" + "".join(
    f" -Wl,-segaddr,{name},0x[0-9a-f]{{1,16}} -Wl,-segprot,{name},{access},{access}"
    for name, access in (("__RRO", "r"), ("__RTEXT", "rx"), ("__RDATA", "rw"))
)


def check_image(image):
    if image.is_symlink() or not image.is_file():
        raise ValueError("compiler did not produce a regular assembly file")
    found = False
    with image.open("rb") as f:
        for line in f:
            if line.startswith(b"// link:"):
                if found or not re.fullmatch(LINK_LINE.encode(), line.rstrip(b"\n")):
                    raise ValueError("invalid or duplicate assembly link flags")
                found = True
    if not found:
        raise ValueError("missing aarch64-macos assembly link flags")


def build(args):
    source = args.source.resolve(strict=True)
    output = args.output.absolute()
    linux = platform.system() == "Linux"
    if platform.machine() not in ("arm64", "aarch64") or platform.system() not in ("Darwin", "Linux"):
        raise ValueError("requires Apple Silicon or Linux ARM64")
    if not source.is_file():
        raise ValueError("expected a source file")
    if output.exists() or output.is_symlink():
        raise ValueError("choose a new output file")
    if linux:
        if args.run or args.image is not None or source.suffix == ".s" or output.suffix != ".s":
            raise ValueError("on Linux, compile .rt or .crates directly to a .s file without --run")
    elif source.suffix == ".s":
        if args.image is not None or args.library or args.compiler or args.mode:
            raise ValueError("compiler options do not apply when linking an existing .s file")
    elif not args.image:
        raise ValueError("on macOS, supply --image or link an existing .s file")
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp)
        image = work / "image.s"
        if source.suffix == ".s":
            shutil.copyfile(source, image)
        else:
            subprocess.run(command(args, source, work), check=True, stdin=subprocess.DEVNULL)
        check_image(image)
        artifact = image
        if not linux:
            artifact = work / "program"
            subprocess.run(["/bin/sh", LINK, image, artifact], check=True, stdin=subprocess.DEVNULL)
        os.link(artifact, output)
    if args.run:
        code = subprocess.run([output, *args.arguments]).returncode
        return code if code >= 0 else 128 - code
    return 0


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source", type=Path)
    parser.add_argument("-o", "--output", type=Path, required=True, help="new output file")
    parser.add_argument("--compiler", help="compiler path on Linux or inside the image (default rattle)")
    parser.add_argument("--library", type=Path, help="library source directory (default rattle/library)")
    parser.add_argument("--image", help="local Linux ARM64 Docker image, required for Mac compilation")
    group = parser.add_mutually_exclusive_group()
    for flag in ("--baseline", "--quick", "-O3"):
        group.add_argument(flag, dest="mode", action="store_const", const=flag)
    parser.add_argument("--run", action="store_true", help="run on Mac, pass arguments after --")
    end = argv.index("--") if "--" in argv else len(argv)
    args = parser.parse_args(argv[:end])
    args.arguments = argv[end + 1:]
    if end < len(argv) and not args.run:
        parser.error("program arguments require --run")
    try:
        return build(args)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"cross: {error}\n")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
