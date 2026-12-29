#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exports of a Mac library with arguments of many sizes, called from C, against the same functions in C.
The signatures are drawn with a fixed seed, long enough that some arguments are on the stack. Takes the
compiler as `build.py` does:

  python3 macos/library/test_signatures.py --image MY_IMAGE
"""
from pathlib import Path
import random
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
SEED, FUNCTIONS = 2029, 96
C = {"bool": "bool", "u8": "uint8_t", "i16": "int16_t", "u32": "uint32_t", "u64": "uint64_t",
     "u128": "__uint128_t", "f32": "float", "f64": "double"}
STRUCTS = {
    "Byte": ["u8"], "Two": ["i16", "i16"], "Three": ["u8", "u8", "u8"], "Twelve": ["u32", "u32", "u32"],
    "Pair": ["u64", "u64"], "Wide": ["u128"], "Mixed": ["u32", "f32"], "Large": ["u64", "u64", "u64"],
    "Single": ["f32"], "Floats": ["f32", "f32"], "Triple": ["f32", "f32", "f32"], "Doubles": ["f64", "f64"],
    "Big": ["f64", "f64", "f64"],
}
# Scalars come more often than any struct.
KINDS = [*C] * 3 + [*STRUCTS]


def signatures():
    draw = random.Random(SEED)
    for _ in range(FUNCTIONS):
        # Some start with whole words or floats, so that what follows is on the stack.
        first = draw.choice([[], ["u64"] * 8, ["f64"] * 8, ["u64"] * 7, ["u64"] * 8 + ["f64"] * 8])
        yield first + [draw.choice(KINDS) for _ in range(draw.randint(3, 12))]


def sources():
    rust = ["use std::alloc::Heap;", "", "#[global_allocator]", "static HEAP: Heap = Heap;"]
    for name, fields in STRUCTS.items():
        listed = " ".join(f"pub m{i}: {t}," for i, t in enumerate(fields))
        rust += ["", "#[repr(C)]", "#[derive(Clone, Copy)]", f"pub struct {name} {{ {listed} }}"]
    host = ["#include <stdbool.h>", "#include <stdio.h>", '#include "signatures.h"', ""]
    calls = []
    draw = random.Random(SEED + 1)
    for at, kinds in enumerate(signatures()):
        leaves, values = [], []
        for n, kind in enumerate(kinds):
            members = STRUCTS.get(kind, [kind])
            chosen = [str(1 if t == "bool" else draw.randint(2, 200)) for t in members]
            leaves += [(f"a{n}.m{i}" if kind in STRUCTS else f"a{n}", t) for i, t in enumerate(members)]
            values.append(f"({kind}){{{', '.join(chosen)}}}" if kind in STRUCTS else chosen[0])
        body = "".join(f"\n        .wrapping_add(({leaf} as u64).wrapping_mul({k}))"
                       for k, (leaf, _) in enumerate(leaves, 1))
        listed = ", ".join(f"a{n}: {kind}" for n, kind in enumerate(kinds))
        rust += ["", "#[unsafe(no_mangle)]", f'pub extern "C" fn f{at}({listed}) -> u64 {{',
                 f"    0u64{body}", "}"]
        spelled = ", ".join(f"{C.get(kind, kind)} a{n}" for n, kind in enumerate(kinds))
        total = " + ".join(f"(uint64_t){leaf} * {k}" for k, (leaf, _) in enumerate(leaves, 1))
        host.append(f"__attribute__((noinline)) static uint64_t c{at}({spelled}) {{ return {total}; }}")
        calls.append(f'    differ += same("f{at}", f{at}({", ".join(values)}), c{at}({", ".join(values)}));')
    host += ["", "static int same(const char *name, uint64_t got, uint64_t want) {",
             "    if (got == want) return 0;", '    printf("%s ", name);', "    return 1;", "}", "",
             "int main(void) {", "    setvbuf(stdout, 0, _IONBF, 0);", "    int differ = 0;", *calls,
             f'    printf("%d of {FUNCTIONS} differ from C\\n", differ);', "    return differ != 0;", "}"]
    return "\n".join(rust) + "\n", "\n".join(host) + "\n"


def main():
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        rust, host = sources()
        (work / "signatures.rt").write_text(rust)
        (work / "signatures.crates").write_text("signatures signatures.rt std\n")
        (work / "host.c").write_text(host)
        out = work / "out"
        subprocess.run([sys.executable, "-B", HERE / "build.py", *sys.argv[1:], work / "signatures.crates",
                        "--name", "signatures", "-o", out], check=True)
        flags = (out / "link-flags").read_text().split()
        subprocess.run(["/usr/bin/xcrun", "clang", "-Wall", "-Werror", "-O1", work / "host.c", "-I", out,
                        out / "libsignatures.a", *flags, "-o", work / "host"], check=True)
        done = subprocess.run([work / "host"], capture_output=True, text=True, timeout=60)
        if (done.returncode, done.stdout) != (0, f"0 of {FUNCTIONS} differ from C\n"):
            sys.exit(f"FAIL {done.returncode} {done.stdout[-1500:]}{done.stderr}")
        print(f"PASS {done.stdout.strip()}, seed {SEED}")


if __name__ == "__main__":
    main()
