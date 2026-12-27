#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run each generated function in an emulator, and check how it orders memory.

    trace.py FORM PROGRAM.elf             FORM is a form of storage or `pairs`
    trace.py FORM PROGRAM.elf --altered   weaken the instructions one by one too

PROGRAM.elf is an AArch64 Linux executable of matrix.py or pairs.py with its
symbols. The emulator, a64.py, runs one thread, and says only which accesses
the instructions make, in program order. The order that Arm promises for them
comes from the instructions themselves, by the rules in `is_directly`.
"""

import argparse
from collections import Counter
import sys
from typing import NamedTuple

import a64
import cells as C
from linux import STACK, STACK_SIZE, Image, Process
import pairs as P

DATA, DATA_SIZE = 0x5800_0000_0000, 0x1000
RETURN = 0x5000_0000_0000
ATOMIC, SECOND, GUARD = DATA + 0x100, DATA + 0x200, DATA + 0x800
XZR = a64.XZR
DMB = {0b1011: "dmb ish", 0b1111: "dmb sy", 0b1001: "dmb ishld", 0b1101: "dmb ld",
       0b1010: "dmb ishst", 0b1110: "dmb st"}


# ---- Instructions

class Ordered(NamedTuple):
    """An instruction that orders memory, or accesses it in one indivisible step."""
    name: str
    size: int
    reads: bool
    writes: bool
    acquires: bool
    releases: bool
    base: int = XZR
    expected: int | None = None  # The register that a compare and swap compares with.
    value: int | None = None  # The register that a store or a swap writes.


def decode(word):
    """None for every instruction that is neither an ordered nor an atomic access, nor a barrier."""
    size, base, low = 1 << (word >> 30), word >> 5 & 31, word & 31
    if word & 0xFFFFF0FF == 0xD50330BF:
        return Ordered(DMB[word >> 8 & 15], 0, False, False, False, False)
    if word & 0x3F000000 == 0x08000000:
        kind = word >> 21 & 0b101  # o2 and o1
        first, last, middle = word >> 22 & 1, word >> 15 & 1, word >> 16 & 31
        if kind == 0b100 and last:
            if first:
                return Ordered("ldar", size, True, False, True, False, base)
            return Ordered("stlr", size, False, True, False, True, base, value=low)
        if kind == 0b101 and word >> 10 & 31 == 31:
            name = "cas" + "a" * first + "l" * last
            return Ordered(name, size, True, True, bool(first), bool(last), base, middle, low)
        raise ValueError(f"an exclusive access, {word:08x}")
    if word & 0x3F200C00 == 0x38200000:
        acquires, releases, source, which = word >> 23 & 1, word >> 22 & 1, word >> 16 & 31, word >> 12 & 15
        if which == 0b1100:
            return Ordered("ldapr", size, True, False, True, False, base)
        name = {0: "ldadd", 1: "ldclr", 2: "ldeor", 3: "ldset", 4: "ldsmax", 5: "ldsmin", 6: "ldumax",
                7: "ldumin", 8: "swp"}[which]
        # A load into the zero register does not acquire.
        return Ordered(name + "a" * acquires + "l" * releases, size, True, True,
                       bool(acquires) and low != XZR, bool(releases), base, value=source)
    return None


NOP = 0xD503201F


def weaker(word):
    """The same instruction without its acquire, and without its release."""
    if word & 0xFFFFF0FF == 0xD50330BF:
        return [("no barrier", NOP)]
    if word & 0x3F000000 == 0x08000000:
        if word >> 21 & 0b101 == 0b101:
            return [("no acquire", word & ~(1 << 22)), ("no release", word & ~(1 << 15))]
        # ldr and str with an offset of 0
        plain = word & 0xC0000000 | 0x39000000 | word & 0x00400000 | word & 0x3FF
        return [("no acquire" if word >> 22 & 1 else "no release", plain)]
    return [("no acquire", word & ~(1 << 23)), ("no release", word & ~(1 << 22))]


def narrower(word):
    """The same access to half as many bytes, if there is one."""
    return word - (1 << 30) if word >> 30 else None


# ---- What Arm keeps in order

class Event(NamedTuple):
    at: int  # The address of the instruction.
    name: str
    kind: str  # "R", "W" or a barrier, "F"
    address: int = 0
    size: int = 0
    acquires: bool = False
    releases: bool = False
    is_swap: bool = False  # The write of an instruction that acquires and releases.
    value: int = 0

    def meets(self, address, size):
        return self.kind != "F" and self.address < address + size and address < self.address + self.size


def is_directly(a, b, is_same):
    """One step of Arm's `ob` between two effects of a thread, `a` first in program order.

    These are the rules of `Directly` in proofs/apart/specs/Suffices.antt that need no dependency and no other
    thread, and the barriers for loads and for stores alone. Leaving rules out can only refuse correct code.
    """
    if "F" in (a.kind, b.kind):
        fence, other = (a, b) if a.kind == "F" else (b, a)
        if fence.name.endswith("ld"):
            return other is b or other.kind == "R"
        if fence.name.endswith("st"):
            return other.kind == "W"
        return True
    return (a.kind == "R" and a.acquires or b.kind == "W" and b.releases
            or a.kind == "W" and a.releases and b.kind == "R" and b.acquires and b.name != "ldapr"
            or a.is_swap or is_same)


class Order:
    def __init__(self, events, numbers):
        self.events = events
        count = len(events)
        self.after = [0] * count
        for i in reversed(range(count)):
            for j in range(i + 1, count):
                if is_directly(events[i], events[j], numbers[i] == numbers[j]):
                    self.after[i] |= 1 << j | self.after[j]

    def keeps(self, i, j):
        return bool(self.after[i] >> j & 1)


# ---- The machine

class Machine(Process):
    """Runs one function of an image at a time, and records the accesses of the last one."""

    def __init__(self, image, is_c):
        super().__init__(image, 1)
        self.is_c = is_c
        self.add_region(DATA, bytearray(DATA_SIZE))
        self.called = set()
        self.is_traced = False
        self.events, self.numbers, self.count, self.now = [], [], 0, None
        # Rattle's start puts the stack's limit in x27, the distance to the thread's variables in x28, and the
        # place of the tables that the baseline generator's code reads in memory.
        self.kept = [0] * 32
        if not is_c:
            self.begin(image.entry, image.function("main"))
            self.kept = list(self.threads[0].x)

    def push(self, kind, address=0, size=0, value=0):
        it = self.now
        if it is None:
            event = Event(self.pc, "str" if kind == "W" else "ldr", kind, address, size, value=value)
        else:
            event = Event(self.pc, it.name, kind, address, size, kind == "R" and it.acquires,
                          kind == "W" and it.releases,
                          kind == "W" and it.reads and it.acquires and it.releases, value)
        self.events.append(event)
        self.numbers.append(self.count)

    def before(self, word):
        if self.is_traced:
            self.count += 1
            self.now = decode(word)
            if self.now and not self.now.size:
                self.push("F")

    def load(self, address, size):
        if self.is_traced:
            self.push("R", address, size)
        return self.word(address, size)

    def store(self, address, size, value):
        value &= 2 ** (8 * size) - 1
        if self.is_traced:
            self.push("W", address, size, value)
        self.put(address, size, value)

    def call(self, function, arguments, is_traced):
        self.events, self.numbers, self.count, self.now = [], [], 0, None
        self.is_traced = is_traced
        self.x = [0xDEAD_0000 + i for i in range(31)] + [0]
        for i, value in enumerate(arguments):
            self.x[i] = value & C.MASK
        self.x[27], self.x[28], self.x[30] = self.kept[27], self.kept[28], RETURN
        self.sp = STACK + STACK_SIZE - 0x8000
        # The first call of a function by the baseline generator fills its tables.
        self.run(function, RETURN, limit=20_000 if function in self.called else 2_000_000)
        self.called.add(function)
        return self.x[0 if self.is_c else 9]


# ---- One operation

class Wrong(Exception):
    """`kind` is which check failed."""

    def __init__(self, kind, text):
        super().__init__(f"{kind}: {text}")
        self.kind = kind


def require(condition, kind, text):
    if not condition:
        raise Wrong(kind, text)


class Matrix:
    """The cells of one form of storage."""

    # Whether each access to the atomic has to acquire or release by itself. `Order` is checked in any case.
    needs_marks = True

    def __init__(self, form, machine, image):
        self.form, self.machine, self.image = form, machine, image
        self.static = {}

    def items(self):
        return C.cells(self.form)

    def inputs(self, cell):
        return C.inputs(cell.type)

    def paths(self, cell):
        """Inputs that take each way through the function."""
        found = {}
        for start, a, b in C.inputs(cell.type):
            key = C.apply(cell.type, cell.operation, start, a, b)[2], start == a, start < a
            found.setdefault(key, (start, a, b))
        return list(found.values())

    def run(self, cell, given, is_traced):
        """Checks the values, and gives the address of the atomic, if it is known before the call."""
        machine, form, size = self.machine, self.form, C.WIDTHS[cell.type] // 8
        start, a, b = given
        for i, value in enumerate((*C.GUARDS, 17)):
            machine.put(GUARD + 8 * i, 8, value)
        address = None
        own = [a % 2 ** (8 * size), b % 2 ** (8 * size), GUARD]
        neighbor = C.edges(cell.type)[1]
        if form == "pointer":
            address, first = ATOMIC, [ATOMIC]
        elif form == "slice":
            address, first = ATOMIC + size, [ATOMIC, 3, 1]
            for at in (ATOMIC, ATOMIC + 2 * size):
                machine.put(at, size, neighbor)
        elif form == "field":
            address, first = ATOMIC + size, [ATOMIC]
            for at in (ATOMIC, ATOMIC + 2 * size):
                machine.put(at, 1, 1)
        elif form == "static":
            address, first = self.static.get(cell.type), []
            if address is None:
                # Where the function's only indivisible access goes, once its tables are filled.
                machine.call(self.image.function(cell.name), own, False)
                machine.call(self.image.function(cell.name), own, True)
                used = {e.address for e in machine.events if e.kind != "F" and self.is_static(e.address)
                        and e.name not in ("ldr", "str")}
                require(len(used) == 1, "place", f"{len(used)} words of the program have ordered accesses")
                address = self.static[cell.type] = used.pop()
                return self.run(cell, given, is_traced)
        else:
            first = [start % 2 ** (8 * size)]
        if address is not None:
            machine.put(address, size, start)
        returned = machine.call(self.image.function(cell.name), first + own, is_traced)
        last, result, _ = C.apply(cell.type, cell.operation, start, a, b)
        guards, wanted = C.finished(result)
        require(returned == wanted, "value", f"returned {returned}, not {wanted}")
        found = tuple(machine.word(GUARD + 8 * i, 8) for i in range(4))
        require(found == guards, "value", f"left {found} in the guards, not {guards}")
        ended = machine.word(GUARD + 32, 8) if address is None else C.word(C.wrap(cell.type, machine.word(address, size)))
        require(ended == C.word(last), "value", f"ended with {ended}, not {C.word(last)}")
        if form in ("slice", "field"):
            for at in (ATOMIC, ATOMIC + 2 * size):
                width = size if form == "slice" else 1
                require(machine.word(at, width) == (neighbor if form == "slice" else 1), "value", "a neighbor changed")
        return address

    def is_static(self, address):
        """Whether it is in a writable part of the program."""
        return any(at <= address < at + size and flags & 2 for at, size, _, flags in self.image.segments)

    def check(self, cell, given):
        """The order of one run. Gives the instructions of the operation."""
        address = self.run(cell, given, True)
        if self.form == "private":
            return []
        events, numbers = self.machine.events, self.machine.numbers
        size = C.WIDTHS[cell.type] // 8
        first, last = 0, len(events)
        if self.form == "local":
            # From where the function shows the address to where it takes it back.
            for i, e in enumerate(events):
                if (e.kind == "W" and e.size == 8 and e.name != "str" and self.is_static(e.address)
                        and STACK <= e.value < STACK + STACK_SIZE):
                    first, address, shown = i, e.value, e.address
                    break
            else:
                raise Wrong("place", "the function never shows its atomic")
            last = next(i for i, e in enumerate(events) if i > first and e.kind == "W" and e.address == shown)
        is_written = C.apply(cell.type, cell.operation, *given)[2]
        own = [i for i in range(first, last) if events[i].meets(address, size)]
        reads, writes = split(events, own)
        check_access(events, own, address, size, self.needs_marks)
        require(len(writes) == is_written, "steps", f"{len(writes)} writes")
        is_store = cell.operation == "store"
        require(reads or is_store, "steps", "no read")
        if is_written and not is_store:
            require(numbers[writes[0]] == numbers[reads[-1]], "steps", "it reads and writes in two steps")

        order = Order(events, numbers)
        guards = {}
        for i, e in enumerate(events):
            if GUARD <= e.address < GUARD + 32:
                require(e.address not in guards, "guards", "a guard is accessed twice")
                guards[e.address] = i
        require(len(guards) == 4, "guards", f"{len(guards)} of the guards are accessed")
        for k in range(4):
            guard = guards[GUARD + 8 * k]
            if k < 2 and is_written:
                require(guard < writes[0] and order.keeps(guard, writes[0]), "order",
                        f"plain access {k}, before the operation, can pass its write")
            if k >= 2 and not is_store:
                require(reads[-1] < guard and order.keeps(reads[-1], guard), "order",
                        f"plain access {k}, after the operation, can pass its read")
        self.around = [events[guards[GUARD + 8 * k]].at for k in range(4)]
        return [events[i] for i in own]

    def is_whole(self, event):
        """Whether the access has to have the width of the type."""
        return True


def split(events, own):
    return [i for i in own if events[i].kind == "R"], [i for i in own if events[i].kind == "W"]


def check_access(events, own, address, size, needs_marks):
    for i in own:
        e = events[i]
        require((e.address, e.size) == (address, size), "width", f"{e.name} of {e.size} bytes at {e.address - address:+}")
        is_marked = e.acquires if e.kind == "R" else e.releases
        require(is_marked or not needs_marks, "mark", f"{e.name} is not ordered")


class Pairs:
    """Two operations on two words."""

    needs_marks = True

    def __init__(self, machine, image):
        self.machine, self.image = machine, image

    def items(self):
        return P.PAIRS

    def inputs(self, pair):
        return P.inputs(pair.type)

    paths = inputs

    def run(self, pair, given, is_traced):
        machine, size = self.machine, C.WIDTHS[pair.type] // 8
        x, y, a, b = given
        machine.put(ATOMIC, size, x)
        machine.put(SECOND, size, y)
        returned = machine.call(self.image.function(pair.name), [ATOMIC, SECOND, a, b], is_traced)
        found = returned, machine.word(ATOMIC, size), machine.word(SECOND, size)
        require(found == P.results(pair, given), "value", f"{found}, not {P.results(pair, given)}")

    def check(self, pair, given):
        self.run(pair, given, True)
        events, size = self.machine.events, C.WIDTHS[pair.type] // 8
        order, sides = Order(events, self.machine.numbers), []
        for address in (ATOMIC, SECOND):
            own = [i for i, e in enumerate(events) if e.meets(address, size)]
            check_access(events, own, address, size, self.needs_marks)
            sides.append(own)
        for i in sides[0]:
            for j in sides[1]:
                one, two = events[i], events[j]
                # Acquire and release alone let a later read pass an earlier write.
                if pair.order == "ra" and one.kind == "W" and two.kind == "R":
                    continue
                require(i < j and order.keeps(i, j), "order", f"{two.name} ({two.kind}) can pass {one.name} ({one.kind})")
        fences = []
        if pair.order == "fence":
            fences = [i for i in range(max(sides[0]) + 1, min(sides[1])) if self.is_fence(i)]
            require(fences, "fence", "no full barrier between the two operations")
        return [events[i] for i in sorted(sides[0] + fences + sides[1])]

    def is_fence(self, i):
        """A swap that acquires and releases on the function's own stack, or a barrier."""
        e, before = self.machine.events[i], self.machine.events[i - 1]
        if e.kind != "F":
            return e.is_swap and STACK <= e.address < STACK + STACK_SIZE
        # The baseline generator has a barrier after each load from its tables, which is no fence of the program.
        is_table = (before.name == "ldr" and self.machine.numbers[i] - self.machine.numbers[i - 1] == 1
                    and not any(at <= before.address < at + size
                                for at, size in ((DATA, DATA_SIZE), (STACK, STACK_SIZE))))
        return e.name in ("dmb ish", "dmb sy") and not is_table

    def is_whole(self, event):
        return event.address in (ATOMIC, SECOND)


# ---- Everything

def check_all(tests, out):
    failures, used, runs, traces = [], Counter(), 0, 0
    for item in tests.items():
        try:
            for given in tests.inputs(item):
                tests.run(item, given, False)
                runs += 1
            for given in tests.paths(item):
                names = {(e.at, e.name) for e in tests.check(item, given)}
                used.update(name for _, name in names)
                traces += 1
        except (Wrong, ValueError, a64.Stop) as error:
            failures.append(f"{item.name}: {error}")
    print(f"{len(tests.items())} functions, {runs} runs with the right values, {traces} traces in order, "
          f"{len(failures)} functions fail", file=out)
    print("  " + ", ".join(f"{count} {name}" for name, count in sorted(used.items())), file=out)
    for failure in failures[:20]:
        print("  FAIL " + failure, file=out)
    return not failures


def refusals(tests, item, ways, changes):
    """What the checks say of a function with other words at some addresses."""
    machine = tests.machine
    before = {at: machine.word(at, 4) for at in changes}
    kinds = set()

    def write(words):
        for at, word in words.items():
            machine.put(at, 4, word)

    write(changes)
    for given in ways:
        try:
            tests.check(item, given)
        except Wrong as wrong:
            kinds.add(wrong.kind)
        except (ValueError, a64.Stop):
            kinds.add("crash")
    write(before)
    return kinds


def alter(tests, out):
    """Changes the instructions of one function at a time, and expects a refusal each time."""
    machine = tests.machine
    told, missed, by_order = Counter(), [], Counter()
    for item in tests.items():
        ways, sites, trades = tests.paths(item), {}, set()
        for given in ways:
            own = tests.check(item, given)
            for e in own:
                sites.setdefault(e.at, e)
            # Which plain access lands on which side matters if the operation writes, or reads.
            if isinstance(tests, Matrix) and tests.form != "private":
                if own[-1].kind == "W":
                    trades.add((tests.around[1], own[-1].at))
                # A store by `swpal` also reads, but nobody gets that value.
                if item.operation != "store" and any(e.kind == "R" for e in own):
                    trades.add((own[-1].at, tests.around[2]))
        changed = []
        for at, e in sites.items():
            word = machine.word(at, 4)
            changed += [(f"{e.name} with {name}", name, {at: new}) for name, new in weaker(word)]
            if tests.is_whole(e) and narrower(word) is not None:
                changed.append((f"{e.name} at half the width", "half the width", {at: narrower(word)}))
        for one, two in trades:
            changed.append(("a plain access on the other side", "traded places",
                            {one: machine.word(two, 4), two: machine.word(one, 4)}))
        for text, name, words in changed:
            kinds = refusals(tests, item, ways, words)
            if not kinds:
                missed.append(f"{item.name}: {text}")
                continue
            told[name, "+".join(sorted(kinds))] += 1
            if "mark" in kinds:
                tests.needs_marks = False
                by_order[name, "order" in refusals(tests, item, ways, words)] += 1
                tests.needs_marks = True
    print(f"  altered: {sum(told.values())} refused, {len(missed)} not", file=out)
    for (name, kind), count in sorted(told.items()):
        print(f"    {name}: {count} by {kind}", file=out)
    for name in sorted({name for name, _ in by_order}):
        print(f"    {name}: without the check of marks, {by_order[name, True]} of "
              f"{by_order[name, True] + by_order[name, False]} still refused for the order", file=out)
    for miss in missed[:20]:
        print("    MISSED " + miss, file=out)
    return not missed


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("form", choices=(*C.FORMS, "pairs"))
    parser.add_argument("elf")
    parser.add_argument("--altered", action="store_true")
    parser.add_argument("--c", action="store_true", help="a program by rustc, with C's calling convention")
    options = parser.parse_args()
    image = Image(options.elf)
    machine = Machine(image, options.c)
    tests = Pairs(machine, image) if options.form == "pairs" else Matrix(options.form, machine, image)
    is_right = check_all(tests, sys.stdout)
    if options.altered and is_right:
        is_right = alter(tests, sys.stdout)
    return 0 if is_right else 1


if __name__ == "__main__":
    sys.exit(main())
