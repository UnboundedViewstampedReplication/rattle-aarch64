#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""A library with one exported function as a relocatable object and a static archive, on ARM64 Linux.

    python3 -B rattle/compiler/backend/aarch64/hosted/archive/check.py --rattle RATTLE --library source

RATTLE is a compiler that has `link --relocatable`. No proof is checked by this script.
"""
import collections
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[5] / "linux-arm64"))
import common

# The relocations that `src/relocatable.rt` writes, by the names that `readelf` gives them.
WRITTEN = {"R_AARCH64_ABS64", "R_AARCH64_PREL64", "R_AARCH64_PREL32", "R_AARCH64_ADR_PREL_PG_HI21",
           "R_AARCH64_ADD_ABS_LO12_NC", "R_AARCH64_LDST8_ABS_LO12_NC", "R_AARCH64_JUMP26",
           "R_AARCH64_CALL26"}
NEEDS = {"__ehdr_start", "exit", "mprotect", "pthread_create", "pthread_detach",
         "pthread_getspecific", "pthread_key_create", "pthread_self", "pthread_setspecific"}
COUNT = 100000000


def symbols(kit, path):
    """The global symbols that the object defines and needs."""
    defined, needed = set(), set()
    for line in kit.inside("readelf", "-W", "-s", path).splitlines():
        words = line.split()
        if len(words) >= 8 and words[4] == "GLOBAL":
            (needed if words[6] == "UND" else defined).add(words[7])
    return defined, needed


def relocations(kit, path):
    """How often each kind of relocation is in the object."""
    lines = (line.split() for line in kit.inside("readelf", "-W", "-r", path).splitlines())
    return collections.Counter(w[2] for w in lines if len(w) > 2 and w[2].startswith("R_"))


def change_a_kind(source, target):
    """A copy of the object whose first call is relocated as a 32-bit address."""
    data = bytearray(source.read_bytes())
    start = struct.unpack_from("<Q", data, 0x28)[0]
    size, count = struct.unpack_from("<HH", data, 0x3a)
    for at in range(start, start + size * count, size):
        kind, offset, length = struct.unpack_from("<4xI16xQQ", data, at)
        if kind != 4:  # SHT_RELA
            continue
        for entry in range(offset, offset + length, 24):
            if struct.unpack_from("<I", data, entry + 8)[0] == 283:  # CALL26
                struct.pack_into("<I", data, entry + 8, 258)  # ABS32
                target.write_bytes(data)
                return
    common.fail("the object has no call to change")


def make(kit, level, folder):
    """The object, the archive and the program, in a new folder."""
    out, step, objects = kit.objects(HERE / "sum.rt", level, "sum", folder=folder)
    (out / "main.c").write_bytes((HERE / "main.c").read_bytes())
    step("link", "--unproved", "--relocatable", "--crate-name", "sum", "--output", "sum.o", *objects)
    kit.inside("ar", "rcsD", "libsum.a", "sum.o", cwd=out)
    kit.inside(kit.cc, "-O2", "main.c", "libsum.a", "-pthread", "-o", "app", cwd=out)
    return out


def main():
    kit = common.Kit(__doc__)
    total = sum(i * i for i in range(10)), (COUNT - 1) * COUNT * (2 * COUNT - 1) // 6 % 2**64
    wanted = f"sum {total[1]}\nsmall {total[0]}\nsampled 1\nthreads 1\n"
    for level in common.LEVELS:
        out, again = make(kit, level, f"{level}-first"), make(kit, level, f"{level}-second")
        for name in ("sum.o", "libsum.a"):
            kit.inside("cmp", out / name, again / name)
        head = kit.inside("readelf", "-W", "-h", out / "sum.o")
        if "REL (Relocatable file)" not in head or "AArch64" not in head:
            common.fail("sum.o isn't a relocatable AArch64 object")
        defined, needed = symbols(kit, out / "sum.o")
        if defined != {"sum_squares"} or needed != NEEDS:
            common.fail(f"sum.o defines {sorted(defined)} and needs {sorted(needed)}")
        found = relocations(kit, out / "sum.o")
        if not found or not set(found) <= WRITTEN:
            common.fail(f"sum.o has the relocations {dict(found)}")
        print(f"{level}: relocations " + ", ".join(f"{k} {n}" for k, n in sorted(found.items())))
        code, got, err = kit.command(["./app"], cwd=out, env={}, timeout=600)
        if code or got != wanted:
            common.fail(f"{level}: the program ended with {code} and said {got!r} {err[:500]}")
        print(f"{level}: object and archive the same twice, cc linked, the program ran with 1 thread")

        # Controls: a changed relocation kind is found, and so is a symbol that is missing.
        change_a_kind(out / "sum.o", out / "changed.o")
        odd = set(relocations(kit, out / "changed.o")) - WRITTEN
        if odd != {"R_AARCH64_ABS32"}:
            common.fail(f"{level}: the changed relocation wasn't found: {odd}")
        kit.inside("objcopy", "--localize-symbol=sum_squares", "sum.o", "short.o", cwd=out)
        code, _, err = kit.command([kit.cc, "-O2", "main.c", "short.o", "-pthread", "-o", "short"], cwd=out)
        if code == 0 or "undefined reference to `sum_squares'" not in err:
            common.fail(f"{level}: the C link went on without the export: {code} {err[:300]}")
        print(f"{level} controls: {', '.join(odd)} is not a kind that is written; "
              "without the symbol cc doesn't link")
    print("PASS")


if __name__ == "__main__":
    main()
