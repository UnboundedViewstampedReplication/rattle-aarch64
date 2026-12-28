#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Record the helper calls of a Rattle program, and name the first call where two runs differ.

  python3 -B macos/diverge/diverge.py record PROGRAM RECORD NUMBER...
  python3 -B macos/diverge/diverge.py compare FIRST SECOND
"""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path


class Refused(Exception):
    pass


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def record(program, path, numbers):
    """One run: its input, output and every call, sealed with a digest."""
    done = subprocess.run([str(Path(program).resolve()), *numbers], capture_output=True,
                          text=True, timeout=600, stdin=subprocess.DEVNULL)
    lines = done.stderr.splitlines()
    body = {"input": numbers, "status": done.returncode, "output": done.stdout, "calls": lines}
    Path(path).write_text(json.dumps({"body": body, "seal": digest(json.dumps(body))}))


def read(path):
    """The record's input and calls, if it is whole."""
    try:
        data = json.loads(Path(path).read_text())
        body = data["body"]
        if data["seal"] != digest(json.dumps(body)):
            raise Refused(f"{path}: changed after it was recorded")
        lines, status = body["calls"], body["status"]
    except (ValueError, KeyError, TypeError) as error:
        raise Refused(f"{path}: not a whole record ({type(error).__name__})") from None
    if status:
        raise Refused(f"{path}: incomplete, the run ended with status {status}")
    if not lines or not lines[-1].startswith("end\t"):
        raise Refused(f"{path}: incomplete, it has no end line")
    calls = [line.split("\t") for line in lines[:-1]]
    numbers = [call[0] for call in calls]
    if (lines[-1] != f"end\t{len(calls)}" or any(len(call) != 5 for call in calls)
            or numbers != [str(n) for n in range(1, len(calls) + 1)]):
        raise Refused(f"{path}: incomplete, its calls don't add up")
    return body["input"], body["output"], calls


def compare(first, second):
    """None if no observed call differs, else a line that names the first that does."""
    (input_a, output_a, a), (input_b, output_b, b) = read(first), read(second)
    if input_a != input_b:
        raise Refused("incomparable: the runs had different inputs")
    for one, two in zip(a, b):
        if one != two:
            number, function, x, y, result = one
            if one[:4] == two[:4]:
                return (f"call {number}, {function}({x}, {y}): returned {result} in the first "
                        f"run and {two[4]} in the second")
            return (f"call {number}: {function}({x}, {y}) in the first run, "
                    f"{two[1]}({two[2]}, {two[3]}) in the second")
    if len(a) != len(b):
        extra, run = (a[len(b)], "first") if len(a) > len(b) else (b[len(a)], "second")
        return f"call {extra[0]}: {extra[1]}({extra[2]}, {extra[3]}) only in the {run} run"
    if output_a != output_b:
        raise Refused("the outputs differ but no recorded call does: a function isn't recorded")
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("record")
    one.add_argument("program")
    one.add_argument("record")
    one.add_argument("numbers", nargs="*")
    two = commands.add_parser("compare")
    two.add_argument("first")
    two.add_argument("second")
    arguments = parser.parse_args()
    try:
        if arguments.command == "record":
            record(arguments.program, arguments.record, arguments.numbers)
        else:
            print(compare(arguments.first, arguments.second) or "no observed call differs")
    except Refused as refusal:
        sys.exit(f"refused: {refusal}")


if __name__ == "__main__":
    main()
