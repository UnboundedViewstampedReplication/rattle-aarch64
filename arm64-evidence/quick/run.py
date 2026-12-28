#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare Quick with the baseline generator and with rustc on an Apple Silicon Mac.

    nice python3 arm64-evidence/quick/run.py OUT --host .../bin/rattle-host

It builds the program of programs.py three times, runs every class of
operations in each, and compares what they print line by line. Then it starts
every trap case in a process of its own. Last, it lists the functions that
Quick left to the baseline generator, from the compiler's notes and from the
machine code. OUT/results.json has the outcome. OUT needs about 300 MB.

--resume keeps the files that an earlier run built in OUT.
"""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import mmap
import os
from pathlib import Path
import platform
import re
import struct
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
MAC = HERE.parents[1] / "macos"
sys.dont_write_bytecode = True
sys.path[:0] = [str(HERE), str(MAC), str(MAC / "hosted"), str(MAC / "optimizer"), str(MAC / "llvm")]
import cross
import macho
import mir_replay
import programs
import validate
import writer

GENERATORS = {"quick": ["--notes"], "baseline": ["--baseline"]}
VERSIONS = ["rust", *GENERATORS]
SIGNALS = {4: "SIGILL", 5: "SIGTRAP", 6: "SIGABRT"}
# `stp x29, x30, [sp, #-16]!` and `mov x29, sp`. Quick has no frame pointer.
BASELINE_START = (0xA9BF7BFD, 0x910003FD)
NOTE = re.compile(r"^note: `(.+?)` (.+)$")


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def say(text):
    print(f"[{time.strftime('%H:%M:%S')}] {text}", flush=True)


def call(command, cwd, timeout=3600):
    result = subprocess.run([str(it) for it in command], cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
                            timeout=timeout)
    return result.returncode, result.stdout.decode(), result.stderr.decode()


class Run:
    def __init__(self, options):
        self.host, self.library, self.out = options.host.resolve(), options.library.resolve(), options.out.resolve()
        self.resume, self.jobs = options.resume, options.jobs
        self.out.mkdir(parents=True, exist_ok=options.resume)
        self.failures = []

    def fail(self, text):
        self.failures.append(text[:400])
        if len(self.failures) <= 40:
            say("FAIL " + text[:400])

    # Building.

    def rust(self):
        root, _ = programs.write(self.out / "rs", True)
        if not (self.resume and (self.out / "rust").exists()):
            say("building with rustc")
            code, _, errors = call(["rustc", "--edition=2024", "-Copt-level=3", "-Coverflow-checks=yes",
                                    "--cap-lints", "allow", root, "-o", self.out / "rust"], self.out)
            if code:
                raise SystemExit(errors[:8000])
        code, _, errors = call(["cc", "-O1", HERE / "stops.c", "-o", self.out / "stops"], self.out)
        if code:
            raise SystemExit(errors)

    def compile(self, generator, target, output):
        """Builds the program with the library from source, once. Gives the compiler's messages."""
        messages = output.with_name(output.name + ".log")
        if self.resume and output.exists() and messages.exists():
            return messages.read_text()
        crates = [f"{name}=" + ",".join([str(self.library / name / "src/lib.rt"), *deps])
                  for name, deps in cross.LIBRARY.items()]
        command = [self.host, "build", "--unproved", "--threads", "1", "--target", target, "--library-crates",
                   ",".join(cross.LIBRARY), "--crate-name", "app", *GENERATORS[generator], "--output", output,
                   *crates, "app=rt/main.rt,core,std"]
        say(f"building {generator} for {target}")
        start = time.time()
        code, shown, errors = call(command, self.out)
        say(f"{generator} for {target} took {time.time() - start:.0f} s")
        # The Mac writer refuses some valid programs, by where their code happens to end.
        if code and target == "aarch64-macos" and "no room for the stubs" in errors:
            output.unlink(missing_ok=True)
            errors = "no room for the stubs\n" + errors
        elif code:
            raise SystemExit(f"{generator} for {target} exited {code}\n{(shown + errors)[:12000]}")
        messages.write_text(errors)
        return errors

    def build(self):
        """The Mac programs come from the ELF files, which name every function."""
        programs.write(self.out / "rt")
        previous = Path.cwd()
        os.chdir(self.out)
        try:
            writer.translator(mir_replay)
        finally:
            os.chdir(previous)
        messages, direct = {}, {}
        for generator in GENERATORS:
            elf = self.out / f"{generator}.elf"
            messages[generator] = self.compile(generator, "aarch64-linux", elf)
            (self.out / generator).unlink(missing_ok=True)
            mir_replay.link(self.out, elf, generator)
        for generator in GENERATORS:
            own = self.out / f"{generator}-direct.s"
            errors = self.compile(generator, "aarch64-macos", own)
            if not own.exists():
                direct[generator] = "refused: no room for the stubs after the code"
            elif own.read_bytes() == (self.out / f"{generator}.s").read_bytes():
                direct[generator] = "the same assembly"
            else:
                direct[generator] = "different"
                self.fail(f"{generator}: the compiler's own Mac assembly differs from the translated ELF file")
            messages[generator + "-direct"] = errors
        return messages, direct

    # Running.

    def results(self, classes):
        """Runs each class in each version, and compares the lines."""
        def output(job):
            code, shown, errors = call([self.out / job[0], job[1]], self.out, 900)
            return job, code, shown, errors

        with ThreadPoolExecutor(self.jobs) as pool:
            found = {job: (code, shown, errors) for job, code, shown, errors
                     in pool.map(output, [(it, name) for name in classes for it in VERSIONS])}
        report = {}
        for name in classes:
            lines = {}
            for version in VERSIONS:
                code, shown, errors = found[version, name]
                (self.out / f"{name}-{version}.txt").write_text(shown)
                if code or errors:
                    self.fail(f"{name}: {version} ended with {code} and {errors[-300:]!r}")
                lines[version] = {line.split()[0]: line for line in shown.splitlines()}
            wanted = lines["rust"]
            for version in GENERATORS:
                wrong = [it for it in {**wanted, **lines[version]} if wanted.get(it) != lines[version].get(it)]
                if wrong:
                    self.fail(f"{name}: {version} differs from rustc in {len(wrong)} functions: {wrong[:12]}")
            report[name] = {"functions": len(wanted), "words": sum(int(it.split()[1]) for it in wanted.values()),
                            "stdout_sha256": {it: hashlib.sha256(found[it, name][1].encode()).hexdigest()
                                              for it in VERSIONS}}
        return report

    def traps(self, classes):
        """Every case has to stop each program, before it prints anything."""
        size = 60
        jobs = [(version, name, at, min(at + size, len(traps))) for name, (_, traps) in classes.items()
                for version in VERSIONS for at in range(0, len(traps), size)]

        def endings(job):
            version, name, first, end = job
            code, shown, errors = call([self.out / "stops", self.out / version, name, first, end], self.out, 300)
            if code:
                raise SystemExit(f"stops: {errors}")
            if errors:
                say(f"{version} {name}: {errors.strip()}")
            return job, [line.split() for line in shown.splitlines()]

        found = {}
        with ThreadPoolExecutor(self.jobs) as pool:
            for (version, name, _, _), rows in pool.map(endings, jobs):
                for number, how, value, length, message in rows:
                    ending = f"exit {value}" if how == "exit" else SIGNALS.get(int(value), f"signal {value}")
                    found[version, name, int(number)] = (ending, int(length), bytes.fromhex(message[1:]).decode())
        report = {}
        for name, (_, traps) in classes.items():
            endings_of = {version: Counter() for version in VERSIONS}
            reasons = Counter()
            for number, label in enumerate(traps):
                ends = {version: found[version, name, number] for version in VERSIONS}
                for version, (ending, length, _) in ends.items():
                    endings_of[version][ending] += 1
                    wanted = {"exit 101", "SIGABRT"} if version == "rust" else {"SIGILL", "SIGTRAP"}
                    if ending not in wanted or length:
                        self.fail(f"{name}: {version} did not stop at {label}: {ending}, {length} bytes")
                if ends["quick"] != ends["baseline"]:
                    self.fail(f"{name}: at {label} Quick gave {ends['quick']}, the baseline {ends['baseline']}")
                reasons[reason(ends["rust"][2])] += 1
            report[name] = {"cases": len(traps), "endings": endings_of, "rust_reasons": reasons}
        return report

    # Which generator made the code.

    def generated(self, messages, classes):
        tested = {f"app::{name}::{it}" for name, (names, _) in classes.items() for it in names}
        report = {}
        everything = {generator: baseline_functions(self.out / f"{generator}.elf") for generator in GENERATORS}
        # A call through a pointer enters by a thunk, which is the baseline generator's in every build.
        starts = {generator: {name: is_baseline for name, is_baseline in functions.items() if not is_thunk(name)}
                  for generator, functions in everything.items()}
        for generator, functions in starts.items():
            missing = tested - functions.keys()
            if missing:
                say(f"{generator}: {len(missing)} tested functions have no code of their own: {sorted(missing)[:8]}")
            report[generator] = {
                "thunks": len(everything[generator]) - len(functions),
                "functions": len(functions), "with_a_baseline_frame": sum(functions.values()),
                "tested": len(tested & functions.keys()),
                "tested_with_a_baseline_frame": sum(functions[it] for it in tested & functions.keys())}
        others = [it for it, is_baseline in starts["baseline"].items() if it.startswith("app::") and not is_baseline]
        if others:
            self.fail(f"the baseline build has {len(others)} functions without its frame: {others[:8]}")
        notes = {}
        for line in messages["quick"].splitlines():
            if match := NOTE.match(line):
                notes.setdefault(match[1], []).append(match[2])
        in_code = sorted(it for it, is_baseline in starts["quick"].items() if is_baseline)
        left = [it for it, reasons in notes.items() if any("left to the baseline" in text for text in reasons)]
        report["notes"] = notes
        report["noted_with_another_frame"] = [it for it in left if starts["quick"].get(it) is False]
        report["baseline_frame_without_a_note"] = [it for it in in_code if it not in left]
        if report["noted_with_another_frame"]:
            self.fail(f"noted, but without a baseline frame: {report['noted_with_another_frame'][:8]}")
        return report

    def same_code(self):
        """The program that ran has the code of the ELF file, byte for byte."""
        report = {}
        for generator in GENERATORS:
            names = Counter(name for name, _, _ in validate.symbols(self.out / f"{generator}.elf"))
            own = [name for name, count in names.items() if name.startswith("app::") and count == 1]
            report[generator] = len(validate.check(self.out / f"{generator}.elf", self.out / generator, own))
        return report


def is_thunk(name):
    return name.endswith(".thunk")


def reason(message):
    """Rust's message, without its numbers."""
    lines = [line for line in message.splitlines() if line and not line.startswith(("note:", "thread ", "fatal"))]
    text = lines[0] if lines else message.strip().splitlines()[0] if message.strip() else ""
    return re.sub(r"\d+", "N", re.sub(r"^thread '.*?' \(\d+\) ", "", text))


def baseline_functions(elf):
    """For each function in the file, whether it starts with the baseline generator's frame."""
    found = {}
    with elf.open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
        for name, _, size, at in validate._functions(data):
            starts = size >= 8 and struct.unpack_from("<II", data, at) == BASELINE_START
            found[name] = found.get(name, False) or starts
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=Path)
    parser.add_argument("--host", type=Path, required=True, help="the hosted compiler")
    parser.add_argument("--library", type=Path, default=cross.ROOT / "library", help="its library sources")
    parser.add_argument("--jobs", type=int, default=4, help="how many programs run at once")
    parser.add_argument("--resume", action="store_true")
    options = parser.parse_args()
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        parser.exit(2, "this needs an Apple Silicon Mac\n")

    run = Run(options)
    run.rust()
    messages, direct = run.build()
    classes = {name: programs.program(name)[1:] for name in programs.PARTS}
    say("running every function")
    functions = run.results(classes)
    say("running every trap case")
    traps = run.traps(classes)
    say("reading the machine code")
    generated = run.generated(messages, classes)
    report = {
        "macos": platform.mac_ver()[0],
        "processor": call(["sysctl", "-n", "machdep.cpu.brand_string"], run.out)[1].strip(),
        "rustc": call(["rustc", "--version"], run.out)[1].strip(),
        "compiler_sha256": digest(run.host),
        "source_sha256": {path.name: digest(path) for path in sorted((run.out / "rt").glob("*.rt"))},
        "elf_sha256": {it: digest(run.out / f"{it}.elf") for it in GENERATORS},
        "mac_assembly_of_the_compiler": direct,
        "functions_with_the_same_code_in_elf_and_mac_program": run.same_code(),
        "results": functions, "traps": traps, "generators": generated, "failures": run.failures[:400]}
    (run.out / "results.json").write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
    total = sum(it["functions"] for it in functions.values()), sum(it["cases"] for it in traps.values())
    left = len([it for it in generated["notes"].values() if any("left to the baseline" in text for text in it)])
    say(f"{f'{len(run.failures)} FAILURES' if run.failures else 'PASS'}: {total[0]} functions and {total[1]} trap cases; "
        f"{left} functions noted as left to the baseline, "
        f"{len(generated['baseline_frame_without_a_note'])} more by their machine code")
    return bool(run.failures)


if __name__ == "__main__":
    sys.exit(main())
