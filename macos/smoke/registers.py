#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Find the instructions of an ARM64 Mac program that name X18, the register that Apple's platforms reserve.

As a command, search the hosted compiler, which has no list of its functions."""
import argparse
from array import array
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import macho

OBJDUMP = ("xcrun", "objdump")
LINE = re.compile(r"^\s*([0-9a-f]+):\s+([0-9a-f]{8})\s+(.*)$")
# V18, Q18 and the like are other registers, and 0x18 and #18 are numbers.
RESERVED = re.compile(r"(?<![\w.#$])[xw]18(?!\w)")
# `stp x29, x30, [sp, #-16]!` and `mov x29, sp`, as most functions of the compiler begin.
PROLOGUE = (0xA9BF7BFD, 0x910003FD)


def named(text):
    """Whether an instruction names X18 or W18, leaving out comments and the names of symbols."""
    return "18" in text and bool(RESERVED.search(re.sub(r"<[^>]*>", "", re.split(r";|//", text, maxsplit=1)[0])))


def lines(program, command=OBJDUMP):
    """LLVM's disassembly of every section that holds instructions, also of words that are 0."""
    with subprocess.Popen([*command, "-d", "-z", program], stdout=subprocess.PIPE, text=True) as process:
        yield from process.stdout
    if process.returncode:
        raise ValueError(f"objdump exited {process.returncode} on {program.name}")


def shown(match):
    return f"{int(match[1], 16):#x}: {match[2]} {' '.join(match[3].split())}"


class Text:
    """Rattle's code and the tables in it, for a program that may not say where its functions are.

    A function starts at a multiple of 16 bytes. Its instructions come first, with 0 where it can't get, and may be
    followed by constants. So for an instruction there is a start from which others lead there, with no undecodable
    word before it, and without ever going on into one."""

    def __init__(self, words, unknown):
        self.words, self.unknown = words, unknown

    def undecoded(self, i):
        # Words below 2^16 are `udf`. Only 0 is written in functions.
        return i in self.unknown or 0 < self.words[i] < 1 << 16

    def next(self, i):
        """Where the instruction can go on in its function, and whether it surely gets there if it runs."""
        def ahead(low, bits):
            value = word >> low & (1 << bits) - 1
            return i + value - (value >> bits - 1 << bits)

        word = self.words[i]
        if word == 0 or word & 0xFFFFFC1F in (0xD65F0000, 0xD61F0000) or word & 0xFFE0001F == 0xD4200000:
            return ()  # udf, ret, br and brk
        if word & 0xFC000000 == 0x14000000:  # b
            return (ahead(0, 26), False),
        if word & 0xFC000000 == 0x94000000 or word & 0xFFFFFC1F == 0xD63F0000:  # bl and blr, which may not return
            return (i + 1, False),
        if word & 0xFF000010 == 0x54000000 or word & 0x7E000000 == 0x34000000:  # b.cond, cbz and cbnz
            return (ahead(5, 19), True), (i + 1, True)
        if word & 0x7E000000 == 0x36000000:  # tbz and tbnz
            return (ahead(5, 14), True), (i + 1, True)
        return (i + 1, True),

    def reached(self, start):
        """The words that a function starting here gets to, or none if it would go on into an undecodable one."""
        seen, waiting = {start}, [start]
        while waiting:
            for i, surely in self.next(waiting.pop()):
                if not 0 <= i < len(self.words) or self.undecoded(i):
                    if surely or not 0 <= i < len(self.words):
                        return set()
                elif i not in seen and (surely or start <= i < start + (1 << 18)):  # Not into another function.
                    seen.add(i)
                    waiting.append(i)
        return seen

    def starts(self, target):
        """Each place where a function that gets to this word could start."""
        first = target
        while first and not self.undecoded(first - 1):
            first -= 1
        return [i for i in range(first + 3 & -4, target + 1, 4) if target in self.reached(i)]


def scan(program, functions=(), text=(0, 0), command=OBJDUMP):
    """Count the program's words and list those that name X18.

    A Rattle program has tables between its functions, which `objdump` decodes as if they were instructions.
    `text` is the first address and the size of that part, and `functions` has the same of each function in it.
    What is in `text` and in no function is a table. Everything else, like the runtime, counts as instructions.
    At O3 a function may end in constants for vectors, so not all of its words decode, but it may not run into
    one that doesn't."""
    ranges = [(start, start + size) for start, size in sorted(functions)]
    if any(end > start for (_, end), (start, _) in zip(ranges, ranges[1:])):
        raise ValueError("overlapping functions")
    found = {"words": 0, "function_words": 0, "constant_words": 0, "table_words": 0, "x18": [], "x18_in_tables": []}
    words, unknown, holders = array("I"), set(), set()
    at = 0
    for match in filter(None, map(LINE.match, lines(program, command))):
        address = int(match[1], 16)
        found["words"] += 1
        while at < len(ranges) and address >= ranges[at][1]:
            at += 1
        inside = at < len(ranges) and address >= ranges[at][0]
        table = not inside and text[0] <= address < text[0] + text[1]
        found["table_words"] += table
        found["function_words"] += inside
        if address == text[0] + 4 * len(words) and len(words) * 4 < text[1]:
            words.append(int(match[2], 16))
        if inside and "<unknown>" in match[3]:
            unknown.add((address - text[0]) // 4)
            holders.add((ranges[at][0] - text[0]) // 4)
        if named(match[3]):
            found["x18_in_tables" if table else "x18"].append(shown(match))
    if found["function_words"] * 4 != sum(end - start for start, end in ranges) or len(words) * 4 != text[1]:
        raise ValueError(f"objdump left out functions of {program.name}")
    code = Text(words, unknown)
    if not all(code.reached(start) for start in holders):
        raise ValueError(f"a function of {program.name} runs into a word that LLVM can't decode")
    found["constant_words"] = len(unknown)
    return found


def compiler(program, command=OBJDUMP):
    """Look for X18 in the whole compiler. What is said of each hit among its own words is where it could run from."""
    files = {}
    segments, sections = macho.layout(program, 2, file_ranges=files)
    base, size, _ = sections["__RTEXT", "__text"]
    words = array("I")
    with program.open("rb") as f:
        f.seek(files["__RTEXT"][0] + base - segments["__RTEXT"][0])
        words.frombytes(f.read(size))
    if len(words) * 4 != size or sys.byteorder != "little":
        raise ValueError("can't read the compiler's code")
    count, unknown, hits, runtime = 0, set(), {}, []
    for match in filter(None, map(LINE.match, lines(program, command))):
        count += 1
        i = (int(match[1], 16) - base) // 4
        own = 0 <= i < len(words)
        if own and "<unknown>" in match[3]:
            unknown.add(i)
        if named(match[3]):
            if own:
                hits[i] = shown(match)
            else:
                runtime.append(shown(match))
    text = Text(words, unknown)
    possible = {name: [f"{base + 4 * start:#x}" for start in text.starts(i)] for i, name in hits.items()}
    # The last word of functions that do run has to pass the test by which others can't.
    begun = [i for i in range(0, len(words) - 1, 4) if (words[i], words[i + 1]) == PROLOGUE]
    ends = [max(text.reached(i), default=None) for i in begun[::max(1, len(begun) // 1000)]]
    missed = sum(end is None or not text.starts(end) for end in ends)
    return {"words": count, "own_words": len(words), "x18_in_runtime": runtime, "own_words_like_x18": len(hits),
            "of_these_possible": {key: value for key, value in possible.items() if value},
            "control": {"functions": len(ends), "missed": missed}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiler", type=Path, help="hosted rattle executable")
    parser.add_argument("--objdump", nargs="+", default=OBJDUMP, help="LLVM's objdump, default xcrun objdump")
    args = parser.parse_args()
    digest = hashlib.sha256(args.compiler.read_bytes()).hexdigest()
    print(json.dumps({"sha256": digest, **compiler(args.compiler, args.objdump)}, indent=1))


if __name__ == "__main__":
    main()
