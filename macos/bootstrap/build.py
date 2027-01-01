#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a .rt program or a .crates project using the native bootstrap CLI."""
import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import ExitStack
import errno
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading

sys.dont_write_bytecode = True
from cache import Cache, location

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import cross
try:
    from host import table as host_table
except ImportError:  # a package of the build script alone has no table of the Mac's calls
    host_table = None

LIBS = "core,os,access,heap,global,alloc,std"
KINDS = ("interface", "codegen-interface", "object")
LIB_FILES = tuple(f"{name}.{kind}" for name in LIBS.split(",") for kind in KINDS)


def run(*args, **kwargs):
    return subprocess.run(args, check=True, stdin=subprocess.DEVNULL, timeout=1800, **kwargs)


def schedule(units, compile_unit, jobs, cancelled):
    """Run each crate after its dependencies, at most `jobs` at a time.

    After a failure nothing new starts. The crates that are running finish.
    """
    waiting = list(units)
    done = set(LIBS.split(","))
    running = {}
    failure = None
    with ThreadPoolExecutor(jobs) as pool, ExitStack() as cleanup:
        # Interrupt any lock waits before joining worker threads on Ctrl+C.
        cleanup.callback(cancelled.set)
        while running or (waiting and not failure):
            for unit in list(waiting):
                if failure or len(running) == jobs:
                    break
                if done.issuperset(unit[2]):
                    waiting.remove(unit)
                    running[pool.submit(compile_unit, *unit)] = unit[0]
            finished, _ = wait(running, return_when=FIRST_COMPLETED)
            for future in finished:
                name = running.pop(future)
                if future.exception():
                    failure = failure or future.exception()
                else:
                    done.add(name)
    if failure:
        raise failure


def compile_project(compiler, library, source, work, image, *, linux=False, cache=None, jobs=1,
                    assembly=None):
    """Use the exact library objects belonging to this compiler generation.

    With `assembly`, a program that calls C functions is linked there for Apple's tools, as the
    kit's linker takes none. Returns the file that was written.
    """
    units = cross.project(source)
    files = {name: library / name for name in LIBS.split(",")}
    common = ("--library-crates", LIBS)
    stages = [(kind, ["--baseline"] if kind == "object" else []) for kind in KINDS]
    files.update({name: work / name for name, _, _ in units})
    outputs = {name: [files[name].with_suffix("." + kind) for kind in KINDS] for name, _, _ in units}
    # A key names its dependencies' keys, so compute them all in manifest order first.
    keys = {name: cache.key(name, root, deps, (common, stages))
            for name, root, deps in units} if cache else {}
    printing = threading.Lock()
    cancelled = threading.Event()

    def compile_unit(name, root, deps):
        if not cache:
            return compile_steps(name, root, deps)
        key = keys[name]
        if cache.restore(key, outputs[name]):
            return
        with cache.lock(name, key, cancelled):
            # Another process may have published while we waited.
            if not cache.restore(key, outputs[name]):
                compile_steps(name, root, deps)
                cache.publish(key, outputs[name])

    def compile_steps(name, root, deps):
        inputs = []
        for dep in deps:
            inputs += ["--interface", files[dep].with_suffix(".interface"),
                       "--codegen-interface", files[dep].with_suffix(".codegen-interface")]
        for (kind, options), output in zip(stages, outputs[name]):
            command = (compiler, kind, *common, "--crate-name", name, "--output", output,
                       *options, *inputs, root)
            if jobs == 1:
                run(*command, cwd=source.parent)
            else:
                # Keep what each compiler says in one piece.
                try:
                    said = run(*command, cwd=source.parent, stderr=subprocess.PIPE).stderr
                except subprocess.CalledProcessError as error:
                    said = error.stderr
                    raise
                finally:
                    with printing:
                        sys.stderr.buffer.write(said or b"")
                        sys.stderr.flush()
            if output.is_symlink() or not output.is_file() or output.stat().st_size == 0:
                raise ValueError(f"{kind} did not write {output}")

    if jobs == 1:
        for unit in units:
            compile_unit(*unit)
    else:
        schedule(units, compile_unit, jobs, cancelled)
    def link_to(output, target):
        try:
            return run(compiler, "link", *common, "--crate-name", units[-1][0], "--output", output,
                       "--unproved", *target, *(p.with_suffix(".object") for p in files.values()),
                       cwd=source.parent, stderr=subprocess.PIPE)
        except subprocess.CalledProcessError as error:
            return subprocess.CompletedProcess(error.cmd, error.returncode, stderr=error.stderr)

    mac = ["--target", "aarch64-macos"]
    linked = link_to(image, [] if linux else mac)
    if linked.returncode and assembly and FOREIGN.search(linked.stderr):
        image, linked = assembly, link_to(assembly, mac)
    sys.stderr.buffer.write(linked.stderr)
    sys.stderr.flush()
    linked.check_returncode()
    return image


def link(image, output):
    cross.check_image(image)
    run("/bin/sh", cross.LINK, image, output)


def require_mac():
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise ValueError("the native bootstrap requires Apple Silicon")


def on_linux():
    """Whether the compiler's executable runs here as it is. The prefix then has a Linux compiler."""
    return (platform.system(), platform.machine()) == ("Linux", "aarch64")


def publish(artifact, output):
    try:
        os.link(artifact, output)
    except OSError as error:
        if error.errno != errno.EXDEV:
            raise
        # A cache can be on another volume. Finish a complete copy on the
        # output volume before exposing it, preserving the executable mode.
        with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
            copy = Path(tmp) / artifact.name
            shutil.copy(artifact, copy)
            os.link(copy, output)


# The link's one refusal of a program that calls C functions, which only Apple's tools link. Nothing
# else tells it apart; macos/declared/check.py fails if these words change.
FOREIGN = re.compile(rb"^error: the program calls foreign code through `[^`\n]+`, so it needs an `--image`$", re.M)
C_FUNCTIONS = "note: the kit's linker takes no C functions, so Apple's tools link this program"

FALLBACK = "note: no kit linker here, so Apple's tools compile and link the runtime's C and assembly sources"


def describe(writer, files):
    """What made the program: the writer, and the SHA-256 of every file that it was given."""
    return {"writer": writer,
            "inputs": {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in files.items()}}


def build(prefix, source, output, emit_asm=False, cache_dir=None, apple_link=False, record=None,
          jobs=1, any_call=False, library_dir=None, work_dir=None, cache_class=Cache):
    linux = on_linux()
    if not linux:
        require_mac()
    elif emit_asm or apple_link:
        raise ValueError("Mac output requires Apple Silicon")
    if output.exists() or output.is_symlink():
        raise ValueError(f"choose a new output file, found {output}")
    if source.suffix not in (".rt", ".rs", ".crates"):
        raise ValueError("expected a .rt, dialect .rs or .crates source")
    if host_table and not (linux or any_call):
        refused = host_table.refused(source)
        if refused:
            raise ValueError("no Mac file, by macos/host/table.tsv:\n" + "\n".join(refused)
                             + "\n--any-call builds it as it is; such a call ends the program")
    directory = location(cache_dir, source, prefix) if cache_dir else None
    with tempfile.TemporaryDirectory(dir=work_dir or directory or output.parent) as tmp:
        work = Path(tmp).resolve()
        image = work / "image.s"
        compiler, library = prefix / "bin/rattle-bootstrap", library_dir or prefix / "lib"
        cache = None
        if directory:
            units = cross.project(source)
            cache = cache_class(directory, source, units, compiler, library, LIB_FILES, work)
            compiler, library = work / "bin/rattle-bootstrap", work / "lib"
            source = work / "src" / source.name
            if cross.project(source) != units:
                raise ValueError("manifest changed during snapshot")
        # The kit's own linker takes the compiler's executable, so no Apple tool runs.
        linker = prefix / "bin/rattle-native"
        # Kits up to 0.3.2 have a linker that only takes source.
        native = (not (linux or emit_asm or apple_link) and linker.is_file()
                  and b"--image" in linker.read_bytes())
        if linux or native:
            image = work / "image.elf"
        written = compile_project(compiler, library, source, work, image, linux=linux or native,
                                  cache=cache, jobs=jobs,
                                  assembly=work / "image.s" if native else None)
        declared = written != image
        if declared:
            image, native = written, False
        if record:
            files = {"compiler": compiler, "image": image}
            files.update({"library/" + f: library / f for f in LIB_FILES if f.endswith(".object")})
            for name, root, _ in cross.project(source):
                files["source/" + name] = source.parent / root
            if native:
                files["linker"] = linker
            writer = "rattle-native" if native else "none" if linux or emit_asm else "apple"
            entry = describe(writer, files)
        if linux:
            artifact = image
        elif emit_asm:
            cross.check_image(image)
            artifact = image
        else:
            artifact = work / "program"
            if native:
                run(linker, "--image", image, "-o", artifact)
            else:
                if not apple_link:
                    print(C_FUNCTIONS if declared else FALLBACK, file=sys.stderr, flush=True)
                link(image, artifact)
                print("note: not checked: Apple's linker wrote this file, and the checker takes "
                      "rattle-native's", file=sys.stderr, flush=True)
        if cache:
            cache.check()
        publish(artifact, output)
        if record:
            with record.open("x") as out:
                json.dump(entry, out, indent=2, sort_keys=True)
                out.write("\n")


def main():
    # The installed command sets PROG: its user types no prefix and never names this file.
    prog = globals().get("PROG")
    usage = prog and (f"{prog} SOURCE -o OUTPUT [--run | --emit-asm] [--cache DIR] "
                      "[--apple-link] [--record FILE]")
    parser = argparse.ArgumentParser(prog=prog, usage=usage, description=__doc__)
    parser.add_argument("prefix", type=Path, help="directory created by mac.py")
    parser.add_argument("source", type=Path)
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("--cache", type=Path, help="trusted private cache outside the source tree")
    parser.add_argument("--emit-asm", action="store_true", help="stop before the Apple linker")
    parser.add_argument("--apple-link", action="store_true",
                        help="link with Apple's tools, not the kit's linker")
    parser.add_argument("--record", type=Path, help="write the writer and its inputs to a new JSON file")
    parser.add_argument("--jobs", type=int, default=1,
                        help="compile this many independent crates at once (default 1)")
    parser.add_argument("--any-call", action="store_true",
                        help="build a program that names a call outside macos/host/table.tsv")
    parser.add_argument("--run", action="store_true", help="execute a trusted program after linking")
    args = parser.parse_args()
    if args.run and args.emit_asm:
        parser.error("--run requires an executable")
    if args.jobs < 1:
        parser.error("--jobs must be at least 1")
    try:
        output = args.output.absolute()
        if args.cache and args.source.is_symlink():
            raise ValueError("expected a regular project file")
        build(args.prefix.resolve(strict=True), args.source.resolve(strict=True),
              output, args.emit_asm, args.cache, args.apple_link, args.record and args.record.absolute(), args.jobs,
              args.any_call)
        if args.run:
            return subprocess.run([output]).returncode
    except subprocess.CalledProcessError as error:
        # The compiler has already said what is wrong. Name the crate, not its whole command.
        words = [str(word) for word in error.cmd]
        step = Path(words[0]).name
        if "--crate-name" in words:
            step = f"crate {words[words.index('--crate-name') + 1]}, step {words[1]},"
        parser.exit(1, f"build: {step} failed with status {error.returncode}\n")
    except KeyboardInterrupt:
        parser.exit(130, "build: cancelled\n")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"build: {error}\n")


if __name__ == "__main__":
    sys.exit(main())
