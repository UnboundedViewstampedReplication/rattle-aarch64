# SPDX-License-Identifier: Apache-2.0
"""Build a standalone application against an installed private Darwin library."""
import argparse
import json
import os
from pathlib import Path
import sys
import subprocess
import tempfile

MAC = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(MAC / "bootstrap"), str(MAC / "package")]
import build
import install as package

COMPILER = "bin/rattle-bootstrap"
LINKER = "bin/darwin-link"
LAUNCHER = "bin/rattle-darwin"
MANIFEST = "darwin.json"
SCOPE = "std::os::darwin"
SUPPORT = (*package.SUPPORT, "macos/package/install.py", "macos/darwin/driver.py")
LIBRARY = (*build.LIB_FILES, *("darwin." + kind for kind in build.KINDS))
FILES = {COMPILER, LINKER, LAUNCHER, *("lib/" + name for name in LIBRARY),
         *("libexec/" + name for name in SUPPORT)}


def inventory(root):
    hashes = {}
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"unexpected link inside profile: {path}")
        if path.is_dir() or path == root / MANIFEST:
            continue
        name = path.relative_to(root).as_posix()
        if name not in FILES or not path.is_file() or not path.stat().st_size:
            raise ValueError(f"unexpected profile file: {path}")
        hashes[name] = package.digest(path)
    if FILES != hashes.keys():
        raise ValueError(f"missing profile file: {min(FILES - hashes.keys())}")
    return hashes


def verify(root):
    info = json.loads((root / MANIFEST).read_text())
    if (not isinstance(info, dict) or info.get("format") != 1 or info.get("scope") != SCOPE
            or info.get("proved") is not False or inventory(root) != info.get("files_sha256")):
        raise ValueError("damaged or incompatible Darwin profile")
    for name in (COMPILER, LINKER):
        package.verify_binary(root / name)
    return info


def compile_crate(compiler, workspace, name, source, deps):
    flags = []
    for dep in deps:
        flags.extend(["--interface", dep.with_suffix(".interface"),
                      "--codegen-interface", dep.with_suffix(".codegen-interface")])
    for kind in build.KINDS:
        mode = ["--baseline"] if kind == "object" else []
        out = workspace / f"{name}.{kind}"
        build.run(compiler, kind, "--library-crates", build.LIBS, "--crate-name", name,
                  "--output", out, *flags, *mode, source.name, cwd=source.parent)
        if out.is_symlink() or not out.is_file() or not out.stat().st_size:
            raise ValueError(f"missing compiler output: {out}")


def compile_program(root, source, dest, *, legacy=False):
    """Compile the application only. Read the installed std and linker in place."""
    build.require_mac()
    if source.is_symlink() or source.suffix != ".rt" or not source.is_file():
        raise ValueError("expected a standalone Rattle .rt application")
    if os.path.lexists(dest) or root in dest.resolve().parents:
        raise ValueError("choose a new output file outside the profile")
    before = verify(root)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        work = Path(tmp).resolve()
        src = work / "src"
        src.mkdir()
        original = source.read_bytes()
        (src / "main.rt").write_bytes(original)
        library = root / "lib"
        names = build.LIBS.split(",")
        if legacy:
            names.append("darwin")
        deps = ("core", "std", "darwin") if legacy else ("core", "std")
        imports = [library / name for name in deps]
        compile_crate(root / COMPILER, work, "app", src / "main.rt", imports)
        image = work / "app.s"
        objects = [library / (name + ".object") for name in names]
        build.run(root / LINKER, image, *objects, work / "app.object", cwd=work)
        program = work / "program"
        build.link(image, program)
        package.verify_binary(program)
        if before != verify(root) or original != source.read_bytes():
            raise ValueError("Darwin profile or application changed during build")
        os.link(program, dest)


def main(root):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, nargs="?")
    parser.add_argument("-o", "--output", type=Path)
    parser.add_argument("--check", action="store_true", help="verify this installation")
    args = parser.parse_args()
    try:
        if args.check:
            if args.source or args.output:
                parser.error("--check takes no application or output")
            print(json.dumps(verify(root), sort_keys=True))
        else:
            if not args.source or not args.output:
                parser.error("supply SOURCE and -o OUTPUT or use --check")
            compile_program(root, args.source.absolute(), args.output.absolute())
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"rattle-darwin: {error}\n")
