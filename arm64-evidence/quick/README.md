# Quick against the baseline and rustc

This runs the same program three times on a Mac, compiled by Quick (Rattle's
development generator), by the baseline generator and by rustc, and compares
what each function gives. It also names the functions that Quick leaves to
the baseline generator.

On an Apple M2 Max with macOS 27.3, Quick, the baseline and rustc 1.100.1
agreed on every function and every trap case, with main's compiler of
27 December 2026 ([main.json](main.json)) and with the released 0.3.0 kit
([released.json](released.json)). The trap cases ran 11 times more with the same
results. Later versions of Quick are [not covered](#what-it-does-not-show).

| Class | What it runs | Functions | Values | Trap cases |
| --- | --- | ---: | ---: | ---: |
| [overflow](overflow.py) | Plain, wrapping, checked, overflowing and saturating arithmetic on the 12 integer types. The 8-bit types run on all 65,536 pairs. | 1,642 | 24,083,779 | 258 |
| [shifts](shifts.py) | Shifts and rotations by a variable, with counts of each width, in and out of range | 852 | 3,103,012 | 552 |
| [frames](frames.py) | Recursion up to 20,000 frames deep, directly, in pairs and through pointers, frames from 8 bytes to 2 MiB, up to 24 arguments | 90 | 3,355 | 2 |
| [indirect](indirect.py) | Function pointers in tables and structs, closures, `dyn`, and 40 random signatures | 51 | 3,180 | 2 |
| [indexed](indexed.py) | Reads and writes at variable and fixed places, for 20 element types of 1 to 4,100 bytes | 623 | 23,736 | 399 |
| [mixed](mixed.py) | Random functions that combine the others | 400 | 326,400 | 0 |

A trap case has to stop the process, such as an addition that overflows, a
shift by 32 of a `u32`, an index past the end or a recursion without an end.
Each ran in a process of its own. Rattle's programs stopped by `SIGILL`, or by
`SIGTRAP` where the stack ran out, before they printed a result. Quick and the
baseline always stopped in the same way, and rustc's program stopped in every
case too, with the reasons that the JSON files count.

**Atomic outcomes** are in [../atomics](../atomics/README.md). Its programs run
compare exchange on all pairs of six edge values for each integer type, so it
both succeeds and fails. Quick, O3 and the baseline give the values that the
definition says. None of the functions under test there falls back either.

## What Quick leaves to the baseline

Of the 3,749 functions under test, with their helpers, Quick compiled 3,747.
The other two hold an array of 2 MiB or more, and Quick takes no variable
above 1 MiB. None was left for its arithmetic, shifts, recursion, calls or
indices. These are left:

| What | Where | Does `--notes` say so? |
| --- | --- | --- |
| Operations on vectors | 290 functions of core and std, listed in [library.json](library.json). They include hash table lookups, ASCII and UTF-8 scans, searches in slices and strings, SIMD shuffles, and the vector versions of `exp`, `sin` and the like. The test program reached four: `has_in_lanes`, `Chars::count`, `start_after` and `ascii_start`. | Yes |
| System calls with more than six arguments | 8 functions of std: `linkat`, `renameat2`, `name_to_handle_at`, four for extended attributes, and `call_rename` | Yes |
| A variable above 1 MiB | `exceeds_at_last` in core, and two functions here | Yes |
| Generic code that its callers share | Generic functions and default trait methods that a pointer or `dyn` leads to. The test program has 40, three of them its own: `smaller`, `Shape::name` and `Shape::both`. In the atomics programs, four in std update atomics, such as the drop of an `Arc`. | **No** |
| Thunks, where a call through a pointer enters | All 907 in the Quick build | **No** |

Vectors are the main gap. The ARM64 version of Quick has no vector registers
yet (`HAS_VECTOR_REGISTERS` in
[vectors.rt](../../rattle/compiler/backend/aarch64/quick/src/data/vectors.rt)).

The generic code shows in the machine code. The baseline starts a function
with `stp x29, x30, [sp, #-16]!` and `mov x29, sp`. All 3,749 functions under
test start so in the baseline build. In the Quick build those that the notes
name do, and no other function under test. Thunks are often too short for a
frame. They are the baseline's in every build, since only it can write them
([thunks.rt](../../rattle/compiler/backend/aarch64/baseline/src/thunks.rt)).

The kit and main leave the same functions.

## Run it

On an Apple Silicon Mac with rustc, clang and LLD:

```sh
nice python3 arm64-evidence/quick/run.py OUT --host PREFIX/bin/rattle-host
nice python3 arm64-evidence/quick/library.py OUT-LIBRARY --host PREFIX/bin/rattle-host
```

`--library` names the compiler's own library sources, if they aren't those of
this checkout. Each takes 4 to 7 minutes on a busy Mac. `run.py` builds the
program with each generator as an ARM64 Linux file, which names every
function, and turns that into a Mac program with the repository's translator.
The compiler's own Mac output has the same bytes, and so have the functions
in the program that runs.

[stops.c](stops.c) traces each trap case, so macOS writes no crash reports. On
a busy Mac a traced case sometimes stays suspended before it runs any code of
its own. It then starts again after 20 seconds, and the log says so.

## What it does not show

- It is a test with chosen and random inputs, and no proof.
- All programs were built with `--unproved`.
- The vector code that falls back isn't tested here beyond what the programs
  use.
- Main's `rattle-host` is the `rattle/` tree 77c423930871, compiled by the
  kit's compiler. Quick stayed the same until commit 0e862899b, which adds its
  proofs, changes its source and gives it four more crates. The comparison has
  not been repeated since. [generations.py](../../macos/hosted/GENERATIONS.md)
  can't build that compiler yet: it expects 214 crates and finds 218.
