#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""Compares the words that the encoder writes with the GNU assembler's.

usage: check.py CASES.TSV... OUTPUT

Each CASES.TSV has a line for each case: its name, a tab, its assembly with the statements apart by ` ; `,
and optionally a tab and its relocations as `OFFSET FIELD SYMBOL`, apart by ` ; `. Assembly of
`declined` says that the encoder gives up. OUTPUT is what `tests:cases` printed. Needs `as`, `ld` and
`objcopy` for aarch64, which AS, LD and OBJCOPY may name.
"""

import os
import subprocess
import sys
import tempfile


def read_output(path):
    cases = {}
    name = None
    for line in open(path):
        line = line.rstrip("\n")
        if line.startswith("case "):
            name = line[5:]
            cases[name] = {"words": None, "relocs": [], "declined": False}
        elif line in ("declined", "refused"):
            cases[name]["declined"] = True
            cases[name]["refused"] = line == "refused"
        elif line.startswith("reloc "):
            cases[name]["relocs"].append(line[6:])
        elif name is not None and cases[name]["words"] is None:
            words = []
            for item in line.split():
                if "*" in item:
                    word, count = item.split("*")
                    words += [int(word, 16)] * int(count)
                else:
                    words.append(int(item, 16))
            cases[name]["words"] = words
    return cases


def assemble(text, work):
    if not text.strip():
        return []
    source = os.path.join(work, "case.s")
    with open(source, "w") as f:
        f.write(".arch armv8.1-a\n.text\n")
        for statement in text.split(" ; "):
            f.write("  " + statement + "\n")
    tools = [os.environ.get("AS", "as"), os.environ.get("LD", "ld"), os.environ.get("OBJCOPY", "objcopy")]
    obj, elf, binary = [os.path.join(work, n) for n in ("case.o", "case.elf", "case.bin")]
    for command in (
        [tools[0], source, "-o", obj],
        [tools[1], "-Ttext=0", "-e", "0", obj, "-o", elf],
        [tools[2], "-O", "binary", "-j", ".text", elf, binary],
    ):
        done = subprocess.run(command, capture_output=True, text=True)
        if done.returncode != 0:
            raise ValueError(done.stderr.strip())
    data = open(binary, "rb").read()
    return [int.from_bytes(data[i : i + 4], "little") for i in range(0, len(data), 4)]


def main():
    wanted = []
    for path in sys.argv[1:-1]:
        wanted += [line.rstrip("\n").split("\t") for line in open(path) if line.strip() and not line.startswith("#")]
    got = read_output(sys.argv[-1])
    failures = 0
    with tempfile.TemporaryDirectory() as work:
        for fields in wanted:
            name, text = fields[0], fields[1]
            relocs = fields[2].split(" ; ") if len(fields) > 2 and fields[2] else []
            if name not in got:
                print(f"{name}: the program wrote no such case")
                failures += 1
                continue
            have = got[name]
            if text == "declined":
                if not have["declined"]:
                    print(f"{name}: expected the encoder to decline")
                    failures += 1
                continue
            if have["declined"]:
                print(f"{name}: the encoder {'was refused by virtual' if have.get('refused') else 'declined'}")
                failures += 1
                continue
            try:
                want = assemble(text, work)
            except ValueError as error:
                print(f"{name}: the assembler refuses `{text}`: {error}")
                failures += 1
                continue
            if have["words"] != want:
                failures += 1
                print(f"{name}: words differ")
                limit = 16
                for index in range(max(len(want), len(have["words"]))):
                    a = want[index] if index < len(want) else None
                    b = have["words"][index] if index < len(have["words"]) else None
                    if a != b:
                        limit -= 1
                        print(f"  word {index}: assembler {a and f'{a:08x}'}, encoder {b and f'{b:08x}'}")
                        if limit == 0:
                            print("  ...")
                            break
            if have["relocs"] != relocs:
                failures += 1
                print(f"{name}: relocations differ\n  want {relocs}\n  have {have['relocs']}")
    extra = [name for name in got if name not in [w[0] for w in wanted] and not name.startswith("sem_")]
    for name in extra:
        print(f"{name}: no expectation in the cases file")
        failures += 1
    if failures:
        print(f"error: {failures} differences in {len(wanted)} cases")
        sys.exit(1)
    print(f"{len(wanted)} cases agree with the assembler")


main()
