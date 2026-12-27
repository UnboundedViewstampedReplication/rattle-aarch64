#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare the unlinked code and metadata emitted by the two runtime entry points."""
from collections import Counter
from pathlib import Path
import struct
import sys

from check import DMB, SVC, check

SLOT = 0xC8E9FCD3       # casal x9, x19, [x6]
GUARD = 0xB4000029      # cbz x9, .+4


def require(ok, what):
    if not ok:
        raise ValueError(what)


def load(path):
    meta, code = [], {}
    for line in (path / "index.tsv").read_text().splitlines():
        kind, name, *data = line.split("\t")
        if kind == "R":
            offset, field, target = data
            code[name][1].append((int(offset), field, target))
            continue
        meta.append(line)
        if kind == "C":
            blob = (path / f"{name}.bin").read_bytes()
            require(name not in code and len(blob) % 4 == 0, name)
            code[name] = (struct.unpack(f"<{len(blob) // 4}I", blob), [])
    return meta, code


def relative(word, pc):
    """Return all non-immediate bits and the byte target of an internal reference."""
    if word & 0x7C000000 == 0x14000000:  # B, BL
        bits, shift = 26, 0
    elif word & 0xFF000010 == 0x54000000 or word & 0x7E000000 == 0x34000000:
        bits, shift = 19, 5             # B.cond, CBZ, CBNZ
    elif word & 0x7E000000 == 0x36000000:
        bits, shift = 14, 5             # TBZ, TBNZ
    elif word & 0x9F000000 == 0x10000000:
        require(not word & 0x60000000, "non-word ADR")
        bits, shift = 19, 5             # ADR with immlo = 0
    else:
        require(word & 0x9F000000 != 0x90000000 and word & 0x3B000000 != 0x18000000,
                "unexpected internal ADRP or literal load")
        return None
    mask = (1 << bits) - 1
    units = (word >> shift) & mask
    if units >= 1 << (bits - 1):
        units -= 1 << bits
    return word & ~(mask << shift), pc + 4 * units


def compare(name, before, after, counts):
    old, rel = before
    new, actual_rel = after
    if name == "_ignore_action":  # data embedded in .text
        require(before == after, name)
        return
    symbols = {offset for offset, _, _ in rel}
    mapped, branches, j = {}, [], 0
    for i, original in enumerate(old):
        pc = 4 * i
        mapped[pc] = 4 * j               # entry before a newly inserted prefix
        where = f"{name}+{pc} -> +{4*j}"
        require(j < len(new), where)
        if pc in symbols:
            require(original == new[j], f"relocation placeholder {where}")
        elif original & 0xFFE0001F == SVC:
            require(new[j:j+3] == (DMB, original, DMB), f"trap {where}")
            counts["svc"] += 1
            j += 2
        elif original & 0x3FE0FC00 == 0x08E0FC00:
            require(name == "_spawn" and original == SLOT and new[j:j+2] == (GUARD, SLOT),
                    f"slot CAS {where}")
            counts["cas"] += 1
            j += 1
        else:
            branch = relative(original, pc)
            if branch is None:
                require(original == new[j], f"changed instruction {where}")
            else:
                got = relative(new[j], 4 * j)
                require(got and got[0] == branch[0], f"branch opcode {where}")
                branches.append((branch[1], got[1], where))
                counts["branches"] += 1
                counts["retargeted"] += original != new[j]
        j += 1
    require(j == len(new), f"{name} trailing words")
    mapped[4 * len(old)] = 4 * j
    for target, actual, where in branches:
        require(mapped.get(target) == actual, f"branch destination {where}")
    expected = [(mapped[off], kind, target) for off, kind, target in rel if off < 4 * len(old)]
    require(len(expected) == len(rel) and expected == actual_rel, f"{name} relocations")
    counts["relocs"] += len(rel)
    counts["moved"] += sum(a != b for a, b in zip(rel, actual_rel))


def main(old, new):
    control = load(old / "stock")
    require(control == load(old / "linux") == load(new / "stock"), "stock Linux object changed")
    print(f"stock Linux unchanged across {len(control[1])} code definitions")
    for mode in ("linux", "libc"):
        baseline, before = load(old / mode)
        candidate, after = load(new / mode)
        require(baseline == candidate == control[0], f"{mode} imports, definitions or data")
        require(before["_start"] == control[1]["_start"] if mode == "linux"
                else before["_start"] != control[1]["_start"], f"{mode} startup")
        counts = Counter()
        for name, body in before.items():
            if name != "_start":
                require(body == control[1][name], f"{mode} control {name}")
            compare(name, body, after[name], counts)
        require(counts["cas"] == 2 and counts["branches"] and counts["relocs"], f"{mode} coverage")
        print(f"{mode} " + " ".join(f"{key}={value}" for key, value in sorted(counts.items())))
        require(check(new / mode) == 0, f"{mode} service coverage")
    print("PASS OW29 runtime objects, Linux and libc")


if __name__ == "__main__":
    main(*(Path(arg) for arg in sys.argv[1:]))
