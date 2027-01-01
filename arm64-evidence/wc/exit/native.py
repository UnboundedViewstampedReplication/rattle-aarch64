#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the words of Constant.antt and Addition.antt on Apple Silicon.

The words come from the checked files. The first two are the whole `main` of a program, whose exit status is read,
and the other two are a function that a C program calls. The words at both entries are read back.
"""
from pathlib import Path
import hashlib
import itertools
import platform
import random
import re
import struct
import subprocess
import tempfile

SOURCES = Path(__file__).resolve().parent.parent / "src"
MOVZ = 0xD2800000
CONSTANTS = [0, 1, 43, 255, 256, 298, 65535]
CORNERS = [0, 1, 2, 42, 2**31, 2**32 - 1, 2**32, 2**63 - 1, 2**63, 2**64 - 2, 2**64 - 1]
DRIVER = """
#include <inttypes.h>
#include <stdio.h>
#include <string.h>
extern uint64_t sum(uint64_t, uint64_t);
int main(void) {
    uint32_t words[2];
    uint64_t a, b;
    memcpy(words, (const void *)sum, sizeof words);
    printf("%08x %08x\\n", words[0], words[1]);
    while (scanf("%" SCNu64 " %" SCNu64, &a, &b) == 2) printf("%" PRIu64 "\\n", sum(a, b));
}
"""


def checked_words(name):
    text = (SOURCES / name).read_text()
    found = [int(word, 16) for word in re.findall(r"^  pub \w+ : Fetches image .* 0x([0-9A-F]{8})$", text, re.M)]
    if len(found) != 2:
        raise SystemExit(f"{name} has {len(found)} words")
    return found


def assembly(name, words):
    return f".text\n.p2align 2\n.globl _{name}\n_{name}:\n" + "".join(f"    .long 0x{word:08x}\n" for word in words)


def build(folder, name, sources):
    paths = []
    for file, text in sources.items():
        paths.append(folder / file)
        paths[-1].write_text(text)
    subprocess.run(["xcrun", "clang", "-arch", "arm64", "-O2", "-Wall", "-Werror", *paths, "-o", folder / name], check=True)
    return folder / name


def words_at_main(executable):
    """The two words where LC_MAIN says that the program starts."""
    data = executable.read_bytes()
    magic, _, _, kind, commands = struct.unpack_from("<5I", data)
    if (magic, kind) != (0xFEEDFACF, 2):
        raise SystemExit("not a 64-bit Mach-O program")
    at = 32
    for _ in range(commands):
        command, size = struct.unpack_from("<2I", data, at)
        if command == 0x80000028:
            return list(struct.unpack_from("<2I", data, struct.unpack_from("<Q", data, at + 8)[0]))
        at += size
    raise SystemExit("no LC_MAIN")


def status_of(folder, words):
    executable = build(folder, "constant", {"main.s": assembly("main", words)})
    if words_at_main(executable) != words:
        raise SystemExit("the program has other words")
    return subprocess.run([executable]).returncode


def main():
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise SystemExit("arm64 macOS required")
    constant, addition = checked_words("Constant.antt"), checked_words("Addition.antt")
    chip = subprocess.check_output(["sysctl", "-n", "machdep.cpu.brand_string"], text=True).strip()
    print(f"{chip}, macOS {platform.mac_ver()[0]}")
    for name in ("Constant.antt", "Addition.antt"):
        print(hashlib.sha256((SOURCES / name).read_bytes()).hexdigest(), f" src/{name}")
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        status = status_of(folder, constant)
        print("PASS" if status == 42 else "FAIL", f"main {constant[0]:08x} {constant[1]:08x}: status {status}")
        good = status == 42
        others = {n: status_of(folder, [MOVZ + 32 * n, constant[1]]) for n in CONSTANTS}
        same = all(status == n % 256 for n, status in others.items())
        print("PASS" if same else "FAIL", "main with another constant:",
              ", ".join(f"{n} gives {status}" for n, status in others.items()))
        rng = random.Random(6)
        pairs = list(itertools.product(CORNERS, CORNERS))
        pairs += [(rng.getrandbits(64), rng.getrandbits(64)) for _ in range(100000)]
        program = build(folder, "addition", {"sum.s": assembly("sum", addition), "driver.c": DRIVER})
        lines = subprocess.run([program], input="".join(f"{a} {b}\n" for a, b in pairs), text=True, check=True,
                               stdout=subprocess.PIPE).stdout.splitlines()
        right = lines[0] == f"{addition[0]:08x} {addition[1]:08x}" and \
            [int(line) for line in lines[1:]] == [(a + b) % 2**64 for a, b in pairs]
        wrapped = sum(a + b >= 2**64 for a, b in pairs)
        print("PASS" if right else "FAIL", f"sum {lines[0]}: {len(pairs)} pairs, {wrapped} of them past 2^64")
    raise SystemExit(not (good and same and right))


if __name__ == "__main__":
    main()
