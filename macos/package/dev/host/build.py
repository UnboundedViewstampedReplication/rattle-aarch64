#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a trusted Rattle project with the installed Apple Silicon compiler."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
SHARE = HERE.parent
PREFIX = SHARE.parents[1]
sys.path[:0] = [str(HERE), str(SHARE / "macos")]
import cross
from proof_cache import NotProved

COMPILER = PREFIX / "bin/rattle-host"
LIBRARY = SHARE / "library"
EMITTER = HERE / "rattle-emit"
NATIVE = PREFIX / "bin/rattle-native"
CHECKER = HERE / "rattle-mac-check"
# What a proved build claims of its machine code, by the kind of code. Each line claims only
# what a theorem on this branch says, and changes when one lands.
COVERAGE = {
    "baseline": "No Mac process theorem covers the executable.",
    "quick": "mac_follows_quick applies to these Quick objects only if they have a HasQuickForm.",
    "o3": "mac_fair_built_beside applies under premises that report.py names.",
}
# How the compiler words the loss of a try that failed, after which it made another.
RETRIES = ("a try failed", "two tries failed", "the first try failed",
           "the specialized program failed", "the optimized MIR failed")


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


def link_verdict(work, program, crates, checked, fixture, projects, cache, level, strict,
                 reuse_only=False):
    """Link the executable that the verdict compiled, with no assembly, C or Apple tool."""
    from proof import verify
    notes, settings = [], []
    mir = verify(COMPILER, SHARE, crates, work, fixture=fixture, projects=projects,
                 cache=cache, executable="image.elf", level=level, strict=strict, notes=notes, settings=settings,
                 reuse_only=reuse_only)
    if strict and notes:
        raise ValueError("--no-fallback: " + notes[0])
    checked[work / "program.mir"] = hashlib.sha256(mir).digest()
    checked[work / "image.elf"] = digest(work / "image.elf")
    require_unchanged(checked, "during proof check")
    print(f"Program MIR checked. {COVERAGE[level]}", file=sys.stderr, flush=True)
    for note in notes:
        print(f"fallback: {note}", file=sys.stderr)
    from elf import thread_starts
    from proof import LEVELS, TRANSFORMED
    threads = thread_starts(work / "image.elf")
    for caller in threads:
        print(f"excluded from any process claim: {caller} starts a thread", file=sys.stderr)
    # With --checked the linker fails unless the checker ran and accepted, so the record can say so.
    file_check = ["--checked"] if CHECKER.is_file() else []
    subprocess.run([NATIVE, "--image", work / "image.elf", "-o", program, *file_check], cwd=work,
                   check=True, stdin=subprocess.DEVNULL)
    require_unchanged(checked, "during linking")
    files = {"compiler": COMPILER, "linker": NATIVE, "verdict.mir": work / "program.mir",
             "image": work / "image.elf"}
    if (work / TRANSFORMED).is_file():
        files[TRANSFORMED] = work / TRANSFORMED
    files.update({"source/" + name: path for name, path, _ in crates if name not in cross.LIBRARY})
    files["output"] = program
    if file_check:
        files["checker"] = CHECKER
    # Only the try that succeeded wrote the image, so the record is that try's.
    retries = [note for note in notes if note.startswith(RETRIES)]
    # A kit names the revision that its compiler was built from in SOURCE.
    revision = PREFIX / "SOURCE"
    return {"compiler_revision": revision.read_text().strip() if revision.is_file() else None,
            "writer": "rattle-native", "file_check": bool(file_check), "compiled_by": " ".join(["rattle-host verdict", *LEVELS[level]]),
            "verified": "the program's MIR, under the ARM64 Linux model",
            "coverage": COVERAGE[level], "fallbacks": notes,
            "level": level, "settings": [str(f) for f in settings],
            "attempt": len(retries) + 1, "retries": retries, "thread_starts": threads,
            "inputs": {name: digest(path).hex() for name, path in files.items()}}


def emit_quick(work, image, crates):
    args = [COMPILER, "build", "--unproved", "--threads", "4", "--target",
            "aarch64-macos", "--library-crates", ",".join(n for n, _, _ in crates if n in cross.LIBRARY),
            "--crate-name", crates[-1][0], "--output", image]
    for name, path, deps in crates:
        args.append(name + "=" + ",".join([str(path), *deps]))
    subprocess.run(args, cwd=work, stdin=subprocess.DEVNULL, check=True)


def require_apple_tools(what):
    """Stop before the compiler runs when link.sh would find no clang."""
    found = subprocess.run(["/usr/bin/xcrun", "--find", "clang"], capture_output=True)
    if found.returncode:
        raise ValueError(f"{what} needs Apple's command line tools, which are missing: "
                         "run `xcode-select --install`, or build without it")


def build(source, output, prove, record=None, level="baseline", strict=False, keep_image=None,
          keep_mir=None, reuse_only=False):
    compile_graph(source, output, roots(source), prove, record=record, level=level, strict=strict,
                  keep_image=keep_image, keep_mir=keep_mir, reuse_only=reuse_only)


def compile_graph(source, output, crates, prove, *, fixture=False, record=None,
                  level="baseline", strict=False, keep_image=None, keep_mir=None, reuse_only=False):
    for path in (output, record, keep_image, keep_mir):
        if path and (path.exists() or path.is_symlink()):
            raise ValueError("choose a new output file")
    native = prove and NATIVE.is_file()
    if prove and not native and (level != "baseline" or strict):
        raise ValueError("a checked Quick or O3 build needs a kit with bin/rattle-native")
    if record and not native:
        raise ValueError("--record needs --prove and a kit with bin/rattle-native")
    if keep_image and not native:
        raise ValueError("--keep-image needs --prove and a kit with bin/rattle-native")
    if keep_mir and not native:
        raise ValueError("--keep-mir needs --prove and a kit with bin/rattle-native")
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp).resolve()
        image, program = work / "image.s", work / "program"
        checked = inputs(source, crates)
        entry = None
        if prove:
            from proof import project_files, verify
            from proof_cache import directory
            projects = project_files(crates)
            for specs, proofs in projects.values():
                for path in (*specs.values(), *proofs.values()):
                    checked[path] = digest(path)
        else:
            emit_quick(work, image, crates)
        if native:
            entry = link_verdict(work, program, crates, checked, fixture, projects, directory(),
                                 level, strict, reuse_only)
        else:
            if prove:
                print("note: no kit linker here, so the checked MIR becomes assembly and "
                      "Apple's tools link it", file=sys.stderr, flush=True)
                checked[EMITTER] = digest(EMITTER)
                mir = verify(COMPILER, SHARE, crates, work, fixture=fixture, projects=projects,
                             cache=directory(), reuse_only=reuse_only)
                emit_mir(work, image, mir, checked)
                checked[image] = digest(image)
            cross.check_image(image)
            if prove:
                require_unchanged(checked, "before linking")
            subprocess.run(["/bin/sh", cross.LINK, image, program], cwd=work, check=True,
                           stdin=subprocess.DEVNULL)
        require_unchanged(checked, "during compilation")
        if prove and projects != project_files(crates):
            raise ValueError("project proof file list changed during compilation")
        os.link(program, output)
        if keep_image:
            os.link(work / "image.elf", keep_image)
        if keep_mir:
            os.link(work / "program.mir", keep_mir)
        if record:
            with record.open("x") as out:
                json.dump(entry, out, indent=2, sort_keys=True)
                out.write("\n")


def check_library(source, crates, *, fixture=False):
    """Check every crate of a library project. No verdict runs and no program is written."""
    from proof import project_files, verify
    from proof_cache import directory
    checked = inputs(source, crates)
    projects = project_files(crates)
    for specs, proofs in projects.values():
        for path in (*specs.values(), *proofs.values()):
            checked[path] = digest(path)
    with tempfile.TemporaryDirectory() as tmp:
        verify(COMPILER, SHARE, crates, Path(tmp).resolve(), fixture=fixture, projects=projects,
               cache=directory(), library=True)
    require_unchanged(checked, "during proof check")
    if projects != project_files(crates):
        raise ValueError("project proof file list changed during the check")


def unproved_libraries(prefix):
    """What a plain build says in a kit whose libraries have no proof records."""
    return ("rattle-mac: nothing was built: this kit has no usable proof records for its libraries. Choose one:\n"
            "  install the release's records, then build again:\n"
            f"    {shlex.quote(str(prefix / 'bin/rattle-mac'))} --install-proofs rattle-proofs-V.tar.xz\n"
            "  add --prove to prove the libraries here, once: 30 minutes and 8.5 GB of memory on an\n"
            "    Apple M2 Max (12 cores, 64 GB) at load 7 to 25\n"
            "  add --unproved: no theorem covers the program\n")


def main(argv):
    parser = argparse.ArgumentParser(prog="rattle-mac", description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("-o", "--output", type=Path)
    parser.add_argument("--library", action="store_true",
                        help="with --prove, check a .crates project that has no main")
    parser.add_argument("--quick", action="store_true",
                        help="use hosted Quick code generation; checks no proof")
    parser.add_argument("--prove", action="store_true", help="require a Rattle MIR verdict first")
    parser.add_argument("--o3", action="store_true",
                        help="with --prove, compile the checked program at O3")
    parser.add_argument("--no-fallback", action="store_true",
                        help="with a checked Quick or O3 build, fail if anything got less")
    parser.add_argument("--record", type=Path,
                        help="with --prove, write the linker's inputs to a new JSON file")
    parser.add_argument("--keep-image", type=Path,
                        help="with --prove, keep the image that the linker read in a new file")
    parser.add_argument("--keep-mir", type=Path,
                        help="with --prove, keep the MIR that the verdict accepted in a new file")
    # The launcher says so when nobody typed --prove: then no library is proved on the way.
    parser.add_argument("--default", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--run", action="store_true", help="run the result with arguments after --")
    at = argv.index("--") if "--" in argv else len(argv)
    args = parser.parse_args(argv[:at])
    if not (args.quick or args.prove) or (at < len(argv) and not args.run):
        parser.error("select --quick or --prove, and use --run before program arguments")
    if args.library:
        if not args.prove or any((args.output, args.quick, args.o3, args.no_fallback, args.record,
                                  args.keep_image, args.keep_mir, args.run)):
            parser.error("--library goes with --prove alone")
    elif not args.output:
        parser.error("the following arguments are required: -o/--output")
    if args.o3 and (args.quick or not args.prove):
        parser.error("--o3 goes with --prove, without --quick")
    level = "o3" if args.o3 else "quick" if args.quick else "baseline"
    if args.no_fallback and not (args.prove and level != "baseline"):
        parser.error("--no-fallback goes with --prove and --quick or --o3")
    try:
        if args.library:
            source = args.source.resolve(strict=True)
            crates = roots(source)
            check_library(source, crates)
            print(f"Checked {crates[-1][0]} and the crates below it. No program or verdict.",
                  file=sys.stderr, flush=True)
            return
        output = args.output.absolute()
        # A checked build in a kit with rattle-native needs none of them.
        if not (args.prove and NATIVE.is_file()):
            require_apple_tools("--quick" if args.quick else "--prove")
        build(args.source.resolve(strict=True), output, args.prove,
              args.record and args.record.absolute(), level, args.no_fallback,
              args.keep_image and args.keep_image.absolute(),
              args.keep_mir and args.keep_mir.absolute(), args.default)
        if args.run:
            os.execv(output, [str(output), *argv[at + 1:]])
    except NotProved:
        parser.exit(2, unproved_libraries(PREFIX))
    except subprocess.CalledProcessError as error:
        step = error.cmd[1] if len(error.cmd) > 1 else error.cmd[0]
        parser.exit(1, f"rattle-mac: {step} failed with status {error.returncode}\n")
    except (ValueError, OSError) as error:
        parser.exit(1, f"rattle-mac: {error}\n")


if __name__ == "__main__":
    main(sys.argv[1:])
