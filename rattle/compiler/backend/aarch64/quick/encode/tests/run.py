#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""Runs the code that the encoder wrote, on this AArch64 core.

usage: run.py CASES.OUT RUNS.TSV

RUNS.TSV has a line for each run: a case's name, a tab, the four arguments (`x0` to `x3`) apart by
commas, a tab, and the value that the code returns in `x0`. Numbers are decimal or `0x`, and may be
negative. A run that takes more than ten seconds has looped. Needs `gcc`.
"""

import os
import subprocess
import sys
import tempfile

C = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>

typedef uint64_t (*code_t)(uint64_t, uint64_t, uint64_t, uint64_t);

int main(int argc, char **argv) {
  if (argc != 6) return 2;
  FILE *f = fopen(argv[1], "rb");
  if (!f) return 3;
  fseek(f, 0, SEEK_END);
  long size = ftell(f);
  fseek(f, 0, SEEK_SET);
  void *m = mmap(0, size + 4096, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
  if (m == MAP_FAILED) return 4;
  if (fread(m, 1, size, f) != (size_t)size) return 5;
  __builtin___clear_cache((char *)m, (char *)m + size);
  uint64_t r = ((code_t)m)(strtoull(argv[2], 0, 0), strtoull(argv[3], 0, 0), strtoull(argv[4], 0, 0),
                           strtoull(argv[5], 0, 0));
  printf("%llu\n", (unsigned long long)r);
  return 0;
}
"""


def read_output(path):
    cases = {}
    name = None
    for line in open(path):
        line = line.rstrip("\n")
        if line.startswith("case "):
            name = line[5:]
            cases[name] = None
        elif line == "declined" or line.startswith("reloc "):
            pass
        elif name is not None and cases[name] is None:
            words = []
            for item in line.split():
                if "*" in item:
                    word, count = item.split("*")
                    words += [int(word, 16)] * int(count)
                else:
                    words.append(int(item, 16))
            cases[name] = words
    return cases


def number(text):
    return int(text, 0) % (1 << 64)


def main():
    cases = read_output(sys.argv[1])
    runs = [line.rstrip("\n").split("\t") for line in open(sys.argv[2]) if line.strip() and not line.startswith("#")]
    failures = 0
    with tempfile.TemporaryDirectory() as work:
        source = os.path.join(work, "exec.c")
        program = os.path.join(work, "exec")
        open(source, "w").write(C)
        subprocess.run(["gcc", "-O1", "-o", program, source], check=True)
        for name, arguments, expected in runs:
            if cases.get(name) is None:
                print(f"{name}: the program wrote no such case")
                failures += 1
                continue
            path = os.path.join(work, name + ".bin")
            with open(path, "wb") as f:
                for word in cases[name]:
                    f.write(word.to_bytes(4, "little"))
            args = [str(number(a)) for a in (arguments.split(",") + ["0"] * 4)[:4]]
            try:
                done = subprocess.run([program, path] + args, capture_output=True, text=True, timeout=10)
            except subprocess.TimeoutExpired:
                print(f"{name}({arguments}): it did not return")
                failures += 1
                continue
            if done.returncode != 0:
                print(f"{name}({arguments}): it stopped with {done.returncode}")
                failures += 1
                continue
            got = int(done.stdout)
            if got != number(expected):
                print(f"{name}({arguments}): returned {got}, expected {number(expected)}")
                failures += 1
    if failures:
        print(f"error: {failures} of {len(runs)} runs went wrong")
        sys.exit(1)
    print(f"{len(runs)} runs returned what they should")


main()
