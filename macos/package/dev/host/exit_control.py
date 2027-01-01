#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Prove and run a total program with the installed command, then refuse a bad edit.

Each case runs `rattle-mac answer.rt --prove -o answer --run` with the installed
standard library. The command reuses no earlier proof, so every case checks the
library again. Sources, logs and any program stay in the new directory WORK.
The default is `accepted`, then `changed`, whose program returns 43 instead.
In `endless`, which runs only by name, the program never returns.
"""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import time

EXAMPLE = Path(__file__).resolve().parent / "exit-example/answer.rt"
BODY = "    identity(42)\n"
# The new body of main, the command's exit status and what the refusal must say.
DEFAULT = ("accepted", "changed")
CASES = {
    "accepted": (BODY, 42, ()),
    "changed": ("    identity(43)\n", 1, ("goal returns", "= `43`")),
    "endless": ("    loop {}\n", 1, ("goal loop-smaller",)),
}


def check(command, name, work):
    body, status, reasons = CASES[name]
    text = EXAMPLE.read_text(encoding="utf-8")
    if text.count(BODY) != 1:
        raise ValueError("the example no longer has the body that the cases edit")
    work.mkdir()
    source, output, log = work / "answer.rt", work / "answer", work / "log.txt"
    source.write_text(text.replace(BODY, body), encoding="utf-8")
    start = time.monotonic()
    with log.open("wb") as errors:
        result = subprocess.run([command, source, "--prove", "-o", output, "--run"],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors)
    seconds = time.monotonic() - start
    said = log.read_text(encoding="utf-8", errors="replace")
    if result.returncode != status or result.stdout:
        raise ValueError(f"{name}: status {result.returncode}, expected {status}\n{said[-4096:]}")
    if status == 42:
        # The command ran the program once. Run the file that it left as well.
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", output], check=True)
        again = subprocess.run([output], stdin=subprocess.DEVNULL, capture_output=True)
        if again.returncode != 42 or again.stdout or again.stderr:
            raise ValueError(f"{name}: the published program did not just exit with 42")
        digest = hashlib.sha256(output.read_bytes()).hexdigest()
        print(f"PASS {name}: exit status 42 twice, SHA-256 {digest}, {seconds:.0f} s", flush=True)
        return
    if os.path.lexists(output) or "Program MIR checked" in said:
        raise ValueError(f"{name}: the refused program got past its proof")
    if not all(reason in said for reason in reasons):
        raise ValueError(f"{name}: refused for another reason\n{said[-4096:]}")
    print(f"PASS {name}: refused with status 1 and no program, {seconds:.0f} s", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("work", type=Path, help="a directory to create")
    parser.add_argument("cases", nargs="*", help=f"some of {', '.join(CASES)} (default {' and '.join(DEFAULT)})")
    parser.add_argument("--command", default="rattle-mac")
    args = parser.parse_args()
    if not CASES.keys() >= set(args.cases):
        parser.error(f"the cases are {', '.join(CASES)}")
    args.work.mkdir(parents=True)
    os.environ["RATTLE_PROOF_CACHE"] = "off"  # every case proves from nothing
    for case in args.cases or DEFAULT:
        check(args.command, case, args.work.resolve() / case)
