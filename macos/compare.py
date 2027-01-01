#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check deterministic native programs using repeated runs or a Rust reference."""

import argparse
import contextlib
import math
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import tempfile
import time
from typing import NamedTuple

LIMIT = 8 * 1024 * 1024


class Result(NamedTuple):
    status: int
    stdout: bytes
    stderr: bytes


def run(label, command, data, timeout, executable=None, cwd=None, env=None):
    """Bound output while draining both pipes. Stop the process group on failure."""
    with tempfile.TemporaryFile() as source, selectors.DefaultSelector() as events:
        source.write(data)
        source.seek(0)
        with subprocess.Popen(command, executable=executable, stdin=source, cwd=cwd, env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              start_new_session=True) as proc:
            try:
                deadline = time.monotonic() + timeout
                out, err = bytearray(), bytearray()
                events.register(proc.stdout, selectors.EVENT_READ, out)
                events.register(proc.stderr, selectors.EVENT_READ, err)
                while events.get_map():
                    left = deadline - time.monotonic()
                    if left <= 0:
                        raise subprocess.TimeoutExpired(command, timeout)
                    for key, _ in events.select(left):
                        chunk = os.read(key.fd, 65536)
                        if not chunk:
                            events.unregister(key.fd)
                        elif len(out) + len(err) + len(chunk) > LIMIT:
                            raise RuntimeError(f"{label} exceeded 8 MiB of output")
                        else:
                            key.data.extend(chunk)
                status = proc.wait(timeout=max(0, deadline - time.monotonic()))
                return Result(status, bytes(out), bytes(err))
            except BaseException as exc:
                # macOS says EPERM for a group whose processes have ended.
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(proc.pid, signal.SIGKILL)
                if isinstance(exc, subprocess.TimeoutExpired):
                    raise RuntimeError(f"{label} timed out after {timeout:g}s") from exc
                raise


def reference(opts, directory):
    # tests/dialect/README.md specifies checked arithmetic and abort on panic.
    binary = Path(directory) / "reference"
    command = [opts.rustc, "--edition", opts.edition, "-C", "overflow-checks=yes",
               "-C", "panic=abort", str(opts.rust.absolute()), "-o", str(binary)]
    build = run("rustc", command, b"", opts.timeout)
    if build.status:
        reason = build.stderr[:4096].decode("utf-8", "replace")
        raise RuntimeError(f"rustc failed with status {build.status}\n{reason}")
    return str(binary)


def difference(a, b):
    parts = []
    if a.status != b.status:
        parts.append(f"status {a.status} vs {b.status}")
    for stream in ("stdout", "stderr"):
        x, y = getattr(a, stream), getattr(b, stream)
        if x != y:
            pos = next((i for i, pair in enumerate(zip(x, y)) if pair[0] != pair[1]),
                       min(len(x), len(y)))
            parts.append(f"{stream} differs at byte {pos} ({len(x)} vs {len(y)} bytes)")
    return ", ".join(parts)


def compare(labels, results):
    # Vote on complete observations. Picking individual streams could produce
    # a combination that none of the processes returned.
    winner = max(results, key=results.count)
    votes = results.count(winner)
    same = votes == len(results)
    if not same:
        first = labels[results.index(winner)]
        for label, item in zip(labels, results):
            if item != winner:
                print(f"compare: mismatch, {first} vs {label}, {difference(winner, item)}",
                      file=sys.stderr)
        if votes < 2:
            print("compare: no majority, output withheld", file=sys.stderr)
            return 1
        print("compare: replaying 2/3 majority, disagreement detected", file=sys.stderr)
    elif winner.status:
        print(f"compare: all runs returned status {winner.status}", file=sys.stderr)
    sys.stdout.buffer.write(winner.stdout)
    sys.stderr.buffer.write(winner.stderr)
    if not same:
        return 1
    return winner.status if winner.status >= 0 else 128 - winner.status


def arguments():
    parser = argparse.ArgumentParser(
        description="Compare two runs of a prebuilt Rattle executable by default. "
                    "Check exit status, stdout and stderr byte for byte.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Use trusted deterministic programs without side effects. Runs share the
working directory. Each gets the same arguments and a fresh file as stdin.
Input and combined output per run are each limited to 8 MiB.

  python3 macos/compare.py ./cat < input
  python3 macos/compare.py --triple --input data ./filter --upper
  python3 macos/compare.py --rust src/main.rs ./main

For --rust, supply a Rattle executable built from that same standalone .rs
crate. Source provenance is up to the caller. Only the common subset works.
Agreement checks this input only and cannot establish correctness.

Agreement replays one result and returns its status (128 + signal if killed).
A mismatch returns 1. Only a triple majority can release mismatched output.
Tool, build, size and timeout errors return 2.""")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--triple", action="store_true", help="run three times and vote")
    mode.add_argument("--rust", metavar="SOURCE.rs", type=Path,
                      help="compare one run against a fresh rustc build")
    parser.add_argument("--rustc", default="rustc", help="Rust compiler path")
    parser.add_argument("--edition", choices=["2015", "2018", "2021", "2024"],
                        default="2024", help="rustc edition (default 2024)")
    parser.add_argument("--timeout", type=float, default=30, metavar="S",
                        help="seconds per process including rustc (default 30)")
    parser.add_argument("--input", metavar="FILE", help="read FILE or - for stdin "
                        "(default redirected stdin, empty if interactive)")
    parser.add_argument("program", help="path to the native Rattle executable")
    parser.add_argument("args", nargs=argparse.REMAINDER, help="arguments for both runs")
    opts = parser.parse_args()
    if not 0 < opts.timeout <= 86400 or not math.isfinite(opts.timeout):
        parser.error("--timeout must be positive and at most 86400 seconds")
    if opts.rust and (opts.rust.suffix != ".rs" or not opts.rust.is_file()):
        parser.error("--rust requires an existing .rs file")
    return opts


def main():
    opts = arguments()
    program = str(Path(opts.program).absolute())
    if not os.path.isfile(program) or not os.access(program, os.X_OK):
        raise RuntimeError(f"missing or non-executable program {program}")
    if opts.input is not None and opts.input != "-":
        with open(opts.input, "rb") as stream:
            data = stream.read(LIMIT + 1)
    else:
        data = b"" if opts.input is None and sys.stdin.isatty() else sys.stdin.buffer.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise RuntimeError("input exceeds 8 MiB")
    with tempfile.TemporaryDirectory(prefix="rattle-compare-") as directory:
        if opts.rust:
            labels = ["supplied binary", "rustc"]
            paths = [program, reference(opts, directory)]
        else:
            paths = [program] * (3 if opts.triple else 2)
            labels = [f"run {i+1}" for i in range(len(paths))]
        # Keep argv[0] identical too, even when launching the Rust reference.
        results = [run(label, [opts.program] + opts.args, data, opts.timeout, path)
                   for label, path in zip(labels, paths)]
    return compare(labels, results)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError) as err:
        print(f"compare: {err}", file=sys.stderr)
        sys.exit(2)
