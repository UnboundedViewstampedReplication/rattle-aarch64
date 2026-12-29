#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check that proving crates side by side changes no verdict and publishes nothing after a failure."""
import argparse
from pathlib import Path
import subprocess
import tempfile
import threading
import time
from unittest.mock import patch

from cache_control import Project


def traced(project, jobs):
    """One check with `jobs` workers. Returns the MIR or the failure, and the commands with
    when each began and ended."""
    crates = project.build.roots(project.work / "app.crates")
    crates[0] = ("core", project.work / "core.rt", ())
    cache = Path(tempfile.mkdtemp(dir=project.work))
    real, lock, commands = subprocess.run, threading.Lock(), []

    def run(command, **options):
        began = time.monotonic()
        try:
            return real(command, **options)
        finally:
            with lock:
                commands.append((command[3], command[1], began, time.monotonic()))

    with tempfile.TemporaryDirectory(dir=project.work) as tmp, patch.object(subprocess, "run", run):
        try:
            outcome = project.proof.verify(project.build.COMPILER, project.share, crates, Path(tmp),
                                           fixture=True, cache=cache, jobs=jobs)
        except subprocess.CalledProcessError as error:
            outcome = error
    return outcome, commands, list(cache.glob("*/record.json"))


def overlaps(commands):
    """The pairs of crates that had a command running at the same time."""
    return {frozenset((a[0], b[0])) for a in commands for b in commands
            if a[0] != b[0] and a[2] < b[3] and b[2] < a[3]}


def names(commands):
    return sorted((crate, step) for crate, step, _, _ in commands)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def check(prefix, jobs):
    with tempfile.TemporaryDirectory() as tmp:
        project = Project(prefix, Path(tmp).resolve())
        serial, one, kept = traced(project, 1)
        require(isinstance(serial, bytes), f"the serial check failed: {serial}")
        require(not overlaps(one), "two crates ran at once with one job")
        parallel, many, also_kept = traced(project, jobs)
        require(isinstance(parallel, bytes), f"the parallel check failed: {parallel}")
        require(parallel == serial, "the parallel check wrote another MIR")
        require(names(many) == names(one), "the parallel check ran other commands")
        require(overlaps(many), "no two crates ran at once")
        require(len(kept) == len(also_kept) == 5, "not the logic step's record and one of each crate were published")
        side = sorted(" and ".join(sorted(pair)) for pair in overlaps(many))
        print(f"PASS same MIR and the same {len(one)} commands with 1 and {jobs} jobs; "
              f"side by side: {', '.join(side)}; 5 records published by each")

        # `caller` needs `helper`, which now promises what it does not do. `sibling` needs neither.
        project.body("result ≡ 1")
        for count in (1, jobs):
            outcome, commands, kept = traced(project, count)
            require(not isinstance(outcome, bytes), "a false postcondition was accepted")
            require(outcome.cmd[3] == "helper", f"refused elsewhere, at {outcome.cmd[3]}")
            # The logic step carries the program's name, and runs before any crate.
            ran = {crate for crate, step, _, _ in commands if step != "logic"}
            require(not ran & {"caller", "app"}, "a crate above the failed one ran")
            require(("app", "verdict") not in names(commands), "a verdict ran after a failure")
            require(not kept, f"{len(kept)} records were published after a failure")
            print(f"PASS false postcondition with {count} jobs: refused at helper "
                  f"{outcome.cmd[1]}; caller never started, no verdict, nothing published")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    check(args.prefix.resolve(strict=True), args.jobs)
