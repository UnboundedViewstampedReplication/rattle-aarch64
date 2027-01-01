#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Take a counterexample from a refused proof and replay it in the executable.

The example promises the larger of two numbers. The control swaps its two results,
and `rattle-mac --prove` has to refuse that with arguments that break the promise.
A build of the same bytes without a proof (`--quick`) then runs on those arguments
and has to print a number that breaks the promise too. Last, the unchanged example
has to be proved, and to keep the promise on the same arguments.

Every proof checks the installed standard library again, which can take long.
Sources, logs and programs stay in the new directory WORK.
"""
import argparse
import hashlib
import os
from pathlib import Path
import re
import subprocess
import time

EXAMPLE = Path(__file__).resolve().parent / "counterexample/larger.rt"
RIGHT = "    if a < b { b } else { a }\n"
WRONG = "    if a < b { a } else { b }\n"
PROMISE = "result ≡ max a b"
# `grind` and `grind_qf` say this only when the kernel has computed the hypotheses
# and the goal at the values. Other reports' values may be mere candidates.
CHECKED = "The hypotheses hold, and the goal fails"


def counterexample(log):
    """The arguments a and b from the one failed goal in the compiler's report."""
    # Long messages wrap, and each of their lines starts with the comment sign.
    text = " ".join(re.sub(r"(?m)^\s*-- ?", "", log).split())
    goals = re.findall(r"\bgoal (\S+?)(?:, line \d+)? : ⟦(.*?)⟧", text)
    if goals != [("returns", PROMISE)] or "`larger` has goals" not in text:
        raise ValueError(f"expected just the broken promise of `larger`, got {goals}")
    if text.count(CHECKED) != 1:
        raise ValueError("the report has no values that the kernel checked")
    found = re.findall(r"`known\.args\.(\w+)` = `(\d+)`", text.split(CHECKED)[1])
    values = {name: int(value) for name, value in found}
    if len(found) != 2 or values.keys() != {"a", "b"}:
        raise ValueError(f"expected one value for each argument, got {found}")
    if max(values.values()) >= 2 ** 32:
        raise ValueError(f"not values of a u32: {values}")
    return values["a"], values["b"]


def build(command, mode, source, output):
    """Runs the installed command. Returns its exit status, its report and the time."""
    start = time.monotonic()
    log = output.with_suffix(".log")
    with log.open("xb") as errors:
        result = subprocess.run([command, source, mode, "-o", output], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=errors)
    if result.stdout:
        raise ValueError(f"unexpected output from the build: {result.stdout[:200]}")
    return result.returncode, log.read_text(encoding="utf-8"), time.monotonic() - start


def run(program, a, b):
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", program], check=True)
    result = subprocess.run([program, str(a), str(b)], stdin=subprocess.DEVNULL,
                            capture_output=True, text=True)
    if result.returncode or result.stderr or not re.fullmatch(r"\d+\n", result.stdout):
        raise ValueError(f"{program.name} {a} {b} failed: {result}")
    return int(result.stdout)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(command, work):
    text = EXAMPLE.read_text(encoding="utf-8")
    if text.count(RIGHT) != 1 or text.count(PROMISE) != 1:
        raise ValueError("the example no longer has the promise or the body that the control uses")
    right, wrong = work / "right.rt", work / "wrong.rt"
    right.write_text(text, encoding="utf-8")
    wrong.write_text(text.replace(RIGHT, WRONG), encoding="utf-8")
    refused = digest(wrong)

    output = work / "wrong-proved"
    status, log, seconds = build(command, "--prove", wrong, output)
    if status != 1 or os.path.lexists(output) or "Program MIR checked" in log:
        raise ValueError(f"the wrong version was not refused: status {status}\n{log[-4096:]}")
    a, b = counterexample(log)
    print(f"PASS refused: goal returns, {PROMISE}, fails at a = {a}, b = {b}, {seconds:.0f} s",
          flush=True)

    program = work / "wrong"
    status, log, _ = build(command, "--quick", wrong, program)
    if status or digest(wrong) != refused:
        raise ValueError(f"no build of the refused bytes: status {status}\n{log[-4096:]}")
    result = run(program, a, b)
    if result == max(a, b):
        raise ValueError(f"larger({a}, {b}) returned {result}, which keeps the promise")
    print(f"PASS replayed: the same source returns {result}, and {max(a, b)} was promised", flush=True)

    program = work / "right"
    status, log, seconds = build(command, "--prove", right, program)
    if status or "Program MIR checked" not in log:
        raise ValueError(f"the right version was not proved: status {status}\n{log[-4096:]}")
    for pair in ((a, b), (b, a), (0, 2 ** 32 - 1), (2 ** 32 - 1, 2 ** 32 - 1)):
        if run(program, *pair) != max(pair):
            raise ValueError(f"the proved program breaks its promise at {pair}")
    print(f"PASS proved: the right version returns {max(a, b)} there, {seconds:.0f} s", flush=True)

    for path in (right, wrong, work / "wrong", program):
        print(f"{digest(path)}  {path.name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("work", type=Path, help="a directory to create")
    parser.add_argument("--command", default="rattle-mac")
    args = parser.parse_args()
    args.work.mkdir(parents=True)
    os.environ["RATTLE_PROOF_CACHE"] = "off"  # both versions prove from nothing
    check(args.command, args.work.resolve())
