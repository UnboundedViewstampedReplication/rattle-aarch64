#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the functions of shared.py with their threads, in an emulator.

    threads.py shared.elf [--seed N] [--only NAME] [--jobs N]

The threads take turns of a random length, so they also stop between the
load and the exchange of a retry loop. For each function this checks the
result and every access to the atomic that its frame shares: each has the
right width, acquires if it reads and releases if it writes. The emulator
lets no thread see another's stores late, so that part rests on the marks.
"""

import argparse
from collections import Counter, defaultdict
from multiprocessing import Pool
import re
import sys

import a64
import cells as C
import shared
from linux import STACK, STACK_SIZE, Image, Process
from trace import decode

RETURN = 0x5000_0000_0000
MARKS = {}


class Watched(Process):
    """Records how the threads access memory while a function runs."""

    def __init__(self, image, seed):
        super().__init__(image, seed)
        self.is_called = self.is_watched = False
        self.now = None
        self.marked, self.plain, self.last, self.steps = Counter(), {}, {}, 0

    def before(self, word):
        if word in MARKS:
            self.now = MARKS[word]
        else:
            self.now = MARKS[word] = decode(word)
        super().before(word)

    def note(self, kind, address, size):
        it, thread = self.now, self.current.number
        self.steps += 1
        if it is None:
            first, count = self.plain.get((address, size, kind, thread), (self.steps, 0))
            self.plain[address, size, kind, thread] = first, count + 1
        else:
            is_marked = it.acquires if kind == "R" else it.releases
            self.marked[address, size, kind, is_marked, thread, it.name] += 1
            self.last[address, thread] = self.steps

    def load(self, address, size):
        if self.is_watched:
            self.note("R", address, size)
        return self.word(address, size)

    def store(self, address, size, value):
        if self.is_watched:
            self.note("W", address, size)
        self.put(address, size, value)

    def starts(self):
        # What the owner did before it had a thread to share with needs no order.
        self.is_watched = self.is_called

    def call(self, function, limit):
        first = self.threads[0]
        saved = list(first.x), list(first.v), first.sp, first.pc
        first.sp -= 0x100
        first.x[30], first.pc = RETURN, function
        self.is_called, self.marked, self.plain, self.last = True, Counter(), {}, {}
        self.go(RETURN, limit)
        self.is_called = self.is_watched = False
        result = first.x[9]
        first.x[:], first.v[:], first.sp, first.pc = saved
        return result


def shared_type(name):
    return name.removeprefix("handoff_") if name.startswith("handoff_") else name.split("_")[0]


def check(process, image, name, wanted):
    """Gives the instructions that accessed the shared atomic, and how many threads did."""
    result = process.call(image.function(name), 60_000_000)
    if result != wanted:
        raise ValueError(f"returned {result}, not {wanted}")
    size = C.WIDTHS[shared_type(name)] // 8
    is_handoff = name.startswith("handoff_")
    uses, writers = defaultdict(Counter), defaultdict(set)
    accesses = [(a, kind, thread, count) for (a, _, kind, _, thread, _), count in process.marked.items()]
    accesses += [(a, kind, thread, count) for (a, _, kind, thread), (_, count) in process.plain.items()]
    for address, kind, thread, count in accesses:
        if STACK <= address < STACK + STACK_SIZE:
            uses[address][thread] += count
            if kind == "W":
                writers[address].add(thread)
    # The threads write the atomic, and nothing else but the plain data of a handoff, which they access less often.
    least = min(shared.ROUNDS, shared.HANDOFFS)
    threads = 2 if is_handoff else shared.HELPERS + 1
    own = [address for address, by in uses.items() if len(writers[address]) == threads and min(by.values()) >= least]
    if not own or len(own) > 1 and not is_handoff:
        raise ValueError(f"{len(own)} words in the frame that {threads} threads write")
    at = max(own, key=lambda address: uses[address].total())
    # The owner may use it plainly again once the other threads are through with it.
    shared_until = max((step for (address, thread), step in process.last.items() if address == at and thread != 1),
                       default=process.steps)
    for (address, width, kind, thread), (step, _) in process.plain.items():
        if address < at + size and at < address + width and (thread != 1 or step < shared_until):
            raise ValueError(f"a plain access ({kind}) of {width} bytes by thread {thread}")
    names = Counter()
    for (address, width, kind, is_marked, thread, instruction), count in process.marked.items():
        if address < at + size and at < address + width:
            if (address, width) != (at, size) or not is_marked:
                raise ValueError(f"{instruction} ({kind}) of {width} bytes is not ordered or not whole")
            names[instruction] += count
    return names


def work(given):
    path, seed, rows = given
    image = Image(path)
    process = Watched(image, seed)
    out = []
    try:
        process.begin(image.entry, image.function("main"))
    except (a64.Stop, ValueError) as error:
        return [("the start", f"{error} (in {where(image, process.pc)})", None)]
    for name, wanted in rows:
        try:
            out.append((name, None, check(process, image, name, wanted)))
        except (a64.Stop, ValueError) as error:
            out.append((name, f"{error} (in {where(image, process.pc)})", None))
            if isinstance(error, a64.Stop):
                process = Watched(image, seed)
                process.begin(image.entry, image.function("main"))
    return out


def where(image, pc):
    """The function that has an address, for a message."""
    below = [(value, name) for name, value in image.symbols.items() if pc is not None and value <= pc]
    if not below:
        return "no function"
    value, name = max(below)
    return f"{name}+{pc - value:#x}"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("elf")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--only", default="")
    parser.add_argument("--jobs", type=int, default=2)
    options = parser.parse_args()
    lines = [line.split() for line in shared.program()[1].splitlines()]
    rows = [(name, int(value)) for name, value in lines if re.search(options.only, name)]
    parts = [(options.elf, options.seed, rows[i::4 * options.jobs]) for i in range(4 * options.jobs)]
    with Pool(options.jobs) as pool:
        found = [row for part in pool.imap_unordered(work, [it for it in parts if it[2]]) for row in part]
    failures = [f"{name}: {error}" for name, error, _ in found if error]
    names = sum((it for _, _, it in found if it), Counter())
    print(f"{len(found)} functions with threads, {len(failures)} fail")
    print("  accesses to the shared atomics: " + ", ".join(f"{n} {name}" for name, n in sorted(names.items())))
    for failure in failures[:20]:
        print("  FAIL " + failure)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
