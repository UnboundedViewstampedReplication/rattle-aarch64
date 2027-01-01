#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare feature programs with rustc in both of Rattle's modes on a Mac, and check what each mode refuses."""
import argparse
import contextlib
import hashlib
import json
from pathlib import Path
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "smoke"), str(HERE.parent / "hosted")]
import smoke
from smoke import compare, cross, mir_replay, mixed, require, validate, writer

PROGRAMS = ("dispatch", "generics", "hidden", "arithmetic", "casts", "registers", "stack", "target", "workarounds")
INPUTS = (0, 1, 2, 7, 1000)
WHOLE = ("-O3", "--whole-program", "--no-fallback")
LEVELS = (*smoke.LEVELS, "whole")
# The two modes. Baseline reads the source, and O3 reads the bodies that another step made from it.
MODES = {"baseline": ("object", "--baseline"), "o3": ("bodies",)}
# Whether rustc accepts each program that Rattle has to refuse. `refused/NAME.stderr` has Rattle's reason.
REFUSED = {"impl_for_dyn.rs": True, "dyn_argument.rs": True, "several_arguments.rs": True, "weak_upcast.rs": True,
           "two_routes.rs": True, "dyn_size.rs": True, "many_traits.rs": True, "function_number.rs": True,
           "overlay.rs": True, "packed.rs": True, "another_target.rt": None, "not_above.rs": False,
           "longer.rs": False, "used_again.rs": False}
# Targets that no mode writes a Mac or Linux program for.
TARGETS = {"x86_64-linux": "error: this compiler writes code for `aarch64-linux` only, "
                           "and `--target` says `x86_64-linux`",
           "riscv64-linux": "error: unknown target `riscv64-linux`, "
                            "which has to be `x86_64-linux` or `aarch64-linux`",
           "aarch64-macos": "error: only `build` and `link`, not incremental, take `--target aarch64-macos`"}
# rustc compiles for another target than Rattle, so these answers are written out. The second line is wrong: `cfg` has
# the target's machine, but `std::env::consts::ARCH` is always `x86_64`. A library with that fixed fails here.
TARGET = """aarch64 linux unknown {n}
x86_64 linux
unix true windows false little true
pointer true 64
atomics true false
bytes true
"""
NO_ANSWER = compare.Result(125, b"before\n", b"shim: Linux system call 26 is not answered yet\n")
# The least number of calls through a table in each function that gets an object of an unknown type.
ROUTES = {"as_root": 1, "as_root_default": 1, "as_left": 2, "as_right": 2, "as_middle": 1, "as_byte": 1,
          "as_half": 1, "as_leaf": 1, "by_object": 8, "by_steps": 10}
# Generic functions that six types share. Baseline makes one copy, which finds the type's methods in a table, and O3
# makes one for each type.
GENERIC = ("by_bound", "by_erasing", "erased")
# What strict O3 still leaves to the baseline generator, by name: calls through a `dyn` that take the box itself.
# It also leaves each upcast, in a small function that is called `...::call-N`.
LEFT = {"dispatch": {"app::take"}, "hidden": {"app::repeat", "app::retire"}}
LEFT_NOTE = re.compile(r"^note: `(app::[^`]+)` is left to the baseline generator", re.MULTILINE)
# The functions of the baseline generator begin with `stp x29, x30, [sp, #-16]!` and `mov x29, sp`. Those of the dev
# generator never do. O3's do where callers share generic code, so its notes have to tell instead.
FRAME = struct.pack("<II", 0xA9BF7BFD, 0x910003FD)


class Compiler(smoke.Compiler):
    """smoke.py's three levels, and the optimizer over the program and its library as one."""

    def __init__(self, path, work):
        super().__init__(path, work)
        self.notes = {}

    def call(self, step, crate, output, *args):
        result = super().call(step, crate, output, *args)
        self.notes[output] = result.stderr
        return result

    def application(self, label, root, folder):
        yield from super().application(label, root, folder)
        own = self.run("object", "app", folder / "app.whole", *WHOLE, *self.bodies("app", self.built))
        name = f"{label}-whole"
        program = self.link(name, [own])
        yield "whole", self.work / (name + ".elf"), program


def rust_text(name):
    """What rustc gets: the same file, or for `hidden.rs` with an `enum` in place of what isn't Rust."""
    text = (HERE / "programs" / f"{name}.rs").read_text()
    twin = HERE / "programs" / f"{name}.twin"
    if not twin.exists():
        return text
    before, rest = text.split("// Replaced for rustc, from here", 1)
    _, after = rest.split("// to here.", 1)
    return before + twin.read_text() + after


def observe(program):
    """What it prints for each input. It must succeed and say nothing on the other stream."""
    seen = {}
    for n in INPUTS:
        result = compare.run(program.name, [program, str(n)], b"", 60)
        require(not result.status and not result.stderr, f"{program.name} failed at {n}: {result!r}"[:4096])
        seen[n] = result.stdout.decode("ascii")
    return seen


def expected(name, folder):
    if name == "target":
        return {n: TARGET.format(n=n) for n in INPUTS}
    reference = folder / "reference"
    require(smoke.rustc(rust_text(name), reference), f"rustc refuses {name}")
    return observe(reference)


def functions(elf):
    """The program's own functions: the name and the code of each."""
    data = elf.read_bytes()
    return [(name, data[at:at + size]) for name, _, size, at in validate._functions(data)
            if name.startswith("app::")]


def calls(code):
    """Count `blr`, a call to an address that only the running program knows."""
    return sum(word & 0xFFFFFC1F == 0xD63F0000 for word, in struct.iter_unpack("<I", code))


def dispatch(own, level):
    """The calls through a table in each function, or in each copy of a generic one.

    An optimizer that knew the objects' types could answer without a table, which would check nothing.
    """
    found = {}
    for route, least in ROUTES.items():
        found[route], = [calls(code) for name, code in own if name == f"app::{route}"]
        require(found[route] >= least, f"{route} has {found[route]} calls through a table at {level}, not {least}")
    for route in GENERIC:
        found[route] = [calls(code) for name, code in own if name.split("#")[0] == f"app::{route}"]
        copies = {"baseline": 1, "o3": 6, "whole": 6}.get(level, len(found[route]))
        require(len(found[route]) == copies, f"{route} has {len(found[route])} copies at {level}, not {copies}")
    require(level != "baseline" or found["by_bound"][0] >= 10, "the shared copy of by_bound doesn't use its table")
    return found


def generators(name, own, level, notes):
    """Which of the program's functions the baseline generator made. `--no-fallback` doesn't refuse those."""
    # Code that is entered through a table has a small function before it, always from the baseline generator.
    own = [(label, code) for label, code in own if not label.endswith(".thunk")]
    left = framed = {label for label, code in own if code[:8] == FRAME}
    if level in ("o3", "whole"):
        left = set(LEFT_NOTE.findall(notes))
        require(left <= framed, f"{level} says that it leaves {sorted(left - framed)}, which have another frame")
    upcasts = {label for label in left if re.search(r"::call-\d+$", label)}
    if level == "baseline":
        require(len(left) == len(own), f"another generator than the baseline made some of {name}")
    elif level != "dev":
        require(left - upcasts == LEFT.get(name, set()), f"{level} leaves {sorted(left - upcasts)} of {name}")
    return {"functions": len(own), "from_baseline": len(left), "upcasts_from_baseline": len(upcasts)}


def programs(rattle):
    report = {}
    for name in PROGRAMS:
        folder = rattle.work / "programs" / name
        folder.mkdir(parents=True)
        root = folder / "app.rs"
        shutil.copyfile(HERE / "programs" / f"{name}.rs", root)
        answers = expected(name, folder)
        row = {"source_sha256": mir_replay.digest(root), "output_lines": sum(a.count("\n") for a in answers.values()),
               "output_sha256": hashlib.sha256("".join(answers.values()).encode()).hexdigest(),
               "levels": {}}
        for level, elf, program in rattle.application(name, root, folder):
            seen = observe(program)
            for n in INPUTS:
                require(seen[n] == answers[n], f"{program.name} differs at {n}: {difference(seen[n], answers[n])}")
            own = functions(elf)
            made = generators(name, own, level, rattle.notes[folder / f"app.{level}"])
            row["levels"][level] = {**smoke.inspect(rattle, elf, program), **made}
            if name == "dispatch":
                row["levels"][level]["calls_through_tables"] = dispatch(own, level)
        report[name] = row
        print("PASS", name, flush=True)
        shutil.rmtree(folder)
        for path in rattle.work.glob(name + "-*"):
            path.unlink()
    return report


def difference(seen, answer):
    for ours, theirs in zip(seen.splitlines(), answer.splitlines()):
        if ours != theirs:
            return f"{ours!r}, and expected {theirs!r}"
    return "one has more lines"


def refusals(rattle):
    """Both modes have to give the recorded reason, exit with 1 and write no file."""
    report = {}
    folder = rattle.work / "refused"
    folder.mkdir()
    for name, is_rust in REFUSED.items():
        root = folder / name
        shutil.copyfile(HERE / "refused" / name, root)
        reason = (HERE / "refused" / name).with_suffix(".stderr").read_text().strip()
        for mode, (step, *flags) in MODES.items():
            said = rattle.refuse("error", step, "app", folder / f"{name}.{mode}", *flags,
                                 *rattle.interfaces("app", rattle.built), root)
            require(said == reason, f"{mode} refuses {name} with another reason:\n{said}")
        if is_rust is not None:
            accepted = smoke.rustc(root.read_text(), folder / "peer")
            require(accepted == is_rust, f"rustc {'accepts' if accepted else 'refuses'} {name}")
        report[name] = {"rustc_accepts": is_rust, "says": reason.splitlines()[0]}
    print("PASS", len(REFUSED), "refused programs", flush=True)
    return report


def targets(rattle):
    """Neither mode may write a program for another target than the one it was asked for."""
    root = rattle.work / "refused" / "target.rs"
    shutil.copyfile(HERE / "programs/target.rs", root)
    flags = rattle.interfaces("app", rattle.built)
    rattle.run("bodies", "app", root.with_suffix(".bodies"), *flags, root)
    rattle.built["app"] = root.parent
    root.with_suffix(".bodies").rename(root.with_name("app.bodies"))
    for target, reason in TARGETS.items():
        for mode, args in (("baseline", ("--baseline", *flags, root)),
                           ("o3", (*mixed.O3, *rattle.bodies("app", rattle.built)))):
            said = rattle.refuse(reason, "object", "app", root.with_name(f"{target}.{mode}"), "--target", target, *args)
            require(said.splitlines()[0] == reason, f"{mode} refuses {target} with another reason:\n{said}")
    print("PASS", len(TARGETS), "refused targets", flush=True)
    return TARGETS


def unanswered(rattle):
    """A program that needs a Linux feature that the Mac lacks builds, and has to stop there with the reason."""
    folder = rattle.work / "unanswered"
    folder.mkdir()
    root = folder / "app.rs"
    shutil.copyfile(HERE / "refused/system_call.rs", root)
    for level, _, program in rattle.application("unanswered", root, folder):
        result = compare.run(program.name, [program], b"", 30)
        require(result == NO_ANSWER, f"{program.name} gave {result!r}")
    print("PASS a system call without an answer", flush=True)
    return {"levels": list(LEVELS), "status": NO_ANSWER.status, "says": NO_ANSWER.stderr.decode().strip()}


def check(path, library, destination):
    require((platform.system(), platform.machine()) == ("Darwin", "arm64"), "use an Apple Silicon Mac")
    require(not destination.exists() and not destination.is_symlink(), "choose a new output file")
    path, library = path.resolve(strict=True), library.resolve(strict=True)
    identity = mir_replay.digest(path)
    report = {"scope": "unproved builds and a finite comparison with rustc", "proved": False,
              "compiler_sha256": identity, "macos": platform.mac_ver()[0], "inputs": list(INPUTS),
              "rustc": subprocess.run(["rustc", "-V"], check=True, capture_output=True, text=True).stdout.strip()}
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        work = Path(tmp).resolve()
        with contextlib.chdir(work):
            report["writer_source_sha256"] = writer.translator(mir_replay)
        rattle = Compiler(path, work)
        parts = work / "parts"
        parts.mkdir()
        rattle.library(library, parts)
        # The refusals first, since they take the least time.
        report["refused"] = refusals(rattle)
        report["refused_targets"] = targets(rattle)
        report["unanswered_system_call"] = unanswered(rattle)
        report["programs"] = programs(rattle)
    require(identity == mir_replay.digest(path), "the compiler changed during the check")
    destination.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiler", type=Path, help="trusted native hosted rattle executable")
    parser.add_argument("--library", type=Path, required=True, help="the library sources of the same installation")
    parser.add_argument("-o", "--output", type=Path, required=True, help="new JSON file for the results")
    args = parser.parse_args()
    try:
        report = check(args.compiler, args.library, args.output.absolute())
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"features: {error}\n")
    print(f"PASS {len(report['programs'])} programs at {len(LEVELS)} levels with {len(INPUTS)} inputs, "
          f"and {len(REFUSED)} refused programs in {len(MODES)} modes")


if __name__ == "__main__":
    main()
