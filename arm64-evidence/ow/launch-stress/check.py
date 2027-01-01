#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""check.py PROBE [--runs N] [--seed S]

Starts probe.rt, built for this machine, with fixed and then random arguments, variables, standard input,
stack limits and stack depths, and compares every byte of what it says that it got with what it was given.
At the end it expects one argument too many of one launch, which has to be reported.
"""
import argparse
import os
import platform
import resource
import subprocess
import sys

# Arguments and variables beyond the program and the depth: (how many arguments, how many variables, the
# length of each argument, the length of each value). The shapes of ../cases/launch.c, smaller where macOS
# allows less than Linux for both together.
SHAPES = ((0, 0, 0, 0), (1, 0, 0, 0), (2, 3, 0, 0), (4, 4, 1, 1), (8, 5, 255, 255), (1, 0, 131000, 0),
          (1, 1, 4, 100000), (2000, 16, 50, 12), (4, 2000, 3, 50), (16000, 16000, 0, 0), (9, 9, 50000, 50000))
# Stack limits in KiB. The Mac's runtime gives every program the same stack, whatever the limit says.
MAC = platform.system() == "Darwin"
LIMITS = (65520,) if MAC else (8192, 16384, 32768, 65520)


class Draw:
    """The generator of ../cases/launch.c, so that a seed means the same launches on both machines."""

    def __init__(self, seed):
        self.seed = seed

    def __call__(self, n):
        self.seed = (self.seed * 6364136223846793005 + 1442695040888963407) % 2**64
        return (self.seed >> 32) % n

    def string(self, size):
        """`size` bytes of any value but NUL, most of them not UTF-8."""
        return bytes(1 + self(255) for _ in range(size))


def said(arguments, variables, given, pages, stack):
    """What the probe has to write."""
    out = [b"arguments %d\n" % len(arguments)]
    out += [b"%d\n" % len(it) + it for it in arguments]
    out.append(b"variables %d\n" % len(variables))
    out += [b"%d %d\n" % (len(name), len(value)) + name + value for name, value in variables.items()]
    total = sum(4096 * ((1 + page) % 256) for page in range(pages + 1))
    out.append(b"input %d\n%sstack %s\ndeep %d\n" % (len(given), given, stack, total))
    return b"".join(out)


def launch(program, draw, shape):
    """One launch: what it got, and the run."""
    limit = LIMITS[draw(len(LIMITS))]
    # One launch in sixteen goes deep. A page of depth takes a little over 4 KiB, so this stays within 3/4 of
    # the limit.
    pages = draw(limit // 6 if draw(16) == 0 else 64)
    if shape is None:
        extra = [draw.string(draw(241)) for _ in range(draw(64))]
        count = draw(64)
        variables = {b"V%05d" % i: draw.string(draw(241)) for i in range(count)}
    else:
        arguments, count, length, size = shape
        extra = [draw.string(length) for _ in range(arguments)]
        variables = {b"V%05d" % i: draw.string(size) for i in range(count)}
    given = bytes(draw(256) for _ in range(draw(5000)))
    arguments = [os.fsencode(program), b"%d" % pages, *extra]

    def prepare():
        resource.setrlimit(resource.RLIMIT_STACK, (limit * 1024, resource.getrlimit(resource.RLIMIT_STACK)[1]))

    run = subprocess.run(arguments, env=variables, input=given, capture_output=True,
                         preexec_fn=None if MAC else prepare, timeout=120)
    return arguments, variables, given, pages, limit, run


def differs(run, expected):
    """Why a run isn't as expected, or None."""
    if run.returncode:
        return f"ended with {run.returncode}: {run.stderr[-300:]!r}"
    if run.stdout != expected:
        at = next((n for n, (a, b) in enumerate(zip(run.stdout, expected)) if a != b),
                  min(len(run.stdout), len(expected)))
        return f"byte {at}: got {run.stdout[at:at + 40]!r}, expected {expected[at:at + 40]!r}"
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("probe")
    parser.add_argument("--runs", type=int, default=15000)
    parser.add_argument("--seed", type=int, default=20261227)
    args = parser.parse_args()
    program = os.path.abspath(args.probe)
    stack = b"no maps" if MAC else b"inside"
    draw, total = Draw(args.seed), 0
    print(f"{platform.system()} {platform.release()} {platform.machine()}, pages of "
          f"{os.sysconf('SC_PAGE_SIZE')} bytes, seed {args.seed}")
    for n, shape in enumerate((*SHAPES, *[None] * args.runs)):
        arguments, variables, given, pages, limit, run = launch(program, draw, shape)
        wrong = differs(run, said(arguments, variables, given, pages, stack))
        if wrong:
            print(f"FAIL launch {n}: {len(arguments)} arguments, {len(variables)} variables, {len(given)} input "
                  f"bytes, stack limit {limit} KiB, {pages} pages: {wrong}")
            return 1
        total += sum(map(len, arguments)) + sum(len(a) + len(b) for a, b in variables.items()) + len(given)
    # The last launch again, with one argument too many expected.
    if not differs(run, said([*arguments, b""], variables, given, pages, stack)):
        print("FAIL: a planted wrong count of arguments wasn't reported")
        return 1
    print("a planted wrong count of arguments is reported")
    print(f"PASS {len(SHAPES)} fixed and {args.runs} random launches, {total} bytes of arguments, variables and "
          f"input, stack {stack.decode()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
