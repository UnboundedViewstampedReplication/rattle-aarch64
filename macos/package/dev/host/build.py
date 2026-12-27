#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a trusted Rattle project with the installed Apple Silicon compiler."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
SHARE = HERE.parent
PREFIX = SHARE.parents[1]
sys.path[:0] = [str(HERE), str(SHARE / "macos")]
import cross

COMPILER = PREFIX / "bin/rattle-host"
LIBRARY = SHARE / "library"
EMITTER = HERE / "rattle-emit"


def roots(source):
    units = cross.project(source)
    need = {d for _, _, deps in units for d in deps}
    for name in reversed(cross.LIBRARY):
        if name in need:
            need.update(cross.LIBRARY[name])
    crates = [(n, LIBRARY / n / "src/lib.rt", ds)
              for n, ds in cross.LIBRARY.items() if n in need]
    crates.extend((n, source.parent / path, ds) for n, path, ds in units)
    for _, path, _ in crates:
        if "," in str(path) or not path.is_file():
            raise ValueError(f"invalid or missing crate root {path}")
    return crates


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def inputs(source, crates):
    # The compiler tracks proof inputs internally. Also catch edits to the
    # manifest or crate roots while the proof and linker run.
    return {f: digest(f) for f in [source] + [path for _, path, _ in crates]}


def require_unchanged(checked, stage):
    for path, expected in checked.items():
        if digest(path) != expected:
            raise ValueError(f"{path.name} changed {stage}")


def emit_mir(work, image, mir, checked):
    # The emitter takes only the immutable bytes read at verdict time. Never
    # feed it a filename, a source graph or a request to rebuild the program.
    checked[work / "program.mir"] = hashlib.sha256(mir).digest()
    require_unchanged(checked, "during proof check")
    print("Program MIR checked. The Mac executable and runtime remain unproved.",
          file=sys.stderr, flush=True)
    with image.open("xb") as assembly:
        subprocess.run([EMITTER], input=mir, stdout=assembly, cwd=work, check=True)


def emit_quick(work, image, crates):
    args = [COMPILER, "build", "--unproved", "--threads", "4", "--target",
            "aarch64-macos", "--library-crates", ",".join(n for n, _, _ in crates if n in cross.LIBRARY),
            "--crate-name", crates[-1][0], "--output", image]
    for name, path, deps in crates:
        args.append(name + "=" + ",".join([str(path), *deps]))
    subprocess.run(args, cwd=work, stdin=subprocess.DEVNULL, check=True)


def build(source, output, prove):
    compile_graph(source, output, roots(source), prove)


def compile_graph(source, output, crates, prove, *, fixture=False):
    if output.exists() or output.is_symlink():
        raise ValueError("choose a new output file")
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp).resolve()
        image, program = work / "image.s", work / "program"
        checked = inputs(source, crates)
        if prove:
            from proof import project_files, verify
            from proof_cache import directory
            projects = project_files(crates)
            for specs, proofs in projects.values():
                for path in (*specs.values(), *proofs.values()):
                    checked[path] = digest(path)
            checked[EMITTER] = digest(EMITTER)
            mir = verify(COMPILER, SHARE, crates, work, fixture=fixture, projects=projects,
                         cache=directory())
            emit_mir(work, image, mir, checked)
            checked[image] = digest(image)
        else:
            emit_quick(work, image, crates)
        cross.check_image(image)
        if prove:
            require_unchanged(checked, "before linking")
        subprocess.run(["/bin/sh", cross.LINK, image, program], cwd=work, check=True,
                       stdin=subprocess.DEVNULL)
        require_unchanged(checked, "during compilation")
        if prove and projects != project_files(crates):
            raise ValueError("project proof file list changed during compilation")
        os.link(program, output)


def main(argv):
    parser = argparse.ArgumentParser(prog="rattle-mac", description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("--quick", action="store_true", help="use hosted Quick code generation")
    parser.add_argument("--prove", action="store_true", help="require a Rattle MIR verdict first")
    parser.add_argument("--run", action="store_true", help="run the result with arguments after --")
    at = argv.index("--") if "--" in argv else len(argv)
    args = parser.parse_args(argv[:at])
    if not (args.quick or args.prove) or (at < len(argv) and not args.run):
        parser.error("select --quick or --prove, and use --run before program arguments")
    try:
        output = args.output.absolute()
        build(args.source.resolve(strict=True), output, args.prove)
        if args.run:
            os.execv(output, [str(output), *argv[at + 1:]])
    except subprocess.CalledProcessError as error:
        step = error.cmd[1] if len(error.cmd) > 1 else error.cmd[0]
        parser.exit(1, f"rattle-mac: {step} failed with status {error.returncode}\n")
    except (ValueError, OSError) as error:
        parser.exit(1, f"rattle-mac: {error}\n")


if __name__ == "__main__":
    main(sys.argv[1:])
