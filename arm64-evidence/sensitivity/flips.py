#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Alter one bit at a time in linked Mac programs, and see whether the checks of linked code notice.

The checks are macos/validate.py, for every function that it can compare, and
arm64-evidence/wc/relax/holds.py, which compares the whole image.

    flips.py [OUT]           all pairs, writes OUT/results.json and OUT/misses.tsv
    flips.py --replay LINE   one line of misses.tsv again, with everything about it

It needs the Python packages unicorn 2.1.4 and capstone 5.0.9, and no Mac.
Altered copies stay in a temporary folder and only ever run in machine.py.
"""

import argparse
from bisect import bisect_right
from collections import Counter
import csv
from functools import cache
import hashlib
from itertools import chain
import json
import lzma
from multiprocessing import Pool
import os
from pathlib import Path
import random
import resource
import struct
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / "macos"), str(HERE.parent / "wc/relax"), str(HERE)]
import capstone
import holds
import validate
from machine import Case, Image, Machine
from twins import Twins

SEED = 2718
PAIRS = ("cat-quick", "cat-o3", "app-quick", "app-o3")
COMPARED = 4000  # altered bits per pair in the functions that validate.py compares
OTHER = 250      # and in every other part
TEXT = bytes(range(256)) * 40
READ, WRITE, MAP, EINTR, EIO, ENOMEM = 63, 64, 222, 4, 5, 12
SMALL = 1 << 20
CASES = {
    "cat": {"text": Case(given=TEXT), "nothing": Case(), "pieces": Case(given=TEXT[:300], chunk=7),
            "read fails": Case(given=TEXT, failing={(READ, 1): EIO}),
            "write fails": Case(given=TEXT, failing={(WRITE, 1): EIO}),
            "interrupted": Case(given=TEXT, failing={(READ, 1): EINTR, (WRITE, 1): EINTR})},
    # With 1 MiB of stack the program ends where kernels::large needs more. Only LONG gets there and beyond.
    "app": {"7": Case(("7",), stack=SMALL), "0": Case(("0",), stack=SMALL),
            "largest": Case(("4294967295",), stack=SMALL), "pieces": Case(("12345",), chunk=5, stack=SMALL),
            "no number": Case(("x",), stack=SMALL), "no argument": Case(stack=SMALL),
            "no memory": Case(("7",), failing={(MAP, 0): ENOMEM}, stack=SMALL),
            "write fails": Case(("7",), failing={(WRITE, 2): EIO}, stack=SMALL), "whole": Case(("7",))},
}
# 79 million instructions with Quick, so only for bits that no other case uses, outside the functions that both checks
# compare.
LONG = "whole"
# The parts of the Mac program.
PARTS = ("compared functions", "functions with a system call", "functions that share a name", "between functions",
         "system call stubs", "read-only data", "variables", "runtime gate", "runtime C code", "rest of the file")
CODE = (0, 1, 2, 4, 7)  # those with instructions
RUN = range(8)  # those that machine.py has as they are in the file
CHECKS = ("validate.py", "holds.py")
EFFECTS = ("equivalent", "differs", "unknown")


def claims(check, part, at):
    """Whether the check says that it covers this byte. holds.py leaves out a stub's three references to the runtime."""
    if check == "validate.py":
        return part == 0
    return part < 7 and not (part == 4 and at % 40 // 4 in (2, 3, 9))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def disassemble(word):
    reader = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_LITTLE_ENDIAN)
    found = (f"{it.mnemonic} {it.op_str}".strip() for it in reader.disasm(struct.pack("<I", word), 0))
    return next(found, "no instruction")


class Pair:
    """A Linux file, the Mac program made of it, and what is where in the program."""

    def __init__(self, name):
        self.name, self.program = name, name.partition("-")[0]
        self.elf, self.mac = (lzma.decompress((HERE / f"pairs/{name}.{kind}.xz").read_bytes())
                              for kind in ("elf", "mac"))
        self.image = image = Image(self.mac)
        self.base = image.symbols["_rat_image"]
        self.functions = list(validate._functions(self.elf))
        count = Counter(it[0] for it in self.functions)
        self.names, self.spans, calls = [], [], 0
        text = next(start for segment, section, start, _, _ in image.sections if segment == "__RTEXT")
        for label, address, size, at in self.functions:
            words = struct.unpack_from(f"<{size // 4}I", self.elf, at)
            made = sum(word & 0xffe0001f == 0xd4000001 for word in words)
            calls += made
            part = 1 if made else 2 if count[label] > 1 else 0
            if not part:
                self.names.append(label)
            self.spans.append((image.offset(self.base + address), size, part, label))
        code, = [it for it in elf_sections(self.elf) if it[1] == 1 and it[2] & 4]
        code_end = self.base + code[3] + code[5]
        self.cover(text, code_end - text, 3, "")
        # Ten instructions for each call, after the code or in a section of their own.
        stubs = next((start for _, section, start, _, _ in image.sections if section == "__rat_stubs"), code_end)
        self.cover(stubs, 40 * calls, 4, "")
        gate, gate_end = image.symbols["_rat_gate"], image.symbols["_rat_enter"] + 16
        self.spans.append((image.offset(gate), gate_end - gate, 7, "gate.s"))
        for segment, section, start, size, place in image.sections:
            part = {"__RRO": 5, "__RDATA": 6}.get(segment, 8 if (segment, section) == ("__TEXT", "__text") else 9)
            if place and segment != "__RTEXT":
                self.cover(start, size, part, f"{segment},{section}")
        self.gaps(0, len(self.mac), 9, "headers, padding, links and signature")
        self.spans.sort()
        self.starts = [it[0] for it in self.spans]
        self.machine = Machine(image, self.base + struct.unpack_from("<Q", self.elf, 24)[0])

    def cover(self, address, size, part, label):
        """Gives the bytes of this range that nothing has yet to `part`."""
        at = self.image.offset(address) if size else 0
        self.gaps(at, at + size, part, label)

    def gaps(self, at, end, part, label):
        """The same for offsets in the file."""
        found = []
        for start, size, _, _ in sorted(self.spans):
            if start + size <= at or start >= end:
                continue
            if at < start:
                found.append((at, start - at, part, label))
            at = max(at, start + size)
        if at < end:
            found.append((at, end - at, part, label))
        self.spans += found

    def where(self, offset):
        return self.spans[bisect_right(self.starts, offset) - 1]

    def sizes(self):
        sizes = [0] * len(PARTS)
        for _, size, part, _ in self.spans:
            sizes[part] += size
        assert sum(sizes) == len(self.mac)
        return sizes

    def address(self, offset):
        for name, start, _, place, held, _ in self.image.segments:
            if place <= offset < place + held and name != "__LINKEDIT":
                return start + offset - place
        return None

    def cases(self):
        return CASES[self.program]

    @cache
    def originals(self):
        """What the unaltered program does in each case, the bytes it runs or loads, and how long it takes."""
        found = {}
        for name, case in self.cases().items():
            visited, loads = Counter(), set()
            outcome = self.machine.run(self.mac, case, visit=lambda at, size: visited.update(((at, size),)),
                                       read=lambda at, size: loads.add((at, size)))
            reached = {at + i for at, size in chain(visited, loads) for i in range(size)}
            found[name] = outcome, reached, sum(size // 4 * times for (_, size), times in visited.items())
        return found


def elf_sections(data):
    offset, = struct.unpack_from("<Q", data, 40)
    count, = struct.unpack_from("<H", data, 60)
    return [struct.unpack_from("<IIQQQQIIQQ", data, offset + 64 * i) for i in range(count)]


pair = cache(Pair)


@cache
def twins():
    return Twins(SEED)


def refusals(it, elf, mac, folder):
    """Why each check refuses these two files, or None if it passes them."""
    paths = [folder / f"{os.getpid()}.{kind}" for kind in ("elf", "mac")]
    for path, data in zip(paths, (elf, mac)):
        path.write_bytes(data)
    found = {}
    for name, check in (("validate.py", lambda: validate.check(*paths, it.names)),
                        ("holds.py", lambda: holds.check(bytes(elf), bytes(mac)))):
        try:
            check()
            found[name] = None
        except ValueError as error:
            found[name] = str(error)
        except Exception as error:  # Ends the program with a traceback, so nobody takes it for a pass.
            found[name] = f"crash: {type(error).__name__}"
    return found


def effect(it, mac, offset, before, after, part):
    """(kind, case, what differs) of an altered program."""
    address, is_code = it.address(offset), part in CODE
    alike = twins().compare(before, after) if is_code else "other"
    if alike == "same":
        return "equivalent", "", ""
    if part not in RUN:
        return "unknown", "", "not run here"
    is_reached = False
    for name, (outcome, reached, steps) in it.originals().items():
        if address not in reached or (name == LONG and is_reached):
            continue
        if name == LONG and not part:
            return "unknown", "", "only the long case reaches it"
        is_reached = True
        new = it.machine.run(mac, it.cases()[name], 2 * steps + 100_000, changed=address & -4 if is_code else None)
        difference = outcome.difference(new)
        if difference:
            return "differs", name, f"{difference}: {getattr(new, difference)}"
    if not is_reached:
        return "unknown", "", "not reached"
    return "unknown", "", "only the order differs" if alike == "order" else "no difference seen"


def trial(job):
    name, offset, bit, folder = job
    it = pair(name)
    start, _, part, label = it.where(offset)
    mac = bytearray(it.mac)
    mac[offset] ^= 1 << bit
    at = offset & -4
    before, after = (struct.unpack_from("<I", data, at)[0] for data in (it.mac, mac))
    kind, case, what = effect(it, mac, offset, before, after, part)
    return {"pair": name, "offset": offset, "bit": bit, "part": part, "label": label, "in": at - start,
            "before": before, "after": after, "effect": kind, "case": case, "what": what,
            "refusals": refusals(it, it.elf, mac, Path(folder))}


def drawn(rng, spans, count):
    """Bits of these (offset, size) spans, all equally likely and none twice."""
    total = 8 * sum(size for _, size in spans)
    for number in sorted(rng.sample(range(total), min(total, count))):
        for start, size in spans:
            if number < 8 * size:
                yield start + number // 8, number % 8
                break
            number -= 8 * size


def sample(it, rng):
    for part in range(len(PARTS)):
        yield from drawn(rng, [(start, size) for start, size, which, _ in it.spans if which == part],
                         OTHER if part else COMPARED)


LINUX = ("Linux file: compared functions", "Linux file: their symbols", "Linux file: headers")


def linux_parts(it):
    """The parts of the Linux file, which the checks take as their reference, as (offset, size, function)."""
    table, = [section for section in elf_sections(it.elf) if section[1] == 2]
    names = elf_sections(it.elf)[table[6]]
    asked = set(it.names)
    symbols = [(at, 24, symbol_name(it.elf, names, at)) for at in range(table[4], table[4] + table[5], 24)]
    return {LINUX[0]: [(at, size, label) for label, _, size, at in it.functions if label in asked],
            LINUX[1]: [symbol for symbol in symbols if symbol[2] in asked],
            LINUX[2]: [(0, 64 + 56 * struct.unpack_from("<H", it.elf, 56)[0], "file and program headers"),
                       (struct.unpack_from("<Q", it.elf, 40)[0], 64 * len(elf_sections(it.elf)), "section headers")]}


def extent(check, elf, names):
    """What the check compares when this is the Linux file: a start and an end for each thing."""
    if check == "validate.py":
        ranges = {name: (address, address + size) for name, address, size, _ in validate._functions(elf)}
        return {name: ranges[name] for name in names}
    (first, _, last), code, _, _ = holds.image_of(elf)
    return {"the code": (0, code), "the read-only data": (0, first["file"]), "the variables": (0, last["file"]),
            "the variables' room": (0, last["memory"])}


def linux_trial(job):
    """The same with a bit of the Linux file, next to the whole Mac program. A pass should still mean what it did."""
    name, offset, bit, folder = job
    it = pair(name)
    part, start, label = next((part, start, label) for part, spans in linux_parts(it).items()
                              for start, size, label in spans if start <= offset < start + size)
    data = bytearray(it.elf)
    data[offset] ^= 1 << bit
    found = {"pair": name, "part": part, "offset": hex(offset), "bit": bit, "function": label,
             "at": hex(offset - start), "verdicts": {}}
    for check, refusal in refusals(it, data, it.mac, Path(folder)).items():
        if refusal:
            found["verdicts"][check] = "refused"
            continue
        asked, compared = (extent(check, bytes(elf), it.names) for elf in (it.elf, data))
        less = [thing for thing, (low, high) in asked.items() if compared[thing][0] > low or compared[thing][1] < high]
        found["verdicts"][check] = "passed, but compared less" if less else "passed"
        if less:
            before, after = ("{:#x} to {:#x}".format(*of[less[0]]) for of in (asked, compared))
            found |= {"before": before, "after": after, "difference": f"not all is compared of {less[0]}",
                      "passed by": ", ".join(filter(None, (found.get("passed by"), check)))}
    return found


def symbol_name(elf, names, at):
    start = names[4] + struct.unpack_from("<I", elf, at)[0]
    return elf[start:elf.index(b"\0", start)].decode()


FIELDS = ("pair", "part", "offset", "bit", "function", "at", "before", "after", "was", "became", "case", "difference",
          "passed by")


def row(found):
    is_code = found["part"] in CODE
    return {"pair": found["pair"], "offset": hex(found["offset"]), "bit": found["bit"], "part": PARTS[found["part"]],
            "function": found["label"], "at": hex(found["in"]), "before": f"{found['before']:08x}",
            "after": f"{found['after']:08x}", "was": disassemble(found["before"]) if is_code else "",
            "became": disassemble(found["after"]) if is_code else "", "case": found["case"],
            "difference": found["what"],
            "passed by": ", ".join(check for check, refusal in found["refusals"].items() if not refusal)}


def summary(it, trials):
    parts = []
    for part, size in enumerate(it.sizes()):
        mine = [found for found in trials if found["part"] == part]
        about = {"part": PARTS[part], "bytes": size, "altered": len(mine),
                 **{kind: sum(found["effect"] == kind for found in mine) for kind in EFFECTS},
                 "unknown because": dict(Counter(found["what"] for found in mine if found["effect"] == "unknown"))}
        for check in CHECKS:
            passed = [found for found in mine if not found["refusals"][check]]
            about[check] = {"refused": len(mine) - len(passed),
                            "passed": {kind: sum(found["effect"] == kind for found in passed) for kind in EFFECTS},
                            "passed_though_covered": sum(claims(check, part, found["in"]) for found in passed)}
        if not part:  # Here a refusal has to name the word that was altered.
            wanted = {"validate.py": lambda found: f"{found['label']}+{found['in']:#x} differs in Mac image",
                      "holds.py": lambda found: f"the word at {it.address(found['offset'] & -4):#x} is not the image's"}
            about["refused_at_the_word"] = {check: sum(found["refusals"][check] == reason(found) for found in mine)
                                            for check, reason in wanted.items()}
        parts.append(about)
    crates = Counter()
    for label, _, size, _ in it.functions:
        crate, is_rattle, _ = label.partition("::")
        crates[("application" if crate in ("cat", "app", "kernels") else "library") if is_rattle else "runtime"] += size
    return {"elf": digest(it.elf), "mac": digest(it.mac), "functions": len(it.functions), "compared": len(it.names),
            "function_bytes": dict(crates), "parts": parts}


def show(results):
    for name, about in results["pairs"].items():
        print(f"\n{name}: validate.py can compare {about['compared']} of {about['functions']} functions")
        print(f"{'':28} {'':>8} {'':>7} | {'validate.py':^38} | {'holds.py':^38}")
        columns = f"{'refused':>8} {'equivalent':>11} {'differs':>8} {'unknown':>8}"
        print(f"{'part':28} {'bytes':>8} {'altered':>7} | {columns} | {columns}")
        for it in about["parts"]:
            line = f"{it['part']:28} {it['bytes']:8,} {it['altered']:7}"
            for check in CHECKS:
                same, differs, unknown = (it[check]["passed"][kind] for kind in EFFECTS)
                line += f" | {it[check]['refused']:8} {same:11} {differs:8} {unknown:8}"
            print(line)
        for it in about["linux_parts"]:
            print(it["part"], {check: it[check] for check in CHECKS})


def limited():
    """Lets a check fail that wants gigabytes because of an altered size, before the machine does."""
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))


def measure(options):
    options.out.mkdir(parents=True, exist_ok=True)
    checks = {name: digest(Path(module.__file__).read_bytes()) for name, module in zip(CHECKS, (validate, holds))}
    results, misses = {"seed": SEED, "checks": checks, "pairs": {}}, []
    for name in options.only:
        it = pair(name)
        rng = random.Random(f"{SEED} {name}")
        with tempfile.TemporaryDirectory() as folder:
            jobs = [(name, *bit, folder) for bit in sample(it, rng)]
            # Every bit of the headers, since the few that matter are easily missed.
            linux_jobs = [(name, *bit, folder) for part, spans in linux_parts(it).items()
                          for bit in drawn(rng, [span[:2] for span in spans], 1 << 20 if part == LINUX[2] else OTHER)]
            with Pool(initializer=limited) as pool:
                linux = pool.map(linux_trial, linux_jobs, chunksize=8)
            it.originals()  # Once, before the processes start.
            with Pool(initializer=os.nice, initargs=(5,)) as pool:
                trials = pool.map(trial, jobs, chunksize=8)
        about = summary(it, trials)
        about["linux_parts"] = [{"part": part, **{check: Counter(found["verdicts"][check] for found in linux
                                                                 if found["part"] == part) for check in CHECKS}}
                                for part in LINUX]
        about["cases"] = {case: {"outcome": vars(outcome), "instructions": steps}
                          for case, (outcome, _, steps) in it.originals().items()}
        results["pairs"][name] = about
        print(name, "done", flush=True)
        misses += [row(found) for found in trials
                   if found["effect"] == "differs" and not all(found["refusals"].values())]
        misses += [found for found in linux if "difference" in found]
    (options.out / "results.json").write_text(json.dumps(results, indent=1) + "\n")
    with (options.out / "misses.tsv").open("w", newline="") as file:
        writer = csv.DictWriter(file, FIELDS, delimiter="\t", lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(misses)
    show(results)
    covered = {check: sum(part[check]["passed_though_covered"] for about in results["pairs"].values()
                          for part in about["parts"]) for check in CHECKS}
    print(f"\n{len(misses)} misses, passed by", dict(Counter(it["passed by"] for it in misses)))
    print("altered in the Mac program where a check says it looks, and passed by it:", covered)
    return any(covered.values())


def replay(line):
    with (HERE / "misses.tsv").open(newline="") as file:
        wanted = list(csv.DictReader(file, delimiter="\t"))[line - 2]
    is_linux = wanted["part"] in LINUX
    with tempfile.TemporaryDirectory() as folder:
        job = wanted["pair"], int(wanted["offset"], 16), int(wanted["bit"]), folder
        found = linux_trial(job) if is_linux else trial(job)
    again = found if is_linux else row(found)
    for field in FIELDS:
        print(f"{field:11} {again.get(field, '')}")
    if not is_linux:
        print(f"unaltered   {pair(wanted['pair']).originals()[found['case']][0]}")
    for check in CHECKS:
        print(f"{check:11} {found['verdicts'][check] if is_linux else found['refusals'][check] or 'passed'}")
    is_same = all(str(again.get(field, "")) == wanted[field] for field in FIELDS)
    print("the same as in misses.tsv" if is_same else "NOT the same as in misses.tsv")
    return not is_same


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=Path, nargs="?", default=HERE)
    parser.add_argument("--only", nargs="+", choices=PAIRS, default=PAIRS)
    parser.add_argument("--replay", type=int, metavar="LINE", help="a line of misses.tsv, whose first is the header")
    options = parser.parse_args()
    return replay(options.replay) if options.replay else measure(options)


if __name__ == "__main__":
    sys.exit(main())
