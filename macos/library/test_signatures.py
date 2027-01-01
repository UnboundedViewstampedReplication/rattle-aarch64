#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exports of a Mac library with 9 to 14 arguments, called from C, against the same functions in C. The
signatures are drawn with a fixed seed, and every byte of every field takes part in the result. Each call
runs in its own process, so that all that differ are named. Also checks that the refusal for an older
compiler names each of those. Takes the compiler as `build.py` does:

  python3 macos/library/test_signatures.py --image MY_IMAGE
"""
from pathlib import Path
import random
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build

SEED, FUNCTIONS = 2029, 320
# Name in Rattle, name in C, bits of a value.
SCALARS = {"bool": ("bool", 1), "u8": ("uint8_t", 8), "i8": ("int8_t", 8), "u16": ("uint16_t", 16),
           "i16": ("int16_t", 16), "u32": ("uint32_t", 32), "i32": ("int32_t", 32), "u64": ("uint64_t", 64),
           "u128": ("unsigned __int128", 128), "f32": ("float", 24), "f64": ("double", 52),
           "*const u8": ("const uint8_t *", 40)}
STRUCTS = {
    "Byte": ["u8"], "Two": ["i16", "i8"], "Three": ["u8", "u8", "u8"], "Six": ["u32", "u16"],
    "Twelve": ["i32", "i32", "i32"], "Pair": ["u64", "u64"], "Wide": ["u128"], "Mixed": ["u32", "f32"],
    "Turned": ["f64", "u8"], "Single": ["f32"], "Floats": ["f32", "f32"], "Triple": ["f32", "f32", "f32"],
    "Quad": ["f32", "f32", "f32", "f32"], "Doubles": ["f64", "f64"], "Big": ["f64", "f64", "f64"],
    "Huge": ["f64", "f64", "f64", "f64"], "Large": ["u64", "u64", "u64"], "Odd": ["u32"] * 5,
    "Split": ["u64", "u128"],
}
# Scalars come more often than any struct.
KINDS = [*SCALARS] * 3 + [*STRUCTS]


def signatures():
    draw = random.Random(SEED)
    for _ in range(FUNCTIONS):
        count = draw.randint(9, 14)
        # Most use up a kind of register first, so that what follows is on the stack.
        first = draw.choice([[], ["u64"] * 8, ["f64"] * 8, ["u64"] * 7, ["u64"] * 8, ["f64"] * 7])
        first = first[:count - 2]
        yield first + [draw.choice(KINDS) for _ in range(count - len(first))]


def literal(draw, kind):
    bits = SCALARS[kind][1]
    if kind == "bool":
        return str(draw.randint(0, 1))
    number = draw.getrandbits(bits - 1) | 1
    if kind == "u128":
        return f"(((unsigned __int128){number >> 64}ULL << 64) | {number % 2**64}ULL)"
    if kind.startswith("i"):
        return str(-number)
    if kind.startswith("*"):
        return f"(const uint8_t *){number}ULL"
    return f"{number}ULL" if kind == "u64" else str(number)


def mixed(leaf, kind, rust):
    """The words that a leaf adds to the result."""
    if kind.startswith("*"):
        return [f"({leaf} as usize as u64)" if rust else f"(uint64_t)(uintptr_t){leaf}"]
    if kind == "u128":
        return ([f"(({leaf} & 0xffff_ffff_ffff_ffffu128) as u64)", f"(({leaf} >> 64) as u64)"] if rust
                else [f"(uint64_t){leaf}", f"(uint64_t)({leaf} >> 64)"])
    if not rust:
        return [f"(uint64_t){leaf}"]
    # `as` needs a number that fits, so the bits of a signed one are kept with `cast_unsigned`.
    return [f"(({leaf} as i64).cast_unsigned())" if kind.startswith("i") else f"({leaf} as u64)"]


def sources():
    """The Rattle crate, the C program, and each signature as `build.check_stack` takes it."""
    rust = ["use std::alloc::Heap;", "", "#[global_allocator]", "static HEAP: Heap = Heap;"]
    for name, fields in STRUCTS.items():
        listed = " ".join(f"pub m{i}: {t}," for i, t in enumerate(fields))
        rust += ["", "#[repr(C)]", "#[derive(Clone, Copy)]", f"pub struct {name} {{ {listed} }}"]
    host = ["#include <stdbool.h>", "#include <stdint.h>", "#include <stdio.h>", "#include <sys/wait.h>",
            "#include <unistd.h>", '#include "signatures.h"', ""]
    runs, listed_of = [], []
    draw = random.Random(SEED + 1)
    for at, kinds in enumerate(signatures()):
        leaves, values = [], []
        for n, kind in enumerate(kinds):
            members = STRUCTS.get(kind, [kind])
            chosen = [literal(draw, t) for t in members]
            leaves += [(f"a{n}.m{i}" if kind in STRUCTS else f"a{n}", t) for i, t in enumerate(members)]
            values.append(f"({kind}){{{', '.join(chosen)}}}" if kind in STRUCTS else chosen[0])
        in_rust = [word for leaf, t in leaves for word in mixed(leaf, t, True)]
        in_c = [word for leaf, t in leaves for word in mixed(leaf, t, False)]
        listed = [(f"a{n}", kind) for n, kind in enumerate(kinds)]
        listed_of.append(listed)
        body = "".join(f"\n    h = h.wrapping_mul(1000003).wrapping_add({word});" for word in in_rust)
        rust += ["", "#[unsafe(no_mangle)]",
                 f'pub extern "C" fn f{at}({", ".join(f"{a}: {t}" for a, t in listed)}) -> u64 {{',
                 f"    let mut h: u64 = 0;{body}", "    h", "}"]
        spelled = ", ".join(f"{SCALARS[t][0] if t in SCALARS else t} {a}" for a, t in listed)
        body = "".join(f" h = h * 1000003u + {word};" for word in in_c)
        host.append(f"__attribute__((noinline)) static uint64_t c{at}({spelled}) "
                    f"{{ uint64_t h = 0;{body} return h; }}")
        call = ", ".join(values)
        host.append(f"static int r{at}(void) {{ return f{at}({call}) != c{at}({call}); }}")
        runs.append(f"r{at}")
    host += ["", f"static int (*const runs[])(void) = {{ {', '.join(runs)} }};", "", "int main(void) {",
             "    int differ = 0;", f"    for (int i = 0; i < {FUNCTIONS}; i++) {{", "        int status = 0;",
             "        pid_t child = fork();", "        if (child == 0) _exit(runs[i]());",
             "        if (child < 0 || waitpid(child, &status, 0) != child) return 2;",
             '        if (status != 0) differ++, printf("f%d ", i);', "    }",
             f'    printf("%d of {FUNCTIONS} differ from C\\n", differ);', "    return differ != 0;", "}"]
    return "\n".join(rust) + "\n", "\n".join(host) + "\n", listed_of


def refused(name, listed):
    records = {struct: ", ".join(f"m{i}: {t}" for i, t in enumerate(fields)) for struct, fields in STRUCTS.items()}
    try:
        build.check_stack(name, listed, records)
    except ValueError:
        return True
    return False


def main():
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        rust, host, listed = sources()
        (work / "signatures.rt").write_text(rust)
        (work / "signatures.crates").write_text("signatures signatures.rt std\n")
        (work / "host.c").write_text(host)
        out = work / "out"
        subprocess.run([sys.executable, "-B", HERE / "build.py", *sys.argv[1:], work / "signatures.crates",
                        "--name", "signatures", "-o", out], check=True)
        flags = (out / "link-flags").read_text().split()
        subprocess.run(["/usr/bin/xcrun", "clang", "-Wall", "-Werror", work / "host.c", "-I", out,
                        out / "libsignatures.a", *flags, "-o", work / "host"], check=True)
        done = subprocess.run([work / "host"], capture_output=True, text=True, timeout=120)
        names = done.stdout.split("\n")[0].split(f"{FUNCTIONS} differ")[0].split()[:-2]
        allowed = [name for name in names if not refused(name, listed[int(name[1:])])]
        total = sum(refused(f"f{at}", one) for at, one in enumerate(listed))
        print(f"{done.stdout.strip()}\nthe refusal for an older compiler names {total} of them"
              + (f", but not {' '.join(allowed)}" if allowed else " and every one that differs"))
        if done.returncode or allowed:
            sys.exit(f"FAIL {done.returncode} {done.stderr}")
        print(f"PASS {FUNCTIONS} signatures, seed {SEED}")


if __name__ == "__main__":
    main()
