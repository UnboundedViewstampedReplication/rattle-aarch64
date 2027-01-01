#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Read from the machine code whether Arm keeps the accesses of each test in order, and take that order away.

    order.py litmus.elf          prints both functions of each test

This uses the emulator and the rules of arm64-evidence/atomics. A test can
have a witness on Arm only if one of its functions doesn't keep its accesses
to `x` before those to `y`, or the other way around.
"""

import argparse
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "atomics"))
import trace
from linux import STACK, STACK_SIZE, Image

import litmus

X, Y, SPAN = trace.DATA + 0x100, trace.DATA + 0x200, 0x100


def plain(word, is_own):
    """The same instruction without any order. A barrier, also one by a swap on the own stack, goes altogether."""
    if word & 0xFFFFF0FF == 0xD50330BF or is_own:
        return trace.NOP
    if word & 0x3F000000 == 0x08000000 and word >> 21 & 0b101 != 0b101:
        return trace.weaker(word)[0][1]
    for _, changed in trace.weaker(word):
        word &= changed
    return word


class Code:
    def __init__(self, path, is_c=False):
        self.path, self.image = Path(path), Image(path)
        self.machine = trace.Machine(self.image, is_c)

    def events(self, name, side):
        """The accesses to `x` and `y` in program order, after a check of what the function does on its own."""
        machine, is_record = self.machine, name.startswith("record")
        start = 1 if is_record and side else 0
        words = [X + 4 * at for at in litmus.WORDS] if is_record else [X]
        for at in [*words, Y]:
            machine.put(at, 4, start)
        function = self.image.function(f"{name}_{side}")
        machine.call(function, [X, Y], False)
        for at in [*words, Y]:
            machine.put(at, 4, start)
        returned = machine.call(function, [X, Y], True)
        wanted = {"x": start, "y": start}
        result = start
        if is_record:
            wanted = {"x": 1, "y": 1}
        else:
            for it in litmus.SHAPES[name.split("_")[0]][side]:
                if not isinstance(it, str):
                    wanted[it[0]] = it[1]
        found = [machine.word(at, 4) for at in [*words, Y]]
        if returned & 0xFFFFFFFF != result or found != [wanted["x"]] * len(words) + [wanted["y"]]:
            raise ValueError(f"{name}_{side} alone returned {returned} and left {found}")
        return machine.events

    def is_kept(self, name, side):
        events = self.events(name, side)
        order = trace.Order(events, self.machine.numbers)
        shape = name.split("_")[0]
        # Of a read-modify-write, the part that the test is about.
        kinds, first = {"x": "RW"[side == 0], "y": "RW"[side == 0]}, "xy"[side]
        if shape != "record":
            kinds = {it if isinstance(it, str) else it[0]: "R" if isinstance(it, str) else "W"
                     for it in litmus.SHAPES[shape][side]}
            first = next(iter(kinds))
        own = {word: [i for i, e in enumerate(events) if e.kind == kinds[word] and at <= e.address < at + SPAN]
               for word, at in (("x", X), ("y", Y))}
        if not own["x"] or not own["y"]:
            raise ValueError(f"{name}_{side} doesn't access both words")
        if (min(own["x"]) < min(own["y"])) != (first == "x"):
            raise ValueError(f"{name}_{side} doesn't access the words in the order of its source")
        return all(order.keeps(min(i, j), max(i, j)) for i in own["x"] for j in own["y"])

    def instructions(self, name, side):
        """The instructions that access memory or order it, one word each."""
        found = {}
        for e in self.events(name, side):
            where = "x" if X <= e.address < X + SPAN else "y" if Y <= e.address < Y + SPAN else "own"
            found.setdefault((e.at, where), e.name if e.kind == "F" else f"{e.name} {where}")
        return list(found.values())

    def weakened(self, name, side):
        """The words to change, by address, so that the function keeps its result and loses its order."""
        start = self.image.function(f"{name}_{side}")
        end = min((it for it in self.image.symbols.values() if it > start), default=start + 4096)
        changes = {}
        for e in self.events(name, side):
            word = self.machine.word(e.at, 4)
            if trace.decode(word) is None:
                continue
            if not start <= e.at < end:
                raise ValueError(f"{name}_{side} has its order from a function that it shares")
            changes[e.at] = plain(word, STACK <= e.address < STACK + STACK_SIZE)
        before = {at: self.machine.word(at, 4) for at in changes}
        self.write(changes)
        if changes and self.is_kept(name, side):
            raise ValueError(f"{name}_{side} is still in order")
        self.write(before)
        return changes

    def write(self, words):
        for at, word in words.items():
            self.machine.put(at, 4, word)

    def fixture(self, changes, output):
        """A copy of the program with the changed words."""
        data = bytearray(self.path.read_bytes())
        for at, word in changes.items():
            data[self.offset(at):self.offset(at) + 4] = word.to_bytes(4, "little")
        output.write_bytes(data)
        output.chmod(0o755)
        written = trace.Machine(Image(output), True)
        if any(written.word(at, 4) != word for at, word in changes.items()):
            raise ValueError("the changed words are not where the program loads them")

    def offset(self, address):
        for start, _, stored, _ in self.image.segments:
            if start <= address < start + len(stored):
                return self.image.bytes.index(stored) + address - start
        raise ValueError(f"{address:#x} is not in the file")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("elf", type=Path)
    parser.add_argument("--c", action="store_true", help="a program by rustc, with C's calling convention")
    options = parser.parse_args()
    code = Code(options.elf, options.c)
    for name in litmus.NAMES:
        for side in (0, 1):
            state = "in order" if code.is_kept(name, side) else "NO ORDER"
            try:
                count = f"{len(code.weakened(name, side))} words to weaken"
            except ValueError as error:
                count = str(error)
            print(f"{name}_{side}: {state}, {', '.join(code.instructions(name, side))} ({count})")


if __name__ == "__main__":
    main()
