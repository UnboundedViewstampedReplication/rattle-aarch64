#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run test programs' MIR in the interpreter and compare with their native Mac runs.

The programs are those of rattle/tests that are one file, use the standard
library and read no input. The interpreter does the host calls listed in its
source, and a program that makes another one has to stop.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "macos"))
import cross

TESTS = ROOT / "rattle/tests"
PLATFORM = ROOT / "rattle/compiler/interpreter/src/machine/platform.rt"
UNSUPPORTED = "needs a system call that the interpreter doesn't have"
# It asks for the process's id, which the interpreter doesn't have.
UNKNOWN = """#[unconfined]
fn main() -> u8 {
    println!("before");
    let id = std::process::id();
    println!("after {}", id > 0);
    0
}
"""


def host_calls():
    """The operations that the interpreter does, from the arms of its own match."""
    arms = re.findall(r'^\s*\(b"(\w+)", \[', PLATFORM.read_text(), re.MULTILINE)
    if len(arms) < 5:
        raise ValueError("the interpreter's list of host calls has moved")
    return arms


def corpus():
    """Each program's source, expected status and name, from its Bazel rule."""
    found = []
    for folder in sorted([*(TESTS / "programs").iterdir(), *(TESTS / "first_programs").iterdir()]):
        build, source = folder / "BUILD.bazel", folder / "src/main.rt"
        if not build.is_file() or not source.is_file():
            continue
        rule = re.search(r"program_test\((.*?)\n\)", build.read_text(), re.DOTALL)
        if not rule or re.search(r"\b(input|arguments|signal|loopback|processor|variables)\s*=",
                                 rule[1]):
            continue
        deps = re.findall(r'"//library/(\w+)"', rule[1])
        if "std" in deps and set(deps) <= {"std", "os"} and len(list(source.parent.iterdir())) == 1:
            status = re.search(r"\bstatus = (\d+)", rule[1])
            found.append((folder.name, source, int(status[1]) if status else 0))
    return found


class Tools:
    def __init__(self, prefix, work):
        self.compiler = prefix / "bin/rattle-host"
        self.native = prefix / "bin/rattle-baseline"
        self.library = prefix / "share/rattle/library"
        self.work = work
        self.below = []

    def step(self, step, name, output, *words):
        command = [self.compiler, step, "--crate-name", name, "--output", output,
                   "--library-crates", ",".join(cross.LIBRARY), *words]
        result = subprocess.run(command, cwd=self.work, capture_output=True,
                                stdin=subprocess.DEVNULL)
        if result.returncode:
            raise ValueError(f"{step} of {name} failed:\n{result.stderr.decode()[-2000:]}")

    def mir(self, name, source, deps, label=None):
        label = label or name
        words = [w for d in deps for w in ("--interface", f"{d}.interface",
                                            "--codegen-interface", f"{d}.rtc")]
        if label == name:
            self.step("interface", name, f"{label}.interface", source, *words,
                      "--codegen-output", f"{label}.rtc")
        self.step("mir", name, f"{label}.mir", source, *words)
        return f"{label}.mir"

    def libraries(self):
        self.below = [self.mir(name, self.library / name / "src/lib.rt", deps)
                      for name, deps in cross.LIBRARY.items()]

    def interpret(self, label, source):
        mir = self.mir("app", source, list(cross.LIBRARY), label)
        command = [self.compiler, "interpret", "--crate-name", "app", "--output",
                   f"{label}.outcome", *self.below, mir]
        result = subprocess.run(command, cwd=self.work, capture_output=True, timeout=600,
                                stdin=subprocess.DEVNULL)
        if result.returncode:
            raise ValueError(f"interpret of {label} failed:\n{result.stderr.decode()[-2000:]}")
        return (self.work / f"{label}.outcome").read_text().strip(), result.stdout, result.stderr

    def run_native(self, label, source):
        binary = self.work / f"{label}.bin"
        built = subprocess.run([self.native, source, "-o", binary], capture_output=True)
        if built.returncode:
            raise ValueError(f"native build of {label} failed:\n{built.stderr.decode()[-2000:]}")
        result = subprocess.run([binary], capture_output=True, timeout=120, cwd=self.work,
                                stdin=subprocess.DEVNULL)
        return result.returncode, result.stdout


def status_of(outcome):
    """The exit status that the native program has to give, or None if the run stopped."""
    first = outcome.partition("\n")[0]
    found = re.fullmatch(r"(?:returned|exited with status) (\d+)", first)
    if found:
        return int(found[1])
    # SIGILL, as a subprocess reports it.
    return -4 if first.startswith("aborted: ") else None


def compare(tools, only):
    rows = []
    for name, source, status in corpus():
        if only and name not in only:
            continue
        try:
            outcome, out, _ = tools.interpret(name, source)
            code, native = tools.run_native(name, source)
        except (ValueError, subprocess.TimeoutExpired) as error:
            rows.append({"program": name, "result": "not run", "why": str(error)[:400]})
            continue
        expected = status_of(outcome)
        if expected is None:
            result = "stopped"
        else:
            result = "same" if (expected, out) == (code, native) else "DIFFERENT"
        rows.append({"program": name, "result": result, "interpreted": outcome.splitlines()[:2],
                     "native status": code})
        print(f"{name}: {result} ({outcome.splitlines()[0]})", file=sys.stderr, flush=True)
    return rows


def unsupported(tools):
    source = tools.work / "unknown.rt"
    source.write_text(UNKNOWN)
    outcome, out, err = tools.interpret("unknown", source)
    if not outcome.startswith(UNSUPPORTED) or out != b"before\n":
        raise ValueError(f"an unsupported host call didn't stop the run: {outcome!r}, {out!r}")
    if "getpid" not in outcome + err.decode():
        return f"it stopped, without the call's name: {outcome}"
    return "it stopped and named getpid"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="an installed kit with the hosted compiler")
    parser.add_argument("--record", type=Path, help="write the host calls and each result as JSON")
    parser.add_argument("--only", action="append", help="run only the program of this name")
    args = parser.parse_args()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            tools = Tools(args.prefix.resolve(), Path(tmp).resolve())
            tools.libraries()
            rows, stop = compare(tools, args.only), unsupported(tools)
        record = {"host calls": host_calls(), "programs": rows, "unsupported": stop}
        if args.record:
            args.record.write_text(json.dumps(record, indent=2) + "\n")
        count = {kind: sum(r["result"] == kind for r in rows)
                 for kind in ("same", "DIFFERENT", "stopped", "not run")}
        good = (count["same"] and not count["DIFFERENT"] and not count["not run"]
                and "named" in stop)
        print(f"{'PASS' if good else 'FAIL'} {len(rows)} programs: {count}; unsupported call: {stop}")
        return 0 if good else 1
    except (ValueError, OSError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"interpret: {error}\n")


if __name__ == "__main__":
    sys.exit(main())
