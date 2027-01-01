# SPDX-License-Identifier: Apache-2.0
"""epoll of a local socket answers on a Mac as it does on Linux."""

import shutil
import subprocess

import common
import empty

HERE = common.ROOT / "macos/observe"
# What epoll.rt printed on ARM64 Linux 6, built by the baseline compiler.
LINUX = HERE / "epoll-linux.txt"
# What epoll-waiters.rt must print. Linux wakes the next waiter while its ready list isn't empty;
# these lines are what that gives, and have not been run on Linux.
WAITERS = ["add: 0", "add the duplicate: 0"] + 5 * ["two waiters: 1 2"]


def answers(prefix, runtime, folder, source="epoll.rt"):
    built = empty.program(prefix, runtime, folder, source)
    done = subprocess.run([built], cwd=folder, capture_output=True, text=True, timeout=60)
    common.need(done.returncode == 0, f"the program ended with {done.returncode}: {done.stderr}")
    return done.stdout.splitlines()


def differences(found):
    expected = LINUX.read_text().splitlines()
    found = found + ["(nothing)"] * (len(expected) - len(found))
    return [f"{a} -> {b}" for a, b in zip(expected, found) if a != b]


def check(arguments):
    prefix = common.kit(arguments.kit)
    with common.scratch() as folder:
        found = answers(prefix, empty.RUNTIME, folder / "native")
        for line in found:
            print(f"  {line}")
        faults = differences(found)
        common.need(not faults, f"not as on Linux: {faults}")
        print(f"{len(found)} answers as on Linux")
        found = answers(prefix, empty.RUNTIME, folder / "waiters", "epoll-waiters.rt")
        common.need(found == WAITERS, f"two waiters: {found}")
        print("two blocked threads, room for one event each, both return, 5 rounds of 5")

        # Control: a one-shot registration that stays armed.
        planted = folder / "runtime"
        shutil.copytree(empty.RUNTIME, planted)
        text = (planted / "epoll.h").read_text()
        changed = text.replace("w->spent = 1;", "w->spent = 0;")
        common.need(changed != text, "nothing to plant")
        (planted / "epoll.h").write_text(changed)
        faults = differences(answers(prefix, planted, folder / "planted"))
        common.need(faults and all(f.startswith("one shot") for f in faults), f"planted: {faults}")
        print(f"control: a one-shot that stays armed is refused, {faults[0]}")

        # Control: no wake for the next waiter.
        text = (planted / "epoll.h").read_text().replace("w->spent = 0;", "w->spent = 1;")
        changed = text.replace("if (count && more)", "if (0 && more)")
        common.need(changed != text, "nothing to plant")
        (planted / "epoll.h").write_text(changed)
        found = answers(prefix, planted, folder / "unwoken", "epoll-waiters.rt")
        stuck = [line for line in found if line.startswith("two waiters: 0 ")]
        common.need(stuck, f"without the wake: {found}")
        print(f"control: without the wake, {len(stuck)} rounds of 5 leave a thread waiting")
